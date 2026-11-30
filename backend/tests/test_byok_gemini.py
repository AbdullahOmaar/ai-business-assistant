"""GEMINI trial (3A-967): the second BYOK provider — Google Gemini
through its OpenAI-compatible endpoint, for the owner's free-key
trial.

Same fixture pattern as test_byok_keys.py (env-aware DB, real
Fernet round-trips, synthetic keys only — the ``AIzaSy...-test``
values below are shaped like Google keys but are NOT real). No
live provider call is ever made: the verify transport is stubbed
and the chat records the provider call instead of sending it. The
live proof is a separate, local, disposable run (see the PR body).

Covered: the provider registry (URLs + tier defaults), gemini key
format + lifecycle independence per provider, the chat resolution
order (openai BYOK > gemini BYOK > platform > unconfigured),
per-provider verify (gemini models URL + the same status mapping),
provider-aware tier models (a DB row naming openai never leaks
into a gemini resolution), the chat calling the gemini endpoint
with the gemini model, tenant isolation, and the leak scan.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from typing import ClassVar
from uuid import UUID

_TMP = tempfile.mkdtemp(prefix="aiba-gemini-test-")
_DB_PATH = os.path.join(_TMP, "gemini.db")

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import byok_keys as byok
from app import byok_keys_api, provider_registry
from app.main import app
from app.models import Base, ByokKey, ModelTierModel

OWNER_A = "gemini-owner-a"
OWNER_B = "gemini-owner-b"
GEMINI_KEY_1 = "AIzaSyA-test-gemini-key-000000000001"
GEMINI_KEY_2 = "AIzaSyB-test-gemini-key-000000000002"
OPENAI_KEY = "sk-test-openai-key-0000000000001"
PLATFORM_KEY = "sk-test-platform-key-0000000001"

GEMINI_CHAT_URL = (
    "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
)
GEMINI_MODELS_URL = "https://generativelanguage.googleapis.com/v1beta/openai/models"


@pytest.fixture(scope="module")
def env():
    # Env-aware database (the D2/D5 fixture pattern): CI sets
    # DATABASE_URL to the disposable PostgreSQL — use it; locally
    # keep a file sqlite DB of our own.
    existing_url = os.environ.get("DATABASE_URL", "").strip()
    if existing_url:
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

        as_user(OWNER_A)
        a_id = post("/api/v1/businesses", {"name": "Gemini A", "currency_code": "EGP"})["id"]
        as_user(OWNER_B)
        b_id = post("/api/v1/businesses", {"name": "Gemini B", "currency_code": "EGP"})["id"]
        as_user(OWNER_A)

        yield {
            "client": client, "factory": factory, "subject": subject,
            "a_id": a_id, "b_id": b_id, "as_user": as_user,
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


def _fresh_business(env, name="Gemini Fresh"):
    client = env["client"]
    env["as_user"](OWNER_A)
    response = client.post(
        "/api/v1/businesses", json={"name": name, "currency_code": "EGP"}
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _add_key(env, business_id, key, provider):
    client = env["client"]
    env["as_user"](OWNER_A)
    response = client.post(
        f"/api/v1/businesses/{business_id}/byok-keys",
        json={"provider": provider, "key": key},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _toggle(env, business_id, enabled):
    client = env["client"]
    env["as_user"](OWNER_A)
    response = client.post(
        f"/api/v1/businesses/{business_id}/byok-keys/toggle",
        json={"enabled": enabled},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _fingerprint(key):
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

def test_registry_shape():
    assert provider_registry.supported_providers() == ("openai", "gemini")
    assert byok.SUPPORTED_PROVIDERS == ("openai", "gemini")
    openai = provider_registry.get_provider("openai")
    # The openai entries mirror the pre-registry hardcoded values.
    assert openai.chat_url == "https://api.openai.com/v1/chat/completions"
    assert openai.models_url == "https://api.openai.com/v1/models"
    assert openai.tier_models == {
        "standard": "gpt-4.1-mini", "premium": "gpt-4.1",
    }
    gemini = provider_registry.get_provider("gemini")
    assert gemini.chat_url == GEMINI_CHAT_URL
    assert gemini.models_url == GEMINI_MODELS_URL
    assert gemini.tier_models["standard"] == "gemini-3.1-flash-lite"
    # Premium fell back to the same verified model in the 3A-967
    # proof: gemini-pro-latest answered 429 (free-tier quota) and
    # gemini-flash-latest timed out upstream.
    assert gemini.tier_models["premium"] == "gemini-3.1-flash-lite"
    with pytest.raises(ValueError):
        provider_registry.get_provider("anthropic")


# ---------------------------------------------------------------------------
# Key format + lifecycle
# ---------------------------------------------------------------------------

def test_gemini_key_format_rules(env):
    # Shape-only for Google keys: no sk- prefix required, but the
    # length + whitespace rules still apply; openai keeps its rule.
    assert byok.validate_key_format(
        provider="gemini", key=GEMINI_KEY_1
    ) == GEMINI_KEY_1
    for bad in ("short", "AIzaSyA-test key with spaces 0001"):
        with pytest.raises(byok.ByokError):
            byok.validate_key_format(provider="gemini", key=bad)
    with pytest.raises(byok.ByokError):
        byok.validate_key_format(provider="openai", key=GEMINI_KEY_1)
    business_id = _fresh_business(env, "Gemini Format API")
    client = env["client"]
    env["as_user"](OWNER_A)
    response = client.post(
        f"/api/v1/businesses/{business_id}/byok-keys",
        json={"provider": "gemini", "key": "short"},
    )
    assert response.status_code == 422, response.text


def test_add_gemini_key_fingerprint_only(env):
    business_id = _fresh_business(env, "Gemini Add")
    body = _add_key(env, business_id, GEMINI_KEY_1, "gemini")
    assert body["provider"] == "gemini"
    assert body["status"] == "active"
    assert body["key_fingerprint"] == _fingerprint(GEMINI_KEY_1)
    assert body["key_last4"] == GEMINI_KEY_1[-4:]
    with env["factory"]() as session:
        row = session.scalar(select(ByokKey).where(
            ByokKey.id == UUID(body["id"]),
        ))
        assert row is not None
        assert row.key_ciphertext != GEMINI_KEY_1
        assert byok.decrypt_key(row.key_ciphertext) == GEMINI_KEY_1


def test_providers_have_independent_active_keys(env):
    business_id = _fresh_business(env, "Gemini Independent")
    _add_key(env, business_id, OPENAI_KEY, "openai")
    gemini_first = _add_key(env, business_id, GEMINI_KEY_1, "gemini")
    client = env["client"]
    env["as_user"](OWNER_A)
    rows = client.get(f"/api/v1/businesses/{business_id}/byok-keys").json()
    assert sorted(
        (row["provider"], row["status"]) for row in rows
    ) == [("gemini", "active"), ("openai", "active")]
    # Rotating the gemini key retires ONLY the gemini row.
    rotated = client.post(
        f"/api/v1/businesses/{business_id}/byok-keys/{gemini_first['id']}/rotate",
        json={"key": GEMINI_KEY_2},
    )
    assert rotated.status_code == 200, rotated.text
    rows = client.get(f"/api/v1/businesses/{business_id}/byok-keys").json()
    by_provider = {}
    for row in rows:
        by_provider.setdefault(row["provider"], []).append(row["status"])
    assert by_provider["openai"] == ["active"]
    assert sorted(by_provider["gemini"]) == ["active", "rotated"]


# ---------------------------------------------------------------------------
# Resolution order
# ---------------------------------------------------------------------------

def test_chat_resolution_gemini_beats_platform(env, monkeypatch):
    business_id = _fresh_business(env, "Gemini Resolve")
    added = _add_key(env, business_id, GEMINI_KEY_1, "gemini")
    _toggle(env, business_id, True)
    monkeypatch.setenv("OPENAI_API_KEY", PLATFORM_KEY)
    with env["factory"]() as session:
        api_key, provider, basis, key_id = byok.resolve_chat_provider_key(
            session, business_id=UUID(business_id)
        )
        assert (provider, basis) == ("gemini", "byok")
        assert api_key == GEMINI_KEY_1
        assert str(key_id) == added["id"]
        # Per-provider resolution agrees, and never substitutes the
        # platform OpenAI key for a gemini resolution.
        key2, basis2, _ = byok.resolve_provider_key(
            session, business_id=UUID(business_id), provider="gemini"
        )
        assert (key2, basis2) == (GEMINI_KEY_1, "byok")


def test_chat_resolution_openai_byok_keeps_priority(env, monkeypatch):
    business_id = _fresh_business(env, "Gemini Priority")
    _add_key(env, business_id, GEMINI_KEY_1, "gemini")
    _add_key(env, business_id, OPENAI_KEY, "openai")
    _toggle(env, business_id, True)
    monkeypatch.setenv("OPENAI_API_KEY", PLATFORM_KEY)
    with env["factory"]() as session:
        api_key, provider, basis, _kid = byok.resolve_chat_provider_key(
            session, business_id=UUID(business_id)
        )
        assert (provider, basis) == ("openai", "byok")
        assert api_key == OPENAI_KEY


def test_chat_resolution_platform_and_unconfigured(env, monkeypatch):
    business_id = _fresh_business(env, "Gemini Platform")
    _add_key(env, business_id, GEMINI_KEY_1, "gemini")
    # Switch OFF: the gemini key is invisible; the platform key wins.
    monkeypatch.setenv("OPENAI_API_KEY", PLATFORM_KEY)
    with env["factory"]() as session:
        api_key, provider, basis, key_id = byok.resolve_chat_provider_key(
            session, business_id=UUID(business_id)
        )
        assert (provider, basis, key_id) == ("openai", "platform", None)
        assert api_key == PLATFORM_KEY
        # Per-provider gemini resolution with the switch off is
        # unconfigured — NOT the platform key in disguise.
        key2, basis2, _ = byok.resolve_provider_key(
            session, business_id=UUID(business_id), provider="gemini"
        )
        assert (key2, basis2) == (None, "unconfigured")
    monkeypatch.delenv("OPENAI_API_KEY")
    with env["factory"]() as session:
        api_key, provider, basis, _kid = byok.resolve_chat_provider_key(
            session, business_id=UUID(business_id)
        )
        assert (api_key, provider, basis) == (None, "openai", "unconfigured")


def test_revoked_gemini_never_resolves(env, monkeypatch):
    business_id = _fresh_business(env, "Gemini Revoke")
    added = _add_key(env, business_id, GEMINI_KEY_1, "gemini")
    _toggle(env, business_id, True)
    client = env["client"]
    env["as_user"](OWNER_A)
    response = client.post(
        f"/api/v1/businesses/{business_id}/byok-keys/{added['id']}/revoke",
        json={},
    )
    assert response.status_code == 200, response.text
    monkeypatch.setenv("OPENAI_API_KEY", PLATFORM_KEY)
    with env["factory"]() as session:
        api_key, provider, basis, _kid = byok.resolve_chat_provider_key(
            session, business_id=UUID(business_id)
        )
        assert (provider, basis) == ("openai", "platform")
        assert api_key == PLATFORM_KEY


# ---------------------------------------------------------------------------
# Tier models per provider
# ---------------------------------------------------------------------------

def test_model_for_provider_db_row_match_rule(env):
    from app.durable_policies import model_for_provider

    with env["factory"]() as session:
        # The seeded DB rows name openai: openai resolution uses
        # them (exactly model_for_tier's behavior)...
        assert model_for_provider(session, "openai", "standard") == (
            "openai", "gpt-4.1-mini",
        )
        assert model_for_provider(session, "openai", "premium") == (
            "openai", "gpt-4.1",
        )
        # ...while gemini takes its registry defaults — the openai
        # model names never leak into a gemini resolution.
        assert model_for_provider(session, "gemini", "standard") == (
            "gemini", "gemini-3.1-flash-lite",
        )
        assert model_for_provider(session, "gemini", "premium") == (
            "gemini", "gemini-3.1-flash-lite",
        )


# ---------------------------------------------------------------------------
# Per-provider verify (stubbed transport — no live call)
# ---------------------------------------------------------------------------

class _StubVerifyResponse:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self._payload = payload or {"data": [{"id": "m1"}, {"id": "m2"}]}

    def json(self):
        return self._payload


class _StubVerifyClient:
    """Stands in for httpx.AsyncClient inside byok_keys_api."""

    calls: ClassVar[list] = []
    next_response: ClassVar = _StubVerifyResponse(200)

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def get(self, url, *, headers):
        type(self).calls.append({"url": url, "headers": headers})
        return type(self).next_response


def _stub_verify_transport(monkeypatch, response):
    _StubVerifyClient.calls = []
    _StubVerifyClient.next_response = response
    monkeypatch.setattr(byok_keys_api.httpx, "AsyncClient", _StubVerifyClient)


async def _verify(api_key, provider):
    return await byok_keys_api.verify_key_with_provider(
        api_key, provider=provider
    )


def test_verify_gemini_hits_gemini_models_url(env, monkeypatch):
    import asyncio

    _stub_verify_transport(monkeypatch, _StubVerifyResponse(200))
    result = asyncio.run(_verify(GEMINI_KEY_1, "gemini"))
    assert result == {"ok": True, "model_count": 2}
    assert len(_StubVerifyClient.calls) == 1
    call = _StubVerifyClient.calls[0]
    assert call["url"] == GEMINI_MODELS_URL
    assert call["headers"]["Authorization"] == f"Bearer {GEMINI_KEY_1}"
    # The openai default still targets the openai URL.
    _stub_verify_transport(monkeypatch, _StubVerifyResponse(200))
    asyncio.run(_verify(OPENAI_KEY, "openai"))
    assert _StubVerifyClient.calls[0]["url"] == (
        "https://api.openai.com/v1/models"
    )


def test_verify_gemini_status_mapping(env, monkeypatch):
    import asyncio

    _stub_verify_transport(monkeypatch, _StubVerifyResponse(401))
    with pytest.raises(byok.ByokError):
        asyncio.run(_verify(GEMINI_KEY_1, "gemini"))
    _stub_verify_transport(monkeypatch, _StubVerifyResponse(503))
    with pytest.raises(byok.ByokUnavailableError):
        asyncio.run(_verify(GEMINI_KEY_1, "gemini"))


def test_verify_endpoint_passes_key_provider(env, monkeypatch):
    business_id = _fresh_business(env, "Gemini Verify EP")
    added = _add_key(env, business_id, GEMINI_KEY_1, "gemini")
    seen = {}

    async def _capturing_verify(api_key, provider="openai"):
        seen["provider"] = provider
        seen["api_key"] = api_key
        return {"ok": True, "model_count": 50}

    monkeypatch.setattr(
        byok_keys_api, "verify_key_with_provider", _capturing_verify
    )
    client = env["client"]
    env["as_user"](OWNER_A)
    response = client.post(
        f"/api/v1/businesses/{business_id}/byok-keys/{added['id']}/verify",
        json={},
    )
    assert response.status_code == 200, response.text
    assert response.json()["model_count"] == 50
    assert seen == {"provider": "gemini", "api_key": GEMINI_KEY_1}


# ---------------------------------------------------------------------------
# Chat through the gemini provider (recorded transport)
# ---------------------------------------------------------------------------

class _RecordingAsyncClient:
    """Stands in for httpx.AsyncClient in assistant_api; records the
    provider call, answers stubbed (the D5 pattern)."""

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
        return _ChatStubResponse()


class _ChatStubResponse:
    status_code = 200

    def json(self):
        return {
            "choices": [{
                "message": {
                    "content": json.dumps(
                        {"answer": "stubbed gemini answer", "source_ids": []}
                    )
                }
            }]
        }


def test_chat_uses_gemini_endpoint_and_model(env, monkeypatch):
    from app import assistant_api

    business_id = _fresh_business(env, "Gemini Chat")
    _add_key(env, business_id, GEMINI_KEY_1, "gemini")
    _toggle(env, business_id, True)
    monkeypatch.setenv("OPENAI_API_KEY", PLATFORM_KEY)
    monkeypatch.setattr(
        assistant_api.httpx, "AsyncClient", _RecordingAsyncClient
    )
    _RecordingAsyncClient.calls = []
    client = env["client"]
    env["as_user"](OWNER_A)
    response = client.post(
        f"/api/v1/businesses/{business_id}/assistant/chat",
        json={"message": "How many invoices are there?"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["model"] == "gemini-3.1-flash-lite"
    assert len(_RecordingAsyncClient.calls) == 1
    call = _RecordingAsyncClient.calls[0]
    assert call["url"] == GEMINI_CHAT_URL
    assert call["headers"]["Authorization"] == f"Bearer {GEMINI_KEY_1}"
    assert call["payload"]["model"] == "gemini-3.1-flash-lite"
    assert PLATFORM_KEY not in json.dumps(call)


# ---------------------------------------------------------------------------
# Tenant isolation + leak scan
# ---------------------------------------------------------------------------

def test_gemini_key_isolated_per_business(env, monkeypatch):
    business_id = _fresh_business(env, "Gemini Isolation")
    added = _add_key(env, business_id, GEMINI_KEY_1, "gemini")
    _toggle(env, business_id, True)
    client = env["client"]
    # The owner of business B cannot see or touch A's gemini key.
    env["as_user"](OWNER_B)
    for method, url in (
        ("GET", f"/api/v1/businesses/{business_id}/byok-keys"),
        ("GET", f"/api/v1/businesses/{business_id}/byok-keys/{added['id']}"),
        ("POST", f"/api/v1/businesses/{business_id}/byok-keys/{added['id']}/revoke"),
    ):
        response = client.request(method, url, json={} if method == "POST" else None)
        assert response.status_code == 403, f"{method} {url}: {response.text}"
    # And B's own resolution never sees A's key.
    monkeypatch.setenv("OPENAI_API_KEY", PLATFORM_KEY)
    with env["factory"]() as session:
        api_key, provider, basis, _kid = byok.resolve_chat_provider_key(
            session, business_id=UUID(env["b_id"])
        )
        assert (provider, basis) == ("openai", "platform")
        assert api_key == PLATFORM_KEY


def test_gemini_leak_scan(env):
    business_id = _fresh_business(env, "Gemini Leak")
    first = _add_key(env, business_id, GEMINI_KEY_1, "gemini")
    client = env["client"]
    env["as_user"](OWNER_A)
    client.post(
        f"/api/v1/businesses/{business_id}/byok-keys/{first['id']}/rotate",
        json={"key": GEMINI_KEY_2},
    )
    _toggle(env, business_id, True)
    responses = [
        client.get(f"/api/v1/businesses/{business_id}/byok-keys").text,
        client.get(f"/api/v1/businesses/{business_id}/audit-events").text,
        client.get(
            f"/api/v1/businesses/{business_id}/byok-keys/model-tiers"
        ).text,
    ]
    rows = client.get(f"/api/v1/businesses/{business_id}/byok-keys").json()
    for row in rows:
        responses.append(client.get(
            f"/api/v1/businesses/{business_id}/byok-keys/{row['id']}"
        ).text)
    blob = "\n".join(responses)
    with env["factory"]() as session:
        ciphertexts = [
            row.key_ciphertext
            for row in session.scalars(select(ByokKey).where(
                ByokKey.business_id == UUID(business_id)
            )).all()
        ]
    for secret in (GEMINI_KEY_1, GEMINI_KEY_2, *ciphertexts):
        assert secret not in blob, f"key material leaked: {secret[:12]}..."
    assert _fingerprint(GEMINI_KEY_1) in blob
    assert GEMINI_KEY_1[-4:] in blob
