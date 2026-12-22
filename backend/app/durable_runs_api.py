"""Durable-run endpoints (D2, 3A-960).

Member-level routes on the business router, plus two owner-only
writes (approve + routing override):

- ``POST /durable-runs/month-end`` — start a month-end run. Any
  member (it is a read). Refuses 409 when the master switch is off
  or the monthly budget would be exceeded. Creates the run row, then
  starts the workflow; the Vercel run id is written back right after.
- ``POST /durable-runs/audit-preparation`` — start an audit
  preparation run (Wave A batch 3, DRN-017). The same shape as
  month-end: member-level, same approval gate, same audit event,
  own step definition + dispatch, own workflow task type.
- ``GET /durable-runs`` — runs, newest first.
- ``GET /durable-runs/{run_id}`` — one run. Syncs the stored status
  from the SDK when the run already ended (best-effort: an SDK read
  failure never breaks the read).
- ``POST /durable-runs/{run_id}/approve`` — owner-only. Resumes the
  approval hook with the decision. 409 when the run is not waiting
  at its hook yet (retryable — the hook registers a moment after the
  draft step) or already decided.
- ``POST /durable-runs/{run_id}/cancel`` — requester or owner.
  Terminates the SDK run and closes the row as cancelled.
- ``GET /durable-runs/model-routing`` — effective routing + spend.
- ``PUT /durable-runs/model-routing`` — owner-only routing override.
- ``GET /durable-runs/model-lifecycle`` — current policy version.

The literal routes are registered BEFORE ``/{run_id}`` (the
summaries ``.csv``-before-detail rule): ``model-routing`` must never
be swallowed by the detail template.

Error mapping mirrors ``summaries_api._run``: AuthorizationError ->
403, WorkflowError -> 422, ValueError/KeyError -> 422,
IntegrityError -> 409, unknown id -> 404. The engine-off and
budget refusals raise HTTPException(409) directly. A failed
``workflow.start()`` marks the row failed and answers 503.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from vercel import workflow as wf_sdk

from app import byok_keys
from app import durable_policies as policies
from app.dependencies import get_principal, get_session
from app.durable_engine import (
    AuditPreparationApproval,
    MonthEndApproval,
    audit_preparation_workflow,
    month_end_report_workflow,
)
from app.durable_settings import durable_engine_enabled
from app.extended_common import _authorized, _dict
from app.models import DurableRun
from app.models.base import MembershipRole
from app.month_end import month_period_bounds
from app.security import AuthenticatedPrincipal, AuthorizationError
from app.services import WorkflowError
from app.services import _audit as _service_audit

router = APIRouter(
    prefix="/api/v1/businesses/{business_id}/durable-runs",
    tags=["durable runs"],
)

logger = logging.getLogger(__name__)

_RUN_FIELDS = (
    "id", "business_id", "workflow", "run_id", "period", "status",
    "model_tier", "cost_basis", "key_id", "estimated_cost_cents",
    "steps_completed", "result", "error", "requester_subject",
    "requester_role", "created_at", "updated_at",
)


def _run_view(row: DurableRun) -> dict:
    """The API shape of a run. The hook wait is derived, not stored:
    a ``running`` run with 2 steps done is waiting for approval."""
    view = _dict(row, _RUN_FIELDS)
    view["stored_status"] = row.status
    if row.status == "running" and row.steps_completed == 2:
        view["status"] = "waiting_for_approval"
    return view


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
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="The operation conflicts with existing business data.") from exc
    except Exception:
        session.rollback()
        raise


async def _run_async(session: Session, operation):
    """Async twin of _run (the start/approve/cancel endpoints await
    the SDK). Same error mapping."""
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
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="The operation conflicts with existing business data.") from exc
    except Exception:
        session.rollback()
        raise


def _find_run(session: Session, *, business_id: UUID, run_id: UUID) -> DurableRun:
    row = session.scalar(select(DurableRun).where(
        DurableRun.id == run_id,
        DurableRun.business_id == business_id,
    ))
    if row is None:
        raise HTTPException(status_code=404, detail="Durable run not found")
    return row


class StartMonthEndBody(BaseModel):
    period: str = Field(min_length=7, max_length=7)


class ApproveBody(BaseModel):
    decision: Literal["approved", "changes"]
    notes: str | None = Field(default=None, max_length=500)


class RoutingBody(BaseModel):
    model_tier: str
    monthly_budget_cents: int = Field(ge=0)


@router.post("/month-end", status_code=status.HTTP_201_CREATED)
async def start_month_end(
    business_id: UUID, body: StartMonthEndBody,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    async def op():
        membership = _authorized(session, principal, business_id)
        month_period_bounds(body.period)  # ValueError -> 422 on a bad period
        if not durable_engine_enabled(session, business_id=business_id):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Durable engine is off for this business.",
            )
        try:
            routing = policies.check_budget(
                session, business_id=business_id, task_type="month_end_report"
            )
        except policies.RoutingError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=str(exc)
            ) from exc
        row = DurableRun(
            business_id=business_id,
            workflow="month_end_report",
            period=body.period,
            requester_subject=principal.subject,
            requester_role=membership.role.name,
            model_tier=str(routing["model_tier"]),
        )
        # D5 (3A-961): which key would pay for this run — resolved
        # now (the run records it) and re-resolved in the publish
        # step (the owner may rotate between start and publish).
        # Unconfigured is fine: a run needs no provider key yet.
        # Wave A batch 3 (3A-973 / DRN-019): the resolution is the
        # REAL chat resolution (byok_keys.resolve_chat_provider_key)
        # — the same path the chat uses — so a gemini-only business
        # records provider gemini, not the openai default; the model
        # is resolved for that provider + tier the same way.
        try:
            _run_api_key, run_provider, run_cost_basis, run_key_id = (
                byok_keys.resolve_chat_provider_key(
                    session, business_id=business_id
                )
            )
        except byok_keys.ByokUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
            ) from exc
        _resolved_provider, run_model = policies.model_for_provider(
            session, run_provider, str(routing["model_tier"])
        )
        row.cost_basis = run_cost_basis
        row.key_id = run_key_id
        session.add(row)
        session.flush()
        # Commit before start(): the collect step loads this row from
        # its own session, so the row must be visible first.
        session.commit()
        try:
            run = await wf_sdk.start(
                month_end_report_workflow,
                durable_run_id=str(row.id),
                business_id=str(business_id),
                period=body.period,
                approval_token=row.approval_token,
            )
        except Exception as exc:
            row.status = "failed"
            row.error = str(exc)[:1000]
            session.commit()
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Durable engine unavailable.",
            ) from exc
        row.run_id = run.run_id
        _service_audit(
            session, business_id=business_id, principal=principal,
            action="durable_run.started", target_type="durable_run",
            target_id=row.id,
            summary=(
                f"Month-end run started for {body.period}"
                f" (run {row.id}, tier {row.model_tier},"
                f" provider {run_provider} ({run_model}),"
                f" cost basis {row.cost_basis}"
                + (f", key {row.key_id}" if row.key_id is not None else "")
                + f", policy v{policies.lifecycle_version(session)})."
            ),
        )
        return _run_view(row)

    return await _run_async(session, op)


@router.post("/audit-preparation", status_code=status.HTTP_201_CREATED)
async def start_audit_preparation(
    business_id: UUID, body: StartMonthEndBody,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    """Start an audit-preparation run (Wave A batch 3, DRN-017).

    Mirrors ``start_month_end`` step for step — the same member-level
    start, the same engine switch + budget gates, the same real
    provider resolution (DRN-019) — with the audit-preparation task
    type, workflow and audit wording. The period body is shared: an
    audit bundle is gathered for one ``YYYY-MM`` month, like the
    month-end report.
    """
    async def op():
        membership = _authorized(session, principal, business_id)
        month_period_bounds(body.period)  # ValueError -> 422 on a bad period
        if not durable_engine_enabled(session, business_id=business_id):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Durable engine is off for this business.",
            )
        try:
            routing = policies.check_budget(
                session, business_id=business_id, task_type="audit_preparation"
            )
        except policies.RoutingError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=str(exc)
            ) from exc
        row = DurableRun(
            business_id=business_id,
            workflow="audit_preparation",
            period=body.period,
            requester_subject=principal.subject,
            requester_role=membership.role.name,
            model_tier=str(routing["model_tier"]),
        )
        # The same real chat resolution as month-end (DRN-019): the
        # run records the provider + cost basis that would serve it.
        try:
            _run_api_key, run_provider, run_cost_basis, run_key_id = (
                byok_keys.resolve_chat_provider_key(
                    session, business_id=business_id
                )
            )
        except byok_keys.ByokUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
            ) from exc
        _resolved_provider, run_model = policies.model_for_provider(
            session, run_provider, str(routing["model_tier"])
        )
        row.cost_basis = run_cost_basis
        row.key_id = run_key_id
        session.add(row)
        session.flush()
        # Commit before start(): the collect step loads this row from
        # its own session, so the row must be visible first.
        session.commit()
        try:
            run = await wf_sdk.start(
                audit_preparation_workflow,
                durable_run_id=str(row.id),
                business_id=str(business_id),
                period=body.period,
                approval_token=row.approval_token,
            )
        except Exception as exc:
            row.status = "failed"
            row.error = str(exc)[:1000]
            session.commit()
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Durable engine unavailable.",
            ) from exc
        row.run_id = run.run_id
        _service_audit(
            session, business_id=business_id, principal=principal,
            action="durable_run.started", target_type="durable_run",
            target_id=row.id,
            summary=(
                f"Audit preparation run started for {body.period}"
                f" (run {row.id}, tier {row.model_tier},"
                f" provider {run_provider} ({run_model}),"
                f" cost basis {row.cost_basis}"
                + (f", key {row.key_id}" if row.key_id is not None else "")
                + f", policy v{policies.lifecycle_version(session)})."
            ),
        )
        return _run_view(row)

    return await _run_async(session, op)


@router.get("")
def list_runs(
    business_id: UUID, limit: int = Query(default=50, ge=1, le=200),
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    def op():
        _authorized(session, principal, business_id)
        rows = session.scalars(select(DurableRun).where(
            DurableRun.business_id == business_id,
        ).order_by(DurableRun.created_at.desc()).limit(limit)).all()
        return [_run_view(row) for row in rows]
    return _run(session, op)


# Literal routes BEFORE /{run_id} (see the module docstring).
@router.get("/model-routing")
def get_routing(
    business_id: UUID,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    def op():
        _authorized(session, principal, business_id)
        routing = policies.routing_for(
            session, business_id=business_id, task_type="month_end_report"
        )
        return {
            "task_type": "month_end_report",
            "model_tier": routing["model_tier"],
            "monthly_budget_cents": routing["monthly_budget_cents"],
            "spent_cents": policies.spent_this_month_cents(
                session, business_id=business_id
            ),
            "rate_card_version": policies.RATE_CARD_VERSION,
            "cents_per_step": dict(policies.CENTS_PER_STEP),
        }
    return _run(session, op)


@router.put("/model-routing")
def put_routing(
    business_id: UUID, body: RoutingBody,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    def op():
        _authorized(session, principal, business_id, owner_only=True)
        try:
            row = policies.set_routing(
                session, business_id=business_id, task_type="month_end_report",
                model_tier=body.model_tier,
                monthly_budget_cents=body.monthly_budget_cents,
                updated_by_subject=principal.subject,
            )
        except policies.RoutingError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            ) from exc
        _service_audit(
            session, business_id=business_id, principal=principal,
            action="model_routing.updated", target_type="model_routing_policy",
            target_id=row.id,
            summary=(
                "Routing for 'month_end_report' set to tier"
                f" {row.model_tier} with monthly budget"
                f" {row.monthly_budget_cents}c."
            ),
        )
        return {
            "task_type": row.task_type,
            "model_tier": row.model_tier,
            "monthly_budget_cents": row.monthly_budget_cents,
        }
    return _run(session, op)


@router.get("/model-lifecycle")
def get_lifecycle(
    business_id: UUID,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    def op():
        _authorized(session, principal, business_id)
        policy = policies.current_lifecycle_policy(session)
        if policy is None:
            return {
                "version": 0, "allowed_tiers": [], "deprecated_tiers": [],
                "notes": None,
            }
        return {
            "version": policy.version,
            "allowed_tiers": policy.allowed_tiers,
            "deprecated_tiers": policy.deprecated_tiers,
            "notes": policy.notes,
            "created_at": policy.created_at.isoformat() if policy.created_at else None,
        }
    return _run(session, op)


@router.get("/{run_id}")
async def get_run(
    business_id: UUID, run_id: UUID,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    async def op():
        _authorized(session, principal, business_id)
        row = _find_run(session, business_id=business_id, run_id=run_id)
        await _sync_terminal_status(session, row)
        return _run_view(row)

    return await _run_async(session, op)


async def _sync_terminal_status(session: Session, row: DurableRun) -> None:
    """Best-effort: when the SDK run already ended but the row still
    says ``running``, close the row. An SDK read failure never breaks
    the read — the stored row is the fallback."""
    if row.status != "running" or not row.run_id:
        return
    try:
        run = wf_sdk.get_run(row.run_id)
        # Best-effort AND bounded: a wedged SDK read must never hang
        # this read endpoint — the stored row is the fallback.
        sdk_status = await asyncio.wait_for(run.status(), timeout=5)
    except Exception as exc:  # noqa: BLE001 - SDK read is best-effort
        logger.debug("durable run %s status sync skipped: %s", row.id, exc)
        return
    if sdk_status == "completed" and row.steps_completed >= 3:
        row.status = "completed"
    elif sdk_status == "failed":
        row.status = "failed"
        row.error = "Workflow run failed (see the workflow event log)."
    elif sdk_status == "cancelled":
        row.status = "cancelled"
    session.flush()


@router.post("/{run_id}/approve")
async def approve_run(
    business_id: UUID, run_id: UUID, body: ApproveBody,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    async def op():
        _authorized(session, principal, business_id, owner_only=True)
        row = _find_run(session, business_id=business_id, run_id=run_id)
        if row.status != "running":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Run is {row.status}, not awaiting approval.",
            )
        if row.steps_completed < 2:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Run has not reached the approval step yet — retry shortly.",
            )
        # The resume uses the hook class the run's workflow waits on:
        # month-end waits on MonthEndApproval, audit preparation on
        # AuditPreparationApproval (same B6 shape, distinct class).
        approval = (
            AuditPreparationApproval(decision=body.decision, notes=body.notes)
            if row.workflow == "audit_preparation"
            else MonthEndApproval(decision=body.decision, notes=body.notes)
        )
        try:
            await approval.resume(row.approval_token)
        except Exception as exc:
            # The hook is not registered yet (replay still reaching
            # .wait()) or already consumed: both are retryable 409s.
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Approval is not available right now — retry shortly.",
            ) from exc
        draft_label = (
            "audit preparation" if row.workflow == "audit_preparation"
            else "month-end"
        )
        _service_audit(
            session, business_id=business_id, principal=principal,
            action="durable_run.approved", target_type="durable_run",
            target_id=row.id,
            summary=(
                f"Owner {principal.subject} decided '{body.decision}' on"
                f" the {draft_label} draft for {row.period} (run {row.id})."
            ),
        )
        return _run_view(row)

    return await _run_async(session, op)


@router.post("/{run_id}/cancel")
async def cancel_run(
    business_id: UUID, run_id: UUID,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    async def op():
        membership = _authorized(session, principal, business_id)
        row = _find_run(session, business_id=business_id, run_id=run_id)
        if row.status != "running":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Run is {row.status} and cannot be cancelled.",
            )
        if (
            principal.subject != row.requester_subject
            and membership.role != MembershipRole.OWNER
        ):
            raise AuthorizationError(
                "only the requester or a business owner may cancel this run"
            )
        if row.run_id:
            try:
                run = wf_sdk.get_run(row.run_id)
                await run.terminate(reason="cancelled by the business")
            except Exception as exc:  # noqa: BLE001 - terminate is best-effort
                logger.debug("durable run %s terminate skipped: %s", row.id, exc)
        row.status = "cancelled"
        run_label = (
            "Audit preparation" if row.workflow == "audit_preparation"
            else "Month-end"
        )
        _service_audit(
            session, business_id=business_id, principal=principal,
            action="durable_run.cancelled", target_type="durable_run",
            target_id=row.id,
            summary=f"{run_label} run for {row.period} cancelled (run {row.id}).",
        )
        return _run_view(row)

    return await _run_async(session, op)
