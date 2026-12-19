"""Tenant identity read path and super-admin controlled branding editor."""

from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.dependencies import get_principal, get_session
from app.models import (
    AuditEvent,
    Business,
    BusinessMembership,
    PlatformTenantIdentityProfile,
)
from app.platform_admin_api import _require_platform_permission, _require_platform_super_admin
from app.security import AuthenticatedPrincipal

router = APIRouter(prefix="/api/v1", tags=["tenant identity"])

BRAND_MARKS = frozenset({"initials", "briefcase", "store", "factory", "sparkles", "leaf"})
THEME_PRESETS = frozenset({"classic", "ocean", "forest", "violet", "sand"})


class TenantIdentityUpdateInput(BaseModel):
    display_name_ar: str | None = Field(default=None, max_length=120)
    display_name_en: str | None = Field(default=None, max_length=120)
    brand_mark: Literal["initials", "briefcase", "store", "factory", "sparkles", "leaf"] = "initials"
    theme_preset: Literal["classic", "ocean", "forest", "violet", "sand"] = "classic"
    show_platform_name: bool = True
    reason: str = Field(min_length=3, max_length=500)


def _clean_display_name(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = " ".join(value.split())
    if not normalized:
        return None
    if any(ord(char) < 32 for char in normalized):
        raise HTTPException(status_code=422, detail="Display names cannot contain control characters.")
    return normalized


def _payload(
    business: Business, profile: PlatformTenantIdentityProfile | None
) -> dict:
    return {
        "business_id": str(business.id),
        "business_name": business.name,
        "display_name_ar": profile.display_name_ar if profile and profile.display_name_ar else business.name,
        "display_name_en": profile.display_name_en if profile and profile.display_name_en else business.name,
        "brand_mark": profile.brand_mark if profile else "initials",
        "theme_preset": profile.theme_preset if profile else "classic",
        "show_platform_name": bool(profile.show_platform_name) if profile else True,
        "configured": profile is not None,
        "updated_at": profile.updated_at.isoformat() if profile and profile.updated_at else None,
    }


def _business_or_404(session: Session, business_id: UUID) -> Business:
    business = session.get(Business, business_id)
    if business is None:
        raise HTTPException(status_code=404, detail="Business not found.")
    return business


@router.get("/businesses/{business_id}/identity")
def get_tenant_identity(
    business_id: UUID,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
) -> dict:
    """Members may read only their own active tenant's display identity."""
    business = _business_or_404(session, business_id)
    if not business.is_active:
        raise HTTPException(status_code=403, detail="This workspace is inactive.")
    membership = session.scalar(
        select(BusinessMembership.id).where(
            BusinessMembership.business_id == business_id,
            BusinessMembership.user_subject == principal.subject,
        ).limit(1)
    )
    if membership is None:
        raise HTTPException(status_code=403, detail="Workspace membership is required.")
    profile = session.scalar(
        select(PlatformTenantIdentityProfile).where(
            PlatformTenantIdentityProfile.business_id == business_id
        )
    )
    return _payload(business, profile)


@router.get("/platform-admin/businesses/{business_id}/identity")
def get_platform_tenant_identity(
    business_id: UUID,
    request: Request,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
) -> dict:
    _require_platform_permission(principal, request, session, "view_workspaces")
    business = _business_or_404(session, business_id)
    profile = session.scalar(
        select(PlatformTenantIdentityProfile).where(
            PlatformTenantIdentityProfile.business_id == business_id
        )
    )
    return _payload(business, profile)


@router.put("/platform-admin/businesses/{business_id}/identity")
def update_platform_tenant_identity(
    business_id: UUID,
    body: TenantIdentityUpdateInput,
    request: Request,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
) -> dict:
    """Only the bootstrap platform super-admin can change tenant identity."""
    _require_platform_super_admin(principal, request)
    business = _business_or_404(session, business_id)
    reason = body.reason.strip()
    if len(reason) < 3:
        raise HTTPException(status_code=422, detail="A meaningful audit reason is required.")

    profile = session.scalar(
        select(PlatformTenantIdentityProfile)
        .where(PlatformTenantIdentityProfile.business_id == business_id)
        .with_for_update()
    )
    if profile is None:
        profile = PlatformTenantIdentityProfile(
            business_id=business_id,
            updated_by_subject=principal.subject,
        )
        session.add(profile)

    profile.display_name_ar = _clean_display_name(body.display_name_ar)
    profile.display_name_en = _clean_display_name(body.display_name_en)
    profile.brand_mark = body.brand_mark
    profile.theme_preset = body.theme_preset
    profile.show_platform_name = body.show_platform_name
    profile.updated_by_subject = principal.subject
    session.add(
        AuditEvent(
            business_id=business_id,
            actor_subject=principal.subject,
            action="platform.tenant_identity.updated",
            target_type="tenant_identity",
            target_id=str(business_id),
            change_summary=reason,
        )
    )
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail="Tenant identity conflicts with an existing profile.") from exc
    session.refresh(profile)
    return _payload(business, profile)
