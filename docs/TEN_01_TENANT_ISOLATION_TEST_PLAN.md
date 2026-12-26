# TEN-01 — tenant isolation acceptance plan

Status: test plan and synthetic regression coverage prepared on `aiba/plat-02-trial-01`.
Evidence boundary: repository tests against disposable local/CI fixtures only. This document does not authorize live sessions, live writes, deployment, or production-data access.

## Objective

Prove that an authenticated principal belonging to tenant A cannot enumerate, dereference, mutate, export, or infer tenant B's business-scoped records, and vice versa. Denials must be fail-closed and must not change either tenant's persisted rows or audit history.

## Fixture contract — synthetic only

- Use generated test principals such as `ten-01-owner-a` and `ten-01-owner-b`; they are not Firebase identities and must never be accepted by a deployed environment.
- Create two distinct workspaces and distinct customer/product/invoice marker records in an in-memory SQLite database or the disposable PostgreSQL service owned by the CI job.
- Prefix all fixture names with `TEN01 Synthetic`; use reserved `.invalid` domains if an email-shaped value is needed.
- Do not call Firebase Identity Toolkit, `POST /api/v1/demo/session`, `POST /api/v1/demo/seed`, or any provider API. Do not load credentials, runtime secrets, customer exports, or production database URLs.
- The focused test `backend/tests/test_tenant_isolation_synthetic_fixtures.py` writes only to an in-memory SQLite database and restores the app's prior session/principal hooks in `finally`.
- Broader route coverage remains in `test_route_role_tenant_matrix.py`, `test_extended_route_snapshot_matrix.py`, and `test_demo_seed.py`; these tests are complementary, not a substitute for deployed acceptance.

## Test matrix

| Actor | Target | Expected result | Data-integrity assertion |
|---|---|---|---|
| Tenant A owner | Tenant A customer list/detail | 200; only A markers | No cross-tenant rows |
| Tenant A owner | Tenant B list/detail | 403 | Snapshot of A and B unchanged |
| Tenant B owner | Tenant B customer list/detail | 200; only B markers | No cross-tenant rows |
| Tenant B owner | Tenant A list/detail | 403 | Snapshot of A and B unchanged |
| No principal | Either tenant | 401 | Snapshot of A and B unchanged |
| Non-member / STAFF / cross-tenant owner | Every registered route | Pinned status from route-role matrix | Full business-row and audit snapshot unchanged on denied requests |

## Required focused checks

Run from repository root:

```bash
cd backend
python -m pytest -q tests/test_tenant_isolation_synthetic_fixtures.py
python -m pytest -q tests/test_route_role_tenant_matrix.py tests/test_extended_route_snapshot_matrix.py tests/test_demo_seed.py
```

For CI PostgreSQL coverage, use only the workflow's disposable PostgreSQL service. Verify the job's exact source SHA before migrations; migration/schema-drift checks must never target a persistent, shared, production, or unidentified database.

## Acceptance criteria

- [ ] Two independently authenticated synthetic principals resolve to different tenant memberships.
- [ ] Each tenant's list/read responses contain only its own fixture IDs and marker text.
- [ ] Cross-tenant collection and object requests return the pinned authorization denial (403); unauthenticated requests return 401.
- [ ] Denied requests leave all business-scoped rows for both tenants byte-identical, including audit rows.
- [ ] Route registry equals the live business/platform route table; every new scoped route receives a role/tenant matrix row or a documented dedicated test.
- [ ] Demo bootstrap tests prove distinct identities, exact environment allowlists, idempotency, and no partial seed on failure without exposing credentials.
- [ ] Test output, artifacts, and screenshots contain no tokens, cookies, passwords, database URLs, customer data, or secret values.
- [ ] The focused tests pass on the exact candidate SHA; results are not transferred from a prior head.

## Explicitly out of scope

No deployed tenant login, synthetic Firebase session, demo session creation, live application write, data cleanup, provider configuration, manual deployment, schema migration execution outside ephemeral CI, or rollback. Passing repository tests is not live-demo acceptance and does not authorize public sessions.



## Additional bidirectional mutation-denial checks

The focused in-memory fixture also pins these controls in both directions:

| Actor | Attempt | Expected | Required postcondition |
|---|---|---|---|
| Tenant A owner | PATCH Tenant B workspace/customer | 403 | Full A+B snapshot unchanged |
| Tenant A owner | PATCH Tenant B customer ID through Tenant A route | 404 | Full A+B snapshot unchanged |
| Tenant B owner | PATCH Tenant A workspace/customer | 403 | Full A+B snapshot unchanged |
| Tenant B owner | PATCH Tenant A customer ID through Tenant B route | 404 | Full A+B snapshot unchanged |

The fixture asserts the snapshot after the full set of denied operations in each
direction. Owner-positive reads are repeated after denials to confirm each
tenant's original marker remains unchanged. These are synthetic CI checks,
not deployed A/B proof.
