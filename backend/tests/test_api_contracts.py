"""API contract tests (D7, Phase 2): the v1 surface is FROZEN.

Every test here pins a promise a client may rely on — response
shapes, the designed refusal shapes, and the version endpoints —
so a later change that breaks a v1 client fails CI before merge
(docs/API_VERSIONING.md). A pinned value changes only with a
deliberate contract decision, never as a side effect of a refactor.

Env-aware fixture (the D2/BYOK pattern): CI's DATABASE_URL when
present, a file sqlite DB locally.
"""
from __future__ import annotations

import os
import re
import tempfile
from uuid import UUID

_TMP = tempfile.mkdtemp(prefix="aiba-contracts-test-")
_DB_PATH = os.path.join(_TMP, "contracts.db")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.feature_switches import FEATURE_DEFAULTS
from app.main import app
from app.models import Base, BusinessSetting
from app.security import AuthenticatedPrincipal

OWNER_A = "contracts-owner-a"
OUTSIDER = "contracts-outsider"


@pytest.fixture(scope="module")
def env():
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
    previous_factory = getattr(app.state, "session_factory", None)
    previous_resolver = getattr(app.state, "principal_resolver", None)
    app.state.session_factory = factory
    subject = {"value": OWNER_A}
    app.state.principal_resolver = lambda request: AuthenticatedPrincipal(
        subject["value"]
    )
    try:
        yield {"client": TestClient(app), "factory": factory, "subject": subject}
    finally:
        if previous_factory is None:
            delattr(app.state, "session_factory")
        else:
            app.state.session_factory = previous_factory
        if previous_resolver is None:
            delattr(app.state, "principal_resolver")
        else:
            app.state.principal_resolver = previous_resolver


@pytest.fixture(scope="module")
def business_id(env):
    response = env["client"].post(
        "/api/v1/businesses",
        json={"name": "Contract Workspace", "currency_code": "EGP"},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _set_setting(env, business_id: str, key: str, value: str) -> None:
    with env["factory"]() as session:
        session.add(BusinessSetting(
            business_id=UUID(business_id), setting_key=key, setting_value=value
        ))
        session.commit()


def test_version_endpoint_contract(env):
    # The root /version endpoint is the client's staleness check:
    # exact keys, the app version, a 12-hex commit (or "unknown"
    # off CI), and a known environment name.
    response = env["client"].get("/version")
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"version", "commit", "environment", "deploymentMode"}
    assert body["version"] == app.version
    assert body["commit"] == "unknown" or re.fullmatch(r"[0-9a-f]{12}", body["commit"])
    assert body["environment"] in {"unknown", "development", "preview", "production"}
    assert body["deploymentMode"] in {"unknown", "demo", "production", "development"}


def test_health_endpoint_contract(env):
    response = env["client"].get("/health")
    assert response.status_code == 200, response.text
    assert response.json() == {"status": "ok"}


def test_v2_version_endpoint_contract(env):
    # v2 discovery (D7): the namespace exists, v1 is frozen, the
    # deprecation policy is announced in the response itself.
    response = env["client"].get("/api/v2/version")
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {
        "api_version", "status", "supported_versions",
        "v1_status", "deprecation_policy",
    }
    assert body["api_version"] == "v2"
    assert body["status"] == "preview"
    assert body["supported_versions"] == ["v1", "v2"]
    assert body["v1_status"] == "frozen"
    assert "No v1 field is deprecated" in body["deprecation_policy"]


def test_v1_business_contract(env, business_id):
    # A v1 read keeps its exact shape: the keys a client was
    # promised, no more and no less.
    response = env["client"].get(f"/api/v1/businesses/{business_id}")
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {
        "id", "name", "currency_code", "locale", "timezone",
        "contact_email", "phone", "address", "is_active",
        "created_at", "updated_at",
    }
    assert body["id"] == business_id
    assert body["name"] == "Contract Workspace"
    assert body["currency_code"] == "EGP"
    assert body["is_active"] is True


def test_features_endpoint_contract(env, business_id):
    # D7: the resolved feature states — every registered feature,
    # each with an enabled bit and a killed bit, plus the tier the
    # defaults came from. HR is OFF by default at every tier.
    response = env["client"].get(f"/api/v1/businesses/{business_id}/features")
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"business_id", "size_tier", "features"}
    assert body["business_id"] == business_id
    assert body["size_tier"] == "small"
    assert set(body["features"]) == set(FEATURE_DEFAULTS)
    for key, state in body["features"].items():
        assert set(state) == {"enabled", "killed"}, key
        assert isinstance(state["enabled"], bool)
        assert isinstance(state["killed"], bool)
    assert body["features"]["hr"] == {"enabled": False, "killed": False}


def test_features_endpoint_override_and_kill(env, business_id, monkeypatch):
    # A per-business override flips the resolved bit; the operator
    # kill switch then beats it — and says so in the payload.
    _set_setting(env, business_id, "hr.enabled", "true")
    response = env["client"].get(f"/api/v1/businesses/{business_id}/features")
    assert response.json()["features"]["hr"] == {"enabled": True, "killed": False}
    monkeypatch.setenv("FEATURE_HR_KILL", "1")
    response = env["client"].get(f"/api/v1/businesses/{business_id}/features")
    assert response.json()["features"]["hr"] == {"enabled": False, "killed": True}


def test_features_endpoint_auth_contract(env, business_id):
    # Unauthenticated -> 401; an authenticated non-member -> 403
    # with no side effects (the matrix pins the same for the row,
    # this pins the shape).
    previous_resolver = app.state.principal_resolver
    try:
        # A resolver returning None is the unauthenticated actor
        # (get_principal answers 401); a MISSING resolver is a
        # 503 host misconfiguration, not an anonymous caller.
        app.state.principal_resolver = lambda request: None
        response = env["client"].get(f"/api/v1/businesses/{business_id}/features")
        assert response.status_code == 401, response.text
    finally:
        app.state.principal_resolver = previous_resolver
    env["subject"]["value"] = OUTSIDER
    try:
        response = env["client"].get(f"/api/v1/businesses/{business_id}/features")
        assert response.status_code == 403, response.text
    finally:
        env["subject"]["value"] = OWNER_A


def test_hr_disabled_refusal_contract(env, business_id):
    # The designed refusal for a disabled feature (D7 shared gate):
    # 422 with the canonical detail — never a raw error, never a 500.
    # (The hr.enabled=true row from the override test above belongs
    # to the same fixture business, so use a fresh business here.)
    response = env["client"].post(
        "/api/v1/businesses",
        json={"name": "Refusal Workspace", "currency_code": "EGP"},
    )
    assert response.status_code == 201, response.text
    fresh_id = response.json()["id"]
    response = env["client"].get(f"/api/v1/businesses/{fresh_id}/hr/shift")
    assert response.status_code == 422, response.text
    assert response.json() == {"detail": "HR is disabled for this business."}
