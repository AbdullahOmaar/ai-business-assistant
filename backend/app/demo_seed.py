"""Fail-closed, idempotent bootstrap for the isolated Neon demo only."""
from __future__ import annotations

import logging
import os
from types import SimpleNamespace

import httpx
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import select, text
from sqlalchemy.engine import make_url

from app.models import Business, BusinessMembership, MembershipRole, PlatformRoleGrant

logger = logging.getLogger(__name__)


class DemoSeedError(RuntimeError):
    """Structured bootstrap failure with safe stage metadata only."""

    def __init__(self, stage: str, reason_code: str, message: str):
        super().__init__(message)
        self.stage = stage
        self.reason_code = reason_code


def _stage_started(stage: str) -> None:
    logger.info("isolated_demo_seed_stage_started stage=%s", stage)

_DEMO_DATABASE_HOST = "ep-twilight-wind-bhe7oehr-pooler.c-10.eu-central-1.aws.neon.tech"
_DEMO_DATABASE_NAME = "neondb"
_PROJECT_ID_REQUIRED = "ai-business-assistant-48eb9"
_IDENTITY_TOOLKIT_URL = "https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword"

_TENANTS = (
    {
        "slot": "A",
        "email": "aiba-demo-tenant-a@demo.aiba.invalid",
        "business_id": UUID("c3a1de26-67f2-5792-b6d6-dfd904b1b05c"),
        "name": "AIBA Demo Tenant A",
        "subject_key": "a",
    },
    {
        "slot": "B",
        "email": "aiba-demo-tenant-b@demo.aiba.invalid",
        "business_id": UUID("9a58fe5d-0379-53e6-af76-e5cf2d4ac2c9"),
        "name": "AIBA Demo Tenant B",
        "subject_key": "b",
    },
)


def _require_isolated_demo_environment(env: dict[str, str]) -> None:
    """Refuse demo startup unless every independent Neon allowlist agrees."""
    if env.get("VERCEL_ENV", "").strip().lower() != "preview":
        raise RuntimeError("Isolated demo bootstrap requires a Vercel Preview deployment.")
    if env.get("AIBA_DEPLOYMENT_MODE", "").strip().lower() != "demo":
        raise RuntimeError("Isolated demo bootstrap requires AIBA_DEPLOYMENT_MODE=demo.")

    # DATABASE_URL is the authoritative database target and is always checked
    # against the exact code-owned allowlist below. Optional duplicated pins are
    # defense-in-depth only: absent values are not a second source of truth, but
    # any explicitly configured value must agree exactly.
    configured_host = env.get("AIBA_DEMO_DATABASE_HOST", "").strip().lower().rstrip(".")
    configured_name = env.get("AIBA_DEMO_DATABASE_NAME", "").strip()
    if (
        (configured_host and configured_host != _DEMO_DATABASE_HOST)
        or (configured_name and configured_name != _DEMO_DATABASE_NAME)
    ):
        raise RuntimeError("Isolated demo database allowlist does not match the approved Neon database.")

    raw_url = env.get("DATABASE_URL", "").strip()
    if not raw_url:
        raise RuntimeError("Isolated demo database connection is not configured.")
    try:
        database_url = make_url(raw_url)
    except Exception as exc:
        raise RuntimeError("Isolated demo database connection is invalid.") from exc

    actual_host = (database_url.host or "").lower().rstrip(".")
    actual_name = (database_url.database or "").lstrip("/")
    if (
        database_url.get_backend_name() != "postgresql"
        or database_url.get_driver_name() not in {"psycopg", "psycopg2"}
        or actual_host != _DEMO_DATABASE_HOST
        or actual_name != _DEMO_DATABASE_NAME
    ):
        raise RuntimeError("DATABASE_URL does not identify the approved isolated Neon database.")

    if env.get("FIREBASE_PROJECT_ID", "").strip() != _PROJECT_ID_REQUIRED:
        raise RuntimeError("Isolated demo Firebase project does not match the approved demo project.")

    for tenant in _TENANTS:
        slot = tenant["slot"]
        if env.get(f"DEMO_TENANT_{slot}_EMAIL", "").strip() != tenant["email"]:
            raise RuntimeError(f"Demo Tenant {slot} email configuration is missing or conflicting.")
        if not env.get(f"DEMO_TENANT_{slot}_PASSWORD", ""):
            raise RuntimeError(f"Demo Tenant {slot} password configuration is missing.")
        if env.get(f"DEMO_TENANT_{slot}_BUSINESS_ID", "").strip() != str(tenant["business_id"]):
            raise RuntimeError(f"Demo Tenant {slot} workspace configuration is missing or conflicting.")


def _firebase_web_api_key(env: dict[str, str] | None = None) -> str:
    values = os.environ if env is None else env
    key = (values.get("FIREBASE_WEB_API_KEY") or values.get("AIBA_RUNTIME_FIREBASE_API_KEY") or "").strip()
    if not key:
        raise RuntimeError("Firebase Web API key is not configured for isolated demo sign-in.")
    return key


def sign_in_demo_identity(email: str, password: str, *, api_key: str | None = None):
    """Authenticate a pre-provisioned synthetic identity using Identity Toolkit REST."""
    key = (api_key or _firebase_web_api_key()).strip()
    if not key or not email.strip() or not password:
        raise RuntimeError("Synthetic demo identity credentials are not configured.")
    try:
        response = httpx.post(
            f"{_IDENTITY_TOOLKIT_URL}?key={key}",
            json={"email": email.strip(), "password": password, "returnSecureToken": True},
            timeout=10.0,
        )
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise RuntimeError("Firebase Identity Toolkit demo sign-in failed.") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("Firebase Identity Toolkit returned an invalid demo identity.")
    uid, returned_email = payload.get("localId"), payload.get("email")
    id_token, refresh_token = payload.get("idToken"), payload.get("refreshToken")
    expires_in = payload.get("expiresIn")
    if (
        not isinstance(uid, str) or not uid.strip() or returned_email != email
        or not isinstance(id_token, str) or not id_token.strip()
        or not isinstance(refresh_token, str) or not refresh_token.strip()
        or not str(expires_in or "").isdigit()
    ):
        raise RuntimeError("Firebase Identity Toolkit returned an incomplete demo identity.")
    return SimpleNamespace(uid=uid, email=returned_email, id_token=id_token,
                           refresh_token=refresh_token, expires_in=int(expires_in))


def _firebase_subject(uid: str, project_id: str) -> str:
    return f"firebase:{project_id}:{uid}"


def seed_isolated_demo_tenants(
    session_factory,
    *,
    env: dict[str, str] | None = None,
    lookup_user=None,
) -> None:
    """Create exactly two synthetic principals/workspaces; safe to repeat at startup.

    lookup_user(email, password) must return an Identity Toolkit sign-in record. It is injectable so
    tests never need Firebase credentials. All database changes share one
    transaction and are serialized across concurrent Preview instances.
    """
    runtime_env = dict(os.environ if env is None else env)
    if runtime_env.get("AIBA_DEPLOYMENT_MODE", "").strip().lower() != "demo":
        return

    stage = "environment_validation"
    _stage_started(stage)
    try:
        _require_isolated_demo_environment(runtime_env)
    except Exception as exc:
        message = str(exc)
        if "VERCEL_ENV" in message:
            reason = "vercel_environment_mismatch"
        elif "AIBA_DEPLOYMENT_MODE" in message:
            reason = "deployment_mode_mismatch"
        elif "allowlist" in message:
            reason = "database_allowlist_mismatch"
        elif "DATABASE_URL is not" in message or "connection is not configured" in message:
            reason = "database_url_missing"
        elif "connection is invalid" in message:
            reason = "database_url_invalid"
        elif "DATABASE_URL" in message:
            reason = "database_url_target_mismatch"
        elif "Firebase project" in message:
            reason = "firebase_project_mismatch"
        elif "Tenant A" in message or "Tenant B" in message:
            reason = "tenant_environment_mismatch"
        else:
            reason = "environment_validation_failed"
        raise DemoSeedError(stage, reason, message) from exc

    stage = "firebase_api_key_config"
    _stage_started(stage)
    try:
        api_key = _firebase_web_api_key(runtime_env)
    except Exception as exc:
        raise DemoSeedError(stage, "firebase_web_api_key_missing", "Firebase Web API key is not configured.") from exc
    if lookup_user is None:
        lookup_user = lambda email, password: sign_in_demo_identity(email, password, api_key=api_key)

    project_id = runtime_env["FIREBASE_PROJECT_ID"].strip()
    resolved = []
    for tenant in _TENANTS:
        slot = tenant["slot"]
        stage = f"firebase_identity_{slot.lower()}"
        _stage_started(stage)
        try:
            password = runtime_env.get(f"DEMO_TENANT_{slot}_PASSWORD", "")
            if not password:
                raise RuntimeError("Synthetic demo password is not configured.")
            user = lookup_user(tenant["email"], password)
        except Exception as exc:
            raise DemoSeedError(stage, "identity_sign_in_failed", f"Firebase demo identity {slot} is missing or unavailable.") from exc
        if (
            not getattr(user, "uid", None)
            or getattr(user, "email", None) != tenant["email"]
            or not getattr(user, "id_token", None)
            or not getattr(user, "refresh_token", None)
        ):
            raise DemoSeedError(stage, "identity_response_invalid", f"Firebase demo identity {slot} is missing or conflicting.")
        resolved.append((tenant, user.uid, _firebase_subject(user.uid, project_id)))

    stage = "identity_security_validation"
    _stage_started(stage)
    if resolved[0][1] == resolved[1][1] or resolved[0][2] == resolved[1][2]:
        raise DemoSeedError(stage, "tenant_identities_not_distinct", "Tenant A and Tenant B must resolve to distinct Firebase identities.")

    configured_admins = {
        item.strip()
        for item in runtime_env.get("PLATFORM_SUPER_ADMIN_UIDS", "").replace(";", ",").split(",")
        if item.strip()
    }
    for tenant, uid, subject in resolved:
        if uid in configured_admins or subject in configured_admins:
            raise DemoSeedError(stage, "demo_identity_is_platform_admin", f"Demo Tenant {tenant['slot']} is configured as a platform administrator.")

    stage = "database_seed_transaction"
    _stage_started(stage)
    try:
        with session_factory() as session:
            with session.begin():
                if session.bind.dialect.name == "postgresql":
                    session.execute(text("SELECT pg_advisory_xact_lock(734820251226)"))

                # Validate every existing identity/workspace before inserting any row.
                for tenant, uid, subject in resolved:
                    if session.scalar(select(PlatformRoleGrant.id).where(
                        PlatformRoleGrant.user_subject == subject,
                        PlatformRoleGrant.is_active.is_(True),
                    ).limit(1)) is not None:
                        raise RuntimeError(f"Demo Tenant {tenant['slot']} has an active delegated platform role.")

                    business = session.get(Business, tenant["business_id"])
                    if business is not None and (
                        business.name != tenant["name"]
                        or business.currency_code != "EGP"
                        or business.locale != "ar"
                        or business.timezone != "Africa/Cairo"
                        or not business.is_active
                    ):
                        raise RuntimeError(f"Reserved Demo Tenant {tenant['slot']} workspace ID is occupied or inactive.")

                    identity_memberships = session.scalars(select(BusinessMembership).where(
                        BusinessMembership.user_subject == subject,
                    )).all()
                    if identity_memberships and (
                        len(identity_memberships) != 1
                        or identity_memberships[0].business_id != tenant["business_id"]
                        or identity_memberships[0].role != MembershipRole.OWNER
                    ):
                        raise RuntimeError(f"Demo Tenant {tenant['slot']} identity has a conflicting workspace membership.")

                    if business is not None:
                        workspace_memberships = session.scalars(select(BusinessMembership).where(
                            BusinessMembership.business_id == tenant["business_id"],
                        )).all()
                        if any(member.user_subject != subject for member in workspace_memberships):
                            raise RuntimeError(f"Reserved Demo Tenant {tenant['slot']} workspace has an unexpected member.")

                for tenant, uid, subject in resolved:
                    business = session.get(Business, tenant["business_id"])
                    if business is None:
                        business = Business(
                            id=tenant["business_id"],
                            name=tenant["name"],
                            currency_code="EGP",
                            locale="ar",
                            timezone="Africa/Cairo",
                            is_active=True,
                        )
                        session.add(business)
                        session.flush()

                    membership = session.scalar(select(BusinessMembership).where(
                        BusinessMembership.user_subject == subject,
                    ))
                    if membership is None:
                        session.add(BusinessMembership(
                            id=uuid5(NAMESPACE_URL, f"aiba:isolated-demo:membership:{tenant['slot']}:v1"),
                            business_id=tenant["business_id"],
                            user_subject=subject,
                            role=MembershipRole.OWNER,
                        ))
                session.flush()
    except DemoSeedError:
        raise
    except Exception as exc:
        safe_message = str(exc)
        if "delegated platform role" in safe_message:
            reason = "delegated_platform_role_detected"
        elif "workspace" in safe_message or "membership" in safe_message or "platform administrator" in safe_message:
            reason = "tenant_isolation_validation_failed"
        else:
            reason = "database_seed_transaction_failed"
        public_message = safe_message if isinstance(exc, RuntimeError) else "Isolated demo database seed transaction failed."
        raise DemoSeedError(stage, reason, public_message) from exc

    logger.info("isolated_demo_seed_stage_succeeded stage=%s", stage)


def seed_isolated_demo_tenants_on_startup(session_factory) -> None:
    """Startup adapter; non-demo deployments never resolve Firebase identities."""
    if os.getenv("AIBA_DEPLOYMENT_MODE", "").strip().lower() != "demo":
        return
    seed_isolated_demo_tenants(session_factory)
