# Neon PostgreSQL and Vercel workflow decision

**Status:** design for Rifaat review; no database, queue, branch, or workflow resource provisioned.

## Decision
Use a dedicated Neon PostgreSQL database as authoritative state and the existing Vercel Workflows SDK as managed durable orchestration. Do not use Cloud SQL, Cloud Tasks, Cloud Run, or the process-local queue for production dispatch.

## PostgreSQL connection model
- `DATABASE_URL` references Neon's pooled endpoint for application traffic.
- Use a direct/unpooled connection only for controlled schema migration operations when Alembic requires it.
- Bound SQLAlchemy connections per function instance and verify aggregate concurrency against Neon plan limits.
- PostgreSQL is the source of truth for tenant ownership, plan entitlements, workflow/job state, audit, idempotency and recovery checkpoints.
- SQLite is a test fixture only; never silently fall back to it in deployed environments.

## Workflow model
The repository already declares `vercel-workflow` and a workflow entrypoint in `backend/pyproject.toml`. `backend/app/durable_engine.py` uses the Vercel workflow runtime when deployed; its local embedded queue is a development/test fallback, not the production worker model.

- Start workflows from an authenticated API request after the business transaction and durable run record are committed.
- Derive tenant identity from the persisted run row; never trust a caller-supplied tenant ID inside workflow steps.
- Persist step results/checkpoints and approval pause/resume state in PostgreSQL.
- Make external effects idempotent and reconcile ambiguous outcomes before replay.
- Do not rely on `asyncio.create_task`, `BackgroundTasks`, an in-memory queue, or an HTTP invocation surviving its response.

Vercel Workflows has platform-specific event/execution quotas. Confirm actual account plan and current quotas before treating the runtime as a free production service. Do not assume Vercel Queues or Daemons are available or included in a no-card plan.

## Required correctness proofs
1. Duplicate workflow starts cannot create duplicate business effects.
2. Tenant binding remains stable across retries, replays and approval resume.
3. Completed steps are not repeated after process interruption.
4. Failed steps use bounded retry and safe terminal error classification.
5. External provider operations use idempotency keys or reconciliation.
6. Human approval is durable and cannot be bypassed by request-payload changes.
7. Per-tenant fairness and concurrency limits prevent starvation.
8. Workflow state and audit events commit transactionally.
9. Queue age, retries, workflow duration, failures and stuck runs are observable without payloads or credentials.

## Alternatives
| Option | Decision |
|---|---|
| Existing Vercel Workflows + Neon | **Selected** for durable orchestration; verify quotas/plan eligibility before production. |
| Neon outbox + scheduled dispatcher | Fallback for bounded jobs only after reliable scheduler and duplicate-delivery tests. |
| Vercel Queues | Not selected; plan availability, quota and no-card behavior are UNVERIFIED. |
| Cloud Tasks / Cloud Run / Cloud SQL | Retired by current hosting pivot. |
| Process-local embedded queue | Development/test only; not production durable dispatch. |

## Recovery
Use additive/expand-contract migrations. Record migration revision and exact source SHA. Prove restore/recovery using a verified zero-cost Neon capability before live data. If Free does not provide acceptable recovery, leave the gate blocked; do not upgrade or create paid resources.
