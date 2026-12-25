import hashlib
import os
import threading
import time
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.models import Business, BusinessMembership, MembershipRole, PlatformRoleGrant

_COUNTER_DDL = """
CREATE TABLE demo_rate_limit_counters (
    key_hash VARCHAR(64) PRIMARY KEY,
    window_start_epoch BIGINT NOT NULL,
    request_count INTEGER NOT NULL CONSTRAINT ck_demo_rate_limit_count_positive CHECK (request_count > 0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
)
"""
ORIGIN = "https://ai-business-assistant-web-git-aiba-pl-c6b9d8-abdullahomarrefaat.vercel.app"


def _sqlite_factory():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with engine.begin() as connection:
        connection.execute(text(_COUNTER_DDL))
        Business.__table__.create(connection)
        BusinessMembership.__table__.create(connection)
        PlatformRoleGrant.__table__.create(connection)
    return sessionmaker(bind=engine), engine


@pytest.fixture
def demo_db(monkeypatch):
    factory, engine = _sqlite_factory()
    business_a, business_b = uuid4(), uuid4()
    with factory() as session:
        session.add_all([
            Business(id=business_a, name="Synthetic A", currency_code="EGP"),
            Business(id=business_b, name="Synthetic B", currency_code="EGP"),
        ])
        session.add_all([
            BusinessMembership(business_id=business_a, user_subject="firebase:test-project:uid-a", role=MembershipRole.OWNER),
            BusinessMembership(business_id=business_b, user_subject="firebase:test-project:uid-b", role=MembershipRole.OWNER),
        ])
        session.commit()
    monkeypatch.setattr(app.state, "session_factory", factory, raising=False)
    # Successful seed is the normal fixture state; failure cases override it.
    monkeypatch.setitem(app.state._state, "demo_seed_ready", True)
    monkeypatch.setenv("AIBA_DEPLOYMENT_MODE", "demo")
    monkeypatch.setenv("DEMO_LOGIN_ENABLED", "true")
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "test-project")
    monkeypatch.setenv("DEMO_TENANT_A_EMAIL", "tenant-a@example.invalid")
    monkeypatch.setenv("DEMO_TENANT_A_PASSWORD", "synthetic-password-a")
    monkeypatch.setenv("DEMO_TENANT_B_EMAIL", "tenant-b@example.invalid")
    monkeypatch.setenv("DEMO_TENANT_B_PASSWORD", "synthetic-password-b")
    monkeypatch.setenv("FIREBASE_WEB_API_KEY", "synthetic-public-web-api-key")
    monkeypatch.setenv("DEMO_TENANT_A_BUSINESS_ID", str(business_a))
    monkeypatch.setenv("DEMO_TENANT_B_BUSINESS_ID", str(business_b))
    monkeypatch.delenv("PLATFORM_SUPER_ADMIN_UIDS", raising=False)
    yield {"factory": factory, "engine": engine, "business_a": business_a, "business_b": business_b}
    engine.dispose()


@pytest.fixture
def demo_firebase(monkeypatch):
    from app import demo_auth_api
    calls = {"sign_ins": []}

    def sign_in(email, password):
        calls["sign_ins"].append(email)
        uid = {"tenant-a@example.invalid": "uid-a", "tenant-b@example.invalid": "uid-b"}.get(email)
        if uid is None or password != f"synthetic-password-{uid[-1]}":
            raise LookupError("unknown synthetic identity")
        return SimpleNamespace(uid=uid, email=email, id_token=f"id-token-{uid}",
                               refresh_token=f"refresh-token-{uid}", expires_in=3600)

    monkeypatch.setattr(demo_auth_api, "sign_in_demo_identity", sign_in)
    return calls


def post(slot="A", *, headers=None, body=None):
    request_headers = {"Origin": ORIGIN}
    if headers:
        request_headers.update(headers)
    return TestClient(app).post(
        "/api/v1/demo/session",
        json=body if body is not None else {"tenant_slot": slot},
        headers=request_headers,
    )


def test_demo_session_fails_closed_when_startup_seed_is_not_ready(demo_db, demo_firebase, monkeypatch):
    monkeypatch.setitem(app.state._state, "demo_seed_ready", False)
    response = post("A")
    assert response.status_code == 503
    assert demo_firebase["sign_ins"] == []
    assert demo_firebase["sign_ins"] == []


def test_demo_session_requires_explicit_demo_mode_and_kill_switch(demo_db, monkeypatch):
    monkeypatch.setenv("AIBA_DEPLOYMENT_MODE", "production")
    assert post().status_code == 404
    monkeypatch.setenv("AIBA_DEPLOYMENT_MODE", "demo")
    monkeypatch.setenv("DEMO_LOGIN_ENABLED", "false")
    assert post().status_code == 404


@pytest.mark.parametrize(("slot", "email", "uid"), [
    ("A", "tenant-a@example.invalid", "uid-a"),
    ("B", "tenant-b@example.invalid", "uid-b"),
])
def test_demo_session_uses_fixed_server_side_identity_and_workspace(demo_db, demo_firebase, slot, email, uid):
    response = post(slot)
    assert response.status_code == 200
    assert response.json() == {"id_token": f"id-token-{uid}", "refresh_token": f"refresh-token-{uid}",
                               "expires_in": 3600, "local_id": uid, "email": email}
    assert demo_firebase["sign_ins"] == [email]
    assert response.headers["cache-control"] == "no-store, private"
    assert response.headers["pragma"] == "no-cache"


def test_demo_session_rejects_missing_invalid_or_repeated_slot_without_fallback(demo_db, demo_firebase):
    client = TestClient(app)
    headers = {"Origin": ORIGIN}
    assert client.post("/api/v1/demo/session", headers=headers, json={}).status_code == 422
    assert client.post("/api/v1/demo/session", headers=headers, json={"tenant_slot": "C"}).status_code == 422
    assert client.post("/api/v1/demo/session", headers=headers, json={"tenant_slot": "A", "email": "evil"}).status_code == 422
    assert demo_firebase["sign_ins"] == []
    assert demo_firebase["sign_ins"] == []


def test_demo_session_requires_exact_allowlisted_origin(demo_db, demo_firebase):
    assert TestClient(app).post("/api/v1/demo/session", json={"tenant_slot": "A"}).status_code == 403
    assert post(headers={"Origin": "https://evil.example.test"}).status_code == 403
    assert post(headers={"Origin": "https://demo.example.test.evil.invalid"}).status_code == 403
    assert demo_firebase["sign_ins"] == []


def test_demo_session_uses_shared_origin_policy_without_legacy_environment_config(demo_db, demo_firebase, monkeypatch):
    monkeypatch.delenv("DEMO_LOGIN_ALLOWED_ORIGINS", raising=False)
    assert post("A").status_code == 200
    assert demo_firebase["sign_ins"] == ["tenant-a@example.invalid"]
    assert demo_firebase["sign_ins"] == ["tenant-a@example.invalid"]

    # A legacy wildcard value must not widen or replace the shared exact-origin policy.
    monkeypatch.setenv("DEMO_LOGIN_ALLOWED_ORIGINS", "*")
    assert post("B").status_code == 200
    denied = post(headers={"Origin": "https://evil.example.test"})
    assert denied.status_code == 403
    assert demo_firebase["sign_ins"] == ["tenant-a@example.invalid", "tenant-b@example.invalid"]


def test_demo_session_rejects_super_admin_and_delegated_platform_roles(demo_db, demo_firebase, monkeypatch):
    monkeypatch.setenv("PLATFORM_SUPER_ADMIN_UIDS", "firebase:test-project:uid-a")
    assert post("A").status_code == 403
    monkeypatch.delenv("PLATFORM_SUPER_ADMIN_UIDS")
    with demo_db["factory"]() as session:
        session.add(PlatformRoleGrant(
            user_subject="firebase:test-project:uid-a", role="workspace_operator", is_active=True,
            granted_by_subject="firebase:test-project:bootstrap", last_reason="synthetic test",
        ))
        session.commit()
    assert post("A").status_code == 403
    assert demo_firebase["sign_ins"] == []


def test_demo_session_rejects_extra_membership_and_wrong_workspace_mapping(demo_db, demo_firebase, monkeypatch):
    with demo_db["factory"]() as session:
        session.add(BusinessMembership(
            business_id=demo_db["business_b"], user_subject="firebase:test-project:uid-a",
            role=MembershipRole.STAFF,
        ))
        session.commit()
    assert post("A").status_code == 403
    assert demo_firebase["sign_ins"] == []


def test_demo_session_rejects_duplicate_slot_identity_or_workspace(demo_db, demo_firebase, monkeypatch):
    monkeypatch.setenv("DEMO_TENANT_B_EMAIL", "tenant-a@example.invalid")
    assert post("A").status_code == 503
    monkeypatch.setenv("DEMO_TENANT_B_EMAIL", "tenant-b@example.invalid")
    monkeypatch.setenv("DEMO_TENANT_B_BUSINESS_ID", str(demo_db["business_a"]))
    assert post("B").status_code == 503
    assert demo_firebase["sign_ins"] == []
    assert demo_firebase["sign_ins"] == []


def test_demo_session_rejects_inactive_workspace(demo_db, demo_firebase):
    with demo_db["factory"]() as session:
        business = session.get(Business, demo_db["business_a"])
        business.is_active = False
        session.commit()
    assert post("A").status_code == 403
    assert demo_firebase["sign_ins"] == []


def test_demo_session_rate_limit_and_fail_closed_store(demo_db, demo_firebase, monkeypatch):
    monkeypatch.setenv("DEMO_RATE_LIMIT_MAX_REQUESTS", "1")
    client = TestClient(app)
    headers = {"Origin": ORIGIN}
    assert client.post("/api/v1/demo/session", json={"tenant_slot": "A"}, headers=headers).status_code == 200
    limited = client.post("/api/v1/demo/session", json={"tenant_slot": "A"}, headers=headers)
    assert limited.status_code == 429
    assert 1 <= int(limited.headers["retry-after"]) <= 60
    assert demo_firebase["sign_ins"] == ["tenant-a@example.invalid"]


def test_demo_rate_limit_fails_closed_when_store_is_missing(demo_db, demo_firebase):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    previous_factory = getattr(app.state, "session_factory", None)
    app.state.session_factory = sessionmaker(bind=engine)
    try:
        assert post().status_code == 503
        assert demo_firebase["sign_ins"] == []
    finally:
        # TestClient lifespan shutdown may remove the runtime-owned factory.
        # Restore the enclosing fixture's factory explicitly before its
        # monkeypatch finalizer runs.
        if previous_factory is None:
            if hasattr(app.state, "session_factory"):
                del app.state.session_factory
        else:
            app.state.session_factory = previous_factory
        engine.dispose()


def _fake_request(factory, client_identity):
    return SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(session_factory=factory)),
        headers={"x-real-ip": client_identity},
        client=None,
    )


@pytest.mark.skipif(not os.getenv("AIBA_TEST_PG_DSN"), reason="disposable PostgreSQL DSN not provided")
def test_demo_rate_limit_concurrent_upserts_are_atomic(monkeypatch):
    from app.demo_auth_api import _enforce_demo_rate_limit
    dsn = os.environ["AIBA_TEST_PG_DSN"]
    database_name = dsn.rsplit("/", 1)[-1].split("?")[0]
    assert database_name.endswith("_test"), "concurrency test requires a disposable *_test database"
    monkeypatch.setenv("DEMO_RATE_LIMIT_MAX_REQUESTS", "100")
    monkeypatch.setenv("DEMO_RATE_LIMIT_WINDOW_SECONDS", "60")
    engine = create_engine(dsn)
    with engine.begin() as connection:
        connection.execute(text("DROP TABLE IF EXISTS demo_rate_limit_counters"))
        connection.execute(text(_COUNTER_DDL))
    factory = sessionmaker(bind=engine)
    errors = []
    identity = f"synthetic-{uuid4().hex}"
    def worker():
        try:
            _enforce_demo_rate_limit(_fake_request(factory, identity))
        except Exception as exc:
            errors.append(exc)
    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads: thread.start()
    for thread in threads: thread.join()
    assert not errors
    hashed = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    with factory() as session:
        count = session.execute(text(
            "SELECT request_count FROM demo_rate_limit_counters WHERE key_hash = :k"
        ), {"k": hashed}).scalar_one()
    assert count == 8
    engine.dispose()
