"""Public synthetic-demo session bootstrap with fixed Tenant A/B identities."""
import hashlib
import os
import time
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from typing import Literal

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select, text

from app.cors import load_origin_policy
from app.demo_seed import sign_in_demo_identity
from app.models import Business, BusinessMembership, PlatformRoleGrant

router = APIRouter(prefix="/api/v1/demo", tags=["demo access"])


class DemoSessionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tenant_slot: Literal["A", "B"]


class DemoSessionOutput(BaseModel):
    id_token: str
    refresh_token: str
    expires_in: int
    local_id: str
    email: str


def _allowed_demo_origins() -> set[str]:
    """Use the same exact-origin source as CORS; never maintain a second allowlist."""
    try:
        policy = load_origin_policy()
        origins = policy["demoPreview"]["webOrigins"]
        if not isinstance(origins, list) or not origins:
            raise ValueError("Shared demo web-origin policy is empty.")
        return set(origins)
    except (RuntimeError, KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="Demo access origin policy is unavailable.") from exc


def _enforce_demo_origin(request: Request) -> None:
    origin = request.headers.get("origin", "")
    if not origin or origin not in _allowed_demo_origins():
        raise HTTPException(status_code=403, detail="Demo access is not available from this origin.")


def _enforce_demo_rate_limit(request: Request) -> None:
    """Apply an atomic shared PostgreSQL fixed-window limit before Firebase work."""
    try:
        limit = int(os.getenv("DEMO_RATE_LIMIT_MAX_REQUESTS", "5"))
        window_seconds = int(os.getenv("DEMO_RATE_LIMIT_WINDOW_SECONDS", "60"))
    except ValueError as exc:
        raise HTTPException(status_code=503, detail="Demo access rate limiting is not configured.") from exc
    if not 1 <= limit <= 100 or not 1 <= window_seconds <= 3600:
        raise HTTPException(status_code=503, detail="Demo access rate limiting is not configured.")
    factory = getattr(request.app.state, "session_factory", None)
    if factory is None:
        raise HTTPException(status_code=503, detail="Demo access rate limiting is not configured.")
    client_ip = request.headers.get("x-real-ip", "").strip()
    if not client_ip and request.client is not None:
        client_ip = request.client.host
    identity = hashlib.sha256((client_ip or "unknown").encode("utf-8")).hexdigest()
    now_epoch = int(time.time())
    window_start = (now_epoch // window_seconds) * window_seconds
    retry_after = max(1, window_start + window_seconds - now_epoch)
    upsert = text(
        "INSERT INTO demo_rate_limit_counters (key_hash, window_start_epoch, request_count, updated_at)"
        " VALUES (:key_hash, :window_start, 1, CURRENT_TIMESTAMP)"
        " ON CONFLICT (key_hash) DO UPDATE SET"
        " window_start_epoch = CASE WHEN excluded.window_start_epoch > demo_rate_limit_counters.window_start_epoch"
        " THEN excluded.window_start_epoch ELSE demo_rate_limit_counters.window_start_epoch END,"
        " request_count = CASE WHEN excluded.window_start_epoch > demo_rate_limit_counters.window_start_epoch"
        " THEN 1 ELSE demo_rate_limit_counters.request_count + 1 END,"
        " updated_at = CURRENT_TIMESTAMP RETURNING request_count"
    )
    try:
        with factory() as session:
            count = session.execute(upsert, {"key_hash": identity, "window_start": window_start}).scalar_one()
            session.commit()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Demo access rate limiting is temporarily unavailable.") from exc
    if int(count) > limit:
        raise HTTPException(429, detail="Demo access request limit reached. Try again later.",
                            headers={"Retry-After": str(retry_after)})


def _slot_configuration(slot: str) -> tuple[str, UUID]:
    configured: dict[str, tuple[str, UUID]] = {}
    try:
        for candidate in ("A", "B"):
            email = os.getenv(f"DEMO_TENANT_{candidate}_EMAIL", "").strip()
            raw_business_id = os.getenv(f"DEMO_TENANT_{candidate}_BUSINESS_ID", "").strip()
            if not email or not raw_business_id:
                raise ValueError("missing slot configuration")
            configured[candidate] = (email, UUID(raw_business_id))
    except ValueError as exc:
        raise HTTPException(status_code=503, detail="Both isolated demo workspaces must be configured.") from exc
    email_a, business_a = configured["A"]
    email_b, business_b = configured["B"]
    if email_a.casefold() == email_b.casefold() or business_a == business_b:
        raise HTTPException(status_code=503, detail="Tenant A and Tenant B must use different identities and workspaces.")
    return configured[slot]


@router.post("/session", response_model=DemoSessionOutput)
def create_demo_session(payload: DemoSessionInput, request: Request, response: Response) -> DemoSessionOutput:
    """Mint a token only for the server-configured identity and its single workspace."""
    response.headers["Cache-Control"] = "no-store, private"
    response.headers["Pragma"] = "no-cache"
    if os.getenv("AIBA_DEPLOYMENT_MODE", "").strip().lower() != "demo":
        raise HTTPException(status_code=404, detail="Demo access is not enabled.")
    if os.getenv("DEMO_LOGIN_ENABLED", "").strip().casefold() != "true":
        raise HTTPException(status_code=404, detail="Demo access is not enabled.")
    if getattr(request.app.state, "demo_seed_ready", False) is not True:
        raise HTTPException(status_code=503, detail="Isolated demo bootstrap is unavailable; demo sign-in remains disabled.")
    _enforce_demo_origin(request)
    email, expected_business_id = _slot_configuration(payload.tenant_slot)
    _enforce_demo_rate_limit(request)

    try:
        password = os.getenv(f"DEMO_TENANT_{payload.tenant_slot}_PASSWORD", "")
        if not password:
            raise HTTPException(status_code=503, detail="Demo sign-in is temporarily unavailable.")
        user = sign_in_demo_identity(email, password)
        project_id = os.getenv("FIREBASE_PROJECT_ID", "").strip()
        if not project_id:
            raise HTTPException(status_code=503, detail="Demo sign-in is temporarily unavailable.")
        subject = f"firebase:{project_id}:{user.uid}"
        super_admins = {
            item.strip() for item in os.getenv("PLATFORM_SUPER_ADMIN_UIDS", "").replace(";", ",").split(",")
            if item.strip()
        }
        if subject in super_admins:
            raise HTTPException(status_code=403, detail="The configured demo identity cannot have platform-wide access.")
        factory = getattr(request.app.state, "session_factory", None)
        if factory is None:
            raise HTTPException(status_code=503, detail="Demo workspace storage is unavailable.")
        with factory() as session:
            delegated = session.scalar(select(PlatformRoleGrant.id).where(
                PlatformRoleGrant.user_subject == subject,
                PlatformRoleGrant.is_active.is_(True),
            ).limit(1))
            memberships = session.scalars(select(BusinessMembership.business_id).where(
                BusinessMembership.user_subject == subject,
            )).all()
            active_business = session.scalar(select(Business.id).where(
                Business.id == expected_business_id,
                Business.is_active.is_(True),
            ))
        if delegated is not None:
            raise HTTPException(status_code=403, detail="The configured demo identity cannot have platform-wide access.")
        if len(memberships) != 1 or memberships[0] != expected_business_id or active_business != expected_business_id:
            raise HTTPException(status_code=403, detail="The selected demo identity is not assigned to its isolated workspace.")
        if user.email != email or not user.id_token or not user.refresh_token:
            raise HTTPException(status_code=503, detail="Demo sign-in is temporarily unavailable.")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Demo sign-in is temporarily unavailable.") from exc
    return DemoSessionOutput(
        id_token=user.id_token,
        refresh_token=user.refresh_token,
        expires_in=user.expires_in,
        local_id=user.uid,
        email=user.email,
    )
