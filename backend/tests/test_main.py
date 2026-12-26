from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_endpoint_returns_ok() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_cors_method_policy_includes_settings_put_route() -> None:
    from starlette.middleware.cors import CORSMiddleware

    from app.main import CORS_ALLOWED_METHODS

    middleware = CORSMiddleware(
        app,
        allow_origins=["https://frontend.example"],
        allow_credentials=True,
        allow_methods=CORS_ALLOWED_METHODS,
        allow_headers=["Authorization", "Content-Type", "Accept"],
        expose_headers=["X-Request-ID"],
    )
    client_with_cors = TestClient(middleware)
    response = client_with_cors.options(
        "/api/v1/businesses/00000000-0000-0000-0000-000000000001/settings/locale",
        headers={
            "Origin": "https://frontend.example",
            "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert response.status_code == 200
    assert "PUT" in response.headers["access-control-allow-methods"]

    # Exposed response headers are sent with actual CORS responses, not preflight.
    get_response = client_with_cors.get(
        "/health",
        headers={"Origin": "https://frontend.example"},
    )
    assert get_response.status_code == 200
    assert "x-request-id" in get_response.headers["access-control-expose-headers"].lower()


def test_health_response_includes_server_generated_request_id() -> None:
    from uuid import UUID

    response = client.get(
        "/health",
        headers={"X-Request-ID": "caller-controlled-value"},
    )

    assert response.status_code == 200
    request_id = response.headers["X-Request-ID"]
    assert str(UUID(request_id)) == request_id
    assert request_id != "caller-controlled-value"


def test_demo_seed_failure_does_not_abort_api_startup(monkeypatch):
    import asyncio
    from app import demo_seed
    from app import main as main_module

    monkeypatch.setenv("AIBA_DEPLOYMENT_MODE", "demo")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(main_module, "configure_firebase_auth", lambda app: True)
    monkeypatch.setattr(
        demo_seed, "seed_isolated_demo_tenants_on_startup",
        lambda factory: (_ for _ in ()).throw(RuntimeError("synthetic seed failure")),
    )

    async def no_queue(stop):
        return None

    monkeypatch.setattr(main_module, "serve_local_queue_forever", no_queue)
    asyncio.run(main_module.configure_runtime())

    assert app.state.demo_seed_ready is False
    assert app.state.durable_queue_task.done()
    assert app.state.durable_queue_task.exception() is None


def test_version_endpoint_uses_only_a_valid_full_provider_sha(monkeypatch):
    monkeypatch.setenv("VERCEL_GIT_COMMIT_SHA", "ABCDEF0123456789abcdef0123456789abcdef01")
    monkeypatch.setenv("GITHUB_SHA", "fedcba9876543210fedcba9876543210fedcba98")
    monkeypatch.setenv("VERCEL_ENV", "production")
    monkeypatch.setenv("AIBA_DEPLOYMENT_MODE", "demo")
    response = client.get("/version")
    assert response.status_code == 200
    assert response.json()["commit"] == "abcdef012345"
    assert response.json()["environment"] == "production"
    assert response.json()["deploymentMode"] == "demo"


def test_version_endpoint_does_not_fall_back_from_invalid_preferred_vercel_sha(monkeypatch):
    monkeypatch.setenv("VERCEL_GIT_COMMIT_SHA", "not-a-full-git-sha")
    monkeypatch.setenv("GITHUB_SHA", "fedcba9876543210fedcba9876543210fedcba98")
    response = client.get("/version")
    assert response.status_code == 200
    assert response.json()["commit"] == "unknown"


def test_health_endpoint_is_liveness_only_without_database_or_identity(monkeypatch):
    monkeypatch.delattr(app.state, "session_factory", raising=False)
    monkeypatch.delattr(app.state, "principal_resolver", raising=False)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readyz_fails_closed_without_database_session_factory(monkeypatch):
    monkeypatch.delattr(app.state, "session_factory", raising=False)
    monkeypatch.setattr(app.state, "principal_resolver", lambda _request: object(), raising=False)
    response = client.get("/readyz")
    assert response.status_code == 503
    assert "PostgreSQL and configured Firebase token verification" in response.json()["detail"]


def test_readyz_fails_closed_without_identity_resolver(monkeypatch):
    class HealthySession:
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def execute(self, _query): return object()
    monkeypatch.setattr(app.state, "session_factory", HealthySession, raising=False)
    monkeypatch.delattr(app.state, "principal_resolver", raising=False)
    response = client.get("/readyz")
    assert response.status_code == 503
    assert "PostgreSQL and configured Firebase token verification" in response.json()["detail"]


def test_readyz_returns_sanitized_503_when_database_probe_fails(monkeypatch):
    class FailingSession:
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def execute(self, _query): raise RuntimeError("synthetic-private-database-detail")
    monkeypatch.setattr(app.state, "session_factory", FailingSession, raising=False)
    monkeypatch.setattr(app.state, "principal_resolver", lambda _request: object(), raising=False)
    response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json() == {"detail": "Database readiness check failed."}
    assert "synthetic-private-database-detail" not in response.text


def test_readyz_reports_ready_only_after_database_probe_and_identity_configuration(monkeypatch):
    calls = []
    class HealthySession:
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def execute(self, _query):
            calls.append("database-probe")
            return object()
    monkeypatch.setattr(app.state, "session_factory", HealthySession, raising=False)
    monkeypatch.setattr(app.state, "principal_resolver", lambda _request: object(), raising=False)
    response = client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {"status": "ready"}
    assert calls == ["database-probe"]
