"""Owner-authorized, allowlist-only configuration copy between clean workspaces."""
import hashlib
import json
from datetime import UTC, datetime
from typing import Literal
from uuid import NAMESPACE_URL, UUID, uuid5

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.dependencies import get_principal, get_session
from app.models import (
    AuditEvent, Base, Business, BusinessMembership, MembershipRole,
    PlatformPlanAssignment, PlatformTenantFeatureOverride, PlatformTenantLimitOverride,
    TenantCopyOperation, TenantIdentityProfile,
)
from app.security import AuthenticatedPrincipal

router = APIRouter(prefix="/api/v1/businesses", tags=["tenant provisioning"])

# These are configuration or audit rows, not operational/customer data. Everything
# else with a business_id must be empty on the target before a copy is allowed.
_TARGET_CONFIGURATION_TABLES = frozenset({
    "tenant_identity_profiles", "platform_plan_assignments", "business_memberships",
    "platform_tenant_feature_overrides", "platform_tenant_limit_overrides",
})
_TARGET_AUDIT_TABLES = frozenset({"audit_events"})


class TenantCopyInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    new_name: str = Field(min_length=1, max_length=160)
    idempotency_key: str = Field(min_length=16, max_length=128)
    confirm_source_owner_consent: Literal[True]
    confirm_target_owner_authorization: Literal[True]
    reason: str = Field(min_length=3, max_length=500)


def _request_hash(source_id: UUID, target_id: UUID, body: TenantCopyInput) -> str:
    material = {
        "source": str(source_id), "target": str(target_id),
        "new_name": body.new_name.strip(), "reason": body.reason.strip(),
        "source_consent": body.confirm_source_owner_consent,
        "target_authorized": body.confirm_target_owner_authorization,
    }
    return hashlib.sha256(json.dumps(material, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _require_owner(session: Session, business_id: UUID, subject: str) -> None:
    membership = session.scalar(select(BusinessMembership).where(
        BusinessMembership.business_id == business_id,
        BusinessMembership.user_subject == subject,
    ).with_for_update())
    if membership is None or membership.role != MembershipRole.OWNER:
        raise HTTPException(status_code=403, detail="The authenticated user must own both source and target workspaces.")


def _assert_clean_target(session: Session, target_id: UUID, subject: str) -> None:
    memberships = session.scalars(select(BusinessMembership).where(
        BusinessMembership.business_id == target_id,
    ).with_for_update()).all()
    if len(memberships) != 1 or memberships[0].user_subject != subject or memberships[0].role != MembershipRole.OWNER:
        raise HTTPException(status_code=409, detail="Target must be a new owner-only workspace controlled by the requesting owner.")
    for table in Base.metadata.sorted_tables:
        if "business_id" not in table.c or table.name in _TARGET_CONFIGURATION_TABLES or table.name in _TARGET_AUDIT_TABLES:
            continue
        count = session.scalar(
            select(func.count()).select_from(table).where(table.c.business_id == target_id)
        )
        if count:
            raise HTTPException(
                status_code=409,
                detail="Target workspace is not an empty template; operational data must not be overwritten.",
            )


@router.post("/{source_business_id}/copy-to/{target_business_id}")
def copy_tenant_configuration(
    source_business_id: UUID,
    target_business_id: UUID,
    body: TenantCopyInput,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
) -> dict:
    """Copy approved configuration only; no memberships, records, credentials, or balances."""
    if source_business_id == target_business_id:
        raise HTTPException(status_code=422, detail="Source and target workspaces must differ.")
    reason = body.reason.strip()
    new_name = body.new_name.strip()
    if len(reason) < 3 or not new_name:
        raise HTTPException(status_code=422, detail="A name and meaningful reason are required.")
    try:
        source = session.scalar(select(Business).where(
            Business.id == source_business_id, Business.is_active.is_(True),
        ).with_for_update())
        target = session.scalar(select(Business).where(
            Business.id == target_business_id, Business.is_active.is_(True),
        ).with_for_update())
        if source is None or target is None:
            raise HTTPException(status_code=404, detail="Source or target workspace was not found.")
        # Explicit affirmative request plus authenticated owner membership on BOTH
        # workspaces is the verifiable two-sided consent/authorization subset.
        _require_owner(session, source_business_id, principal.subject)
        _require_owner(session, target_business_id, principal.subject)
        request_hash = _request_hash(source_business_id, target_business_id, body)
        prior = session.scalar(select(TenantCopyOperation).where(
            TenantCopyOperation.source_business_id == source_business_id,
            TenantCopyOperation.target_business_id == target_business_id,
            TenantCopyOperation.idempotency_key == body.idempotency_key,
        ).with_for_update())
        if prior is not None:
            if prior.request_hash != request_hash:
                raise HTTPException(status_code=409, detail="Idempotency key was reused with different copy settings.")
            replay = dict(prior.result)
            replay["idempotent_replay"] = True
            return replay

        _assert_clean_target(session, target_business_id, principal.subject)
        source_features = session.scalars(select(PlatformTenantFeatureOverride).where(
            PlatformTenantFeatureOverride.business_id == source_business_id,
        )).all()
        source_limits = session.scalars(select(PlatformTenantLimitOverride).where(
            PlatformTenantLimitOverride.business_id == source_business_id,
        )).all()
        source_identity = session.get(TenantIdentityProfile, source_business_id)
        source_plan = session.scalar(select(PlatformPlanAssignment).where(
            PlatformPlanAssignment.business_id == source_business_id,
            PlatformPlanAssignment.is_current.is_(True),
        ).with_for_update())

        target.name = new_name
        target.currency_code = source.currency_code
        target.locale = source.locale
        target.timezone = source.timezone
        target.contact_email = None
        target.phone = None
        target.address = None

        target_identity = session.get(TenantIdentityProfile, target_business_id)
        if source_identity is None:
            if target_identity is not None:
                session.delete(target_identity)
        elif target_identity is None:
            session.add(TenantIdentityProfile(
                business_id=target_business_id,
                display_name_ar=source_identity.display_name_ar,
                display_name_en=source_identity.display_name_en,
                brand_mark=source_identity.brand_mark,
                theme_preset=source_identity.theme_preset,
                show_platform_name=source_identity.show_platform_name,
                version=1,
                updated_by_subject=principal.subject,
            ))
        else:
            target_identity.display_name_ar = source_identity.display_name_ar
            target_identity.display_name_en = source_identity.display_name_en
            target_identity.brand_mark = source_identity.brand_mark
            target_identity.theme_preset = source_identity.theme_preset
            target_identity.show_platform_name = source_identity.show_platform_name
            target_identity.version += 1
            target_identity.updated_by_subject = principal.subject

        session.execute(delete(PlatformTenantFeatureOverride).where(
            PlatformTenantFeatureOverride.business_id == target_business_id,
        ))
        for row in source_features:
            session.add(PlatformTenantFeatureOverride(
                business_id=target_business_id, feature_key=row.feature_key,
                enabled=row.enabled, is_active=row.is_active,
                actor_subject=principal.subject, reason=f"Copied from {source_business_id}: {reason}",
            ))
        session.execute(delete(PlatformTenantLimitOverride).where(
            PlatformTenantLimitOverride.business_id == target_business_id,
        ))
        for row in source_limits:
            session.add(PlatformTenantLimitOverride(
                business_id=target_business_id, limit_key=row.limit_key,
                limit_value=row.limit_value, is_active=row.is_active,
                actor_subject=principal.subject, reason=f"Copied from {source_business_id}: {reason}",
            ))

        target_plan = session.scalar(select(PlatformPlanAssignment).where(
            PlatformPlanAssignment.business_id == target_business_id,
            PlatformPlanAssignment.is_current.is_(True),
        ).with_for_update())
        if target_plan is not None:
            target_plan.is_current = False
        if source_plan is not None:
            session.add(PlatformPlanAssignment(
                business_id=target_business_id, plan_id=source_plan.plan_id,
                status=source_plan.status, is_current=True,
                starts_at=source_plan.starts_at, ends_at=source_plan.ends_at,
                trial_ends_at=source_plan.trial_ends_at,
                assigned_by_subject=principal.subject,
                reason=f"Copied from {source_business_id}: {reason}",
            ))

        operation_id = UUID(int=0)
        operation = TenantCopyOperation(
            source_business_id=source_business_id,
            target_business_id=target_business_id,
            requested_by_subject=principal.subject,
            idempotency_key=body.idempotency_key,
            request_hash=request_hash,
            result={},
        )
        session.add(operation)
        session.flush()
        operation_id = operation.id
        copied = {
            "business_profile": ["name", "currency_code", "locale", "timezone"],
            "tenant_identity": source_identity is not None,
            "plan_assignment": source_plan is not None,
            "feature_overrides": len(source_features),
            "limit_overrides": len(source_limits),
        }
        result = {
            "operation_id": str(operation_id),
            "source_business_id": str(source_business_id),
            "target_business_id": str(target_business_id),
            "business": {
                "id": str(target.id), "name": target.name,
                "currency_code": target.currency_code, "locale": target.locale,
                "timezone": target.timezone,
            },
            "copied": copied,
            "idempotent_replay": False,
        }
        operation.result = result
        session.add_all([
            AuditEvent(
                business_id=source_business_id, actor_subject=principal.subject,
                action="tenant.copy.source_consented", target_type="tenant_copy",
                target_id=str(operation_id), change_summary=f"Owner-authorized configuration copy to {target_business_id}: {reason}",
            ),
            AuditEvent(
                business_id=target_business_id, actor_subject=principal.subject,
                action="tenant.copy.configuration_applied", target_type="tenant_copy",
                target_id=str(operation_id), change_summary=f"Allowlisted configuration copied from {source_business_id}: {reason}",
            ),
        ])
        session.commit()
        return result
    except HTTPException:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        raise


@router.post("/{source_business_id}/provision-from-template", status_code=201)
def provision_workspace_from_template(
    source_business_id: UUID,
    body: TenantCopyInput,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
) -> dict:
    """Create an owner-only clean workspace, then atomically apply template config.

    The source owner is the authenticated creator and becomes the new target
    owner. This deliberately does not impersonate or approve for a different
    target owner; a separate-owner invitation/acceptance flow is still distinct.
    """
    if not principal.subject.strip():
        raise HTTPException(status_code=401, detail="Authentication required.")
    try:
        source = session.scalar(select(Business).where(
            Business.id == source_business_id,
            Business.is_active.is_(True),
        ).with_for_update())
        if source is None:
            raise HTTPException(status_code=404, detail="Source workspace was not found.")
        _require_owner(session, source_business_id, principal.subject)

        # Deterministic target identity makes retries safe before the ledger row
        # exists, while the ledger still validates request-fingerprint reuse.
        target_id = uuid5(
            NAMESPACE_URL,
            f"aiba:tenant-template:{source_business_id}:{body.idempotency_key}",
        )
        target = session.get(Business, target_id)
        if target is None:
            target = Business(
                id=target_id,
                name=body.new_name.strip(),
                currency_code=source.currency_code,
                locale=source.locale,
                timezone=source.timezone,
                contact_email=None,
                phone=None,
                address=None,
            )
            session.add(target)
            session.flush()
            session.add(BusinessMembership(
                business_id=target_id,
                user_subject=principal.subject,
                role=MembershipRole.OWNER,
            ))
            session.add(AuditEvent(
                business_id=target_id,
                actor_subject=principal.subject,
                action="business.created_from_template",
                target_type="business",
                target_id=str(target_id),
                change_summary="New owner-only workspace provisioned from an approved template.",
            ))
            session.flush()
        else:
            prior = session.scalar(select(TenantCopyOperation).where(
                TenantCopyOperation.source_business_id == source_business_id,
                TenantCopyOperation.target_business_id == target_id,
                TenantCopyOperation.idempotency_key == body.idempotency_key,
            ))
            if prior is None:
                raise HTTPException(
                    status_code=409,
                    detail="A workspace already occupies this provisioning key without a completed copy record.",
                )

        # Reuse the same owner checks, clean-target guard, allowlist, audit,
        # transaction and idempotency fingerprint as the existing copy route.
        return copy_tenant_configuration(
            source_business_id=source_business_id,
            target_business_id=target_id,
            body=body,
            session=session,
            principal=principal,
        )
    except HTTPException:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        raise
