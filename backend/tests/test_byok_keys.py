"""D5 (3A-961): customer BYOK keys + key lifecycle tests.

Real Fernet round-trips against one shared database: a FILE sqlite
DB locally, or the DATABASE_URL already in the environment (CI's
disposable PostgreSQL — startup wires the app to it, so the fixture
must use that same database; the D2 lesson). The master key is a
freshly generated Fernet key per module run — synthetic keys only
(``sk-test-...``), never a real key in code, tests, logs, tickets,
or PRs. No live provider call is ever made: the verify transport is
patched, and the chat test records the provider call instead of
sending it.

Covered: add/rotate/revoke/verify lifecycle + audit events, the
one-active-key rule, owner-only permissions (staff / outsider /
cross-tenant 403), bad-format 422, master-key-missing 503, the
byok.enabled switch (DEFAULT OFF) + its activation audit, the
tier -> model mapping (DB row + code fallback), the durable-run
cost_basis/key_id wiring (including the re-resolve inside the
publish step, which proves Fernet loads in the sandbox), the
leak scan (no key material in any response or audit event), the
master-key rotation script on synthetic data, and the chat
resolving the BYOK key before the platform key.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import ClassVar
from uuid import UUID

_TMP = tempfile.mkdtemp(prefix="aiba-byok-test-")
_DB_PATH = os.path.join(_TMP, "byok.db")
os.environ.setdefault(
    "WORKFLOW_LOCAL_DATA_DIR", os.path.join(_TMP, "workflow-data")
)

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import byok_keys as byok
from app import byok_keys_api
from app.main import app
from app.models import (
    Base,
    BusinessMembership,
    ByokKey,
    MembershipRole,
    ModelTierModel,
)

OWNER_A = "byok-owner-a"
OWNER_A2 = "byok-owner-a2"
STAFF_A = "byok-staff-a"
OWNER_B = "byok-owner-b"
KEY_1 = "sk-test-byok-first-key-0000000001"
KEY_2 = "sk-test-byok-second-key-00000002"
KEY_3 = "sk-test-byok-third-key-0000000003"
PLATFORM_KEY = "sk-test-platform-key-0000000001"
PERIOD = datetime.now(UTC).strftime("%Y-%m")


def _wait_for_run(client, business_id, run_id, want_status, timeout=30):
    """Poll one durable run until it reaches the wanted (derived) status."""
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        response = client.get(
            f"/api/v1/businesses/{business_id}/durable-runs/{run_id}"
        )
        assert response.status_code == 200, response.text
        last = response.json()
        if last["status"] == want_status:
            return last
        if last["status"] in ("failed",):
            raise AssertionError(f"run {run_id} failed: {last}")
        time.sleep(0.2)
    raise AssertionError(
        f"run {run_id} never reached {want_status}; last={last}"
    )


@pytest.fixture(scope="module")
def env():
    # Env-aware database (the D2 fixture pattern): CI sets
    # DATABASE_URL to the disposable PostgreSQL — use it; locally
    # DATABASE_URL is unset, so the fixture keeps its file sqlite
    # DB (the durable steps open their own session from
    # DATABASE_URL, so it must be a file the steps can see).
    existing_url = os.environ.get("DATABASE_URL", "").strip()
    use_env_db = bool(existing_url)
    if use_env_db:
        engine = create_engine(existing_url)
    else:
        engine = create_engine(
            f"sqlite+pysqlite:///{_DB_PATH}",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    # create_all does not run migrations, so seed the tier mapping
    # here — mirroring migration 0027 (production seeds it).
    # Insert only when a tier row is missing: the suite shares one
    # database per process (CI) and the tier column is the PK.
    with factory() as session:
        for tier, model in (
            ("standard", "gpt-4.1-mini"),
            ("premium", "gpt-4.1"),
        ):
            if session.scalar(select(ModelTierModel).where(
                ModelTierModel.tier == tier
            )) is None:
                session.add(ModelTierModel(
                    tier=tier, provider="openai", model=model,
                ))
        session.commit()
    previous_factory = getattr(app.state, "session_factory", None)
    previous_resolver = getattr(app.state, "principal_resolver", None)
    previous_database_url = os.environ.get("DATABASE_URL")
    previous_master_key = os.environ.get("BYOK_MASTER_KEY")
    previous_platform_key = os.environ.get("OPENAI_API_KEY")
    master_key = Fernet.generate_key().decode()
    app.state.session_factory = factory
    subject = {"value": OWNER_A}
    from app.security import AuthenticatedPrincipal

    app.state.principal_resolver = lambda request: AuthenticatedPrincipal(
        subject["value"]
    )
    os.environ["BYOK_MASTER_KEY"] = master_key
    os.environ.pop("OPENAI_API_KEY", None)
    with TestClient(app, raise_server_exceptions=False) as client:
        def as_user(value: str) -> None:
            subject["value"] = value

        def post(path, payload, expect=(200, 201)):
            response = client.post(path, json=payload)
            assert response.status_code in expect, response.text
            return response.json()

        # --- Business A: owner-a + owner-a2 + staff-a -------------------
        as_user(OWNER_A)
        a_id = post("/api/v1/businesses", {"name": "BYOK A", "currency_code": "EGP"})["id"]
        with factory() as session:
            session.add(BusinessMembership(
                business_id=UUID(a_id), user_subject=OWNER_A2,
                role=MembershipRole.OWNER,
            ))
            session.add(BusinessMembership(
                business_id=UUID(a_id), user_subject=STAFF_A,
                role=MembershipRole.STAFF,
            ))
            session.commit()
        # --- Business B: a different owner, for cross-tenant checks ----
        as_user(OWNER_B)
        b_id = post("/api/v1/businesses", {"name": "BYOK B", "currency_code": "EGP"})["id"]
        as_user(OWNER_A)

        # Seeding done — only now point the durable steps at the
        # file db (the D2 rule: a failed fixture must never leak a
        # sqlite URL into the rest of the suite).
        if not use_env_db:
            os.environ["DATABASE_URL"] = f"sqlite+pysqlite:///{_DB_PATH}"

        yield {
            "client": client, "factory": factory, "subject": subject,
            "a_id": a_id, "b_id": b_id, "as_user": as_user,
            "master_key": master_key,
        }

        if previous_database_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous_database_url
        if previous_master_key is None:
            os.environ.pop("BYOK_MASTER_KEY", None)
        else:
            os.environ["BYOK_MASTER_KEY"] = previous_master_key
        if previous_platform_key is None:
            os.environ.pop("OPENAI_API_KEY", None)
        else:
            os.environ["OPENAI_API_KEY"] = previous_platform_key
    # Shutdown (close_runtime) already deletes the session factory
    # when a database engine exists (CI) — a bare `del` here would
    # raise KeyError on the second delete. Guard both deletes.
    if previous_factory is None:
        if hasattr(app.state, "session_factory"):
            del app.state.session_factory
    else:
        app.state.session_factory = previous_factory
    if previous_resolver is None:
        if hasattr(app.state, "principal_resolver"):
            del app.state.principal_resolver
    else:
        app.state.principal_resolver = previous_resolver


def _fresh_business(env, name="BYOK Fresh"):
    """A new business owned by owner-a (each key-state test gets its
    own, so tests never depend on each other's keys)."""
    client = env["client"]
    env["as_user"](OWNER_A)
    response = client.post(
        "/api/v1/businesses", json={"name": name, "currency_code": "EGP"}
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _add_key(env, business_id, key, provider="openai"):
    client = env["client"]
    env["as_user"](OWNER_A)
    response = client.post(
        f"/api/v1/businesses/{business_id}/byok-keys",
        json={"provider": provider, "key": key},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _audit_items(env, business_id, prefix):
    client = env["client"]
    env["as_user"](OWNER_A)
    response = client.get(f"/api/v1/businesses/{business_id}/audit-events")
    assert response.status_code == 200, response.text
    return [
        item for item in response.json()["items"]
        if str(item.get("action", "")).startswith(prefix)
    ]


def _fingerprint(key):
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def test_add_key_returns_fingerprint_never_plaintext(env):
    business_id = _fresh_business(env, "BYOK Add")
    body = _add_key(env, business_id, KEY_1)
    assert body["provider"] == "openai"
    assert body["status"] == "active"
    assert body["key_fingerprint"] == _fingerprint(KEY_1)
    assert body["key_last4"] == KEY_1[-4:]
    assert "key" not in body
    assert "key_ciphertext" not in body
    # The stored ciphertext is not the plaintext and decrypts back.
    with env["factory"]() as session:
        row = session.scalar(select(ByokKey).where(
            ByokKey.id == UUID(body["id"]),
        ))
        assert row is not None
        assert row.key_ciphertext != KEY_1
        assert byok.decrypt_key(row.key_ciphertext) == KEY_1
    events = _audit_items(env, business_id, "byok_key.added")
    assert len(events) == 1
    assert KEY_1 not in json.dumps(events)


def test_add_second_key_rotates_first(env):
    business_id = _fresh_business(env, "BYOK Second")
    first = _add_key(env, business_id, KEY_1)
    second = _add_key(env, business_id, KEY_2)
    assert second["key_fingerprint"] == _fingerprint(KEY_2)
    assert second["id"] != first["id"]
    client = env["client"]
    env["as_user"](OWNER_A)
    old = client.get(
        f"/api/v1/businesses/{business_id}/byok-keys/{first['id']}"
    )
    assert old.status_code == 200, old.text
    assert old.json()["status"] == "rotated"
    rows = client.get(f"/api/v1/businesses/{business_id}/byok-keys")
    assert rows.status_code == 200, rows.text
    assert [row["status"] for row in rows.json()].count("active") == 1
    assert len(_audit_items(env, business_id, "byok_key.added")) == 2


def test_rotate_replaces_active_and_old_never_resolves(env, monkeypatch):
    business_id = _fresh_business(env, "BYOK Rotate")
    first = _add_key(env, business_id, KEY_1)
    client = env["client"]
    env["as_user"](OWNER_A)
    response = client.post(
        f"/api/v1/businesses/{business_id}/byok-keys/{first['id']}/rotate",
        json={"key": KEY_2},
    )
    assert response.status_code == 200, response.text
    replacement = response.json()
    assert replacement["status"] == "active"
    assert replacement["key_fingerprint"] == _fingerprint(KEY_2)
    # Rotating the already-rotated row is a conflict, not a new key.
    again = client.post(
        f"/api/v1/businesses/{business_id}/byok-keys/{first['id']}/rotate",
        json={"key": KEY_3},
    )
    assert again.status_code == 409, again.text
    # Resolution returns the NEW key only.
    toggle = client.post(
        f"/api/v1/businesses/{business_id}/byok-keys/toggle",
        json={"enabled": True},
    )
    assert toggle.status_code == 200, toggle.text
    monkeypatch.setenv("OPENAI_API_KEY", PLATFORM_KEY)
    with env["factory"]() as session:
        api_key, basis, key_id = byok.resolve_provider_key(
            session, business_id=UUID(business_id)
        )
        assert basis == "byok"
        assert str(key_id) == replacement["id"]
        assert api_key == KEY_2
    events = _audit_items(env, business_id, "byok_key.rotated")
    assert len(events) == 1
    assert KEY_2 not in json.dumps(events)


def test_revoke_never_resolves_and_falls_back_to_platform(env, monkeypatch):
    business_id = _fresh_business(env, "BYOK Revoke")
    added = _add_key(env, business_id, KEY_1)
    client = env["client"]
    env["as_user"](OWNER_A)
    toggle = client.post(
        f"/api/v1/businesses/{business_id}/byok-keys/toggle",
        json={"enabled": True},
    )
    assert toggle.status_code == 200, toggle.text
    monkeypatch.setenv("OPENAI_API_KEY", PLATFORM_KEY)
    with env["factory"]() as session:
        _key, basis, _kid = byok.resolve_provider_key(
            session, business_id=UUID(business_id)
        )
        assert basis == "byok"
    response = client.post(
        f"/api/v1/businesses/{business_id}/byok-keys/{added['id']}/revoke",
        json={},
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "revoked"
    # A revoked key never resolves: the platform key is used instead.
    with env["factory"]() as session:
        api_key, basis, key_id = byok.resolve_provider_key(
            session, business_id=UUID(business_id)
        )
        assert basis == "platform"
        assert api_key == PLATFORM_KEY
        assert key_id is None
    # Revoke / verify / rotate on a revoked row are conflicts.
    for verb in ("revoke", "verify", "rotate"):
        body = {"key": KEY_2} if verb == "rotate" else {}
        denied = client.post(
            f"/api/v1/businesses/{business_id}/byok-keys/{added['id']}/{verb}",
            json=body,
        )
        assert denied.status_code == 409, denied.text
    events = _audit_items(env, business_id, "byok_key.revoked")
    assert len(events) == 1


async def _fake_verify_ok(api_key, provider="openai"):
    return {"ok": True, "model_count": 3}


async def _fake_verify_rejected(api_key, provider="openai"):
    raise byok.ByokError("The provider rejected this key.")


def test_verify_success_audited(env, monkeypatch):
    business_id = _fresh_business(env, "BYOK Verify OK")
    added = _add_key(env, business_id, KEY_1)
    monkeypatch.setattr(
        byok_keys_api, "verify_key_with_provider", _fake_verify_ok
    )
    client = env["client"]
    env["as_user"](OWNER_A)
    response = client.post(
        f"/api/v1/businesses/{business_id}/byok-keys/{added['id']}/verify",
        json={},
    )
    assert response.status_code == 200, response.text
    assert response.json() == {
        "ok": True, "model_count": 3, "key_id": added["id"],
    }
    events = _audit_items(env, business_id, "byok_key.verified")
    assert len(events) == 1
    assert "3 models" in events[0]["change_summary"]


def test_verify_rejected_key_422_no_audit(env, monkeypatch):
    business_id = _fresh_business(env, "BYOK Verify Bad")
    added = _add_key(env, business_id, KEY_1)
    monkeypatch.setattr(
        byok_keys_api, "verify_key_with_provider", _fake_verify_rejected
    )
    client = env["client"]
    env["as_user"](OWNER_A)
    response = client.post(
        f"/api/v1/businesses/{business_id}/byok-keys/{added['id']}/verify",
        json={},
    )
    assert response.status_code == 422, response.text
    assert _audit_items(env, business_id, "byok_key.verified") == []


def test_permissions_staff_outsider_cross_tenant_403(env):
    business_id = _fresh_business(env, "BYOK Perms")
    added = _add_key(env, business_id, KEY_1)
    client = env["client"]
    # Staff of the same business: every key write/read is owner-only.
    env["as_user"](STAFF_A)
    # NOTE: staff-a is a member of business A only — use business A
    # for the staff checks (a staff member of another business is an
    # outsider here). Re-seed one key on business A for the checks.
    a_id = env["a_id"]
    env["as_user"](OWNER_A)
    a_key = _add_key(env, a_id, KEY_1)
    env["as_user"](STAFF_A)
    staff_denied = [
        ("POST", f"/api/v1/businesses/{a_id}/byok-keys", {"provider": "openai", "key": KEY_2}),
        ("GET", f"/api/v1/businesses/{a_id}/byok-keys", None),
        ("GET", f"/api/v1/businesses/{a_id}/byok-keys/{a_key['id']}", None),
        ("POST", f"/api/v1/businesses/{a_id}/byok-keys/{a_key['id']}/rotate", {"key": KEY_2}),
        ("POST", f"/api/v1/businesses/{a_id}/byok-keys/{a_key['id']}/revoke", {}),
        ("POST", f"/api/v1/businesses/{a_id}/byok-keys/{a_key['id']}/verify", {}),
        ("POST", f"/api/v1/businesses/{a_id}/byok-keys/toggle", {"enabled": True}),
    ]
    for method, url, body in staff_denied:
        response = client.request(method, url, json=body)
        assert response.status_code == 403, f"{method} {url}: {response.text}"
    # The tier mapping is member-level: staff may read it.
    tiers = client.get(f"/api/v1/businesses/{a_id}/byok-keys/model-tiers")
    assert tiers.status_code == 200, tiers.text
    # Outsider (no membership anywhere on this business) + the owner
    # of another business: 403 on the key surface.
    env["as_user"](OWNER_B)
    for method, url, body in [
        ("GET", f"/api/v1/businesses/{business_id}/byok-keys", None),
        ("GET", f"/api/v1/businesses/{business_id}/byok-keys/{added['id']}", None),
        ("POST", f"/api/v1/businesses/{business_id}/byok-keys/{added['id']}/revoke", {}),
    ]:
        response = client.request(method, url, json=body)
        assert response.status_code == 403, f"{method} {url}: {response.text}"
    env["as_user"]("byok-outsider")
    outsider = client.get(f"/api/v1/businesses/{business_id}/byok-keys")
    assert outsider.status_code == 403, outsider.text
    env["as_user"](OWNER_A)


def test_bad_format_422(env):
    business_id = _fresh_business(env, "BYOK Format")
    client = env["client"]
    env["as_user"](OWNER_A)
    for payload in (
        {"provider": "openai", "key": "not-a-key"},
        {"provider": "openai", "key": "sk-short"},
        {"provider": "openai", "key": "sk-test-has space inside-key-0001"},
        {"provider": "anthropic", "key": KEY_1},
    ):
        response = client.post(
            f"/api/v1/businesses/{business_id}/byok-keys", json=payload
        )
        assert response.status_code == 422, f"{payload}: {response.text}"
    assert client.get(f"/api/v1/businesses/{business_id}/byok-keys").json() == []


def test_master_key_missing_503(env, monkeypatch):
    business_id = _fresh_business(env, "BYOK No Master")
    client = env["client"]
    env["as_user"](OWNER_A)
    monkeypatch.delenv("BYOK_MASTER_KEY", raising=False)
    response = client.post(
        f"/api/v1/businesses/{business_id}/byok-keys",
        json={"provider": "openai", "key": KEY_1},
    )
    assert response.status_code == 503, response.text
    assert "BYOK is not configured" in response.json()["detail"]
    # The toggle does not need the master key — it still works.
    toggle = client.post(
        f"/api/v1/businesses/{business_id}/byok-keys/toggle",
        json={"enabled": True},
    )
    assert toggle.status_code == 200, toggle.text


def test_toggle_audits_activation_and_default_off(env, monkeypatch):
    business_id = _fresh_business(env, "BYOK Toggle")
    client = env["client"]
    env["as_user"](OWNER_A)
    # DEFAULT OFF: a fresh business resolves to platform/unconfigured.
    monkeypatch.setenv("OPENAI_API_KEY", PLATFORM_KEY)
    with env["factory"]() as session:
        _key, basis, _kid = byok.resolve_provider_key(
            session, business_id=UUID(business_id)
        )
        assert basis == "platform"
    on = client.post(
        f"/api/v1/businesses/{business_id}/byok-keys/toggle",
        json={"enabled": True},
    )
    assert on.status_code == 200, on.text
    assert on.json() == {"enabled": True}
    off = client.post(
        f"/api/v1/businesses/{business_id}/byok-keys/toggle",
        json={"enabled": False},
    )
    assert off.json() == {"enabled": False}
    assert len(_audit_items(env, business_id, "byok.activated")) == 1
    assert len(_audit_items(env, business_id, "byok.deactivated")) == 1


def test_disabled_switch_uses_platform_key(env, monkeypatch):
    business_id = _fresh_business(env, "BYOK Disabled")
    _add_key(env, business_id, KEY_1)
    monkeypatch.setenv("OPENAI_API_KEY", PLATFORM_KEY)
    with env["factory"]() as session:
        api_key, basis, _kid = byok.resolve_provider_key(
            session, business_id=UUID(business_id)
        )
        assert basis == "platform"
        assert api_key == PLATFORM_KEY
    client = env["client"]
    env["as_user"](OWNER_A)
    toggle = client.post(
        f"/api/v1/businesses/{business_id}/byok-keys/toggle",
        json={"enabled": True},
    )
    assert toggle.status_code == 200, toggle.text
    with env["factory"]() as session:
        api_key, basis, key_id = byok.resolve_provider_key(
            session, business_id=UUID(business_id)
        )
        assert basis == "byok"
        assert api_key == KEY_1
        assert key_id is not None


def test_model_tiers_mapping_and_code_fallback(env):
    client = env["client"]
    env["as_user"](OWNER_A)
    business_id = env["a_id"]
    response = client.get(f"/api/v1/businesses/{business_id}/byok-keys/model-tiers")
    assert response.status_code == 200, response.text
    tiers = {row["tier"]: row for row in response.json()}
    assert tiers["standard"] == {
        "tier": "standard", "provider": "openai", "model": "gpt-4.1-mini",
    }
    assert tiers["premium"] == {
        "tier": "premium", "provider": "openai", "model": "gpt-4.1",
    }
    # Code fallback: without a DB row the same mapping applies (a
    # database built with create_all, without the migration seed).
    from sqlalchemy import delete

    from app.durable_policies import model_for_tier

    with env["factory"]() as session:
        session.execute(
            delete(ModelTierModel).where(ModelTierModel.tier == "premium")
        )
        session.commit()
        assert model_for_tier(session, "premium") == ("openai", "gpt-4.1")
        session.add(ModelTierModel(
            tier="premium", provider="openai", model="gpt-4.1",
        ))
        session.commit()


def test_durable_run_records_byok_basis(env):
    """A run started with BYOK on records cost_basis=byok + key_id,
    and the publish step re-resolves the same key inside the sandbox
    (Fernet loads there — the run must COMPLETE, not fail)."""
    business_id = _fresh_business(env, "BYOK Run")
    added = _add_key(env, business_id, KEY_1)
    client = env["client"]
    env["as_user"](OWNER_A)
    for key in ("durable_engine.enabled", "byok.enabled"):
        switch = client.put(
            f"/api/v1/businesses/{business_id}/settings/{key}",
            json={"setting_value": "true"},
        )
        assert switch.status_code == 200, switch.text
    # NOTE: byok.enabled is written through the generic settings
    # endpoint here (the same key the toggle writes); the toggle
    # endpoint is the audited path — the switch read is identical.
    start = client.post(
        f"/api/v1/businesses/{business_id}/durable-runs/month-end",
        json={"period": PERIOD},
    )
    assert start.status_code == 201, start.text
    run_id = start.json()["id"]
    assert start.json()["cost_basis"] == "byok"
    assert start.json()["key_id"] == added["id"]
    parked = _wait_for_run(
        client, business_id, run_id, "waiting_for_approval"
    )
    assert parked["steps_completed"] == 2
    approve = client.post(
        f"/api/v1/businesses/{business_id}/durable-runs/{run_id}/approve",
        json={"decision": "approved"},
    )
    assert approve.status_code == 200, approve.text
    done = _wait_for_run(client, business_id, run_id, "completed")
    assert done["cost_basis"] == "byok"
    assert done["key_id"] == added["id"]
    assert done["result"]["status"] == "published"
    cost_events = [
        item for item in _audit_items(env, business_id, "durable_run.cost")
        if str(item.get("target_id")) == run_id
    ]
    assert len(cost_events) == 1
    assert "cost basis byok" in cost_events[0]["change_summary"]


# --- Wave A batch 3 (3A-973 / DRN-019) ------------------------------
# The durable layer records the provider + model from the REAL chat
# resolution (byok_keys.resolve_chat_provider_key) — the same path
# the chat uses. Every key here is a synthetic trial key
# (``sk-test-...`` / ``AIza-test-...``); no live provider call is
# ever made — the month-end flow resolves the key, never calls it.
GEMINI_TRIAL_KEY = "AIza-test-wavea3-gemini-0000000001"


def _enable_durable_and_byok(env, business_id):
    client = env["client"]
    env["as_user"](OWNER_A)
    for key in ("durable_engine.enabled", "byok.enabled"):
        switch = client.put(
            f"/api/v1/businesses/{business_id}/settings/{key}",
            json={"setting_value": "true"},
        )
        assert switch.status_code == 200, switch.text


def _enable_durable_only(env, business_id):
    client = env["client"]
    env["as_user"](OWNER_A)
    switch = client.put(
        f"/api/v1/businesses/{business_id}/settings/durable_engine.enabled",
        json={"setting_value": "true"},
    )
    assert switch.status_code == 200, switch.text


def _run_month_end_to_completion(env, business_id):
    """Start a month-end run, approve the parked draft, wait for the
    completed run; return (start view, completed view)."""
    client = env["client"]
    env["as_user"](OWNER_A)
    start = client.post(
        f"/api/v1/businesses/{business_id}/durable-runs/month-end",
        json={"period": PERIOD},
    )
    assert start.status_code == 201, start.text
    run_id = start.json()["id"]
    parked = _wait_for_run(
        client, business_id, run_id, "waiting_for_approval"
    )
    assert parked["steps_completed"] == 2
    approve = client.post(
        f"/api/v1/businesses/{business_id}/durable-runs/{run_id}/approve",
        json={"decision": "approved"},
    )
    assert approve.status_code == 200, approve.text
    done = _wait_for_run(client, business_id, run_id, "completed")
    return start.json(), done


def test_durable_run_records_real_provider_gemini(env, monkeypatch):
    """DRN-019: a gemini-only business (trial key, switch ON, no
    platform key) records provider gemini + the gemini registry
    model — before this fix the layer defaulted to openai/platform
    and recorded no provider at all."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    business_id = _fresh_business(env, "BYOK Gemini Run")
    added = _add_key(env, business_id, GEMINI_TRIAL_KEY, provider="gemini")
    _enable_durable_and_byok(env, business_id)
    start, done = _run_month_end_to_completion(env, business_id)
    assert start["cost_basis"] == "byok"
    assert start["key_id"] == added["id"]
    assert done["cost_basis"] == "byok"
    assert done["key_id"] == added["id"]
    assert done["result"]["provider"] == "gemini"
    assert done["result"]["model"] == "gemini-3.1-flash-lite"
    assert done["result"]["status"] == "published"
    started = _audit_items(env, business_id, "durable_run.started")
    assert any(
        "provider gemini (gemini-3.1-flash-lite)" in item["change_summary"]
        for item in started
    )
    cost_events = [
        item for item in _audit_items(env, business_id, "durable_run.cost")
        if str(item.get("target_id")) == start["id"]
    ]
    assert len(cost_events) == 1
    assert "provider gemini (gemini-3.1-flash-lite)" in (
        cost_events[0]["change_summary"]
    )


def test_durable_run_records_platform_provider(env, monkeypatch):
    """DRN-019: no BYOK keys + a platform key -> provider openai,
    model gpt-4.1-mini (the standard tier row), cost_basis platform."""
    business_id = _fresh_business(env, "BYOK Platform Run")
    _enable_durable_only(env, business_id)
    monkeypatch.setenv("OPENAI_API_KEY", PLATFORM_KEY)
    start, done = _run_month_end_to_completion(env, business_id)
    assert start["cost_basis"] == "platform"
    assert start["key_id"] is None
    assert done["cost_basis"] == "platform"
    assert done["result"]["provider"] == "openai"
    assert done["result"]["model"] == "gpt-4.1-mini"
    assert done["result"]["status"] == "published"


def test_durable_run_records_unconfigured_provider(env, monkeypatch):
    """DRN-019: no BYOK keys and no platform key -> provider openai
    (the resolution default), cost_basis unconfigured."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    business_id = _fresh_business(env, "BYOK Unconfigured Run")
    _enable_durable_only(env, business_id)
    start, done = _run_month_end_to_completion(env, business_id)
    assert start["cost_basis"] == "unconfigured"
    assert start["key_id"] is None
    assert done["cost_basis"] == "unconfigured"
    assert done["result"]["provider"] == "openai"
    assert done["result"]["model"] == "gpt-4.1-mini"
    assert done["result"]["status"] == "published"


def test_leak_scan_no_key_material(env, monkeypatch):
    """The spike's leak proof as a test: the plaintext keys and
    their ciphertexts appear NOWHERE in any API response or audit
    event — only fingerprints + last4 leave the server."""
    business_id = _fresh_business(env, "BYOK Leak")
    first = _add_key(env, business_id, KEY_1)
    client = env["client"]
    env["as_user"](OWNER_A)
    monkeypatch.setattr(
        byok_keys_api, "verify_key_with_provider", _fake_verify_ok
    )
    client.post(
        f"/api/v1/businesses/{business_id}/byok-keys/{first['id']}/verify",
        json={},
    )
    client.post(
        f"/api/v1/businesses/{business_id}/byok-keys/{first['id']}/rotate",
        json={"key": KEY_2},
    )
    client.post(
        f"/api/v1/businesses/{business_id}/byok-keys/toggle",
        json={"enabled": True},
    )
    responses = []
    responses.append(client.get(f"/api/v1/businesses/{business_id}/byok-keys").text)
    rows = client.get(f"/api/v1/businesses/{business_id}/byok-keys").json()
    for row in rows:
        responses.append(client.get(
            f"/api/v1/businesses/{business_id}/byok-keys/{row['id']}"
        ).text)
    responses.append(client.get(
        f"/api/v1/businesses/{business_id}/audit-events"
    ).text)
    responses.append(client.get(
        f"/api/v1/businesses/{business_id}/byok-keys/model-tiers"
    ).text)
    blob = "\n".join(responses)
    with env["factory"]() as session:
        ciphertexts = [
            row.key_ciphertext
            for row in session.scalars(select(ByokKey).where(
                ByokKey.business_id == UUID(business_id)
            )).all()
        ]
    for secret in (KEY_1, KEY_2, *ciphertexts):
        assert secret not in blob, f"key material leaked: {secret[:12]}..."
    # The fingerprint + last4 ARE visible (that is their purpose).
    assert _fingerprint(KEY_1) in blob
    assert KEY_1[-4:] in blob


def _load_rotation_script():
    import importlib.util

    path = (
        Path(__file__).resolve().parent.parent
        / "scripts" / "rotate_byok_master_key.py"
    )
    spec = importlib.util.spec_from_file_location(
        "rotate_byok_master_key", path
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_rotation_script_reencrypts_on_synthetic_data(env):
    business_id = _fresh_business(env, "BYOK Rotation")
    added = _add_key(env, business_id, KEY_1)
    module = _load_rotation_script()
    new_master = Fernet.generate_key().decode()
    with env["factory"]() as session:
        row = session.scalar(select(ByokKey).where(
            ByokKey.id == UUID(added["id"])
        ))
        original_ciphertext = row.key_ciphertext
    # A tampered row aborts the whole rotation: nothing is written.
    with env["factory"]() as session:
        row = session.scalar(select(ByokKey).where(
            ByokKey.id == UUID(added["id"])
        ))
        row.key_ciphertext = "AAAA-invalid-ciphertext"
        session.commit()
    with env["factory"]() as session:
        from cryptography.fernet import InvalidToken

        with pytest.raises(InvalidToken):
            module.reencrypt_all(
                session, old_master=env["master_key"], new_master=new_master
            )
        session.rollback()
    with env["factory"]() as session:
        row = session.scalar(select(ByokKey).where(
            ByokKey.id == UUID(added["id"])
        ))
        assert row.key_ciphertext == "AAAA-invalid-ciphertext"
        row.key_ciphertext = original_ciphertext
        session.commit()
    # Happy path: every row re-encrypts under the new master...
    with env["factory"]() as session:
        count = module.reencrypt_all(
            session, old_master=env["master_key"], new_master=new_master
        )
        session.commit()
        assert count >= 1
        row = session.scalar(select(ByokKey).where(
            ByokKey.id == UUID(added["id"])
        ))
        assert row is not None
        new_ciphertext = row.key_ciphertext
    # ...the row decrypts under the NEW master and not under the old one.
    old_env = os.environ.get("BYOK_MASTER_KEY")
    try:
        os.environ["BYOK_MASTER_KEY"] = new_master
        assert byok.decrypt_key(new_ciphertext) == KEY_1
        os.environ["BYOK_MASTER_KEY"] = env["master_key"]
        with pytest.raises(byok.ByokUnavailableError):
            byok.decrypt_key(new_ciphertext)
    finally:
        if old_env is None:
            os.environ.pop("BYOK_MASTER_KEY", None)
        else:
            os.environ["BYOK_MASTER_KEY"] = old_env
    # Identical masters are refused before any write.
    with (
        env["factory"]() as session,
        pytest.raises(ValueError, match="must differ"),
    ):
        module.reencrypt_all(
            session, old_master=new_master, new_master=new_master
        )
    # ...and back under the fixture master, so no later test (or the
    # matrix suite) finds rows it cannot decrypt.
    with env["factory"]() as session:
        count = module.reencrypt_all(
            session, old_master=new_master, new_master=env["master_key"]
        )
        session.commit()
        assert count >= 1
        row = session.scalar(select(ByokKey).where(
            ByokKey.id == UUID(added["id"])
        ))
        assert byok.decrypt_key(row.key_ciphertext) == KEY_1


class _RecordingAsyncClient:
    """Stands in for httpx.AsyncClient; records the provider call,
    answers stubbed (the provider-payload test's pattern)."""

    calls: ClassVar[list] = []

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, url, *, headers, json):
        type(self).calls.append(
            {"url": url, "headers": headers, "payload": json}
        )
        return _StubResponse()


class _StubResponse:
    status_code = 200

    def json(self):
        return {
            "choices": [{
                "message": {
                    "content": json.dumps(
                        {"answer": "stubbed provider answer", "source_ids": []}
                    )
                }
            }]
        }


def test_chat_uses_byok_key_then_platform_key(env, monkeypatch):
    from app import assistant_api

    business_id = _fresh_business(env, "BYOK Chat")
    _add_key(env, business_id, KEY_1)
    monkeypatch.setenv("OPENAI_API_KEY", PLATFORM_KEY)
    monkeypatch.setattr(assistant_api.httpx, "AsyncClient", _RecordingAsyncClient)
    client = env["client"]
    env["as_user"](OWNER_A)
    # BYOK ON: the chat uses the business's own key, not the platform's.
    toggle = client.post(
        f"/api/v1/businesses/{business_id}/byok-keys/toggle",
        json={"enabled": True},
    )
    assert toggle.status_code == 200, toggle.text
    _RecordingAsyncClient.calls = []
    response = client.post(
        f"/api/v1/businesses/{business_id}/assistant/chat",
        json={"message": "How many invoices are there?"},
    )
    assert response.status_code == 200, response.text
    assert len(_RecordingAsyncClient.calls) == 1
    call = _RecordingAsyncClient.calls[0]
    assert call["headers"]["Authorization"] == f"Bearer {KEY_1}"
    assert PLATFORM_KEY not in json.dumps(call)
    assert call["payload"]["model"] == "gpt-4.1-mini"
    # BYOK OFF: the same chat falls back to the platform key.
    off = client.post(
        f"/api/v1/businesses/{business_id}/byok-keys/toggle",
        json={"enabled": False},
    )
    assert off.status_code == 200, off.text
    _RecordingAsyncClient.calls = []
    response = client.post(
        f"/api/v1/businesses/{business_id}/assistant/chat",
        json={"message": "How many invoices are there?"},
    )
    assert response.status_code == 200, response.text
    assert len(_RecordingAsyncClient.calls) == 1
    assert _RecordingAsyncClient.calls[0]["headers"]["Authorization"] == (
        f"Bearer {PLATFORM_KEY}"
    )
