"""FastAPI application entry point and production runtime configuration."""
import asyncio
import logging
import os
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from app.api import router as business_router
from app.api_versions import router as api_versions_router
from app.assistant_api import router as assistant_router
from app.bulk_api import router as bulk_router
from app.byok_keys_api import router as byok_keys_router
from app.core_features_api import router as core_features_router
from app.cors import cors_settings, load_origin_policy
from app.database import create_database_engine
from app.demo_auth_api import router as demo_auth_router
from app.durable_engine import serve_local_queue_forever
from app.durable_runs_api import router as durable_runs_router
from app.employee_payroll_api import router as employee_payroll_router
from app.extended_api import router as extended_business_router
from app.firebase_auth import configure_firebase_auth
from app.hr_api import public_router as attendance_public_router
from app.hr_api import router as hr_router
from app.inventory_api import router as inventory_router
from app.mcp_api import router as mcp_router
from app.monitoring import configure_sentry
from app.orders_api import router as orders_router
from app.org_api import router as org_router
from app.platform_admin_api import router as platform_admin_router
from app.tenant_copy_api import router as tenant_copy_router
from app.platform_plans_api import router as platform_plans_router
from app.purchasing_api import router as purchasing_router
from app.summaries_api import router as summaries_router
from app.whatsapp_api import router as whatsapp_router
from app.whatsapp_api import webhook_router as whatsapp_webhook_router

# Error monitoring stays off unless SENTRY_DSN is set by the operator; it
# must be configured before the app serves requests (see app/monitoring.py).
configure_sentry()

logger = logging.getLogger(__name__)

CORS_ALLOWED_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]


def _interactive_docs_enabled() -> bool:
    """Interactive API docs (3A-364, owner decision 2026-11-22): available
    in local development only. Every deployed environment — Vercel
    ``preview`` and ``production`` — leaves the docs routes unregistered,
    so /docs, /redoc and /openapi.json answer 404 there. ``VERCEL_ENV`` is
    the same deployment signal the /version endpoint already reports."""
    return os.getenv("VERCEL_ENV", "").strip().lower() in ("", "development")


_DOCS_ENABLED = _interactive_docs_enabled()


app = FastAPI(
    title="AI Business Assistant API",
    version="1.17.0",
    description=(
        "Business workflows with PostgreSQL, Firebase ID-token verification, "
        "tenant-scoped authorization, and grounded assistant chat."
    ),
    docs_url="/docs" if _DOCS_ENABLED else None,
    redoc_url="/redoc" if _DOCS_ENABLED else None,
    openapi_url="/openapi.json" if _DOCS_ENABLED else None,
)

@app.middleware("http")
async def attach_request_id(request, call_next):
    """Attach a server-generated correlation ID without trusting caller input."""
    request_id = str(uuid4())
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    return response


# CORS is exact-origin only. Every browser origin must be explicitly listed.
allowed_origins = cors_settings()
if allowed_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=CORS_ALLOWED_METHODS,
        allow_headers=["Authorization", "Content-Type", "Accept", load_origin_policy()["probeHeader"]],
        expose_headers=["X-Request-ID"],
    )

app.include_router(business_router)
app.include_router(api_versions_router)
app.include_router(core_features_router)
app.include_router(extended_business_router)
app.include_router(purchasing_router)
app.include_router(assistant_router)
app.include_router(platform_admin_router)
app.include_router(tenant_copy_router)
app.include_router(platform_plans_router)
app.include_router(employee_payroll_router)
app.include_router(orders_router)
app.include_router(inventory_router)
app.include_router(mcp_router)
app.include_router(summaries_router)
app.include_router(durable_runs_router)
app.include_router(byok_keys_router)
app.include_router(hr_router)
app.include_router(attendance_public_router)
app.include_router(org_router)
app.include_router(demo_auth_router)
app.include_router(bulk_router)
app.include_router(whatsapp_router)
app.include_router(whatsapp_webhook_router)


@app.on_event("startup")
async def configure_runtime() -> None:
    """Initialize production dependencies only when explicitly configured.

    Async (not sync) on purpose: it also starts the durable engine's
    local queue consumer, which must be entered in a task that
    outlives every request (see ``serve_local_queue_forever``) — a
    sync handler runs in a threadpool with no event loop to create
    that task on. On Vercel the consumer is a no-op.
    """
    if os.getenv("DATABASE_URL", "").strip():
        engine = create_database_engine()
        app.state.database_engine = engine
        app.state.session_factory = sessionmaker(
            bind=engine, autoflush=False, expire_on_commit=False
        )
    configure_firebase_auth(app)
    if os.getenv("AIBA_DEPLOYMENT_MODE", "").strip().lower() == "demo":
        # Demo bootstrap is optional: its failure must not take down the API.
        # Demo sessions remain disabled until the complete seed succeeds.
        app.state.demo_seed_ready = False
        try:
            from app.demo_seed import DemoSeedError, seed_isolated_demo_tenants_on_startup
            session_factory = getattr(app.state, "session_factory", None)
            if session_factory is None:
                raise DemoSeedError(
                    "postgres_session_factory",
                    "session_factory_unavailable",
                    "Isolated demo PostgreSQL session factory is unavailable.",
                )
            seed_isolated_demo_tenants_on_startup(session_factory)
        except Exception as exc:
            stage = getattr(exc, "stage", "startup_bootstrap")
            reason_code = getattr(exc, "reason_code", "unexpected_bootstrap_error")
            logger.error(
                "isolated_demo_seed_failed; demo sessions remain disabled "
                "(stage=%s reason_code=%s error_type=%s)",
                stage,
                reason_code,
                type(exc).__name__,
            )
        else:
            app.state.demo_seed_ready = True
            logger.info("isolated_demo_seed_succeeded; demo sessions enabled")
    stop = asyncio.Event()
    queue_task = asyncio.create_task(serve_local_queue_forever(stop))
    app.state.durable_queue_stop = stop
    app.state.durable_queue_task = queue_task
    # Fail fast if the local queue consumer cannot start (a broken
    # SDK upgrade must not silently park every run): give the task a
    # moment to enter the service, then surface its exception. A task
    # that already finished cleanly is the non-local world.
    for _ in range(40):
        if queue_task.done():
            break
        await asyncio.sleep(0.05)
    if queue_task.done() and queue_task.exception() is not None:
        raise queue_task.exception()


@app.on_event("shutdown")
async def close_runtime() -> None:
    stop = getattr(app.state, "durable_queue_stop", None)
    queue_task = getattr(app.state, "durable_queue_task", None)
    if stop is not None and queue_task is not None and not queue_task.done():
        stop.set()
        await queue_task
    engine = getattr(app.state, "database_engine", None)
    if engine is not None:
        engine.dispose()
        del app.state.database_engine
        if hasattr(app.state, "session_factory"):
            del app.state.session_factory


@app.get("/version", tags=["health"])
def version_info() -> dict[str, str]:
    """Expose non-sensitive release metadata so the UI can detect stale API deployments."""
    # A 12-character fingerprint is meaningful only when derived from a
    # complete Git SHA. Prefer Vercel's immutable build identity; use the
    # GitHub Actions value only when Vercel did not provide one.
    candidate_sha = os.getenv("VERCEL_GIT_COMMIT_SHA", "").strip()
    if not candidate_sha:
        candidate_sha = os.getenv("GITHUB_SHA", "").strip()
    is_full_git_sha = (
        len(candidate_sha) == 40
        and all(character in "0123456789abcdefABCDEF" for character in candidate_sha)
    )
    commit = candidate_sha[:12].lower() if is_full_git_sha else "unknown"
    return {
        "version": app.version,
        "commit": commit,
        # Keep provider environment separate from the explicit app mode:
        # a Vercel Production deployment can host an isolated internal demo.
        "environment": os.getenv("VERCEL_ENV", "unknown"),
        "deploymentMode": os.getenv("AIBA_DEPLOYMENT_MODE", "").strip().lower() or "unknown",
    }


@app.get("/health", tags=["health"])
def health_check() -> dict[str, str]:
    """Report process liveness only; does not imply database readiness."""
    return {"status": "ok"}


@app.get("/readyz", tags=["health"])
def readiness_check() -> dict[str, str]:
    """Return ready only when database and trusted identity verification exist."""
    factory = getattr(app.state, "session_factory", None)
    resolver = getattr(app.state, "principal_resolver", None)
    if factory is None or resolver is None:
        raise HTTPException(
            status_code=503,
            detail="Readiness requires PostgreSQL and configured Firebase token verification.",
        )
    try:
        with factory() as session:
            session.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Database readiness check failed.") from exc
    return {"status": "ready"}
