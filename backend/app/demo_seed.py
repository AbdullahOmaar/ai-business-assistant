"""Fail-closed, idempotent bootstrap for the isolated Neon demo only."""
from __future__ import annotations

import os
from types import SimpleNamespace
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import select, text
from sqlalchemy.engine import make_url

from app.models import Business, BusinessMembership, MembershipRole, PlatformRoleGrant

_DEMO_DATABASE_HOST = "ep-twilight-wind-bhe7oehr-pooler.c-10.eu-central-1.aws.neon.tech"
_DEMO_DATABASE_NAME = "neondb"
_PROJECT_ID_REQUIRED = "ai-business-assistant-48eb9"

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

    configured_host = env.get("AIBA_DEMO_DATABASE_HOST", "").strip().lower().rstrip(".")
    configured_name = env.get("AIBA_DEMO_DATABASE_NAME", "").strip()
    if configured_host != _DEMO_DATABASE_HOST or configured_name != _DEMO_DATABASE_NAME:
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
        if env.get(f"DEMO_TENANT_{slot}_BUSINESS_ID", "").strip() != str(tenant["business_id"]):
            raise RuntimeError(f"Demo Tenant {slot} workspace configuration is missing or conflicting.")


def _firebase_subject(uid: str, project_id: str) -> str:
    return f"firebase:{project_id}:{uid}"


def seed_isolated_demo_tenants(
    session_factory,
    *,
    env: dict[str, str] | None = None,
    lookup_user=None,
) -> None:
    """Create exactly two synthetic principals/workspaces; safe to repeat at startup.

    lookup_user(email) must return the Firebase user record. It is injectable so
    tests never need Firebase credentials. All database changes share one
    transaction and are serialized across concurrent Preview instances.
    """
    runtime_env = dict(os.environ if env is None else env)
    if runtime_env.get("AIBA_DEPLOYMENT_MODE", "").strip().lower() != "demo":
        return
    _require_isolated_demo_environment(runtime_env)
    if lookup_user is None:
        from firebase_admin import auth
        from app.firebase_auth import get_firebase_admin_app_for_demo_identity

        firebase_app = get_firebase_admin_app_for_demo_identity()
        lookup_user = lambda email: auth.get_user_by_email(email, app=firebase_app)

    project_id = runtime_env["FIREBASE_PROJECT_ID"].strip()
    resolved = []
    for tenant in _TENANTS:
        try:
            user = lookup_user(tenant["email"])
        except Exception as exc:
            raise RuntimeError(f"Firebase demo identity {tenant['slot']} is missing or unavailable.") from exc
        if (
            not getattr(user, "uid", None)
            or getattr(user, "email", None) != tenant["email"]
            or bool(getattr(user, "disabled", False))
        ):
            raise RuntimeError(f"Firebase demo identity {tenant['slot']} is missing or conflicting.")
        resolved.append((tenant, user.uid, _firebase_subject(user.uid, project_id)))

    if resolved[0][1] == resolved[1][1] or resolved[0][2] == resolved[1][2]:
        raise RuntimeError("Tenant A and Tenant B must resolve to distinct Firebase identities.")

    configured_admins = {
        item.strip()
        for item in runtime_env.get("PLATFORM_SUPER_ADMIN_UIDS", "").replace(";", ",").split(",")
        if item.strip()
    }
    for tenant, uid, subject in resolved:
        if uid in configured_admins or subject in configured_admins:
            raise RuntimeError(f"Demo Tenant {tenant['slot']} is configured as a platform administrator.")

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


def seed_isolated_demo_tenants_on_startup(session_factory) -> None:
    """Startup adapter; non-demo deployments never resolve Firebase identities."""
    if os.getenv("AIBA_DEPLOYMENT_MODE", "").strip().lower() != "demo":
        return
    seed_isolated_demo_tenants(session_factory)
