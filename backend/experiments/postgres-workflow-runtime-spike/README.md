# PostgreSQL-backed durable workflow runtime spike

Status: **design/compatibility spike only — NOT IMPLEMENTED, NOT RUN, NOT production-ready**.

This note is deliberately isolated from the application runtime. It adds no dependency, changes no workflow behavior, creates no cloud resource, and contains no credentials or environment values.

## Question

Can the existing Python durable workflow engine run on a self-hosted PostgreSQL-backed Workflow World, so the FastAPI container can move away from Vercel-managed workflow infrastructure without losing durable replay, hooks, queue delivery, or tenant binding?

## Repository facts at the inspected branch head

- `backend/pyproject.toml` pins `vercel-workflow>=0.13.2,<0.14`; the Python SDK is explicitly beta.
- The workflow entrypoint is `app.durable_engine:wf`.
- `backend/app/durable_engine.py` imports the Python package and its private `vercel.workflow._internal.py_sandbox.SandboxPolicy` API.
- The existing application database layer is SQLAlchemy + psycopg and validates a PostgreSQL `DATABASE_URL`.
- Existing durable workflow correctness depends on replay, independently executed steps, persisted event history, approval hooks, and worker lifetime/recovery. An ordinary SQLAlchemy application database connection does not itself provide these Workflow World semantics.

## Published compatibility findings (checked 2026-12-22)

| Capability | Published implementation | Finding for this Python app |
|---|---|---|
| Python workflow authoring | `vercel-workflow` Python SDK | Supported, but beta |
| Self-hosted PostgreSQL World | `@workflow/world-postgres` | Official reference implementation is published as an npm package; no supported Python adapter/package was established in this spike |
| Durable event/run storage | Postgres World tables | Available in the reference World, not proven callable from this Python runtime |
| Queue and workers | Graphile Worker; long-running server calls `start()` | Requires a persistent process, not a serverless-only execution model |
| Recovery | Re-enqueue active runs on World startup; stale job locks redeliver work | Must be tested with this app's Python worker lifecycle and replay behavior |
| Deployment affinity | Optional Postgres World deployment ID | Requires a deliberate build-pinning and old-run compatibility policy |
| Encryption | Optional encryption key configuration | Must be configured and tested before persisting sensitive workflow inputs/outputs |
| Workflow invocation security | Postgres World differs from managed Vercel World | Production route protections must be reviewed and tested before any external exposure |

Official references:
- Python SDK: https://workflow-sdk.dev/docs/getting-started/python
- Worlds selection: https://workflow-sdk.dev/docs/configuration/worlds
- Postgres World: https://workflow-sdk.dev/worlds/postgres
- Postgres World configuration: https://workflow-sdk.dev/worlds/postgres-configuration
- Postgres production deployment: https://workflow-sdk.dev/worlds/postgres-production
- Vercel World: https://workflow-sdk.dev/worlds/vercel

## Spike conclusion

**Do not set `WORKFLOW_TARGET_WORLD=@workflow/world-postgres` in the current Python service yet.** The published Postgres World is an official self-hosted reference backend, but this repository's Python SDK integration has not been shown to implement or load that World. A successful Docker build or a reachable PostgreSQL database would not prove that workflow runs, events, hooks, queue jobs, or recovery are durable.

The safe next engineering step is a separately versioned compatibility adapter/prototype, not a production environment toggle or a manifest-only deployment. It must be tested against the exact Python SDK version in this repository and the official Postgres World contract. If the adapter cannot be supported without relying on unstable/private SDK internals, prefer a deliberate migration of the durable workflow runtime to the supported TypeScript/JavaScript runtime over a fragile shim.

## Required isolated acceptance matrix (all NOT RUN)

1. **World contract:** adapter loads in a clean Python 3.12 process and implements every World operation required by this exact SDK version; no silent fallback to Local World.
2. **Persistence:** start a workflow, commit several steps, terminate the worker process, start a fresh process, and prove the same run resumes from its durable event log without repeating completed side effects.
3. **Hooks:** park on an approval hook, restart the worker, resume once, reject duplicate/stale tokens, and prove the decision is audited once.
4. **Queue reliability:** prove queued work survives process termination, lease expiry, and two concurrent workers without lost or duplicate committed effects.
5. **Tenant binding:** replay and resume using only the persisted durable-run row's tenant binding; prove cross-tenant reads and writes remain rejected.
6. **Deployment compatibility:** prove old runs resume on their pinned compatible build and define a drain/retention plan before removing any worker version.
7. **Encryption and route controls:** verify workflow payload encryption/key rotation and the deployment's invocation authentication before any externally reachable test.
8. **Operations:** exercise graceful shutdown, database interruption/reconnect, worker restart, observability, backup/restore, and migration rollback using disposable local/test infrastructure only.

## Guardrails

- No Vercel/Cloud Run/Cloud SQL deployment, resource creation, paid provisioning, account change, or secret handling.
- No production `DATABASE_URL` or credentials in tests, logs, command arguments, fixtures, or this repository.
- Do not change `backend/pyproject.toml`, `durable_engine.py`, workflow entrypoint, or runtime environment until the compatibility matrix passes.
- Use only a disposable local PostgreSQL instance or an explicitly isolated CI service for future integration tests.
- Keep this spike out of application imports and runtime startup.
- Container backend + managed PostgreSQL remain a target architecture, not a live or completed deployment.

## Decision

**HOLD on runtime migration.** The current Docker/PostgreSQL application layer is a useful container target, but durable workflow compatibility is an independent release blocker. Continue with the existing Vercel workflow runtime until a Python-compatible World or a tested runtime migration is proven.