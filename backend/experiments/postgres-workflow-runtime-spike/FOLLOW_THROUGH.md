# Durable workflow / PostgreSQL runtime spike — follow-through

Status: **repository inspection completed; no adapter or runtime migration implemented; no local PostgreSQL integration test run in this spike.** This is a non-runtime engineering note only.

Inspected source revision: `503191d6f31401f7e11281c19e82097f04a9ab13`.

## 1. Existing Python runtime behavior (verified in repository)

- Dependency: `vercel-workflow>=0.13.2,<0.14` (Python beta SDK); entrypoint `app.durable_engine:wf`.
- `app.durable_engine.serve_local_queue_forever()` selects `WORKFLOW_TARGET_WORLD`; absent that variable it chooses `vercel` only when `VERCEL_DEPLOYMENT_ID` exists, otherwise `local`.
- That function starts the embedded queue only for target `local`. Any other target returns without starting the local queue.
- **Important distinction:** this function does not install or select a Postgres World. It is only the local queue lifecycle hook. Setting `WORKFLOW_TARGET_WORLD=postgres` would skip this local queue startup, but this source does not prove that the Python SDK loaded a PostgreSQL World. Likewise, a container without Vercel deployment identity defaults to the local World unless a supported World-selection mechanism is separately configured.
- Local workflow event data uses `WORKFLOW_LOCAL_DATA_DIR`, defaulting to a temp-directory path. The app's SQLAlchemy PostgreSQL database stores application/durable-run tenant records, but that does not by itself move SDK event history or queue state into PostgreSQL.
- The app deliberately holds the embedded local queue in an app-lifetime task; entering it in a request task was already found to terminate the consumer with the request. This lifecycle must not be copied into a multi-worker production container without an explicit worker topology.

## 2. Existing tests inspected (do not duplicate blindly)

| Concern | Existing evidence in repository | Remaining proof |
|---|---|---|
| Durable replay and process restart | `backend/tests/test_durable_engine.py` documents real SDK local-world runs, SIGKILL/restart replay, approval-hook parking/resume and no repeated side effects | Repeat the same suite against a supported PostgreSQL World and fresh worker process |
| Tenant binding across replay | Durable engine loads the `durable_runs` row by run ID and derives tenant from that row; test `test_tenant_isolation_across_replay` asserts tenant B sees only B's report data | Repeat after queue redelivery, worker restart, and build-version transition on Postgres World |
| Tenant identity boundaries | `backend/tests/test_tenant_identity_profiles_api.py` checks membership scoping, cross-tenant denial, admin authorization, audit reason and versioning | CI is the current verification; do not create another near-duplicate test |
| Business/ERP tenant boundaries | `backend/tests/test_business_tenant_boundaries.py` covers foreign IDs, side-effect prevention and workspace scoping | Review only when a concrete uncovered resource or operation is identified |
| ERP-to-delivery readiness | `backend/tests/test_customer_orders_acceptance.py` covers delivery orders, second-unit quantities, conversion/issue stock effects, cancellation, feature switch, entitlement proposal and switch-off between create/convert | Confirm full backend regression result on this exact head; no live ERP/delivery claim |
| WhatsApp allowances and trial | `backend/tests/test_whatsapp_billing.py` asserts service 300/1000/2000, offers 10/30/60, top-up 100, EGP 49,000 minor units, SAR 3,000 minor units, and 14-day default | CI exact-head backend job still running at inspection time |
 
## 3. Mandatory no-fallback / compatibility gates before any container cutover

A future adapter or runtime migration must fail closed. A non-local value in `WORKFLOW_TARGET_WORLD` is **not** evidence of a configured non-local World. Before any cutover:

1. Resolve the exact supported Python SDK API/version for World injection/selection. Do not rely on private internals unless explicitly version-pinned, contract-tested and accepted as a temporary adapter.
2. At startup, assert the selected World implementation and backend identity. If the requested target is PostgreSQL but the loaded World is Local, abort startup. Never silently fall back to local filesystem event storage.
3. Assert that production container configuration cannot select Local World and cannot create or write `WORKFLOW_LOCAL_DATA_DIR`; test filesystem permissions and assert no local event-store artifacts are created.
4. Implement every World contract operation required by the pinned SDK: durable run/event persistence, step completion/replay, hooks, queue publish/consume, cancellation, retries, idempotency and worker registration.
5. Run two independent worker processes against one disposable PostgreSQL database. Kill a worker after committed steps; prove another worker resumes from the persisted event log without repeating completed side effects.
6. Exercise queue visibility/lease expiry, duplicate delivery, concurrent consumers, graceful shutdown, database disconnect/reconnect and restart recovery. Verify no lost work and no duplicate committed effects.
7. Prove tenant identity is loaded only from the persisted durable-run row on every initial execution, retry, replay and hook resume. Include cross-tenant run-ID substitution attempts.
8. Prove approval-hook token one-use semantics and audit atomicity survive restart and duplicate delivery.
9. Pin deployment/build identity for active runs; define compatibility/drain policy before old workers or workflow code are removed.
10. Configure encryption for persisted workflow inputs, outputs and event payloads; test key rotation, restore and failure behavior. Do not assume PostgreSQL disk encryption protects application-level workflow payloads.
11. Authenticate workflow invocation and worker/control endpoints; verify authorization and tenant scope. No public route or auth bypass.
12. Run backup/restore and migration rollback on disposable data; document retention, observability and operational recovery.

## 4. Architecture decision

**Keep current Vercel-managed workflow runtime unchanged until the compatibility gates pass.** The existing backend container build and authenticated API smoke are useful app-container checks, not proof of a PostgreSQL-backed workflow runtime. No production environment toggle, adapter, lockfile, Dockerfile, migration, cloud resource or deployment manifest is added by this note.

If the Python SDK cannot support the required World contract through a stable supported interface, evaluate a controlled migration of workflow execution to the official JS/TS Postgres World runtime, with explicit API/worker boundary, event compatibility and tenant-binding acceptance tests. Do not build a fragile shim around unverified private APIs.

## 5. Verification state

- Repository source inspection: **DONE** (source references above).
- Existing test coverage mapping: **DONE** (inspection only).
- New Python/Postgres adapter: **NOT IMPLEMENTED**.
- PostgreSQL World contract integration: **NOT RUN**.
- Worker kill/recovery and queue redelivery on PostgreSQL: **NOT RUN**.
- Tenant replay on PostgreSQL World: **NOT RUN**.
- Payload encryption/key rotation: **NOT RUN**.
- Local-filesystem fallback rejection test in a container configured for PostgreSQL: **NOT RUN**.
- Managed PostgreSQL, Cloud Run, migrations, live runtime-config: **NOT RUN**.
- No credentials, secrets, paid resources or production changes used.
