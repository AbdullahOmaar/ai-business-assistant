"""Wave A batch 2 (3A-971): BYK-017 — ``ai_configured`` reads BYOK.

The two status readers (the §9.9 system-status summary and
``GET .../operations/health``) used to look only at the platform
``OPENAI_API_KEY`` env var, so a business running on its own BYOK
key alone read ``false``. Both now resolve through
``byok_keys.ai_configured`` — active BYOK key first, then the
platform key — and fail CLOSED (``False``) when the master key
cannot decrypt the stored key: a status read must never 500.

Covered: nothing configured / platform key only / BYOK only /
BYOK key present with the switch OFF / master key broken (rotated
away AND malformed) — each asserted at the helper, at the §9.9
answer text, and at the operations-health endpoint. The BYOK
lifecycle itself (add/rotate/revoke/verify, the switch, the tier
mapping) is covered by ``test_byok_keys.py``; the durable-run
approval surface (DRN-015) is frontend-only and covered by
``assistant-workspace-durable-runs.spec.ts``.
"""
from __future__ import annotations

import os
import tempfile
from uuid import UUID

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import byok_keys
from app.assistant_reads import _system_status
from app.main import app
from app.models import Base
from app.security import AuthenticatedPrincipal

_TMP = tempfile.mkdtemp(prefix="aiba-wavea2-")
_DB_PATH = os.path.join(_TMP, "wavea2.db")

OWNER = "wavea2-owner"
KEY_1 = "sk-test-wavea2-byok-0000000000000001"
PLATFORM_KEY = "sk-test-wavea2-platform-0000000001"


@pytest.fixture(scope="module")
def env():
    # Env-aware database (the D2 fixture pattern): CI sets
    # DATABASE_URL to the disposable PostgreSQL — use it; locally
    # DATABASE_URL is unset, so the fixture keeps its file sqlite
    # DB. The master key is freshly generated per module run —
    # synthetic keys only, never a real key in code, tests, logs,
    # tickets, or PRs.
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
    previous_master_key = os.environ.get("BYOK_MASTER_KEY")
    previous_platform_key = os.environ.get("OPENAI_API_KEY")
    master_key = Fernet.generate_key().decode()
    app.state.session_factory = factory
    subject = {"value": OWNER}
    app.state.principal_resolver = lambda request: AuthenticatedPrincipal(
        subject["value"]
    )
    os.environ["BYOK_MASTER_KEY"] = master_key
    os.environ.pop("OPENAI_API_KEY", None)
    with TestClient(app, raise_server_exceptions=False) as client:
        yield {
            "client": client, "factory": factory,
            "master_key": master_key,
        }
    if previous_master_key is None:
        os.environ.pop("BYOK_MASTER_KEY", None)
    else:
        os.environ["BYOK_MASTER_KEY"] = previous_master_key
    if previous_platform_key is None:
        os.environ.pop("OPENAI_API_KEY", None)
    else:
        os.environ["OPENAI_API_KEY"] = previous_platform_key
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


def _fresh_business(env) -> UUID:
    """A new business owned by the fixture owner (each test gets its
    own, so no test depends on another's keys or switch state)."""
    response = env["client"].post(
        "/api/v1/businesses", json={"name": "Wave A2 Shop", "currency_code": "EGP"}
    )
    assert response.status_code == 201, response.text
    return UUID(response.json()["id"])


def _add_key(env, business_id: UUID) -> None:
    response = env["client"].post(
        f"/api/v1/businesses/{business_id}/byok-keys",
        json={"provider": "openai", "key": KEY_1},
    )
    assert response.status_code == 201, response.text


def _toggle(env, business_id: UUID, enabled: bool) -> None:
    response = env["client"].post(
        f"/api/v1/businesses/{business_id}/byok-keys/toggle",
        json={"enabled": enabled},
    )
    assert response.status_code == 200, response.text


def _ai_configured(env, business_id: UUID) -> bool:
    with env["factory"]() as session:
        return byok_keys.ai_configured(session, business_id=business_id)


def _system_status_answer(env, business_id: UUID) -> str:
    with env["factory"]() as session:
        return _system_status(
            session, business_id=business_id, arabic=False
        ).answer


def _operations_health(env, business_id: UUID) -> dict:
    response = env["client"].get(
        f"/api/v1/businesses/{business_id}/operations/health"
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_ai_configured_false_when_nothing_configured(env):
    business_id = _fresh_business(env)
    assert _ai_configured(env, business_id) is False
    assert "not configured" in _system_status_answer(env, business_id)
    assert _operations_health(env, business_id)["ai_configured"] is False


def test_ai_configured_true_with_platform_key_only(env, monkeypatch):
    business_id = _fresh_business(env)
    monkeypatch.setenv("OPENAI_API_KEY", PLATFORM_KEY)
    assert _ai_configured(env, business_id) is True
    assert "AI provider configured" in _system_status_answer(env, business_id)
    assert _operations_health(env, business_id)["ai_configured"] is True


def test_ai_configured_true_with_byok_only(env):
    business_id = _fresh_business(env)
    _add_key(env, business_id)
    _toggle(env, business_id, True)
    # No platform key in this module (the fixture pops it): the
    # business reads configured on its own key alone.
    assert _ai_configured(env, business_id) is True
    assert "AI provider configured" in _system_status_answer(env, business_id)
    assert _operations_health(env, business_id)["ai_configured"] is True


def test_ai_configured_false_when_byok_switch_off(env):
    business_id = _fresh_business(env)
    _add_key(env, business_id)
    # The switch stays OFF (DEFAULT): adding a key alone must not
    # light the flag — the platform key is the fallback, and there
    # is none.
    assert _ai_configured(env, business_id) is False
    assert "not configured" in _system_status_answer(env, business_id)
    assert _operations_health(env, business_id)["ai_configured"] is False


def test_ai_configured_false_when_master_key_broken(env, monkeypatch):
    business_id = _fresh_business(env)
    _add_key(env, business_id)
    _toggle(env, business_id, True)
    assert _ai_configured(env, business_id) is True
    # Rotated-away master: a different valid Fernet key cannot
    # decrypt the stored token — the read fails CLOSED, never 500.
    monkeypatch.setenv("BYOK_MASTER_KEY", Fernet.generate_key().decode())
    assert _ai_configured(env, business_id) is False
    health = _operations_health(env, business_id)
    assert health["ai_configured"] is False
    # Malformed master: _fernet() raises ByokUnavailableError too.
    monkeypatch.setenv("BYOK_MASTER_KEY", "not-a-fernet-key")
    assert _ai_configured(env, business_id) is False
    assert _operations_health(env, business_id)["ai_configured"] is False
