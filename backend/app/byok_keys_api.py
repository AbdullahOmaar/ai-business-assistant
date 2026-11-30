"""Customer BYOK key endpoints (D5, 3A-961).

Owner-only key lifecycle on the business router, plus one
member-level read:

- ``POST /byok-keys`` — add a key (201). Retires the previous
  active key for the provider (``rotated``, never deleted) and
  stores the new one encrypted. The plaintext key is never
  returned, logged, or audited — only its fingerprint + last4.
- ``GET /byok-keys`` — list keys (owner-only), newest first.
- ``GET /byok-keys/{key_id}`` — one key (owner-only).
- ``POST /byok-keys/{key_id}/rotate`` — replace the active key
  with a new one (owner-only). The old row becomes ``rotated``.
- ``POST /byok-keys/{key_id}/revoke`` — revoke the active key
  (owner-only). A revoked key never resolves again.
- ``POST /byok-keys/{key_id}/verify`` — one cheap
  ``GET /v1/models`` call against the key's provider (3A-967: the
  models URL comes from the provider registry, so a gemini key is
  verified against Google, not OpenAI), behind an explicit owner
  click only (owner-only). No live provider call happens in
  tests — the transport is a module function tests patch.
- ``POST /byok-keys/toggle`` — flip the ``byok.enabled`` master
  switch (owner-only; DEFAULT OFF). Audits ``byok.activated`` /
  ``byok.deactivated``.
- ``GET /byok-keys/model-tiers`` — the tier -> provider-model
  mapping (member-level; no key material).

The literal routes are registered BEFORE ``/{key_id}`` (the
durable-runs literal-before-detail rule): ``model-tiers`` must
never be swallowed by the detail template.

Error mapping mirrors ``durable_runs_api._run`` (AuthorizationError
-> 403, WorkflowError/ValueError -> 422, IntegrityError -> 409,
unknown id -> 404), plus ``ByokUnavailableError`` -> 503 when the
platform master key is missing/invalid or a stored key no longer
decrypts. A failed provider verify answers 422 (key rejected) or
503 (provider unreachable) — never a raw transport error.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import byok_keys as byok
from app import provider_registry
from app.byok_settings import BYOK_ENABLED_KEY
from app.dependencies import get_principal, get_session
from app.durable_policies import model_for_tier
from app.extended_common import _authorized, _dict
from app.models import BusinessSetting, ByokKey
from app.security import AuthenticatedPrincipal, AuthorizationError
from app.services import WorkflowError
from app.services import _audit as _service_audit

router = APIRouter(
    prefix="/api/v1/businesses/{business_id}/byok-keys",
    tags=["byok keys"],
)

logger = logging.getLogger(__name__)

_KEY_FIELDS = (
    "id", "business_id", "provider", "status",
    "key_fingerprint", "key_last4", "created_at", "updated_at",
)

_VERIFY_TIMEOUT_SECONDS = 10.0


def _run(session: Session, operation):
    try:
        result = operation()
        session.commit()
        return result
    except AuthorizationError as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except WorkflowError as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=str(exc)) from exc
    except (ValueError, KeyError) as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=str(exc)) from exc
    except byok.ByokUnavailableError as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail=str(exc)) from exc
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="The operation conflicts with existing business data.") from exc
    except Exception:
        session.rollback()
        raise


async def _run_async(session: Session, operation):
    """Async twin of _run (the verify endpoint awaits the provider).
    Same error mapping."""
    try:
        result = await operation()
        session.commit()
        return result
    except AuthorizationError as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except WorkflowError as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=str(exc)) from exc
    except (ValueError, KeyError) as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=str(exc)) from exc
    except byok.ByokUnavailableError as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail=str(exc)) from exc
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="The operation conflicts with existing business data.") from exc
    except Exception:
        session.rollback()
        raise


def _find_key(session: Session, *, business_id: UUID, key_id: UUID) -> ByokKey:
    row = session.scalar(select(ByokKey).where(
        ByokKey.id == key_id,
        ByokKey.business_id == business_id,
    ))
    if row is None:
        raise HTTPException(status_code=404, detail="BYOK key not found")
    return row


def _key_view(row: ByokKey) -> dict:
    """The API shape of a key — fingerprint + last4 only, never the
    plaintext or the ciphertext."""
    return _dict(row, _KEY_FIELDS)


class AddKeyBody(BaseModel):
    provider: str = "openai"
    key: str = Field(min_length=1, max_length=500)


class RotateKeyBody(BaseModel):
    key: str = Field(min_length=1, max_length=500)


class ToggleBody(BaseModel):
    enabled: bool


async def verify_key_with_provider(api_key: str, provider: str = "openai") -> dict:
    """One cheap provider call: does this key list models? Returns
    ``{"ok": True, "model_count": n}``. A 401 means the provider
    rejected the key (422); a 429/5xx or a transport failure means
    the provider is unreachable (503). Module-level so tests patch
    it instead of calling the live provider. The models URL is the
    key's provider's own endpoint from the provider registry
    (3A-967) — the status mapping is identical for every provider."""
    try:
        async with httpx.AsyncClient(timeout=_VERIFY_TIMEOUT_SECONDS) as client:
            response = await client.get(
                provider_registry.models_url(provider),
                headers={"Authorization": f"Bearer {api_key}"},
            )
    except httpx.TransportError as exc:
        raise byok.ByokUnavailableError(
            "The AI provider is temporarily unavailable. Please try again."
        ) from exc
    if response.status_code == 401:
        raise byok.ByokError("The provider rejected this key.")
    if response.status_code == 429 or response.status_code >= 500:
        raise byok.ByokUnavailableError(
            "The AI provider is temporarily unavailable. Please try again."
        )
    if response.status_code >= 400:
        raise byok.ByokError("The provider could not verify this key.")
    data = response.json()
    models = data.get("data") if isinstance(data, dict) else None
    return {"ok": True, "model_count": len(models) if isinstance(models, list) else 0}


@router.get("/model-tiers")
def list_model_tiers(
    business_id: UUID,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    """The tier -> provider-model mapping (member-level; no key
    material — the UI shows which model each tier uses)."""
    try:
        _authorized(session, principal, business_id)
        return [
            {"tier": tier, "provider": provider, "model": model}
            for tier in ("standard", "premium")
            for provider, model in [model_for_tier(session, tier)]
        ]
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/toggle")
def toggle_byok(
    business_id: UUID, body: ToggleBody,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    """Flip the ``byok.enabled`` master switch (owner-only; DEFAULT
    OFF). The audit event names the new state only — the switch
    value is the state, and no key material is ever involved."""
    def op():
        _authorized(session, principal, business_id, owner_only=True)
        item = session.scalars(select(BusinessSetting).where(
            BusinessSetting.business_id == business_id,
            BusinessSetting.setting_key == BYOK_ENABLED_KEY,
        ).with_for_update()).one_or_none()
        value = "true" if body.enabled else "false"
        if item is None:
            item = BusinessSetting(
                business_id=business_id, setting_key=BYOK_ENABLED_KEY,
                setting_value=value,
            )
            session.add(item)
        else:
            item.setting_value = value
            item.updated_at = datetime.now(UTC)
        session.flush()
        _service_audit(
            session, business_id=business_id, principal=principal,
            action="byok.activated" if body.enabled else "byok.deactivated",
            target_type="business_setting", target_id=str(item.id),
            summary="BYOK enabled" if body.enabled else "BYOK disabled",
        )
        session.flush()
        return {"enabled": body.enabled}

    return _run(session, op)


@router.post("", status_code=status.HTTP_201_CREATED)
def add_key(
    business_id: UUID, body: AddKeyBody,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    """Add a key (owner-only). Retires the previous active key for
    the provider first (``rotated``, never deleted). Adding is
    allowed while the switch is OFF — the owner sets up before
    enabling."""
    def op():
        _authorized(session, principal, business_id, owner_only=True)
        plaintext = byok.validate_key_format(provider=body.provider, key=body.key)
        byok.retire_active_key(
            session, business_id=business_id, provider=body.provider
        )
        row = ByokKey(
            business_id=business_id,
            provider=body.provider,
            status="active",
            key_ciphertext=byok.encrypt_key(plaintext),
            key_fingerprint=byok.fingerprint_key(plaintext),
            key_last4=plaintext[-4:],
        )
        session.add(row)
        session.flush()
        _service_audit(
            session, business_id=business_id, principal=principal,
            action="byok_key.added", target_type="byok_key",
            target_id=row.id,
            summary=(
                f"BYOK key added for provider '{body.provider}'"
                f" (fingerprint {row.key_fingerprint[:12]}...,"
                f" last4 {row.key_last4})"
            ),
        )
        session.flush()
        return _key_view(row)

    return _run(session, op)


@router.get("")
def list_keys(
    business_id: UUID,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    """List the business's keys (owner-only), newest first."""
    try:
        _authorized(session, principal, business_id, owner_only=True)
        rows = session.scalars(select(ByokKey).where(
            ByokKey.business_id == business_id,
        ).order_by(ByokKey.created_at.desc())).all()
        return [_key_view(row) for row in rows]
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/{key_id}")
def get_key(
    business_id: UUID, key_id: UUID,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    """One key (owner-only)."""
    try:
        _authorized(session, principal, business_id, owner_only=True)
        return _key_view(_find_key(session, business_id=business_id, key_id=key_id))
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/{key_id}/rotate")
def rotate_key(
    business_id: UUID, key_id: UUID, body: RotateKeyBody,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    """Replace the ACTIVE key with a new one (owner-only). Only the
    active row can be rotated; the old row becomes ``rotated`` and
    the new row is the active one."""
    def op():
        _authorized(session, principal, business_id, owner_only=True)
        row = _find_key(session, business_id=business_id, key_id=key_id)
        if row.status != "active":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only the active key can be rotated.",
            )
        plaintext = byok.validate_key_format(provider=row.provider, key=body.key)
        row.status = "rotated"
        session.flush()
        replacement = ByokKey(
            business_id=business_id,
            provider=row.provider,
            status="active",
            key_ciphertext=byok.encrypt_key(plaintext),
            key_fingerprint=byok.fingerprint_key(plaintext),
            key_last4=plaintext[-4:],
        )
        session.add(replacement)
        session.flush()
        _service_audit(
            session, business_id=business_id, principal=principal,
            action="byok_key.rotated", target_type="byok_key",
            target_id=replacement.id,
            summary=(
                f"BYOK key rotated for provider '{row.provider}'"
                f" (new fingerprint {replacement.key_fingerprint[:12]}...,"
                f" last4 {replacement.key_last4})"
            ),
        )
        session.flush()
        return _key_view(replacement)

    return _run(session, op)


@router.post("/{key_id}/revoke")
def revoke_key(
    business_id: UUID, key_id: UUID,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    """Revoke the ACTIVE key (owner-only). A revoked key never
    resolves again; the row stays for the audit trail."""
    def op():
        _authorized(session, principal, business_id, owner_only=True)
        row = _find_key(session, business_id=business_id, key_id=key_id)
        if row.status != "active":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only the active key can be revoked.",
            )
        row.status = "revoked"
        session.flush()
        _service_audit(
            session, business_id=business_id, principal=principal,
            action="byok_key.revoked", target_type="byok_key",
            target_id=row.id,
            summary=(
                f"BYOK key revoked for provider '{row.provider}'"
                f" (fingerprint {row.key_fingerprint[:12]}...,"
                f" last4 {row.key_last4})"
            ),
        )
        session.flush()
        return _key_view(row)

    return _run(session, op)


@router.post("/{key_id}/verify")
async def verify_key(
    business_id: UUID, key_id: UUID,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    """Verify the ACTIVE key against the provider (owner-only, one
    cheap GET /v1/models behind this explicit click). Only the
    active key can be verified. A successful verify is audited; a
    rejected key answers 422 with no audit row (the failure is the
    response itself)."""
    async def op():
        _authorized(session, principal, business_id, owner_only=True)
        row = _find_key(session, business_id=business_id, key_id=key_id)
        if row.status != "active":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only the active key can be verified.",
            )
        plaintext = byok.decrypt_key(row.key_ciphertext)
        result = await verify_key_with_provider(plaintext, provider=row.provider)
        _service_audit(
            session, business_id=business_id, principal=principal,
            action="byok_key.verified", target_type="byok_key",
            target_id=row.id,
            summary=(
                f"BYOK key verified for provider '{row.provider}'"
                f" (fingerprint {row.key_fingerprint[:12]}...,"
                f" {result['model_count']} models listed)"
            ),
        )
        session.flush()
        return {**result, "key_id": str(row.id)}

    return await _run_async(session, op)
