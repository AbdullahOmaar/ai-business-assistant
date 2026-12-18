"""Single server-side resolver for assigned plan features and limits."""
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import (
    PlatformPlan,
    PlatformPlanAssignment,
    PlatformPlanFeature,
    PlatformPlanLimit,
    PlatformTenantFeatureOverride,
    PlatformTenantLimitOverride,
)


def current_plan_assignment(session: Session, *, business_id: UUID) -> PlatformPlanAssignment | None:
    """Return the current assignment record, including paused/expired states."""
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
    row = session.scalar(
        select(PlatformTenantLimitOverride).where(
            PlatformTenantLimitOverride.business_id == business_id,
            PlatformTenantLimitOverride.limit_key == limit_key,
            PlatformTenantLimitOverride.is_active.is_(True),
        )
    )
    return row.limit_value if row is not None else None


def assigned_plan_limit(session: Session, *, business_id: UUID, limit_key: str) -> int | None:
    assignment = active_plan_assignment(session, business_id=business_id)
    if assignment is None:
        return None
    return session.scalar(
        select(PlatformPlanLimit.limit_value).where(
            PlatformPlanLimit.plan_id == assignment.plan_id,
            PlatformPlanLimit.limit_key == limit_key,
        )
    )
