"""CORS origin policy: exact list plus the optional origin regex.

Regression guard for the failure that made every Vercel preview and the
re-created web project unreachable: an origin missing from the exact list is
answered with 400 on preflight, the browser drops every API call, and the
signed-in user sees the app's "cannot reach the data server" state.
"""
from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware
from starlette.testclient import TestClient

from app.cors import cors_settings, parse_allowed_origins, parse_origin_regex

PROJECT_ALIAS_REGEX = r"https://ai-business-assistant-web[a-z0-9-]*\.vercel\.app"


def _client(origins: list[str], origin_regex: str | None) -> TestClient:
    app = FastAPI()

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_origin_regex=origin_regex,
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


def test_blank_regex_means_not_configured() -> None:
    assert parse_origin_regex(None) is None
    assert parse_origin_regex("") is None
    assert parse_origin_regex("   ") is None
    assert parse_origin_regex(" " + PROJECT_ALIAS_REGEX + " ") == PROJECT_ALIAS_REGEX


def test_regex_admits_project_aliases_and_still_refuses_other_origins() -> None:
    client = _client([], PROJECT_ALIAS_REGEX)

    for origin in (
        "https://ai-business-assistant-web-three.vercel.app",
        "https://ai-business-assistant-web-git-aiba-wave-c5-team.vercel.app",
    ):
        response = client.get("/health", headers={"Origin": origin})
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == origin

    blocked = client.get("/health", headers={"Origin": "https://not-our-app.example"})
    assert blocked.status_code == 200
    assert "access-control-allow-origin" not in blocked.headers


def test_unlisted_origin_preflight_is_refused() -> None:
    client = _client(["https://frontend.example"], None)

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


def test_first_party_cloudflare_origins_are_exact_and_not_a_wildcard(monkeypatch) -> None:
    monkeypatch.delenv("CORS_ALLOWED_ORIGINS", raising=False)
    monkeypatch.delenv("CORS_ALLOWED_ORIGIN_REGEX", raising=False)
    origins, origin_regex = cors_settings()

    stable_demo = "https://ai-business-assistant-web.pages.dev"
    branch_preview = "https://aiba-platform-tenant-identit.ai-business-assistant-web.pages.dev"
    assert stable_demo in origins
    assert branch_preview in origins
    assert origin_regex is None

    client = _client(origins, origin_regex)
    for origin in (stable_demo, branch_preview):
        for path in ("/version", "/api/v1/demo/session"):
            response = client.options(
                path,
                headers={
                    "Origin": origin,
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "content-type",
                },
            )
            assert response.status_code == 200
            assert response.headers["access-control-allow-origin"] == origin

    # No sibling Pages preview or lookalike host is implicitly trusted.
    for origin in (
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
    monkeypatch.setenv(
        "CORS_ALLOWED_ORIGINS",
        "https://ai-business-assistant-web.pages.dev,https://tenant.example",
    )
    monkeypatch.delenv("CORS_ALLOWED_ORIGIN_REGEX", raising=False)
    origins, _ = cors_settings()

    assert origins.count("https://ai-business-assistant-web.pages.dev") == 1
    assert "https://aiba-platform-tenant-identit.ai-business-assistant-web.pages.dev" in origins
    assert "https://tenant.example" in origins
