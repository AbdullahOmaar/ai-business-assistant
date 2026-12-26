"""Tests for the shared exact-origin CORS policy."""
import json

import pytest
from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware
from starlette.testclient import TestClient

from app.cors import cors_settings, load_origin_policy


NEW_WEB_PREVIEW_ORIGIN = (
    "https://ai-business-assistant-web-git-aiba-pl-c6b9d8-abdullahomarrefaat.vercel.app"
)


def _client(origins: list[str], *, allow_credentials: bool = True) -> TestClient:
    app = FastAPI()

    @app.get("/health")
    def health():
        return {"status": "ok"}

    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=allow_credentials,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Accept", load_origin_policy()["probeHeader"]],
    )
    return TestClient(app)


def test_demo_uses_only_exact_shared_web_aliases(monkeypatch) -> None:
    monkeypatch.setenv("AIBA_DEPLOYMENT_MODE", "demo")
    monkeypatch.delenv("CORS_ALLOWED_ORIGINS", raising=False)
    origins = cors_settings()
    assert origins == load_origin_policy()["demoPreview"]["webOrigins"]
    assert all("*" not in origin for origin in origins)
    assert all(origin.startswith("https://") and origin.count("://") == 1 for origin in origins)
    assert NEW_WEB_PREVIEW_ORIGIN in origins
    for allow_credentials in (True, False):
        client = _client(origins, allow_credentials=allow_credentials)
        for origin in origins:
            response = client.options("/health", headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type,x-aiba-live-probe",
            })
            assert response.status_code == 200
            assert response.headers["access-control-allow-origin"] == origin
            actual = client.get("/health", headers={"Origin": origin})
            assert actual.status_code == 200
            assert actual.json() == {"status": "ok"}
            assert actual.headers["access-control-allow-origin"] == origin
            if allow_credentials:
                assert actual.headers["access-control-allow-credentials"] == "true"
                assert response.headers["access-control-allow-credentials"] == "true"
            else:
                assert "access-control-allow-credentials" not in actual.headers
                assert "access-control-allow-credentials" not in response.headers


def test_demo_rejects_unlisted_provider_aliases_and_lookalikes(monkeypatch) -> None:
    monkeypatch.setenv("AIBA_DEPLOYMENT_MODE", "demo")
    client = _client(cors_settings())
    for origin in (
        "null",
        "https://other.pages.dev",
        "https://prefix-ai-business-assistant-web.pages.dev",
        "https://ai-business-assistant-web.pages.dev:8443",
        "https://another-branch.ai-business-assistant-web.pages.dev",
        "https://ai-business-assistant-web.pages.dev.attacker.example",
        "http://ai-business-assistant-web.pages.dev",
        "https://ai-business-assistant-web.pages.dev/path",
        "https://ai-business-assistant-web.pages.dev?x=1",
        "https://ai-business-assistant-web-git-aiba-pl-c6b9d8-abdullahomarrefaat.vercel.app.attacker.example",
        "https://sub.ai-business-assistant-web-git-aiba-pl-c6b9d8-abdullahomarrefaat.vercel.app",
        "https://ai-business-assistant-web-git-aiba-pl-other-abdullahomarrefaat.vercel.app",
        "http://ai-business-assistant-web-git-aiba-pl-c6b9d8-abdullahomarrefaat.vercel.app",
        "https://ai-business-assistant-web-git-aiba-pl-c6b9d8-abdullahomarrefaat.vercel.app/path",
        "https://ai-business-assistant-web-git-aiba-pl-c6b9d8-abdullahomarrefaat.vercel.app?x=1",
    ):
        response = client.options("/health", headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        })
        assert response.status_code == 400
        assert "access-control-allow-origin" not in response.headers
        actual = client.get("/health", headers={"Origin": origin})
        assert actual.status_code == 200
        assert "access-control-allow-origin" not in actual.headers


def test_shared_origin_policy_rejects_wildcard_aliases(monkeypatch, tmp_path) -> None:
    from app import cors as cors_module
    policy = load_origin_policy()
    policy["demoPreview"]["webOrigins"].append("https://*.pages.dev")
    policy_path = tmp_path / "origin-policy.json"
    policy_path.write_text(json.dumps(policy), encoding="utf-8")
    monkeypatch.setattr(cors_module, "POLICY_PATH", policy_path)
    with pytest.raises(ValueError, match="wildcard"):
        load_origin_policy()


def test_production_requires_exact_custom_web_origin(monkeypatch) -> None:
    monkeypatch.setenv("AIBA_DEPLOYMENT_MODE", "production")
    monkeypatch.setenv("AIBA_PRODUCTION_WEB_ORIGIN", "https://app.example.com")
    assert cors_settings() == ["https://app.example.com"]
    for invalid in (
        "https://x.pages.dev", "https://x.vercel.app",
        "https://app.example.com/path", "https://app.example.com?x=1",
        "http://app.example.com", "https://user:pass@app.example.com",
        "https://app.example.com:invalid", "https://*.example.com",
        "__AIBA_PRODUCTION_WEB_ORIGIN__",
    ):
        monkeypatch.setenv("AIBA_PRODUCTION_WEB_ORIGIN", invalid)
        with pytest.raises(ValueError):
            cors_settings()

    monkeypatch.delenv("AIBA_PRODUCTION_WEB_ORIGIN", raising=False)
    with pytest.raises(RuntimeError, match="AIBA_PRODUCTION_WEB_ORIGIN"):
        cors_settings()


def test_development_origins_reject_wildcards_credentials_and_malformed_ports(monkeypatch) -> None:
    monkeypatch.setenv("AIBA_DEPLOYMENT_MODE", "development")
    for invalid in (
        "https://*.example.test",
        "https://user:pass@example.test",
        "https://example.test:invalid",
        "https://example.test:",
        "https://example.test/path",
        "https://example.test?x=1",
        "http://example.test",
        "null",
    ):
        monkeypatch.setenv("CORS_ALLOWED_ORIGINS", invalid)
        with pytest.raises(ValueError):
            cors_settings()

    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "https://dev.example.test,http://localhost:4200")
    assert cors_settings() == ["https://dev.example.test", "http://localhost:4200"]


def test_missing_production_mode_fails_closed(monkeypatch) -> None:
    monkeypatch.delenv("AIBA_DEPLOYMENT_MODE", raising=False)
    monkeypatch.setenv("VERCEL_ENV", "production")
    with pytest.raises(RuntimeError, match="AIBA_DEPLOYMENT_MODE"):
        cors_settings()
