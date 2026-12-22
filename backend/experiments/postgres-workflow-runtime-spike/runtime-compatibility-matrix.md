# Python workflow / PostgreSQL compatibility matrix

Status: **planning and source-inspection artifact only**. No adapter, runtime switch, integration test, deployment, or managed resource is implemented by this document.

Scope: the current Python workflow entrypoint and the official PostgreSQL-backed Workflow World contract. This matrix is intentionally isolated under `backend/experiments/`; it must not be imported by application code.

## Compatibility baseline

| Area | Current repository evidence | Required proof before adoption | Status |
|---|---|---|---|
| Python SDK | `vercel-workflow>=0.13.2,<0.14`; Python SDK is beta | Pin exact resolved version and verify a documented World injection API | INSPECTED; adapter NOT RUN |
| World selection | Current helper selects local/Vercel behavior; setting an environment label does not install a World | Assert runtime World class and backend identity; abort if requested PostgreSQL World is not loaded | NOT RUN |
| Durable event log | Local World currently owns workflow event persistence | Write/read/replay events from PostgreSQL across fresh processes | NOT RUN |
| Queue | Current local queue lifecycle is process-bound | Durable enqueue, lease expiry, retry, redelivery and concurrent consumers | NOT RUN |
| Worker lifecycle | Existing API process has an app-lifetime local queue task | Separate long-running worker topology, graceful shutdown and restart recovery | NOT RUN |
| Step idempotency | Existing replay tests cover local runtime | Kill worker after committed side effect; prove no duplicate effect after redelivery | NOT RUN |
| Approval hooks | Existing tests cover local hook park/resume | Persist hook state; reject replayed/stale tokens; atomically audit one decision | NOT RUN |
| Tenant binding | Existing durable-run row carries tenant context; local replay test exists | Derive tenant only from persisted run row on every retry/resume; reject substituted run IDs | NOT RUN |
| Encryption | No PostgreSQL World payload encryption proof in this repository | Encrypt sensitive workflow inputs/outputs/events; test key rotation and restore | NOT RUN |
| Invocation security | Current app authentication is not proof of World route protection | Authenticate invocation/control endpoints and test tenant authorization | NOT RUN |
| Deployment affinity | No verified active-run/build compatibility policy | Pin compatible build for active runs and test old-run drain/resume | NOT RUN |
| Operations | App database migration checks exist in CI | Backup/restore, DB interruption, reconnect, observability and migration rollback | NOT RUN |
| Filesystem fallback | Local World has filesystem-backed state | PostgreSQL target must fail closed; assert no local event-store creation or writes | NOT RUN |

## Safe test sequence

1. Resolve and pin an exact SDK release in a disposable experiment; do not alter application dependencies yet.
2. Prove the documented Python API can load a non-local World. If no supported API exists, stop; do not shim private internals.
3. Use a disposable local PostgreSQL service and isolated schema. No production URLs, credentials, paid resources or cloud provisioning.
4. Implement the smallest adapter prototype outside application imports, only if the World contract is fully documented and supportable.
5. Run two worker processes. Persist a multi-step run, terminate one worker after committed steps, then resume from the second process.
6. Exercise duplicate delivery, lease expiry, concurrent workers, process restart, DB disconnect/reconnect and graceful shutdown.
7. Exercise approval hook park/resume and idempotent side effects across worker restart.
8. Attempt cross-tenant run-ID substitution during initial execution, retry, replay and hook resume; require denial.
9. Verify payload encryption, key rotation, backup/restore and authenticated invocation endpoints.
10. Prove a PostgreSQL-target configuration cannot silently load Local World or create/write the local filesystem event store.
11. Record exact SDK/runtime versions, test commands, logs, results and known limitations before proposing any application integration.

## Stop conditions

- No supported Python World injection/selection API.
- Adapter requires undocumented/private internals without a version-pinned contract test.
- Any silent Local World/filesystem fallback.
- Lost/duplicated committed effects, cross-tenant access, replayed approval, or unauthenticated invocation.
- Missing payload encryption or inability to rotate/restore keys.
- Worker lifecycle cannot recover after process/database interruption.

Any stop condition means **keep the current workflow runtime unchanged**. A deliberate JS/TS runtime migration may be evaluated separately, with explicit API boundary, event compatibility, tenant-binding and migration acceptance tests.

## Release boundary

This matrix does not authorize a runtime flag, dependency change, Docker/Cloud Run/Cloud SQL resource, deployment manifest, production migration, secret handling, or cutover. Container image build and disposable-PostgreSQL CI success do not establish a PostgreSQL-backed durable workflow runtime.
