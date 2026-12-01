"""Durable assistant engine (D2, 3A-960) — Vercel Workflow SDK 5.x (Python).

The engine is the Workflow SDK's durable-function model: a workflow is
a stateful function, each step's result is recorded in an event log,
and after a crash or deploy the run replays deterministically from
where it stopped instead of re-executing completed steps. The spike
(``aiba-phase2-plan/d2-spike/``, all proofs green) proved this with
the real SDK: a SIGKILLed run resumed in a fresh process without
re-executing any completed step; the approval hook parked the run;
tenant isolation held across replay.

Rules this module follows (all proven in the spike):
- The workflow body only orchestrates. Every side effect (database
  writes, audit events) lives in a step — the body replays, so a
  write in the body would repeat.
- Steps never take a caller-supplied ``business_id``. They load the
  ``durable_runs`` row by its own id (created by the API before the
  workflow starts) and derive the tenant from that row — the row IS
  the tenant binding. The Vercel run id is written back after
  ``workflow.start()`` returns; steps never need it.
- Steps open their own session from ``DATABASE_URL`` (a sqlite URL is
  accepted so the test suite can drive real runs against a file DB;
  anything else goes through ``create_database_engine()``, which
  requires PostgreSQL). Steps may run in a different process from the
  API — even a re-imported sandbox copy of this module — so they must
  never rely on FastAPI app state or in-memory state.
- The approval hook is a *publish confirmation* for a read-only
  report, not a write authorization: it binds to the run's one-use
  approval token, the draft it approves is the recorded step result
  (it cannot change under the approval), and the decision is audited.
  Four-eyes (a different owner approving) governs *writes* through
  the proposal system; a read-only month-end draft is approved by any
  OWNER of the business, including the requesting owner.
- The local world (dev/tests) keeps its event log under
  ``WORKFLOW_LOCAL_DATA_DIR``. The default is a tmp directory, NOT
  the repo — importing this module must never create a
  ``.workflow-data`` directory in the checkout. Tests set the var to
  a tmp_path dir. On Vercel the managed world is used and the dir is
  never touched.
- The SDK is beta (``vercel-workflow`` 0.13.x, pinned ``<0.14``).
  One known beta noise: the embedded queue service prints an anyio
  cancel-scope traceback to stderr on process shutdown. It is
  cosmetic — exit code stays 0 and runs complete.
- LOCAL QUEUE LIFETIME (proven 2026-11-29): the embedded local
  queue service is entered lazily by the first ``world.queue()``
  call, inside THAT caller's task — so when the first
  ``workflow.start()`` happens inside a FastAPI endpoint, the
  consumer dies with the request: the run's first step executes
  (during the request) and the body never continues (the event log
  shows step 1 completed, then nothing; the service's async
  generator is closed from a different task, which is the anyio
  cancel-scope traceback). The spike never hit this because its
  driver task outlived the run. The fix is
  ``serve_local_queue_forever()`` below: the service is entered
  ONCE in a task that lives as long as the app (the FastAPI
  startup handler in ``app.main``) and never in a request. On
  Vercel this is a no-op: the managed world has no embedded
  service — the queue is external and the workflow function is a
  separate invocation.
- Sandbox rules (proven by failed runs whose event logs named the
  exact calls): the SDK re-imports this module inside a determinism
  sandbox that BLOCKS ``tempfile.gettempdir()`` (it calls
  ``os.getpid()``) and serves a FROZEN copy of ``os.environ``
  (taken at first ``vercel.workflow`` import). So the module-top
  default below reads ``TMPDIR`` with plain ``os.environ.get`` (no
  tempfile import), and the steps read ``DATABASE_URL`` through
  ``app.durable_env`` — a passthrough module served from the host,
  so its reads see the live process environment.
- Passthrough scope is SURGICAL, not whole-``app``: declaring the
  whole ``app`` package passthrough leaves steps stuck ``pending``
  forever (the executor cannot resolve a step whose module was
  served from the host instead of re-imported into the sandbox's
  registry — proven 2026-11-29). Only five modules are
  passthrough: ``sqlalchemy`` (its import chain calls the blocked
  ``platform.python_implementation()`` — it cannot be imported
  inside the sandbox at all), ``app.database`` (``load_dotenv``
  runs on the host at first import, never inside the sandbox),
  ``app.durable_env`` (live env reads), ``app.byok_keys`` (D5: the
  key-resolution module — its ``cryptography`` import cannot run
  inside the sandbox, so the module is served from the host) and
  ``cryptography`` (D5: the Fernet implementation the BYOK module
  needs). Everything else — including this module and the step
  functions — IS re-imported fresh per sandbox, which is what
  makes replay + step resolution work.
"""
from __future__ import annotations

import asyncio
import contextlib
import os
from typing import Literal
from uuid import UUID

os.environ.setdefault(
    "WORKFLOW_LOCAL_DATA_DIR",
    os.path.join(os.environ.get("TMPDIR", "/tmp"), "aiba-workflow-data"),
)

import pydantic
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from vercel import workflow
from vercel.workflow._internal.py_sandbox import SandboxPolicy

from app import byok_keys, durable_env
from app.audit_preparation import (
    build_audit_preparation_draft,
    collect_audit_inputs,
)
from app.database import create_database_engine
from app.durable_policies import (
    AUDIT_PREPARATION_STEP_COUNT,
    MONTH_END_STEP_COUNT,
    estimate_run_cost_cents,
    lifecycle_version,
    model_for_provider,
)
from app.models import DurableRun
from app.month_end import build_month_end_draft, collect_month_end
from app.security import AuthenticatedPrincipal
from app.services import _audit as _service_audit

wf = workflow.Workflows(
    sandbox_policy=SandboxPolicy(
        passthrough_modules=frozenset(
            {"sqlalchemy", "app.database", "app.durable_env",
             "app.byok_keys", "cryptography"}
        )
    )
)


class MonthEndApproval(pydantic.BaseModel, workflow.BaseHook):
    """Human approval for a month-end draft (B6 shape: one use, bound
    to the run's approval token, audited on resume)."""

    decision: Literal["approved", "changes"]
    notes: str | None = None


class AuditPreparationApproval(pydantic.BaseModel, workflow.BaseHook):
    """Human approval for an audit-preparation draft (Wave A batch 3,
    DRN-017) — the same B6 shape as MonthEndApproval: one use, bound
    to the run's approval token, audited on resume. A distinct class
    so the waiting workflow and the resume path name the same hook."""

    decision: Literal["approved", "changes"]
    notes: str | None = None


@contextlib.contextmanager
def _step_session():
    """A step's own session. Never FastAPI app state: a step may run
    in a different process (or a re-imported sandbox copy) from the
    API that started the run. The URL comes from ``durable_env``
    (passthrough — live host environment), never from the sandbox's
    frozen ``os.environ`` copy."""
    url = durable_env.durable_database_url()
    if url.startswith("sqlite"):
        engine = create_engine(
            url, connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
    else:
        engine = create_database_engine()
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = factory()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _load_run(session: Session, durable_run_id: str) -> DurableRun:
    row = session.scalar(select(DurableRun).where(
        DurableRun.id == UUID(durable_run_id),
    ))
    if row is None:
        raise ValueError(f"durable run {durable_run_id} not found")
    return row


def _principal_for(row: DurableRun) -> AuthenticatedPrincipal:
    return AuthenticatedPrincipal(subject=row.requester_subject)


@wf.step
async def collect_month_end_step(*, durable_run_id: str) -> dict:
    """Step 1: tenant-scoped aggregation for the run's business+period.

    Writes the totals onto the run row (steps_completed=1) so the API
    can show the draft while the run waits for approval.
    """
    with _step_session() as session:
        row = _load_run(session, durable_run_id)
        totals = collect_month_end(
            session, business_id=row.business_id, period=row.period,
            requester_role=row.requester_role,
        )
        row.result = totals
        row.steps_completed = 1
        session.commit()
        return totals


@wf.step
async def build_month_end_draft_step(*, totals: dict, durable_run_id: str) -> dict:
    """Step 2: pure transform — the draft adds the per-currency net.

    The draft is recorded as the step result (replayed, never
    recomputed) and stored on the run row (steps_completed=2). The
    run is now waiting at the approval hook.
    """
    draft = build_month_end_draft(totals)
    with _step_session() as session:
        row = _load_run(session, durable_run_id)
        row.result = draft
        row.steps_completed = 2
        session.commit()
        return draft


@wf.step
async def publish_month_end_step(*, draft: dict, durable_run_id: str) -> dict:
    """Step 3: publish the approved draft.

    The only outward effect of the workflow: the run completes, the
    estimated cost is recorded on the row AND in the audit log
    (``durable_run.cost``), and the publish is audited
    (``durable_run.published``).
    """
    published = {**draft, "draft": False, "status": "published"}
    with _step_session() as session:
        row = _load_run(session, durable_run_id)
        # D5 (3A-961): re-resolve the key inside the step — the owner
        # may have rotated between start and publish, so the
        # start-time basis is stale by publish. The step reads the
        # key state from the DB (its own session) and the master key
        # from the live env (the byok_keys passthrough module), which
        # proves both reads work inside the sandbox. A master-key
        # problem fails the run: it is a server misconfiguration,
        # not a run error to hide behind a silent fallback.
        # Wave A batch 3 (3A-973 / DRN-019): the re-resolution is
        # the REAL chat resolution (resolve_chat_provider_key) — the
        # same path the chat uses — and the published record names
        # the provider + model that actually served the run, so a
        # gemini-only business no longer reads as openai/platform.
        # model_for_provider lives in durable_policies, already
        # imported at module top (its sibling helpers run in this
        # step today), so the call is sandbox-safe.
        _step_api_key, step_provider, step_cost_basis, step_key_id = (
            byok_keys.resolve_chat_provider_key(
                session, business_id=row.business_id
            )
        )
        _resolved_provider, step_model = model_for_provider(
            session, step_provider, row.model_tier
        )
        published = {
            **published,
            "provider": step_provider,
            "model": step_model,
        }
        row.cost_basis = step_cost_basis
        row.key_id = step_key_id
        cost = estimate_run_cost_cents(
            model_tier=row.model_tier, steps=MONTH_END_STEP_COUNT
        )
        row.result = published
        row.steps_completed = MONTH_END_STEP_COUNT
        row.estimated_cost_cents = cost
        row.status = "completed"
        principal = _principal_for(row)
        _service_audit(
            session, business_id=row.business_id, principal=principal,
            action="durable_run.published", target_type="durable_run",
            target_id=row.id,
            summary=(
                f"Month-end report for {row.period} published"
                f" (run {row.id}, tier {row.model_tier},"
                f" provider {step_provider} ({step_model}),"
                f" cost basis {row.cost_basis}"
                + (f", key {row.key_id}" if row.key_id is not None else "")
                + f", policy v{lifecycle_version(session)})."
            ),
        )
        _service_audit(
            session, business_id=row.business_id, principal=principal,
            action="durable_run.cost", target_type="durable_run",
            target_id=row.id,
            summary=(
                f"Estimated cost {cost}c for run {row.id}"
                f" ({MONTH_END_STEP_COUNT} steps x"
                f" {cost // MONTH_END_STEP_COUNT}c, tier {row.model_tier},"
                f" provider {step_provider} ({step_model}),"
                f" cost basis {row.cost_basis},"
                f" rate card v1 — estimate, not a provider bill)."
            ),
        )
        session.commit()
        return published


@wf.step
async def record_changes_requested_step(
    *, draft: dict, durable_run_id: str, notes: str | None
) -> dict:
    """The non-publish path: the owner asked for changes. Nothing is
    published; the run closes as ``changes_requested`` and the request
    is audited."""
    with _step_session() as session:
        row = _load_run(session, durable_run_id)
        row.result = {**draft, "draft": True, "status": "changes_requested"}
        row.steps_completed = 2
        row.status = "changes_requested"
        _service_audit(
            session, business_id=row.business_id,
            principal=_principal_for(row),
            action="durable_run.changes_requested", target_type="durable_run",
            target_id=row.id,
            summary=(
                f"Month-end report for {row.period} sent back for changes"
                f" (run {row.id})" + (f": {notes}" if notes else ".")
            ),
        )
        session.commit()
        return {"status": "changes_requested", "draft": draft}


@wf.workflow
async def month_end_report_workflow(
    *, durable_run_id: str, business_id: str, period: str, approval_token: str
) -> dict:
    """Month-end report, end to end: collect -> draft -> human approval
    -> publish (or back for changes).

    ``business_id`` / ``period`` are recorded inputs (the workflow
    replays from them); the steps re-derive the tenant from the run
    row, never from ambient state.
    """
    totals = await collect_month_end_step(durable_run_id=durable_run_id)
    draft = await build_month_end_draft_step(
        totals=totals, durable_run_id=durable_run_id
    )
    async for event in MonthEndApproval.wait(token=approval_token):
        if event.decision == "approved":
            return await publish_month_end_step(
                draft=draft, durable_run_id=durable_run_id
            )
        return await record_changes_requested_step(
            draft=draft, durable_run_id=durable_run_id, notes=event.notes
        )
    return {"status": "no_decision"}


@wf.step
async def collect_audit_inputs_step(*, durable_run_id: str) -> dict:
    """Step 1 (audit preparation): tenant-scoped gathering of the
    audit inputs for the run's business+period.

    Writes the inputs onto the run row (steps_completed=1) so the API
    can show the bundle while the run waits for approval.
    """
    with _step_session() as session:
        row = _load_run(session, durable_run_id)
        inputs = collect_audit_inputs(
            session, business_id=row.business_id, period=row.period,
            requester_role=row.requester_role,
        )
        row.result = inputs
        row.steps_completed = 1
        session.commit()
        return inputs


@wf.step
async def build_audit_draft_step(*, inputs: dict, durable_run_id: str) -> dict:
    """Step 2 (audit preparation): pure transform — the draft names
    the prepared sections.

    The draft is recorded as the step result (replayed, never
    recomputed) and stored on the run row (steps_completed=2). The
    run is now waiting at the approval hook.
    """
    draft = build_audit_preparation_draft(inputs)
    with _step_session() as session:
        row = _load_run(session, durable_run_id)
        row.result = draft
        row.steps_completed = 2
        session.commit()
        return draft


@wf.step
async def publish_audit_preparation_step(*, draft: dict, durable_run_id: str) -> dict:
    """Step 3 (audit preparation): publish the approved bundle.

    The only outward effect of the workflow: the run completes, the
    estimated cost is recorded on the row AND in the audit log
    (``durable_run.cost``), and the publish is audited
    (``durable_run.published``). The key re-resolution is the same
    real chat resolution the month-end publish uses (DRN-019).
    """
    published = {**draft, "draft": False, "status": "published"}
    with _step_session() as session:
        row = _load_run(session, durable_run_id)
        _step_api_key, step_provider, step_cost_basis, step_key_id = (
            byok_keys.resolve_chat_provider_key(
                session, business_id=row.business_id
            )
        )
        _resolved_provider, step_model = model_for_provider(
            session, step_provider, row.model_tier
        )
        published = {
            **published,
            "provider": step_provider,
            "model": step_model,
        }
        row.cost_basis = step_cost_basis
        row.key_id = step_key_id
        cost = estimate_run_cost_cents(
            model_tier=row.model_tier, steps=AUDIT_PREPARATION_STEP_COUNT
        )
        row.result = published
        row.steps_completed = AUDIT_PREPARATION_STEP_COUNT
        row.estimated_cost_cents = cost
        row.status = "completed"
        principal = _principal_for(row)
        _service_audit(
            session, business_id=row.business_id, principal=principal,
            action="durable_run.published", target_type="durable_run",
            target_id=row.id,
            summary=(
                f"Audit preparation for {row.period} published"
                f" (run {row.id}, tier {row.model_tier},"
                f" provider {step_provider} ({step_model}),"
                f" cost basis {row.cost_basis}"
                + (f", key {row.key_id}" if row.key_id is not None else "")
                + f", policy v{lifecycle_version(session)})."
            ),
        )
        _service_audit(
            session, business_id=row.business_id, principal=principal,
            action="durable_run.cost", target_type="durable_run",
            target_id=row.id,
            summary=(
                f"Estimated cost {cost}c for run {row.id}"
                f" ({AUDIT_PREPARATION_STEP_COUNT} steps x"
                f" {cost // AUDIT_PREPARATION_STEP_COUNT}c, tier {row.model_tier},"
                f" provider {step_provider} ({step_model}),"
                f" cost basis {row.cost_basis},"
                f" rate card v1 — estimate, not a provider bill)."
            ),
        )
        session.commit()
        return published


@wf.step
async def record_audit_changes_requested_step(
    *, draft: dict, durable_run_id: str, notes: str | None
) -> dict:
    """The non-publish path (audit preparation): the owner asked for
    changes. Nothing is published; the run closes as
    ``changes_requested`` and the request is audited."""
    with _step_session() as session:
        row = _load_run(session, durable_run_id)
        row.result = {**draft, "draft": True, "status": "changes_requested"}
        row.steps_completed = 2
        row.status = "changes_requested"
        _service_audit(
            session, business_id=row.business_id,
            principal=_principal_for(row),
            action="durable_run.changes_requested", target_type="durable_run",
            target_id=row.id,
            summary=(
                f"Audit preparation for {row.period} sent back for changes"
                f" (run {row.id})" + (f": {notes}" if notes else ".")
            ),
        )
        session.commit()
        return {"status": "changes_requested", "draft": draft}


@wf.workflow
async def audit_preparation_workflow(
    *, durable_run_id: str, business_id: str, period: str, approval_token: str
) -> dict:
    """Audit preparation, end to end: collect -> draft -> human
    approval -> publish (or back for changes).

    The same shape as ``month_end_report_workflow``: ``business_id``
    / ``period`` are recorded inputs; the steps re-derive the tenant
    from the run row, never from ambient state.
    """
    inputs = await collect_audit_inputs_step(durable_run_id=durable_run_id)
    draft = await build_audit_draft_step(
        inputs=inputs, durable_run_id=durable_run_id
    )
    async for event in AuditPreparationApproval.wait(token=approval_token):
        if event.decision == "approved":
            return await publish_audit_preparation_step(
                draft=draft, durable_run_id=durable_run_id
            )
        return await record_audit_changes_requested_step(
            draft=draft, durable_run_id=durable_run_id, notes=event.notes
        )
    return {"status": "no_decision"}


async def serve_local_queue_forever(stop: asyncio.Event) -> None:
    """Hold the local workflow queue consumer open for the app's lifetime.

    The SDK's embedded local queue service is entered lazily by the
    first ``world.queue()`` call, inside that caller's task. Entered
    from a request, it dies with the request (see the module
    docstring); entered here — in a task the app startup owns —
    it lives as long as the app and consumes queue messages between
    requests. On Vercel this returns at once: the managed world has
    no embedded service.

    The stop is a graceful event, not a cancellation: ``aclose()``
    must run in THIS task — the service's anyio task group was
    entered here, and exiting it from a different task raises
    "Attempted to exit cancel scope in a different task" (an
    ``asyncio.shield`` around the close spawns exactly that wrong
    task — proven 2026-11-29). The service context manager is
    replaced when no service is live: the SDK builds it once per
    world, so a startup that closed it leaves an exhausted manager
    behind and the next startup in the same process (the test
    suite runs several) could not re-enter it.

    Uses the SDK's internal world API: ``vercel-workflow`` 0.13.2
    ships no public local-worker entrypoint (its CLI only has
    ``manifest``). The journey test fails loudly if a later SDK
    changes it.
    """
    target = os.environ.get("WORKFLOW_TARGET_WORLD")
    if target is None:
        target = "vercel" if os.environ.get("VERCEL_DEPLOYMENT_ID") else "local"
    if target != "local":
        return
    from vercel.workflow._internal import world as _world

    local_world = _world.get_world()
    if (
        local_world._queue_client is None
        and local_world._embedded_queue_service is None
    ):
        # No live service: either a fresh world (the CM below is
        # unused) or a world whose service an earlier startup closed
        # — the SDK builds the service context manager once and never
        # recreates it, so a closed one is exhausted and re-entering
        # it fails. A fresh manager makes repeated startups in one
        # process (the test suite) work; a live service is untouched.
        from vercel.queue import embedded as _vqs_embedded

        local_world._embedded_queue_service_cm = (
            _vqs_embedded.embedded_queue_service()
        )
    # Enters the embedded queue service in THIS task; its consumer
    # loop then runs until startup's stop event is set.
    await local_world._get_queue_client()
    try:
        await stop.wait()
    finally:
        await local_world.aclose()
