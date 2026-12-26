"""Core first-ten-feature APIs: workspace onboarding, profile and dashboard.

All routes require a host-configured trusted identity resolver and a database
session. This module never trusts caller-provided identity claims.
"""
import hashlib
import re
import secrets
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.confirmation_guard import require_match, require_text
from app.dependencies import get_principal, get_session
from app.feature_switches import require_feature
from app.feature_switches import company_size_tier, feature_states
from app.models import (
    AuditEvent,
    Business,
    BusinessInvitation,
    BusinessMembership,
    PlatformPlan,
    PlatformPlanAssignment,
    PlatformPlanAuditEvent,
    PlatformPlanLimit,
    TenantIdentityProfile,
    Expense,
    Invoice,
    MembershipRole,
    Payment,
    PaymentAllocation,
    SalesReturn,
)
from app.rate_limit import rate_limit
from app.platform_plan_resolution import active_plan_assignment, current_plan_assignment, resolve_trial_days
from app.whatsapp_billing import trial_end_at
from app.security import (
    AuthenticatedPrincipal,
    AuthorizationError,
    apply_expense_visibility,
    authorize_membership,
)

router = APIRouter(prefix="/api/v1", tags=["workspace and dashboard"])


class BusinessCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=160)
    currency_code: str = Field(min_length=3, max_length=3)
    locale: str = Field(default="en", min_length=2, max_length=16)
    timezone: str = Field(default="UTC", min_length=1, max_length=64)
    contact_email: str | None = Field(default=None, max_length=254)
    phone: str | None = Field(default=None, max_length=32)
    address: str | None = Field(default=None, max_length=500)


class BusinessPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=160)
    currency_code: str | None = Field(default=None, min_length=3, max_length=3)
    locale: str | None = Field(default=None, min_length=2, max_length=16)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    contact_email: str | None = Field(default=None, max_length=254)
    phone: str | None = Field(default=None, max_length=32)
    address: str | None = Field(default=None, max_length=500)


class BusinessDeleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Typed confirmation: the caller must repeat the business name
    # exactly (B3) — a delete is never one stray click away.
    confirm_name: str = Field(min_length=1, max_length=160)


class AccountDeleteConfirmation(BaseModel):
    """Typed confirmation for deleting one's own account (B3, Wave A
    GUARD-001). The field stays optional in the model so Pydantic
    never pre-empts the explicit guard below — a missing body, a NULL
    or a blank value are refused in code with their own message,
    after authentication and before any effect."""

    model_config = ConfigDict(extra="forbid")
    confirm: str | None = Field(default=None, max_length=32)


class MembershipRolePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: MembershipRole


class BusinessInvitationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=254)


class BusinessInvitationAccept(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=32, max_length=128)


def _serialize_tenant_identity_profile(profile: TenantIdentityProfile | None, business: Business) -> dict:
    return {
        "business_id": str(business.id),
        "display_name_ar": profile.display_name_ar if profile else None,
        "display_name_en": profile.display_name_en if profile else None,
        "brand_mark": profile.brand_mark if profile else "monogram",
        "theme_preset": profile.theme_preset if profile else "modern-hybrid",
        "show_platform_name": bool(profile.show_platform_name) if profile else True,
        "version": int(profile.version) if profile else 0,
        "updated_at": profile.updated_at.isoformat() if profile and profile.updated_at else None,
    }


def _serialize_business(item: Business) -> dict:
    return {
        "id": str(item.id), "name": item.name, "currency_code": item.currency_code,
        "locale": item.locale, "timezone": item.timezone,
        "contact_email": item.contact_email, "phone": item.phone,
        "address": item.address, "is_active": item.is_active,
        "created_at": item.created_at.isoformat() if item.created_at else None,
        "updated_at": item.updated_at.isoformat() if item.updated_at else None,
    }


def _authorize(session: Session, principal: AuthenticatedPrincipal, business_id: UUID,
               *, owner_only: bool = False):
    return authorize_membership(
        session, principal=principal, business_id=business_id,
        allowed_roles={MembershipRole.OWNER} if owner_only else None,
    )


def _currency(value: str) -> str:
    result = value.strip().upper()
    if len(result) != 3 or not result.isalpha():
        raise HTTPException(status_code=422, detail="Currency must be a three-letter code")
    return result


def _timezone_zone(value: str) -> ZoneInfo:
    """Resolve a configured IANA timezone or reject invalid business settings."""
    try:
        return ZoneInfo(value.strip())
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise HTTPException(
            status_code=422,
            detail="Business timezone must be a valid IANA timezone.",
        ) from exc


def _business_timezone(session: Session, business_id: UUID) -> str:
    business = session.scalars(select(Business).where(
        Business.id == business_id, Business.is_active.is_(True),
    )).one_or_none()
    if business is None:
        raise HTTPException(status_code=404, detail="Business not found")
    _timezone_zone(business.timezone)
    return business.timezone


def _day_bounds(
    start_date: date | None, end_date: date | None, timezone_name: str = "UTC",
):
    """Convert inclusive business-local dates to UTC half-open timestamp bounds."""
    if start_date and end_date and start_date > end_date:
        raise HTTPException(status_code=422, detail="start_date must be on or before end_date")
    zone = _timezone_zone(timezone_name)
    start = (
        datetime.combine(start_date, time.min, tzinfo=zone).astimezone(UTC)
        if start_date else None
    )
    end = (
        datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=zone).astimezone(UTC)
        if end_date else None
    )
    return start, end


def _date_filter(column, start, end):
    clauses = []
    if start is not None:
        clauses.append(column >= start)
    if end is not None:
        clauses.append(column < end)
    return clauses


@router.get("/businesses")
def list_businesses(session: Session = Depends(get_session),
                    principal: AuthenticatedPrincipal = Depends(get_principal)):
    """List only active workspaces where the verified user has membership."""
    rows = session.execute(
        select(Business, BusinessMembership.role)
        .join(BusinessMembership, BusinessMembership.business_id == Business.id)
        .where(
            BusinessMembership.user_subject == principal.subject,
            Business.is_active.is_(True),
        )
        .order_by(Business.name)
    ).all()
    return [
        {**_serialize_business(business), "role": role.value}
        for business, role in rows
    ]


@router.get("/businesses/{business_id}/memberships")
def list_business_memberships(
    business_id: UUID,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    """List membership identities and roles for workspace owners only."""
    try:
        _authorize(session, principal, business_id, owner_only=True)
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    rows = session.scalars(
        select(BusinessMembership)
        .where(BusinessMembership.business_id == business_id)
        .order_by(BusinessMembership.created_at, BusinessMembership.id)
    ).all()
    return [
        {
            "id": str(row.id),
            "user_subject": row.user_subject,
            "role": row.role.value,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
        for row in rows
    ]


@router.patch("/businesses/{business_id}/memberships/{membership_id}")
def update_business_membership_role(
    business_id: UUID,
    membership_id: UUID,
    body: MembershipRolePatch,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    """Allow owners to change existing member roles without accepting caller identity claims."""
    try:
        _authorize(session, principal, business_id, owner_only=True)
        # Serialize membership mutations per workspace to prevent concurrent
        # requests from accidentally removing/demoting the last owner.
        business = session.scalars(
            select(Business).where(
                Business.id == business_id, Business.is_active.is_(True)
            ).with_for_update()
        ).one_or_none()
        if business is None:
            raise HTTPException(status_code=404, detail="Business not found")
        # Refresh ORM identity-map state before revalidation. The initial auth query
        # may have cached OWNER membership while this request waited for the row lock.
        session.expire_all()
        _authorize(session, principal, business_id, owner_only=True)
        membership = session.scalars(
            select(BusinessMembership).where(
                BusinessMembership.id == membership_id,
                BusinessMembership.business_id == business_id,
            ).with_for_update()
        ).one_or_none()
        if membership is None:
            raise HTTPException(status_code=404, detail="Membership not found")
        if membership.role is MembershipRole.OWNER and body.role is not MembershipRole.OWNER:
            owner_count = session.scalar(
                select(func.count()).select_from(BusinessMembership).where(
                    BusinessMembership.business_id == business_id,
                    BusinessMembership.role == MembershipRole.OWNER,
                )
            ) or 0
            if owner_count <= 1:
                raise HTTPException(status_code=422, detail="A workspace must retain at least one owner")
        old_role = membership.role
        membership.role = body.role
        session.add(AuditEvent(
            business_id=business_id,
            actor_subject=principal.subject,
            action="membership.role_changed",
            target_type="business_membership",
            target_id=str(membership.id),
            change_summary=f"Role changed from {old_role.value} to {body.role.value}",
        ))
        session.commit()
        session.refresh(membership)
        return {
            "id": str(membership.id),
            "user_subject": membership.user_subject,
            "role": membership.role.value,
            "created_at": membership.created_at.isoformat() if membership.created_at else None,
        }
    except AuthorizationError as exc:
        session.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except HTTPException:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        raise


@router.delete("/businesses/{business_id}/memberships/{membership_id}", status_code=204)
def remove_business_membership(
    business_id: UUID,
    membership_id: UUID,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    """Remove an existing member while preserving at least one workspace owner."""
    try:
        _authorize(session, principal, business_id, owner_only=True)
        business = session.scalars(
            select(Business).where(
                Business.id == business_id, Business.is_active.is_(True)
            ).with_for_update()
        ).one_or_none()
        if business is None:
            raise HTTPException(status_code=404, detail="Business not found")
        # Refresh ORM identity-map state before revalidation. The initial auth query
        # may have cached OWNER membership while this request waited for the row lock.
        session.expire_all()
        _authorize(session, principal, business_id, owner_only=True)
        membership = session.scalars(
            select(BusinessMembership).where(
                BusinessMembership.id == membership_id,
                BusinessMembership.business_id == business_id,
            ).with_for_update()
        ).one_or_none()
        if membership is None:
            raise HTTPException(status_code=404, detail="Membership not found")
        if membership.role is MembershipRole.OWNER:
            owner_count = session.scalar(
                select(func.count()).select_from(BusinessMembership).where(
                    BusinessMembership.business_id == business_id,
                    BusinessMembership.role == MembershipRole.OWNER,
                )
            ) or 0
            if owner_count <= 1:
                raise HTTPException(status_code=422, detail="A workspace must retain at least one owner")
        session.add(AuditEvent(
            business_id=business_id,
            actor_subject=principal.subject,
            action="membership.removed",
            target_type="business_membership",
            target_id=str(membership.id),
        ))
        session.delete(membership)
        session.commit()
        return Response(status_code=204)
    except AuthorizationError as exc:
        session.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except HTTPException:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        raise


def _normalize_invitation_email(value: str) -> str:
    email = value.strip().casefold()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise HTTPException(status_code=422, detail="A valid invitation email is required")
    return email


def _invitation_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _utc_datetime(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _serialize_invitation(item: BusinessInvitation) -> dict:
    now = datetime.now(UTC)
    status = item.status
    if status == "pending" and _utc_datetime(item.expires_at) <= now:
        status = "expired"
    return {
        "id": str(item.id),
        "email": item.target_email,
        "role": MembershipRole.STAFF.value,
        "status": status,
        "expires_at": _utc_datetime(item.expires_at).isoformat(),
        "created_at": _utc_datetime(item.created_at).isoformat() if item.created_at else None,
    }


@router.post("/businesses/{business_id}/invitations", status_code=201)
def create_business_invitation(
    business_id: UUID,
    body: BusinessInvitationCreate,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    """Create a one-time STAFF invitation; this endpoint never sends email."""
    email = _normalize_invitation_email(body.email)
    now = datetime.now(UTC)
    token = secrets.token_urlsafe(32)
    try:
        _authorize(session, principal, business_id, owner_only=True)
        business = session.scalars(
            select(Business).where(
                Business.id == business_id, Business.is_active.is_(True)
            ).with_for_update()
        ).one_or_none()
        if business is None:
            raise HTTPException(status_code=404, detail="Business not found")
        session.expire_all()
        _authorize(session, principal, business_id, owner_only=True)

        pending_count = session.scalar(
            select(func.count()).select_from(BusinessInvitation).where(
                BusinessInvitation.business_id == business_id,
                BusinessInvitation.status == "pending",
                BusinessInvitation.expires_at > now,
            )
        ) or 0
        actor_count = session.scalar(
            select(func.count()).select_from(BusinessInvitation).where(
                BusinessInvitation.business_id == business_id,
                BusinessInvitation.invited_by_subject == principal.subject,
                BusinessInvitation.created_at >= now - timedelta(hours=1),
            )
        ) or 0
        if pending_count >= 10 or actor_count >= 5:
            raise HTTPException(status_code=429, detail="Invitation limit reached; try again later")

        duplicate = session.scalars(
            select(BusinessInvitation).where(
                BusinessInvitation.business_id == business_id,
                BusinessInvitation.target_email == email,
                BusinessInvitation.status == "pending",
                BusinessInvitation.expires_at > now,
            )
        ).first()
        if duplicate is not None:
            raise HTTPException(status_code=409, detail="A pending invitation already exists for this email")

        invitation = BusinessInvitation(
            business_id=business_id,
            target_email=email,
            token_hash=_invitation_token_hash(token),
            invited_by_subject=principal.subject,
            status="pending",
            expires_at=now + timedelta(hours=72),
        )
        session.add(invitation)
        session.flush()
        session.add(AuditEvent(
            business_id=business_id,
            actor_subject=principal.subject,
            action="membership.invitation_created",
            target_type="business_invitation",
            target_id=str(invitation.id),
            change_summary="STAFF invitation created",
        ))
        session.commit()
        session.refresh(invitation)
        return {**_serialize_invitation(invitation), "token": token}
    except AuthorizationError as exc:
        session.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except HTTPException:
        session.rollback()
        raise
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail="Invitation could not be created") from exc
    except Exception:
        session.rollback()
        raise


@router.get("/businesses/{business_id}/invitations")
def list_business_invitations(
    business_id: UUID,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    """List invitation metadata for workspace owners; never return token material."""
    try:
        _authorize(session, principal, business_id, owner_only=True)
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    rows = session.scalars(
        select(BusinessInvitation)
        .where(BusinessInvitation.business_id == business_id)
        .order_by(BusinessInvitation.created_at.desc(), BusinessInvitation.id)
    ).all()
    return [_serialize_invitation(row) for row in rows]


@router.delete("/businesses/{business_id}/invitations/{invitation_id}", status_code=204)
def revoke_business_invitation(
    business_id: UUID,
    invitation_id: UUID,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    """Revoke a pending invitation; only an active workspace OWNER may do so."""
    try:
        _authorize(session, principal, business_id, owner_only=True)
        business = session.scalars(
            select(Business).where(
                Business.id == business_id, Business.is_active.is_(True)
            ).with_for_update()
        ).one_or_none()
        if business is None:
            raise HTTPException(status_code=404, detail="Business not found")
        session.expire_all()
        _authorize(session, principal, business_id, owner_only=True)
        invitation = session.scalars(
            select(BusinessInvitation).where(
                BusinessInvitation.id == invitation_id,
                BusinessInvitation.business_id == business_id,
            ).with_for_update()
        ).one_or_none()
        if invitation is None:
            raise HTTPException(status_code=404, detail="Invitation not found")
        if invitation.status == "pending":
            if _utc_datetime(invitation.expires_at) <= datetime.now(UTC):
                invitation.status = "expired"
            else:
                invitation.status = "revoked"
                invitation.revoked_at = datetime.now(UTC)
            session.add(AuditEvent(
                business_id=business_id,
                actor_subject=principal.subject,
                action="membership.invitation_revoked",
                target_type="business_invitation",
                target_id=str(invitation.id),
                change_summary="STAFF invitation revoked or expired",
            ))
        session.commit()
        return Response(status_code=204)
    except AuthorizationError as exc:
        session.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except HTTPException:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        raise


@router.post("/invitations/accept", status_code=201, dependencies=[Depends(rate_limit("INVITATION_ACCEPT", default_limit=30))])
def accept_business_invitation(
    body: BusinessInvitationAccept,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    """Accept a single-use STAFF invite bound to the verified Firebase email."""
    if not principal.email_verified or not principal.email:
        raise HTTPException(status_code=403, detail="A verified email address is required")
    email = _normalize_invitation_email(principal.email)
    token_hash = _invitation_token_hash(body.token)
    invitation = session.scalars(
        select(BusinessInvitation).where(BusinessInvitation.token_hash == token_hash)
    ).one_or_none()
    if invitation is None:
        raise HTTPException(status_code=404, detail="Invitation not found or no longer available")

    now = datetime.now(UTC)
    try:
        business = session.scalars(
            select(Business).where(
                Business.id == invitation.business_id,
                Business.is_active.is_(True),
            ).with_for_update()
        ).one_or_none()
        if business is None:
            raise HTTPException(status_code=404, detail="Invitation not found or no longer available")
        locked_invitation = session.scalars(
            select(BusinessInvitation).where(
                BusinessInvitation.id == invitation.id,
                BusinessInvitation.business_id == business.id,
                BusinessInvitation.token_hash == token_hash,
            ).with_for_update().execution_options(populate_existing=True)
        ).one_or_none()
        if locked_invitation is None or locked_invitation.status != "pending":
            raise HTTPException(status_code=410, detail="Invitation is no longer available")
        if _utc_datetime(locked_invitation.expires_at) <= now:
            locked_invitation.status = "expired"
            session.commit()
            raise HTTPException(status_code=410, detail="Invitation has expired")
        if locked_invitation.target_email != email:
            raise HTTPException(status_code=403, detail="Invitation email does not match the verified account")

        session.expire_all()
        inviter = session.scalars(
            select(BusinessMembership).where(
                BusinessMembership.business_id == business.id,
                BusinessMembership.user_subject == locked_invitation.invited_by_subject,
                BusinessMembership.role == MembershipRole.OWNER,
            )
        ).one_or_none()
        if inviter is None:
            locked_invitation.status = "revoked"
            locked_invitation.revoked_at = now
            session.add(AuditEvent(
                business_id=business.id,
                actor_subject=None,
                action="membership.invitation_revoked",
                target_type="business_invitation",
                target_id=str(locked_invitation.id),
                change_summary="Invitation invalidated because inviter is no longer an active OWNER",
            ))
            session.commit()
            raise HTTPException(status_code=410, detail="Invitation is no longer available")

        existing = session.scalars(
            select(BusinessMembership).where(
                BusinessMembership.business_id == business.id,
                BusinessMembership.user_subject == principal.subject,
            )
        ).one_or_none()
        if existing is not None:
            raise HTTPException(status_code=409, detail="Account is already a workspace member")

        membership = BusinessMembership(
            business_id=business.id,
            user_subject=principal.subject,
            role=MembershipRole.STAFF,
        )
        locked_invitation.status = "accepted"
        locked_invitation.accepted_subject = principal.subject
        locked_invitation.accepted_at = now
        session.add(membership)
        session.add(AuditEvent(
            business_id=business.id,
            actor_subject=principal.subject,
            action="membership.invitation_accepted",
            target_type="business_invitation",
            target_id=str(locked_invitation.id),
            change_summary="STAFF invitation accepted",
        ))
        session.commit()
        session.refresh(membership)
        return {
            "id": str(membership.id),
            "business_id": str(membership.business_id),
            "role": membership.role.value,
            "created_at": _utc_datetime(membership.created_at).isoformat() if membership.created_at else None,
        }
    except HTTPException:
        session.rollback()
        raise
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail="Account is already a workspace member") from exc
    except Exception:
        session.rollback()
        raise


def _assign_default_trial_plan(session: Session, *, business_id: UUID, actor_subject: str) -> PlatformPlanAssignment:
    """Attach the explicitly configured published trial plan within onboarding."""
    plan = session.scalar(
        select(PlatformPlan).where(
            PlatformPlan.is_default_trial.is_(True),
            PlatformPlan.status == "published",
        ).with_for_update()
    )
    if plan is None:
        raise HTTPException(status_code=503, detail="تعذر إنشاء مساحة العمل لأن خطة التجربة الافتراضية المنشورة غير مُعدّة. يُرجى المحاولة لاحقًا أو التواصل مع الدعم.")
    try:
        trial_days = resolve_trial_days(
            session, business_id=business_id, plan_id=plan.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=503, detail="تعذر بدء التجربة لأن مدة الخطة الافتراضية غير صالحة. يُرجى التواصل مع الدعم.") from exc
    starts_at = datetime.now(UTC)
    assignment = PlatformPlanAssignment(
        business_id=business_id, plan_id=plan.id, status="trialing",
        is_current=True, starts_at=starts_at,
        trial_ends_at=trial_end_at(starts_at, trial_days=trial_days),
        assigned_by_subject=actor_subject,
        reason="Default published trial plan assigned during workspace creation.",
    )
    session.add(assignment)
    session.flush()
    session.add(PlatformPlanAuditEvent(
        actor_subject=actor_subject, action="platform.tenant_plan.assigned",
        target_type="business", target_id=str(business_id),
        reason="Default published trial plan assigned during workspace creation.",
        details={"assignment_id": str(assignment.id), "plan_id": str(plan.id),
                 "plan_key": plan.plan_key, "version": plan.version,
                 "status": "trialing", "trial_days": trial_days},
    ))
    return assignment


@router.post("/businesses", status_code=201, dependencies=[Depends(rate_limit("BUSINESS_CREATE", default_limit=30))])
def create_business(body: BusinessCreate,
                    session: Session = Depends(get_session),
                    principal: AuthenticatedPrincipal = Depends(get_principal)):
    """Create a workspace and assign its verified creator the owner role."""
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Business name is required")
    if not principal.subject.strip():
        raise HTTPException(status_code=401, detail="Authentication required")
    timezone_name = body.timezone.strip()
    _timezone_zone(timezone_name)
    item = Business(
        name=name, currency_code=_currency(body.currency_code),
        locale=body.locale.strip(), timezone=timezone_name,
        contact_email=body.contact_email, phone=body.phone, address=body.address,
    )
    try:
        session.add(item)
        session.flush()
        # A workspace starts with its own default identity/theme row. Keep it
        # in the same transaction as the trusted creator membership and the
        # creation event so onboarding cannot leave a partial workspace.
        session.add(TenantIdentityProfile(
            business_id=item.id,
            updated_by_subject=principal.subject,
        ))
        session.add(BusinessMembership(
            business_id=item.id, user_subject=principal.subject,
            role=MembershipRole.OWNER,
        ))
        # Wave A ACT-015: creation leaves its own audit row — the
        # activity log (D1) reads AuditEvent rows, and a workspace
        # with no creation event had a hole at its very start.
        session.add(AuditEvent(
            business_id=item.id, actor_subject=principal.subject,
            action="business.created", target_type="business",
            target_id=str(item.id),
            change_summary=f"Business {name} created",
        ))
        _assign_default_trial_plan(
            session, business_id=item.id, actor_subject=principal.subject,
        )
        session.commit()
        session.refresh(item)
        return _serialize_business(item)
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail="Workspace could not be created due to a data conflict") from exc
    except Exception:
        session.rollback()
        raise


@router.get("/businesses/{business_id}")
def get_business(business_id: UUID, session: Session = Depends(get_session),
                 principal: AuthenticatedPrincipal = Depends(get_principal)):
    try:
        _authorize(session, principal, business_id)
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    item = session.scalars(select(Business).where(
        Business.id == business_id, Business.is_active.is_(True),
    )).one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Business not found")
    return _serialize_business(item)


@router.get("/businesses/{business_id}/identity")
def get_business_identity(business_id: UUID, session: Session = Depends(get_session),
                          principal: AuthenticatedPrincipal = Depends(get_principal)):
    """Return only the identity profile for a workspace the caller belongs to."""
    try:
        _authorize(session, principal, business_id)
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    business = session.scalars(select(Business).where(
        Business.id == business_id, Business.is_active.is_(True),
    )).one_or_none()
    if business is None:
        raise HTTPException(status_code=404, detail="Business not found")
    profile = session.get(TenantIdentityProfile, business_id)
    return _serialize_tenant_identity_profile(profile, business)


@router.post("/businesses/{business_id}/session/active")
def activate_business_session(business_id: UUID, session: Session = Depends(get_session),
                              principal: AuthenticatedPrincipal = Depends(get_principal)):
    """Record the caller's active business (D6 session model).

    The frontend keeps the active business as its single session
    truth; switching calls this endpoint so every switch leaves
    exactly one audit row (``business.switched``). Membership is
    the only gate — any member may activate a business they belong
    to. The call writes nothing else and changes no membership: a
    non-member gets 403 with no side effects, and an unknown id is
    403, never 404 — the membership check runs first and a missing
    business has no membership row, so the 404 branch below is
    unreachable by construction (D7 docstring correction of the D6
    QA note; the behaviour is unchanged).
    """
    try:
        membership = _authorize(session, principal, business_id)
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    item = session.scalars(select(Business).where(
        Business.id == business_id, Business.is_active.is_(True),
    )).one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Business not found")
    session.add(AuditEvent(
        business_id=business_id, actor_subject=principal.subject,
        action="business.switched", target_type="business",
        target_id=str(business_id),
        change_summary=f"Active business switched to {item.name}",
    ))
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise
    return {**_serialize_business(item), "role": membership.role.value}




@router.get("/businesses/{business_id}/plan-state")
def get_business_plan_state(
    business_id: UUID,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    """Read the current tenant plan/trial snapshot without materializing transitions."""
    try:
        _authorize(session, principal, business_id)
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    business = session.scalars(select(Business).where(
        Business.id == business_id, Business.is_active.is_(True),
    )).one_or_none()
    if business is None:
        raise HTTPException(status_code=404, detail="Business not found")

    now = datetime.now(UTC)
    assignment = current_plan_assignment(session, business_id=business_id)
    effective = active_plan_assignment(session, business_id=business_id) is not None
    if assignment is None:
        return {
            "business_id": str(business_id),
            "assignment": None,
            "evaluated_at": now.isoformat(),
        }

    remaining_seconds = None
    if assignment.status == "trialing" and assignment.trial_ends_at is not None:
        trial_end = assignment.trial_ends_at
        if trial_end.tzinfo is None:
            trial_end = trial_end.replace(tzinfo=UTC)
        remaining_seconds = max(0, int((trial_end - now).total_seconds()))

    return {
        "business_id": str(business_id),
        "assignment": {
            "id": str(assignment.id),
            "status": assignment.status,
            "is_effective": effective,
            "starts_at": assignment.starts_at.isoformat(),
            "ends_at": assignment.ends_at.isoformat() if assignment.ends_at else None,
            "trial_ends_at": assignment.trial_ends_at.isoformat() if assignment.trial_ends_at else None,
            "trial_remaining_seconds": remaining_seconds,
        },
        "evaluated_at": now.isoformat(),
    }

@router.get("/businesses/{business_id}/features")
def get_business_features(business_id: UUID, session: Session = Depends(get_session),
                          principal: AuthenticatedPrincipal = Depends(get_principal)):
    """Resolved feature states for one business (D7).

    The single answer the UI reads instead of re-implementing the
    resolver from raw setting rows: every registered feature with
    its resolved ``enabled`` bit and its operator ``killed`` bit,
    plus the business's size tier (the tier the defaults came
    from). Membership-level read, like the business itself — any
    member may read it; a non-member gets 403 with no side effects.
    """
    try:
        _authorize(session, principal, business_id)
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    item = session.scalars(select(Business).where(
        Business.id == business_id, Business.is_active.is_(True),
    )).one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Business not found")
    return {
        "business_id": str(business_id),
        "size_tier": company_size_tier(session, business_id=business_id),
        "features": feature_states(session, business_id=business_id),
    }


@router.patch("/businesses/{business_id}")
def patch_business(business_id: UUID, body: BusinessPatch,
                  session: Session = Depends(get_session),
                  principal: AuthenticatedPrincipal = Depends(get_principal)):
    try:
        _authorize(session, principal, business_id, owner_only=True)
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    item = session.scalars(select(Business).where(
        Business.id == business_id, Business.is_active.is_(True),
    ).with_for_update()).one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Business not found")
    changes = body.model_dump(exclude_unset=True)
    for key, value in changes.items():
        if value is None and key in {"name", "currency_code", "locale", "timezone"}:
            raise HTTPException(status_code=422, detail=f"{key} cannot be null")
        if isinstance(value, str):
            value = value.strip()
        if key == "name" and not value:
            raise HTTPException(status_code=422, detail="Business name is required")
        if key == "currency_code" and value is not None:
            value = _currency(value)
        if key == "timezone" and value is not None:
            _timezone_zone(value)
        setattr(item, key, value)
    # Wave A ACT-014: an update leaves its own audit row, naming the
    # changed fields — same shape as the other business events.
    if changes:
        session.add(AuditEvent(
            business_id=business_id, actor_subject=principal.subject,
            action="business.updated", target_type="business",
            target_id=str(business_id),
            change_summary=f"Business {item.name} updated: " + ", ".join(sorted(changes.keys())) + ".",
        ))
    try:
        session.commit()
        session.refresh(item)
    except Exception:
        session.rollback()
        raise
    return _serialize_business(item)


def _delete_identity_user(subject: str) -> None:
    """Delete the caller's identity-provider user (B3 account deletion).

    A user the provider does not know is already deleted — not an
    error. Any other provider failure propagates, so the endpoint can
    refuse BEFORE anything in the database changes.
    """
    from firebase_admin import auth

    from app.firebase_auth import get_firebase_admin_app

    app_instance = get_firebase_admin_app()
    try:
        auth.delete_user(subject, app=app_instance)
    except auth.UserNotFoundError:
        return


@router.delete("/businesses/{business_id}", status_code=204)
def delete_business(business_id: UUID, body: BusinessDeleteRequest,
                    session: Session = Depends(get_session),
                    principal: AuthenticatedPrincipal = Depends(get_principal)):
    """Soft-delete a business (B3): access ends immediately for every
    member (authorize_membership requires an active business), the
    data is retained for the purge window in
    docs/RETENTION_AND_DELETION.md, and the deletion itself is audited.
    Owner only, with the business name typed as confirmation."""
    try:
        _authorize(session, principal, business_id, owner_only=True)
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    item = session.scalars(select(Business).where(
        Business.id == business_id, Business.is_active.is_(True),
    ).with_for_update()).one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Business not found")
    # Wave A GUARD-001: the blank check is explicit and runs BEFORE
    # the name comparison — a NULL / empty / whitespace-only
    # confirmation is refused as missing, never coalesced to "" and
    # never lumped in with a wrong name.
    try:
        confirm_name = require_text(body.confirm_name, what="Confirmation")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if confirm_name != item.name:
        raise HTTPException(
            status_code=422,
            detail="Confirmation does not match the business name",
        )
    item.is_active = False
    item.deleted_at = datetime.now(UTC)
    session.add(AuditEvent(
        business_id=business_id, actor_subject=principal.subject,
        action="business.deleted", target_type="business",
        target_id=str(business_id),
        change_summary=f"Business {item.name} deleted (soft delete; purge after the retention window)",
    ))
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise
    return Response(status_code=204)


@router.get("/businesses/{business_id}/export")
def export_business(business_id: UUID,
                    session: Session = Depends(get_session),
                    principal: AuthenticatedPrincipal = Depends(get_principal)):
    """The verifiable full export (B3, «بياناتك ليك»): every row the
    business owns + a manifest of counts and a SHA-256 the owner can
    recompute. Owner only; the export itself is audited."""
    try:
        _authorize(session, principal, business_id, owner_only=True)
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    item = session.scalars(select(Business).where(
        Business.id == business_id, Business.is_active.is_(True),
    )).one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Business not found")
    from app.business_export import build_business_export

    document = build_business_export(session, item, exported_by=principal.subject)
    session.add(AuditEvent(
        business_id=business_id, actor_subject=principal.subject,
        action="business.exported", target_type="business",
        target_id=str(business_id),
        change_summary=f"Full data export for business {item.name}",
    ))
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise
    return document


@router.delete("/me", status_code=204)
def delete_my_account(body: AccountDeleteConfirmation | None = None,
                      session: Session = Depends(get_session),
                      principal: AuthenticatedPrincipal = Depends(get_principal)):
    """Delete the caller's own account (B3): memberships removed and
    the identity-provider user deleted. Refused (409) while the caller
    is the ONLY owner of an active business — delete or transfer those
    businesses first, so no business is left ownerless."""
    if not principal.subject.strip():
        raise HTTPException(status_code=401, detail="Authentication required")
    # Wave A GUARD-001: deleting an account had no confirmation at
    # all — the caller must type DELETE explicitly. The guard runs
    # before any membership is touched, so a missing / NULL / blank /
    # wrong value is refused with zero side effects.
    try:
        require_match(body.confirm if body is not None else None,
                      expected="DELETE", what="Account deletion confirmation")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    memberships = session.scalars(select(BusinessMembership).where(
        BusinessMembership.user_subject == principal.subject,
    )).all()
    blocking: list[str] = []
    for membership in memberships:
        if membership.role != MembershipRole.OWNER:
            continue
        business = session.get(Business, membership.business_id)
        if business is None or not business.is_active:
            continue
        other_owners = session.scalars(select(BusinessMembership).where(
            BusinessMembership.business_id == membership.business_id,
            BusinessMembership.role == MembershipRole.OWNER,
            BusinessMembership.user_subject != principal.subject,
        )).all()
        if not other_owners:
            blocking.append(business.name)
    if blocking:
        raise HTTPException(
            status_code=409,
            detail=(
                "You are the only owner of an active business: "
                + ", ".join(sorted(blocking))
                + ". Delete or transfer those businesses first."
            ),
        )
    try:
        _delete_identity_user(principal.subject)
    except Exception as exc:
        raise HTTPException(
            status_code=502, detail="Identity provider could not delete the user"
        ) from exc
    for membership in memberships:
        session.add(AuditEvent(
            business_id=membership.business_id, actor_subject=principal.subject,
            action="account.deleted", target_type="membership",
            target_id=str(membership.id),
            change_summary="Account deleted by its owner; membership removed",
        ))
        session.delete(membership)
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise
    return Response(status_code=204)


@router.get("/businesses/{business_id}/dashboard")
def dashboard(business_id: UUID, start_date: date | None = None, end_date: date | None = None,
              session: Session = Depends(get_session),
              principal: AuthenticatedPrincipal = Depends(get_principal)):
    """Return source-record metrics by currency; never label invoice totals as cash."""
    try:
        membership = _authorize(session, principal, business_id)
        require_feature(session, business_id=business_id, feature_key="accounting")
        require_feature(session, business_id=business_id, feature_key="invoices")
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    timezone_name = _business_timezone(session, business_id)
    if start_date is None and end_date is None:
        business_today = datetime.now(_timezone_zone(timezone_name)).date()
        start_date = business_today - timedelta(days=29)
        end_date = business_today
    start, end = _day_bounds(start_date, end_date, timezone_name)

    invoice_clauses = [Invoice.business_id == business_id, Invoice.status == "issued"]
    invoice_clauses.extend(_date_filter(Invoice.issue_date, start, end))
    sales = session.execute(select(
        Invoice.currency_code, func.count(Invoice.id), func.coalesce(func.sum(Invoice.total), 0)
    ).where(*invoice_clauses).group_by(Invoice.currency_code)).all()

    expense_clauses = [Expense.business_id == business_id]
    expense_clauses.extend(_date_filter(Expense.incurred_at, start, end))
    expense_statement = select(
        Expense.currency_code, func.count(Expense.id), func.coalesce(func.sum(Expense.amount), 0)
    ).where(*expense_clauses)
    expense_statement = apply_expense_visibility(
        expense_statement, business_id=business_id, role=membership.role
    )
    expenses = session.execute(expense_statement.group_by(Expense.currency_code)).all()

    payment_clauses = [Payment.business_id == business_id]
    payment_clauses.extend(_date_filter(Payment.received_at, start, end))
    collected = session.execute(select(
        Payment.currency_code, func.count(Payment.id), func.coalesce(func.sum(Payment.amount), 0)
    ).where(*payment_clauses).group_by(Payment.currency_code)).all()

    allocated = select(
        PaymentAllocation.invoice_id.label("invoice_id"),
        func.coalesce(func.sum(PaymentAllocation.amount), 0).label("allocated_total"),
    ).where(PaymentAllocation.business_id == business_id).group_by(
        PaymentAllocation.invoice_id
    ).subquery()
    outstanding_rows = session.execute(select(
        Invoice.currency_code,
        func.coalesce(func.sum(Invoice.total - func.coalesce(allocated.c.allocated_total, 0)), 0),
    ).outerjoin(allocated, allocated.c.invoice_id == Invoice.id).where(
        *invoice_clauses
    ).group_by(Invoice.currency_code)).all()

    def amounts(rows):
        return [{"currency_code": currency, "count": int(count), "total": str(total)}
                for currency, count, total in rows]

    return {
        "period": {"start_date": start_date.isoformat() if start_date else None,
                   "end_date": end_date.isoformat() if end_date else None,
                   "timezone": timezone_name},
        "invoiced_sales": amounts(sales),
        "collected_payments": amounts(collected),
        "expenses": amounts(expenses),
        "outstanding_balances": [
            {"currency_code": currency, "total": str(max(Decimal(0), Decimal(str(total))))}
            for currency, total in outstanding_rows
        ],
        "limitations": [
            "Currency totals are kept separate and are never converted.",
            "Outstanding balances are derived from issued invoices less recorded allocations.",
            "This dashboard does not claim net profit; product cost and other cost data may be incomplete.",
        ],
    }


@router.get("/businesses/{business_id}/profit-loss")
def profit_loss(
    business_id: UUID,
    period: str = Query(default="30d", pattern="^(30d|month|all|custom)$"),
    start_date: date | None = None,
    end_date: date | None = None,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    """Summarize invoiced revenue and recorded expenses without overstating net profit."""
    try:
        membership = _authorize(session, principal, business_id)
        require_feature(session, business_id=business_id, feature_key="accounting")
        require_feature(session, business_id=business_id, feature_key="invoices")
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    timezone_name = _business_timezone(session, business_id)
    business_zone = _timezone_zone(timezone_name)
    today = datetime.now(business_zone).date()
    if period == "custom":
        if start_date is None or end_date is None:
            raise HTTPException(status_code=422, detail="Custom period requires start_date and end_date.")
        start, end = start_date, end_date
    elif period == "month":
        start, end = today.replace(day=1), today
    elif period == "30d":
        start, end = today - timedelta(days=29), today
    else:
        start, end = None, None

    if start and end and start > end:
        raise HTTPException(status_code=422, detail="start_date must be on or before end_date.")

    start_ts, end_ts = _day_bounds(start, end, timezone_name)

    invoice_query = select(
        Invoice.currency_code,
        func.count(Invoice.id),
        func.coalesce(func.sum(Invoice.total), 0),
    ).where(Invoice.business_id == business_id, Invoice.status == "issued")
    expense_query = select(
        Expense.currency_code,
        func.count(Expense.id),
        func.coalesce(func.sum(Expense.amount), 0),
    ).where(Expense.business_id == business_id)
    if start_ts is not None:
        invoice_query = invoice_query.where(Invoice.issue_date >= start_ts)
        expense_query = expense_query.where(Expense.incurred_at >= start_ts)
    if end_ts is not None:
        invoice_query = invoice_query.where(Invoice.issue_date < end_ts)
        expense_query = expense_query.where(Expense.incurred_at < end_ts)
    expense_query = apply_expense_visibility(
        expense_query, business_id=business_id, role=membership.role
    )

    revenue_rows = session.execute(invoice_query.group_by(Invoice.currency_code)).all()
    expense_rows = session.execute(expense_query.group_by(Expense.currency_code)).all()

    # Returns are shown separately and are deliberately not netted from revenue:
    # the schema does not yet allocate tax/discounts or link credit notes/refunds.
    # Period membership follows the original invoice issue date, not return creation
    # time, because the model does not persist an approval timestamp.
    return_query = select(
        Invoice.currency_code,
        func.count(SalesReturn.id),
        func.coalesce(func.sum(SalesReturn.total), 0),
    ).join(
        Invoice,
        (Invoice.id == SalesReturn.invoice_id) & (Invoice.business_id == SalesReturn.business_id),
    ).where(
        SalesReturn.business_id == business_id,
        SalesReturn.status == "approved",
        Invoice.status == "issued",
    )
    if start_ts is not None:
        return_query = return_query.where(Invoice.issue_date >= start_ts)
    if end_ts is not None:
        return_query = return_query.where(Invoice.issue_date < end_ts)
    return_rows = session.execute(return_query.group_by(Invoice.currency_code)).all()

    revenue = {currency: (int(count), Decimal(str(total))) for currency, count, total in revenue_rows}
    expenses = {currency: (int(count), Decimal(str(total))) for currency, count, total in expense_rows}
    approved_returns = {
        currency: (int(count), Decimal(str(total))) for currency, count, total in return_rows
    }
    currencies = sorted(set(revenue) | set(expenses) | set(approved_returns))
    rows = []
    for currency in currencies:
        revenue_count, revenue_total = revenue.get(currency, (0, Decimal(0)))
        expense_count, expense_total = expenses.get(currency, (0, Decimal(0)))
        return_count, return_total = approved_returns.get(currency, (0, Decimal(0)))
        rows.append({
            "currency_code": currency,
            "revenue": str(revenue_total),
            "revenue_invoice_count": revenue_count,
            "approved_return_total": str(return_total),
            "approved_return_count": return_count,
            "expenses": str(expense_total),
            "expense_count": expense_count,
            "operating_result_before_cost_of_goods": str(revenue_total - expense_total),
        })
    return {
        "period": {
            "type": period,
            "start_date": start.isoformat() if start else None,
            "end_date": end.isoformat() if end else None,
            "timezone": timezone_name,
        },
        "currencies": rows,
        "revenue_basis": "gross issued invoice totals before sales returns; stored invoice tax is included",
        "limitations": [
            "Revenue is based on issued invoice totals, not cash collected.",
            "Invoice totals include stored tax amounts; approved sales returns are not netted from this figure.",
            "This result subtracts recorded expenses only and excludes cost of goods sold because product purchase costs are not yet linked to sales.",
            "Tax liability treatment and tax allocation to returns are not represented as a complete accounting ledger.",
            "Currencies are kept separate and never converted or combined.",
        ],
    }
