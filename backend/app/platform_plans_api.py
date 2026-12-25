"""Platform Admin plan catalogue and tenant entitlement management.

Writes are bootstrap-super-admin-only and every mutation is reasoned and audited.
No checkout, billing provider, payment collection or automatic tenant backfill exists.
"""
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.dependencies import get_principal, get_session
from app.feature_switches import FEATURE_DEFAULTS, feature_states
from app.models import (
    Business,
    PlatformPlan,
    PlatformPlanAssignment,
    PlatformPlanAuditEvent,
    PlatformPlanFeature,
    PlatformPlanLimit,
    PlatformTenantFeatureOverride,
    PlatformTenantLimitOverride,
)
from app.plan_limits import PLAN_RATE_LIMITS, resolve_rate_limit
from app.platform_admin_api import _require_platform_permission, _require_platform_super_admin
from app.platform_plan_resolution import active_plan_assignment, current_plan_assignment, resolve_trial_days
from app.whatsapp_billing import OFFER_CAPS, SERVICE_CAPS, TOP_UP_MESSAGES, TOP_UP_PRICES_MINOR, TRIAL_DAYS, trial_end_at
from app.security import AuthenticatedPrincipal

router = APIRouter(prefix="/api/v1/platform-admin", tags=["platform plan administration"])
WHATSAPP_LIMIT_KEYS = frozenset(
    [f"whatsapp.{category}.{tier}.monthly" for category in ("service", "offer") for tier in ("basic", "growth", "pro")]
    + ["whatsapp.topup.messages", "whatsapp.topup.egp_minor", "whatsapp.topup.sar_minor", "whatsapp.trial_days"]
)


def _default_whatsapp_limits(plan_key: str) -> dict[str, int]:
    # Keep every commercial tier visible/editable in each plan version.
    # The assigned plan key selects the active tier at reservation time.
    return {
        "whatsapp.service.basic.monthly": SERVICE_CAPS["basic"],
        "whatsapp.service.growth.monthly": SERVICE_CAPS["growth"],
        "whatsapp.service.pro.monthly": SERVICE_CAPS["pro"],
        "whatsapp.offer.basic.monthly": OFFER_CAPS["basic"],
        "whatsapp.offer.growth.monthly": OFFER_CAPS["growth"],
        "whatsapp.offer.pro.monthly": OFFER_CAPS["pro"],
        "whatsapp.topup.messages": TOP_UP_MESSAGES,
        "whatsapp.topup.egp_minor": TOP_UP_PRICES_MINOR["EGP"],
        "whatsapp.topup.sar_minor": TOP_UP_PRICES_MINOR["SAR"],
        "whatsapp.trial_days": TRIAL_DAYS,
    }
LIMIT_KEYS = frozenset(PLAN_RATE_LIMITS["standard"]) | WHATSAPP_LIMIT_KEYS


class PlanCreateInput(BaseModel):
    plan_key: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{1,63}$")
    name_ar: str = Field(min_length=1, max_length=120)
    name_en: str = Field(min_length=1, max_length=120)
    features: dict[str, bool] = Field(default_factory=dict)
    limits: dict[str, int] = Field(default_factory=dict)
    reason: str = Field(min_length=3, max_length=500)


class PlanUpdateInput(BaseModel):
    name_ar: str | None = Field(default=None, min_length=1, max_length=120)
    name_en: str | None = Field(default=None, min_length=1, max_length=120)
    features: dict[str, bool] | None = None
    limits: dict[str, int] | None = None
    price_amount: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    currency_code: str | None = Field(default=None, min_length=3, max_length=3)
    reason: str = Field(min_length=3, max_length=500)


class PlanPublishInput(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class DefaultTrialPlanInput(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class PlanAssignmentInput(BaseModel):
    plan_id: UUID
    status: Literal["trialing", "active", "paused", "expired"]
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    trial_ends_at: datetime | None = None
    reason: str = Field(min_length=3, max_length=500)
    expected_current_assignment_id: UUID | None = None
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=160, pattern=r"^[A-Za-z0-9._:-]+$")


class FeatureOverrideInput(BaseModel):
    enabled: bool | None
    reason: str = Field(min_length=3, max_length=500)


class LimitOverrideInput(BaseModel):
    value: int | None = Field(default=None, ge=1, le=1_000_000)
    reason: str = Field(min_length=3, max_length=500)


def _require_read(request: Request, session: Session, principal: AuthenticatedPrincipal) -> None:
    _require_platform_permission(principal, request, session, "view_overview")


def _require_write(request: Request, principal: AuthenticatedPrincipal) -> None:
    _require_platform_super_admin(principal, request)


def _business_or_404(session: Session, business_id: UUID) -> Business:
    business = session.get(Business, business_id)
    if business is None:
        raise HTTPException(status_code=404, detail="Workspace not found.")
    return business


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _validate_maps(features: dict[str, bool], limits: dict[str, int]) -> None:
    unknown_features = sorted(set(features) - set(FEATURE_DEFAULTS))
    if unknown_features:
        raise HTTPException(status_code=422, detail="The plan contains an unsupported feature key.")
    unknown_limits = sorted(set(limits) - LIMIT_KEYS)
    if unknown_limits:
        raise HTTPException(status_code=422, detail="The plan contains an unsupported usage-limit key.")
    if any(not isinstance(value, int) or isinstance(value, bool) or value < 1 or value > 1_000_000 for value in limits.values()):
        raise HTTPException(status_code=422, detail="Usage limits must be positive integers within the supported range.")
    if limits.get("whatsapp.trial_days") == 10:
        raise HTTPException(status_code=422, detail="A 10-day trial is prohibited; configure a different positive duration.")


def _audit(
    session: Session,
    *,
    actor: str,
    action: str,
    target_type: str,
    target_id: str,
    reason: str,
    details: dict | None = None,
) -> None:
    if len(reason.strip()) < 3:
        raise HTTPException(status_code=422, detail="A meaningful audit reason is required.")
    session.add(PlatformPlanAuditEvent(
        actor_subject=actor,
        action=action,
        target_type=target_type,
        target_id=target_id,
        reason=reason.strip(),
        details=details or {},
    ))


def _plan_payload(session: Session, plan: PlatformPlan) -> dict:
    features = session.execute(
        select(PlatformPlanFeature.feature_key, PlatformPlanFeature.enabled)
        .where(PlatformPlanFeature.plan_id == plan.id)
        .order_by(PlatformPlanFeature.feature_key)
    ).all()
    limits = session.execute(
        select(PlatformPlanLimit.limit_key, PlatformPlanLimit.limit_value)
        .where(PlatformPlanLimit.plan_id == plan.id)
        .order_by(PlatformPlanLimit.limit_key)
    ).all()
    return {
        "id": str(plan.id),
        "plan_key": plan.plan_key,
        "version": plan.version,
        "name_ar": plan.name_ar,
        "name_en": plan.name_en,
        "status": plan.status,
        "is_default_trial": bool(plan.is_default_trial),
        "price_amount": str(plan.price_amount) if plan.price_amount is not None else None,
        "currency_code": plan.currency_code,
        "features": {key: bool(enabled) for key, enabled in features},
        "limits": {key: int(value) for key, value in limits},
        "published_at": plan.published_at.isoformat() if plan.published_at else None,
        "created_at": plan.created_at.isoformat() if plan.created_at else None,
        "updated_at": plan.updated_at.isoformat() if plan.updated_at else None,
    }


def _replace_plan_maps(session: Session, plan_id: UUID, features: dict[str, bool], limits: dict[str, int]) -> None:
    _validate_maps(features, limits)
    session.execute(delete(PlatformPlanFeature).where(PlatformPlanFeature.plan_id == plan_id))
    session.execute(delete(PlatformPlanLimit).where(PlatformPlanLimit.plan_id == plan_id))
    session.add_all([
        PlatformPlanFeature(plan_id=plan_id, feature_key=key, enabled=value)
        for key, value in sorted(features.items())
    ])
    session.add_all([
        PlatformPlanLimit(plan_id=plan_id, limit_key=key, limit_value=value)
        for key, value in sorted(limits.items())
    ])


def _commit(session: Session) -> None:
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail="The plan or assignment conflicts with an existing record.") from exc
    except Exception:
        session.rollback()
        raise


@router.get("/plans")
def list_platform_plans(
    request: Request,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
) -> dict:
    _require_read(request, session, principal)
    plans = session.scalars(
        select(PlatformPlan).order_by(PlatformPlan.plan_key.asc(), PlatformPlan.version.desc())
    ).all()
    return {"items": [_plan_payload(session, plan) for plan in plans], "limit": len(plans)}


@router.post("/plans")
def create_platform_plan(
    body: PlanCreateInput,
    request: Request,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
) -> dict:
    _require_write(request, principal)
    defaults = _default_whatsapp_limits(body.plan_key)
    configured_limits = {**defaults, **body.limits}
    _validate_maps(body.features, configured_limits)
    version = int(session.scalar(
        select(func.max(PlatformPlan.version)).where(PlatformPlan.plan_key == body.plan_key)
    ) or 0) + 1
    plan = PlatformPlan(
        plan_key=body.plan_key,
        version=version,
        name_ar=body.name_ar.strip(),
        name_en=body.name_en.strip(),
        status="draft",
        price_amount=None,
        currency_code=None,
        created_by_subject=principal.subject,
        updated_by_subject=principal.subject,
    )
    try:
        session.add(plan)
        session.flush()
        _replace_plan_maps(session, plan.id, body.features, configured_limits)
        _audit(session, actor=principal.subject, action="platform.plan.created",
               target_type="plan", target_id=str(plan.id), reason=body.reason,
               details={"plan_key": plan.plan_key, "version": version})
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail="A plan version with this key already exists.") from exc
    except Exception:
        session.rollback()
        raise
    return _plan_payload(session, plan)


@router.patch("/plans/{plan_id}")
def update_platform_plan(
    plan_id: UUID,
    body: PlanUpdateInput,
    request: Request,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
) -> dict:
    _require_write(request, principal)
    plan = session.scalar(select(PlatformPlan).where(PlatformPlan.id == plan_id).with_for_update())
    if plan is None:
        raise HTTPException(status_code=404, detail="Plan not found.")
    if plan.status != "draft":
        raise HTTPException(status_code=409, detail="Published plan versions are immutable; create a new draft version.")
    fields = body.model_fields_set
    if "name_ar" in fields:
        if body.name_ar is None:
            raise HTTPException(status_code=422, detail="Arabic plan name cannot be empty.")
        plan.name_ar = body.name_ar.strip()
    if "name_en" in fields:
        if body.name_en is None:
            raise HTTPException(status_code=422, detail="English plan name cannot be empty.")
        plan.name_en = body.name_en.strip()
    if "features" in fields:
        _replace_plan_maps(
            session, plan.id, body.features or {},
            {key: int(value) for key, value in session.execute(
                select(PlatformPlanLimit.limit_key, PlatformPlanLimit.limit_value)
                .where(PlatformPlanLimit.plan_id == plan.id)
            ).all()},
        )
    if "limits" in fields:
        current_features = {
            key: bool(value) for key, value in session.execute(
                select(PlatformPlanFeature.feature_key, PlatformPlanFeature.enabled)
                .where(PlatformPlanFeature.plan_id == plan.id)
            ).all()
        }
        current_limits = {
            key: int(value) for key, value in session.execute(
                select(PlatformPlanLimit.limit_key, PlatformPlanLimit.limit_value)
                .where(PlatformPlanLimit.plan_id == plan.id)
            ).all()
        }
        merged_limits = {**_default_whatsapp_limits(plan.plan_key), **current_limits, **(body.limits or {})}
        _replace_plan_maps(session, plan.id, current_features, merged_limits)
    if "price_amount" in fields:
        plan.price_amount = body.price_amount
        if body.price_amount is None:
            plan.currency_code = None
    if "currency_code" in fields:
        plan.currency_code = body.currency_code.upper() if body.currency_code else None
    if plan.price_amount is not None and not plan.currency_code:
        raise HTTPException(status_code=422, detail="A currency code is required when a draft price is set.")
    if plan.price_amount is None and plan.currency_code is not None:
        raise HTTPException(status_code=422, detail="A price amount is required before setting a currency.")
    plan.updated_by_subject = principal.subject
    _audit(session, actor=principal.subject, action="platform.plan.updated",
           target_type="plan", target_id=str(plan.id), reason=body.reason,
           details={"fields": sorted(fields - {"reason"})})
    _commit(session)
    return _plan_payload(session, plan)


@router.post("/plans/{plan_id}/publish")
def publish_platform_plan(
    plan_id: UUID,
    body: PlanPublishInput,
    request: Request,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
) -> dict:
    _require_write(request, principal)
    plan = session.scalar(select(PlatformPlan).where(PlatformPlan.id == plan_id).with_for_update())
    if plan is None:
        raise HTTPException(status_code=404, detail="Plan not found.")
    if plan.status != "draft":
        raise HTTPException(status_code=409, detail="Only a draft plan version can be published.")
    if not plan.name_ar.strip() or not plan.name_en.strip():
        raise HTTPException(status_code=422, detail="Both localized plan names are required.")
    plan.status = "published"
    plan.published_at = datetime.now(UTC)
    plan.updated_by_subject = principal.subject
    _audit(session, actor=principal.subject, action="platform.plan.published",
           target_type="plan", target_id=str(plan.id), reason=body.reason,
           details={"plan_key": plan.plan_key, "version": plan.version})
    _commit(session)
    return _plan_payload(session, plan)


@router.post("/plans/{plan_id}/default-trial")
def set_default_trial_plan(
    plan_id: UUID,
    body: DefaultTrialPlanInput,
    request: Request,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
) -> dict:
    """Select the published plan used for new workspace trials."""
    _require_write(request, principal)
    plan = session.scalar(
        select(PlatformPlan).where(PlatformPlan.id == plan_id).with_for_update()
    )
    if plan is None:
        raise HTTPException(status_code=404, detail="Plan not found.")
    if plan.status != "published":
        raise HTTPException(status_code=409, detail="Only a published plan can be the default trial plan.")
    current_defaults = session.scalars(
        select(PlatformPlan).where(PlatformPlan.is_default_trial.is_(True)).with_for_update()
    ).all()
    for current in current_defaults:
        current.is_default_trial = False
    # Flush the clear before selecting the new row; the partial unique index
    # is immediate on PostgreSQL and must never see two defaults in one flush.
    session.flush()
    plan.is_default_trial = True
    plan.updated_by_subject = principal.subject
    _audit(
        session, actor=principal.subject, action="platform.default_trial_plan.selected",
        target_type="plan", target_id=str(plan.id), reason=body.reason,
        details={"plan_key": plan.plan_key, "version": plan.version},
    )
    _commit(session)
    return _plan_payload(session, plan)

@router.post("/businesses/{business_id}/plan")
def assign_platform_plan(
    business_id: UUID,
    body: PlanAssignmentInput,
    request: Request,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
) -> dict:
    """Assign a new plan or perform an optimistic, idempotent lifecycle transition."""
    _require_write(request, principal)
    _business_or_404(session, business_id)
    plan = session.get(PlatformPlan, body.plan_id)
    if plan is None or plan.status != "published":
        raise HTTPException(status_code=422, detail="Only a published plan version can be assigned.")

    now = datetime.now(UTC)
    starts_at = body.starts_at or now
    if starts_at.tzinfo is None:
        starts_at = starts_at.replace(tzinfo=UTC)
    ends_at = body.ends_at
    trial_ends_at = body.trial_ends_at
    effective_trial_days: int | None = None
    if ends_at is not None and ends_at.tzinfo is None:
        ends_at = ends_at.replace(tzinfo=UTC)
    if trial_ends_at is not None and trial_ends_at.tzinfo is None:
        trial_ends_at = trial_ends_at.replace(tzinfo=UTC)
    if ends_at is not None and ends_at <= starts_at:
        raise HTTPException(status_code=422, detail="The assignment end must be later than its start.")
    if body.status == "trialing":
        try:
            effective_trial_days = resolve_trial_days(
                session, business_id=business_id, plan_id=plan.id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="The effective trial duration must be a positive number of days.") from exc
        fixed_trial_end = trial_end_at(starts_at, trial_days=effective_trial_days)
        if trial_ends_at is not None and abs((trial_ends_at - fixed_trial_end).total_seconds()) > 2:
            raise HTTPException(status_code=422, detail="Trial assignments use the platform-configured trial window.")
        trial_ends_at = fixed_trial_end
    if trial_ends_at is not None and trial_ends_at <= starts_at:
        raise HTTPException(status_code=422, detail="The trial end must be later than the assignment start.")
    if trial_ends_at is not None and ends_at is not None and trial_ends_at > ends_at:
        raise HTTPException(status_code=422, detail="The trial end cannot be later than the assignment end.")

    # Serialize both transitions and replacements per tenant.
    session.scalar(select(Business.id).where(Business.id == business_id).with_for_update())
    current = session.scalar(
        select(PlatformPlanAssignment)
        .where(
            PlatformPlanAssignment.business_id == business_id,
            PlatformPlanAssignment.is_current.is_(True),
        )
        .with_for_update()
    )

    if body.expected_current_assignment_id is not None:
        if not body.idempotency_key:
            raise HTTPException(status_code=422, detail="Lifecycle transitions require an idempotency key.")
        # The tenant row lock serializes requests. Replays return the original
        # response and never append a second audit event.
        prior_events = session.scalars(
            select(PlatformPlanAuditEvent).where(
                PlatformPlanAuditEvent.action == "platform.tenant_plan.transitioned",
                PlatformPlanAuditEvent.target_type == "business",
                PlatformPlanAuditEvent.target_id == str(business_id),
            ).order_by(PlatformPlanAuditEvent.created_at.desc())
        ).all()
        for event in prior_events:
            if event.details.get("idempotency_key") == body.idempotency_key:
                if (event.details.get("request_status") != body.status
                        or event.details.get("request_plan_id") != str(plan.id)
                        or event.details.get(
                            "request_expected_assignment_id", event.details.get("assignment_id")
                        ) != str(body.expected_current_assignment_id)):
                    raise HTTPException(status_code=409, detail="The idempotency key was already used for a different lifecycle request.")
                return event.details["response"]

        if current is None or current.id != body.expected_current_assignment_id:
            raise HTTPException(status_code=409, detail="The current plan assignment changed; refresh before retrying.")
        if current.plan_id != plan.id:
            raise HTTPException(status_code=409, detail="A lifecycle transition cannot change the assigned plan version.")
        allowed_transitions = {
            "trialing": {"active", "paused", "expired"},
            "active": {"paused", "expired"},
            "paused": {"active", "expired"},
            "expired": set(),
        }
        if body.status not in allowed_transitions[current.status]:
            raise HTTPException(status_code=409, detail="The requested plan lifecycle transition is not allowed.")
        if body.status == "active":
            ends_at_utc = _as_utc(current.ends_at)
            trial_ends_at_utc = _as_utc(current.trial_ends_at)
            if ends_at_utc is not None and ends_at_utc <= now:
                raise HTTPException(status_code=409, detail="An expired assignment cannot be reactivated.")
            if trial_ends_at_utc is not None and trial_ends_at_utc <= now:
                raise HTTPException(status_code=409, detail="An expired trial cannot be reactivated.")
        previous_status = current.status
        current.status = body.status
        current.reason = body.reason.strip()
        response = {
            "assignment_id": str(current.id),
            "business_id": str(business_id),
            "plan_id": str(plan.id),
            "plan_key": plan.plan_key,
            "plan_version": plan.version,
            "status": current.status,
            "starts_at": current.starts_at.isoformat(),
            "ends_at": current.ends_at.isoformat() if current.ends_at else None,
            "trial_ends_at": current.trial_ends_at.isoformat() if current.trial_ends_at else None,
            "is_current": current.is_current,
        }
        _audit(
            session, actor=principal.subject, action="platform.tenant_plan.transitioned",
            target_type="business", target_id=str(business_id), reason=body.reason,
            details={
                "assignment_id": str(current.id),
                "idempotency_key": body.idempotency_key,
                "request_status": body.status,
                "request_plan_id": str(plan.id),
                "request_expected_assignment_id": str(body.expected_current_assignment_id),
                "before_status": previous_status,
                "after_status": current.status,
                "response": response,
            },
        )
        _commit(session)
        return response

    if current is not None and current.plan_id == plan.id and current.status != "expired":
        raise HTTPException(
            status_code=409,
            detail="An existing plan assignment requires expected_current_assignment_id for lifecycle changes.",
        )

    if body.status == "trialing":
        prior_trial = session.scalar(
            select(PlatformPlanAssignment.id)
            .where(
                PlatformPlanAssignment.business_id == business_id,
                PlatformPlanAssignment.trial_ends_at.is_not(None),
            )
            .limit(1)
        )
        if prior_trial is not None:
            raise HTTPException(
                status_code=409,
                detail="This workspace has already used its trial; a second trial assignment is not allowed.",
            )

    if current is not None:
        current.is_current = False
        session.flush()
    assignment = PlatformPlanAssignment(
        business_id=business_id,
        plan_id=plan.id,
        status=body.status,
        is_current=True,
        starts_at=starts_at,
        ends_at=ends_at,
        trial_ends_at=trial_ends_at,
        assigned_by_subject=principal.subject,
        reason=body.reason.strip(),
    )
    session.add(assignment)
    session.flush()
    _audit(
        session, actor=principal.subject, action="platform.tenant_plan.assigned",
        target_type="business", target_id=str(business_id), reason=body.reason,
        details={
            "assignment_id": str(assignment.id), "plan_id": str(plan.id),
            "plan_key": plan.plan_key, "version": plan.version, "status": body.status,
            "trial_days": effective_trial_days,
        },
    )
    _commit(session)
    return {
        "assignment_id": str(assignment.id),
        "business_id": str(business_id),
        "plan_id": str(plan.id),
        "plan_key": plan.plan_key,
        "plan_version": plan.version,
        "status": assignment.status,
        "starts_at": assignment.starts_at.isoformat(),
        "ends_at": assignment.ends_at.isoformat() if assignment.ends_at else None,
        "trial_ends_at": assignment.trial_ends_at.isoformat() if assignment.trial_ends_at else None,
        "is_current": assignment.is_current,
    }


@router.get("/businesses/{business_id}/entitlements")
def get_platform_business_entitlements(
    business_id: UUID,
    request: Request,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
) -> dict:
    _require_read(request, session, principal)
    business = _business_or_404(session, business_id)
    assignment = current_plan_assignment(session, business_id=business_id)
    active = active_plan_assignment(session, business_id=business_id)
    plan = session.get(PlatformPlan, assignment.plan_id) if assignment else None
    limits = {}
    for key in sorted(LIMIT_KEYS):
        if key.startswith("whatsapp."):
            default = _default_whatsapp_limits(plan.plan_key if plan else "basic").get(key, 1)
        else:
            default = PLAN_RATE_LIMITS["standard"][key]
        limits[key] = resolve_rate_limit(
            session, business_id=business_id, scope=key, default_limit=default,
        )
    return {
        "business_id": str(business.id),
        "business_name": business.name,
        "assignment": ({
            "id": str(assignment.id),
            "plan_id": str(assignment.plan_id),
            "plan_key": plan.plan_key if plan else None,
            "plan_version": plan.version if plan else None,
            "status": assignment.status,
            "effective": active is not None,
            "starts_at": assignment.starts_at.isoformat(),
            "ends_at": assignment.ends_at.isoformat() if assignment.ends_at else None,
            "trial_ends_at": assignment.trial_ends_at.isoformat() if assignment.trial_ends_at else None,
        } if assignment else None),
        "features": feature_states(session, business_id=business_id),
        "limits": limits,
    }


@router.put("/businesses/{business_id}/feature-overrides/{feature_key}")
def set_platform_tenant_feature_override(
    business_id: UUID,
    feature_key: str,
    body: FeatureOverrideInput,
    request: Request,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
) -> dict:
    _require_write(request, principal)
    _business_or_404(session, business_id)
    if feature_key not in FEATURE_DEFAULTS:
        raise HTTPException(status_code=404, detail="Feature key not found.")
    row = session.scalar(select(PlatformTenantFeatureOverride).where(
        PlatformTenantFeatureOverride.business_id == business_id,
        PlatformTenantFeatureOverride.feature_key == feature_key,
    ).with_for_update())
    if row is None and body.enabled is None:
        return {"changed": False, "active": False, "feature_key": feature_key}
    if row is None:
        row = PlatformTenantFeatureOverride(
            business_id=business_id, feature_key=feature_key, enabled=bool(body.enabled),
            is_active=True, actor_subject=principal.subject, reason=body.reason.strip(),
        )
        session.add(row)
    else:
        row.is_active = body.enabled is not None
        if body.enabled is not None:
            row.enabled = body.enabled
        row.actor_subject = principal.subject
        row.reason = body.reason.strip()
    _audit(session, actor=principal.subject,
           action="platform.tenant_feature_override.cleared" if body.enabled is None else "platform.tenant_feature_override.set",
           target_type="business", target_id=str(business_id), reason=body.reason,
           details={"feature_key": feature_key, "enabled": body.enabled})
    _commit(session)
    return {"changed": True, "active": body.enabled is not None, "feature_key": feature_key, "enabled": body.enabled}


@router.put("/businesses/{business_id}/limit-overrides/{limit_key}")
def set_platform_tenant_limit_override(
    business_id: UUID,
    limit_key: str,
    body: LimitOverrideInput,
    request: Request,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
) -> dict:
    _require_write(request, principal)
    _business_or_404(session, business_id)
    if limit_key not in LIMIT_KEYS:
        raise HTTPException(status_code=404, detail="Usage-limit key not found.")
    if limit_key == "whatsapp.trial_days" and body.value == 10:
        raise HTTPException(status_code=422, detail="A 10-day trial is prohibited; configure a different positive duration.")
    row = session.scalar(select(PlatformTenantLimitOverride).where(
        PlatformTenantLimitOverride.business_id == business_id,
        PlatformTenantLimitOverride.limit_key == limit_key,
    ).with_for_update())
    if row is None and body.value is None:
        return {"changed": False, "active": False, "limit_key": limit_key}
    if row is None:
        row = PlatformTenantLimitOverride(
            business_id=business_id, limit_key=limit_key, limit_value=body.value,
            is_active=True, actor_subject=principal.subject, reason=body.reason.strip(),
        )
        session.add(row)
    else:
        row.is_active = body.value is not None
        row.limit_value = body.value
        row.actor_subject = principal.subject
        row.reason = body.reason.strip()
    _audit(session, actor=principal.subject,
           action="platform.tenant_limit_override.cleared" if body.value is None else "platform.tenant_limit_override.set",
           target_type="business", target_id=str(business_id), reason=body.reason,
           details={"limit_key": limit_key, "value": body.value})
    _commit(session)
    return {"changed": True, "active": body.value is not None, "limit_key": limit_key, "value": body.value}


@router.get("/plan-audit-events")
def list_platform_plan_audit_events(
    request: Request,
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=1_000_000),
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
) -> dict:
    _require_read(request, session, principal)
    total = int(session.scalar(select(func.count(PlatformPlanAuditEvent.id))) or 0)
    events = session.scalars(
        select(PlatformPlanAuditEvent)
        .order_by(PlatformPlanAuditEvent.created_at.desc(), PlatformPlanAuditEvent.id.desc())
        .limit(limit).offset(offset)
    ).all()
    return {
        "items": [{
            "id": str(event.id), "actor_subject": event.actor_subject,
            "action": event.action, "target_type": event.target_type,
            "target_id": event.target_id, "reason": event.reason,
            "details": event.details, "created_at": event.created_at.isoformat(),
        } for event in events],
        "total": total, "limit": limit, "offset": offset,
    }
