# Durable workflow and queue decision

**Status:** recommended architecture for review; no queue, worker, Cloud Run service, or cloud resource has been provisioned.

## Decision

Adopt **Cloud Tasks for delivery and retry scheduling, with PostgreSQL as the authoritative workflow/outbox state store**.

This separates durable business state from transport. Cloud Tasks provides managed delivery; PostgreSQL remains the source of truth for tenant ownership, workflow state, idempotency, attempts, leases, approvals, and audit history.

## Current repository baseline

The current PR branch already contains PostgreSQL-backed durable queue primitives and an opt-in worker implementation. The worker is not an automatically managed production runtime. The current workflow engine can use the Vercel Workflow SDK when its deployment context is present; its embedded local fallback is process-local and must not be treated as a reliable multi-instance Cloud Run queue.

The existing implementation is useful as a model and possible state-store foundation, but it is not accepted as a production dispatch topology without the controls below. Do not simply start the current opt-in worker in every API replica.

## Responsibility split

### PostgreSQL

Persist:
- workflow/job identity, tenant/business identity, job type and schema version;
- lifecycle state, scheduled/available time, attempt count, lease owner and lease expiry;
- idempotency key and deduplication scope;
- approval/pause/resume state and durable step checkpoints;
- bounded, non-sensitive result metadata and error classification;
- outbox records for work that must be dispatched;
- audit events and terminal/dead-letter disposition.

Use tenant-scoped unique constraints and transactional writes so the business change and its dispatch intent commit atomically. Store references/metadata, not raw credentials or unnecessary customer/message payloads.

### Cloud Tasks

Deliver a small authenticated request containing an opaque job identifier and expected dispatch generation. It is a transport signal, not the source of truth. Configure bounded dispatch rate, concurrency, retry policy, task age, and queue separation by workload class where justified.

A task handler must reload and validate the job from PostgreSQL before performing work. Duplicate delivery is expected and must be safe.

### Worker runtime

Run as a separately bounded Cloud Run service with a dedicated least-privilege runtime identity. It must:
- validate the task invocation through the platform-supported authenticated service-to-service mechanism;
- claim the job transactionally using a lease/fencing token;
- verify tenant scope and job state before executing;
- make external side effects idempotent or reconcile them before retry;
- persist step progress and result state;
- acknowledge success only after durable state is committed;
- release or let leases expire on termination, then permit safe recovery.

Do not run queue consumers inside API request workers or let every API replica poll and execute the same queue.

## Required delivery semantics

Cloud Tasks delivery is at-least-once. The application must therefore prove:

1. **Idempotency:** a stable operation key is enforced at the database boundary and propagated to external adapters where supported.
2. **Claim safety:** atomic claim/lease update prevents concurrent execution of one logical job; lease renewal is bounded.
3. **Fencing:** stale workers cannot commit after a newer claim has taken ownership.
4. **Retry policy:** transient and permanent failures are classified; retries are bounded with backoff and jitter.
5. **Dead-letter handling:** exhausted work is retained for operator inspection and explicit replay/discard decisions.
6. **Tenant fairness:** per-tenant quotas prevent one tenant from starving others.
7. **Restart recovery:** expired leases and pending outbox records are reconciled after process loss.
8. **Approval lifecycle:** human approval pauses durable workflow state and resumes from a persisted checkpoint, not process memory.
9. **Observability:** queue age, oldest pending job, attempt distribution, lease expiry, retry exhaustion, and dead-letter volume are measurable.
10. **Data minimization:** logs and task bodies contain opaque IDs and safe error codes, not message content, phone numbers, tokens, or credentials.

## Dispatch lifecycle

1. API transaction writes domain state and an outbox row.
2. A dispatcher claims pending outbox rows and creates Cloud Tasks using a deterministic task identity.
3. Successful task creation is recorded; duplicate creation is handled as an idempotent outcome.
4. Cloud Tasks invokes the worker with an opaque job ID.
5. Worker loads the PostgreSQL row, validates tenant/state/generation, and atomically acquires a lease.
6. Worker performs one idempotent step and persists its checkpoint/result.
7. Worker commits terminal or next-step state before acknowledging delivery.
8. A reconciler finds expired leases, undispatched outbox rows, and exhausted attempts and applies bounded recovery rules.

The dispatcher/reconciler may run as a scheduled Cloud Run Job or a dedicated worker loop, but it must have one explicit ownership model and bounded concurrency.

## Alternatives considered

| Option | Assessment |
|---|---|
| PostgreSQL polling queue only | Fewer services and may be adequate at small scale, but requires a carefully operated poller, backoff, fairness, and wake-up strategy. Keep as a fallback if Cloud Tasks adds unjustified complexity. |
| **Cloud Tasks + PostgreSQL** | **Recommended:** managed delivery/retry transport with durable tenant-aware state and transactional outbox. Adds a cloud dependency and requires idempotent handlers. |
| Managed Temporal | Strong workflow semantics and richer orchestration, but greater operational and cost complexity than currently justified. Revisit only if workflow requirements outgrow the simpler contract. |
| Process-local embedded queue | Not suitable for production reliability across Cloud Run instances, restarts, or scale-to-zero. |

## Exit criteria before production use

- Architecture and implementation reviewed by Rifaat.
- Schema and state transitions documented; transactional outbox and dispatcher recovery tested.
- Duplicate delivery, concurrent claims, stale lease/fencing, restart, retry exhaustion, dead-letter, tenant fairness, and approval pause/resume tests pass.
- External side-effect idempotency demonstrated for each adapter.
- Load test establishes Cloud Tasks dispatch bounds and Cloud SQL connection/pool budgets.
- Dashboards, alerts, replay controls, and operator runbook reviewed.
- No production rollout until the exact image/SHA passes the project's full acceptance gates.
