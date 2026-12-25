"""Tests for the shared exact-origin CORS policy."""
import pytest
from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware
from starlette.testclient import TestClient

from app.cors import cors_settings, load_origin_policy


NEW_WEB_PREVIEW_ORIGIN = (
    "https://ai-business-assistant-web-git-aiba-pl-c6b9d8-abdullahomarrefaat.vercel.app"
)


def _client(origins: list[str]) -> TestClient:
    app = FastAPI()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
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
    client = _client(origins)
    for origin in origins:
        response = client.options("/health", headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-aiba-live-probe",
        })
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == origin


def test_demo_rejects_unlisted_provider_aliases_and_lookalikes(monkeypatch) -> None:
    monkeypatch.setenv("AIBA_DEPLOYMENT_MODE", "demo")
    client = _client(cors_settings())
    for origin in (
        "https://other.pages.dev",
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


def test_production_requires_exact_custom_web_origin(monkeypatch) -> None:
    monkeypatch.setenv("AIBA_DEPLOYMENT_MODE", "production")
    monkeypatch.setenv("AIBA_PRODUCTION_WEB_ORIGIN", "https://app.example.com")
    assert cors_settings() == ["https://app.example.com"]
    for invalid in (
        "https://x.pages.dev", "https://x.vercel.app",
        "https://app.example.com/path", "https://app.example.com?x=1",
        "http://app.example.com",
    ):
        monkeypatch.setenv("AIBA_PRODUCTION_WEB_ORIGIN", invalid)
        with pytest.raises(ValueError):
            cors_settings()


def test_missing_production_mode_fails_closed(monkeypatch) -> None:
    monkeypatch.delenv("AIBA_DEPLOYMENT_MODE", raising=False)
    monkeypatch.setenv("VERCEL_ENV", "production")
    with pytest.raises(RuntimeError, match="AIBA_DEPLOYMENT_MODE"):
        cors_settings()
