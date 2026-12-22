"""CORS origin policy: exact literal origin allowlist only.

Regression guard for the failure that made every Vercel preview and the
re-created web project unreachable: an origin missing from the exact list is
answered with 400 on preflight, the browser drops every API call, and the
signed-in user sees the app's "cannot reach the data server" state.
"""
from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware
from starlette.testclient import TestClient

from app.cors import cors_settings, parse_allowed_origins



def _client(origins: list[str]) -> TestClient:
    app = FastAPI()

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type", "Accept", "X-AIBA-Cors-Probe"],
        expose_headers=["X-Request-ID"],
    )
    return TestClient(app)


def test_exact_origins_are_trimmed_and_blanks_dropped() -> None:
    raw = " https://a.example , ,https://b.example/ "

    assert parse_allowed_origins(raw) == ["https://a.example", "https://b.example"]
    assert parse_allowed_origins("") == []
    assert parse_allowed_origins(None) == []
    assert parse_allowed_origins("http://localhost:4200") == ["http://localhost:4200"]


def test_origin_parser_rejects_wildcards_paths_and_insecure_remote_origins() -> None:
    import pytest

    for raw in (
        "*",
        "https://*.example.com",
        "https://example.com/path",
        "https://example.com?next=other",
        "http://example.com",
        "javascript://example.com",
    ):
        with pytest.raises(ValueError):
            parse_allowed_origins(raw)


def test_unlisted_preview_and_regex_like_origins_are_not_admitted() -> None:
    client = _client(["https://frontend.example"])

    for origin in (
        "https://ai-business-assistant-web-three.vercel.app",
        "https://ai-business-assistant-web-git-aiba-wave-c5-team.vercel.app",
        "https://not-our-app.example",
    ):
        response = client.get("/health", headers={"Origin": origin})
        assert response.status_code == 200
        assert "access-control-allow-origin" not in response.headers


def test_unlisted_origin_preflight_is_refused() -> None:
    client = _client(["https://frontend.example"])

    allowed = client.options(
        "/health",
        headers={
            "Origin": "https://frontend.example",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == "https://frontend.example"

    refused = client.options(
        "/health",
        headers={
            "Origin": "https://ai-business-assistant-web-three.vercel.app",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert refused.status_code == 400
    assert "access-control-allow-origin" not in refused.headers


def test_stable_first_party_cloudflare_origin_is_exact_and_not_a_wildcard(monkeypatch) -> None:
    monkeypatch.delenv("CORS_ALLOWED_ORIGINS", raising=False)
    origins = cors_settings()

    stable_demo = "https://ai-business-assistant-web.pages.dev"
    assert stable_demo in origins
    assert "https://aiba-platform-tenant-identit.ai-business-assistant-web.pages.dev" not in origins

    client = _client(origins)
    for path in ("/version", "/api/v1/demo/session"):
        response = client.options(
            path,
            headers={
                "Origin": stable_demo,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == stable_demo

    # Sibling Pages previews and lookalike hosts are never implicitly trusted.
    for origin in (
        "https://aiba-platform-tenant-identit.ai-business-assistant-web.pages.dev",
        "https://another-branch.ai-business-assistant-web.pages.dev",
        "https://ai-business-assistant-web.pages.dev.attacker.example",
        "http://ai-business-assistant-web.pages.dev",
    ):
        response = client.options(
            "/health",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        assert response.status_code == 400
        assert "access-control-allow-origin" not in response.headers


def test_operator_exact_origins_are_merged_without_duplicates(monkeypatch) -> None:
    stable_demo = "https://ai-business-assistant-web.pages.dev"
    operator_preview = "https://aiba-platform-tenant-identit.ai-business-assistant-web.pages.dev"
    monkeypatch.setenv(
        "CORS_ALLOWED_ORIGINS",
        f"{stable_demo},https://tenant.example,{operator_preview}",
    )
    origins = cors_settings()

    assert origins.count(stable_demo) == 1
    # A branch-preview origin is accepted only when the operator explicitly
    # configures that exact origin; it is never admitted by a default rule.
    assert operator_preview in origins
    assert "https://another-branch.ai-business-assistant-web.pages.dev" not in origins
    assert "https://tenant.example" in origins

    client = _client(origins)
    allowed = client.options(
        "/health",
        headers={
            "Origin": operator_preview,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == operator_preview

    refused = client.options(
        "/health",
        headers={
            "Origin": "https://another-branch.ai-business-assistant-web.pages.dev",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert refused.status_code == 400
    assert "access-control-allow-origin" not in refused.headers
