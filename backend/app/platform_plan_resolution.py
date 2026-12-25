"""Single server-side resolver for assigned plan features and limits."""
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import inspect, or_, select
from sqlalchemy.orm import Session

from app.models import (
    PlatformPlan,
    PlatformPlanAssignment,
    PlatformPlanFeature,
    PlatformPlanLimit,
    PlatformTenantFeatureOverride,
    PlatformTenantLimitOverride,
)
from app.whatsapp_billing import TRIAL_DAYS


def _platform_plan_schema_available(session: Session) -> bool:
    """Whether this database has the additive platform-plan schema.

    Older workspaces may still be running a migration head before 0038.
    Keep their legacy feature settings usable until the additive catalogue
    migration is applied; cache the schema probe for this request/session.
    """
    cache_key = "_aiba_platform_plan_schema_available"
    if cache_key not in session.info:
        session.info[cache_key] = inspect(session.connection()).has_table(
            "platform_tenant_feature_overrides"
        )
    return bool(session.info[cache_key])



def require_platform_plan_schema(session: Session) -> None:
    """Raise when the plan catalogue schema is unavailable; callers must fail closed."""
    if not _platform_plan_schema_available(session):
        raise RuntimeError("Platform plan schema is unavailable; WhatsApp sending is disabled.")


def current_plan_assignment(session: Session, *, business_id: UUID) -> PlatformPlanAssignment | None:
    """Return the current assignment record, including paused/expired states."""
    if not _platform_plan_schema_available(session):
        return None
    return session.scalar(
        select(PlatformPlanAssignment)
        .where(
            PlatformPlanAssignment.business_id == business_id,
            PlatformPlanAssignment.is_current.is_(True),
        )
        .order_by(PlatformPlanAssignment.created_at.desc(), PlatformPlanAssignment.id.desc())
        .limit(1)
    )


def active_plan_assignment(session: Session, *, business_id: UUID) -> PlatformPlanAssignment | None:
    """Only a published plan with a live active/trialing assignment grants entitlements."""
    if not _platform_plan_schema_available(session):
        return None
    now = datetime.now(UTC)
    return session.scalar(
        select(PlatformPlanAssignment)
        .join(PlatformPlan, PlatformPlan.id == PlatformPlanAssignment.plan_id)
        .where(
            PlatformPlanAssignment.business_id == business_id,
            PlatformPlanAssignment.is_current.is_(True),
            PlatformPlanAssignment.status.in_(("active", "trialing")),
            PlatformPlanAssignment.starts_at <= now,
            or_(PlatformPlanAssignment.ends_at.is_(None), PlatformPlanAssignment.ends_at > now),
            or_(PlatformPlanAssignment.trial_ends_at.is_(None), PlatformPlanAssignment.trial_ends_at > now),
            PlatformPlan.status == "published",
        )
        .order_by(PlatformPlanAssignment.created_at.desc(), PlatformPlanAssignment.id.desc())
        .limit(1)
    )


def tenant_feature_override(session: Session, *, business_id: UUID, feature_key: str) -> bool | None:
    if not _platform_plan_schema_available(session):
        return None
    value = session.scalar(
        select(PlatformTenantFeatureOverride.enabled).where(
            PlatformTenantFeatureOverride.business_id == business_id,
            PlatformTenantFeatureOverride.feature_key == feature_key,
            PlatformTenantFeatureOverride.is_active.is_(True),
        )
    )
    return bool(value) if value is not None else None


def assigned_plan_feature(session: Session, *, business_id: UUID, feature_key: str) -> bool | None:
    assignment = current_plan_assignment(session, business_id=business_id)
    if assignment is None:
        return None
    active = active_plan_assignment(session, business_id=business_id)
    if active is None:
        # An explicitly paused/expired/future assignment must not silently
        # fall back to legacy size-tier defaults and re-enable paid features.
        return False
    assignment = active
    value = session.scalar(
        select(PlatformPlanFeature.enabled).where(
            PlatformPlanFeature.plan_id == assignment.plan_id,
            PlatformPlanFeature.feature_key == feature_key,
        )
    )
    return bool(value) if value is not None else False


def tenant_limit_override(session: Session, *, business_id: UUID, limit_key: str) -> int | None:
    if not _platform_plan_schema_available(session):
        return None
    row = session.scalar(
        select(PlatformTenantLimitOverride).where(
            PlatformTenantLimitOverride.business_id == business_id,
            PlatformTenantLimitOverride.limit_key == limit_key,
            PlatformTenantLimitOverride.is_active.is_(True),
        )
    )
    return row.limit_value if row is not None else None


def resolve_trial_days(
    session: Session,
    *,
    business_id: UUID,
    plan_id: UUID,
) -> int:
    """Resolve one tenant's trial window consistently for onboarding and reassignment.

    Explicit tenant override wins; otherwise use the selected published plan's
    configured duration; if that row is absent, preserve the approved 14-day
    platform default. The caller persists the returned effective value.
    """
    override_days = tenant_limit_override(
        session, business_id=business_id, limit_key="whatsapp.trial_days"
    )
    if override_days is not None:
        days = int(override_days)
    else:
        configured_days = session.scalar(
            select(PlatformPlanLimit.limit_value).where(
                PlatformPlanLimit.plan_id == plan_id,
                PlatformPlanLimit.limit_key == "whatsapp.trial_days",
            )
        )
        days = int(configured_days) if configured_days is not None else TRIAL_DAYS
    if days < 1:
        raise ValueError("The effective trial duration must be a positive number of days.")
    if days == 10:
        raise ValueError("A 10-day trial is prohibited.")
    return days


def resolve_plan_feature(session: Session, *, business_id: UUID, feature_key: str) -> bool | None:
    """Resolve tenant override before current plan; inactive assignments fail closed."""
    override = tenant_feature_override(session, business_id=business_id, feature_key=feature_key)
    if override is not None:
        return override
    return assigned_plan_feature(session, business_id=business_id, feature_key=feature_key)


def assigned_plan_limit(session: Session, *, business_id: UUID, limit_key: str) -> int | None:
    if not _platform_plan_schema_available(session):
        return None
    assignment = active_plan_assignment(session, business_id=business_id)
    if assignment is None:
        return None
    return session.scalar(
        select(PlatformPlanLimit.limit_value).where(
            PlatformPlanLimit.plan_id == assignment.plan_id,
            PlatformPlanLimit.limit_key == limit_key,
        )
    )
