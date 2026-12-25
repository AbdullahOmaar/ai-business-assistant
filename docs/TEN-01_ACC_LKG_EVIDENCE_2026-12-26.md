# EXEC-PULSE-20261226-0138B — exact-head deployment identity / origin, LKG, rollback and ACC checkpoint

**Superseding checkpoint for this evidence ledger.** This section supersedes the earlier “fresh Verify required” status below; earlier SHA-specific entries are retained as historical evidence and must not be re-used as current-head evidence.

## Control-plane and exact-head Verify

- Repository: `AbdullahOmaar/ai-business-assistant`.
- PR #568: **OPEN / DRAFT / UNMERGED**, branch `aiba/plat-02-trial-01`; exact pre-batch head `f814fb67cdae41d83df9f7c27864cfcb6de394e7`.
- Verify run [51865327092](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51865327092): **COMPLETED / SUCCESS — 13/13 jobs**, including `backend-accounting`, `authenticated-api-smoke`, `secrets-scan`, and `all-checks-passed`. This result applies to `f814fb67cdae41d83df9f7c27864cfcb6de394e7` only.
- Backend regression job [160349769479](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51865327092/job/160349769479): **1,742 passed, 2 skipped, 56 warnings**.
- Frontend unit job [160349769241](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51865327092/job/160349769241): **1,035 passed**. The job runs `node --experimental-strip-types --test src/app/*.spec.ts scripts/*.spec.mjs`, which includes `scripts/runtime-config-env.spec.mjs`.
- Authenticated API smoke job [160349769340](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51865327092/job/160349769340): terminal result **PASS**. Its summary records exact candidate API SHA/readiness, unauthenticated denial, two synthetic identities/workspaces, bidirectional cross-tenant workspace denial, exact-origin CORS positive preflight/GET and lookalike-origin rejection, EGP draft create/edit/reload, invoice audit events, and cross-tenant invoice/workspace/audit denial.
- **Important Demo-bootstrap limitation:** the same smoke log records `isolated_demo_seed_failed` with stage `environment_validation`, reason `database_url_target_mismatch`; the application consequently kept Demo sessions disabled. The smoke's synthetic CI identity/workspace checks are not proof that a deployed isolated Demo is provisioned or safe for sign-in. No live demo session was created.
- Migration-bearing CI steps used disposable GitHub Actions PostgreSQL service containers only. No persistent/shared/production database was migrated.

## (a) Deployment identity + exact-origin CSP/CORS evidence closure

**Disposition: REPOSITORY + CI POLICY EVIDENCE CLOSED; DEPLOYED IDENTITY / PUBLISHED-HEADER ACCEPTANCE STILL BLOCKED.**

### Source and CI evidence

- Shared policy: `backend/app/origin-policy.json`. Demo/Preview API and Web entries are individually enumerated HTTPS origins; `connectSrcStatic` entries are individually enumerated HTTPS origins. No wildcard entry is present.
- API CORS implementation: `backend/app/cors.py`. It rejects wildcard and non-exact origins, requires HTTPS for non-local origins, requires an explicit deployment mode in deployed Preview/Production contexts, and limits Demo CORS to the shared exact Web-origin list. Production requires one exact custom Web origin.
- Backend policy tests: `backend/tests/test_cors_origin_policy.py`. They exercise exact-origin preflight and GET allow responses, unlisted/lookalike negative controls, wildcard policy rejection, exact custom Production origin validation, and fail-closed behavior when Production mode is missing. The full backend regression suite passed on the exact SHA above.
- Frontend policy/CSP tests: `frontend/scripts/runtime-config-env.spec.mjs`. They compare Vercel and Cloudflare static `connect-src` values against the same shared exact allowlist, require exact HTTPS origins, and reject wildcard/unlisted/lookalike/path/query/credential-bearing origins. The full frontend suite (which includes `scripts/*.spec.mjs`) passed 1,035/1,035 on the exact SHA above.
- Read-only deployed acceptance procedure: `docs/DEPLOYMENT_IDENTITY_ACCEPTANCE.md`. It defines provider SHA/URL correlation, API GET checks (`/health`, `/readyz`, `/version`), Web runtime-config/build identity, and positive/negative deployed CORS checks without credentials or mutation.

### Boundary: not deployed acceptance

- Provider-correlated deployment ID + immutable URL + full 40-character SHA for both surfaces: **NOT VERIFIED**.
- Cloudflare Pages: **FAILED** (reported for this checkpoint); provider log/root cause remains **UNKNOWN**. No retry, redeploy, or settings change.
- Semaphore: **FAILURE** (last reported status); provider task/log root cause remains **UNKNOWN**. No retry or settings change.
- Effective deployed CSP response headers and browser-enforced `connect-src`: **NOT VERIFIED**.
- Live API CORS positive and negative probes against the deployed candidate: **NOT RUN**.
- Live API `/health`, `/readyz`, `/version` identity correlated to a provider deployment: **NOT VERIFIED**.
- Web canonical HTTP 200 + served build fingerprint correlated to the same intended release: **NOT VERIFIED**.
- The CI smoke's readiness result is CI-only and does not override the Demo bootstrap failure or prove deployed identity.

**Conclusion:** exact-origin policy and source-level CSP/CORS consistency are covered by passing exact-head CI. The deployed identity and published CSP/CORS acceptance rows remain BLOCKED/NOT VERIFIED. No wildcard or broader origin was added.

## (b) API/Web LKG and rollback readiness audit — template/readiness only

Canonical criteria: `docs/ROLLBACK_RUNBOOK.md`, section “Known-good deployment (LKG) selection and evidence contract”; rollback is independently evaluated per surface.

| Required evidence | API | Web |
|---|---|---|
| Provider deployment ID | NOT VERIFIED | NOT VERIFIED |
| Immutable canonical deployment URL | NOT VERIFIED | NOT VERIFIED |
| Surface / environment / branch | NOT VERIFIED | NOT VERIFIED |
| Full 40-character source SHA | NOT VERIFIED | NOT VERIFIED |
| Successful terminal provider deployment status | NOT VERIFIED | NOT VERIFIED |
| Prior Owner acceptance of that exact SHA on same surface/environment (reference + timestamp) | NOT VERIFIED | NOT VERIFIED |
| Live runtime identity / health / readiness / version | NOT VERIFIED | N/A |
| Canonical HTTP 200 + served build fingerprint matching full SHA | N/A | NOT VERIFIED |
| Compatibility / unresolved-incident review | NOT VERIFIED | NOT VERIFIED |
| Read-only confirmation exact recovery target is still available | NOT VERIFIED | NOT VERIFIED |
| LKG verdict | **NOT VERIFIED AS LKG** | **NOT VERIFIED AS LKG** |

A green Verify run, a provider “Ready” label, a recent deployment, or a version string alone does not qualify an LKG. The exact full SHA must have prior Owner acceptance on the same surface/environment and all applicable runtime, compatibility, and recovery-target evidence must be present. Neither surface meets that standard at this checkpoint.

**Rollback readiness:** the existing runbook's decision/audit template remains the required record. No incident decision naming a surface and exact target was supplied; no LKG is qualified; no explicit rollback authorization exists. **Rollback NOT AUTHORIZED / NOT RUN.** No provider state change, rollback, redeploy, Alembic downgrade, database restore, or provider settings change was attempted. If future evidence is incomplete or identity/compatibility is ambiguous, stop.

## (c) ACC ledger update

**Aggregate remains: 0 PASS / 1 FAIL / 5 BLOCKED / 3 NOT RUN. Sprint 0 remains 0/10.** The exact-head CI results add evidence to the CI-only rows; they do not promote live acceptance.

| Acceptance row | Status at this checkpoint | Evidence / boundary |
|---|---|---|
| TEN-01 automated synthetic tenant-isolation coverage | **PASS — CI slice only** | Exact-head backend regression + authenticated PostgreSQL smoke on `f814fb67cdae41d83df9f7c27864cfcb6de394e7`; synthetic identities/workspaces and bidirectional cross-tenant denial. Not live deployed A/B. |
| Exact-origin CORS policy and static CSP consistency | **PASS — repository/CI only** | Shared exact-origin policy, backend positive/negative CORS tests, frontend Vercel/Cloudflare CSP comparison; exact-head Verify green. Published headers remain unverified. |
| Deployment identity (API + Web) | **BLOCKED / NOT VERIFIED** | No provider-correlated immutable deployment IDs/URLs/full SHAs and matching live fingerprints for both surfaces. |
| Authenticated visual acceptance 390×844 | **NOT RUN** | No authenticated isolated Demo session or qualifying deployment identity. |
| Authenticated visual acceptance 1440×900 | **NOT RUN** | Same missing prerequisites; no matching same-deployment capture. |
| Live Tenant A→B and B→A acceptance | **NOT RUN** | Demo bootstrap reports `database_url_target_mismatch`; Demo sessions remain disabled. |
| Published CSP / deployed exact-origin CORS | **NOT VERIFIED** | Source and CI pass only; protected deployed response headers/browser behavior not inspected. |
| API LKG | **NOT VERIFIED** | Required immutable identity, prior owner acceptance, runtime evidence, compatibility and recovery target incomplete. |
| Web LKG | **NOT VERIFIED** | Required immutable identity, prior owner acceptance, live fingerprint, compatibility and recovery target incomplete. |
| Rollback | **NOT RUN** | No qualified LKG or explicit Owner authorization for exact surface/target. |
| Cloudflare Pages failure diagnosis | **FAIL / UNKNOWN** | Build failed; provider logs and first failing command/exit code unavailable. |
| Semaphore failure diagnosis | **FAIL / UNKNOWN** | Provider task/log root cause unavailable. |

The ledger's aggregate is intentionally retained exactly as directed: CI-only PASS rows do not change the aggregate while live deployment/visual/tenant/LKG acceptance is absent.

## Non-actions and preserved invariants

- Authenticated live Tenant A/B probes: **NOT RUN**. Authenticated 390×844 and 1440×900 captures: **NOT RUN**.
- No payment, sign-in, public demo session, provider write, settings change, deploy, publish, merge, Ready transition, main write, force push, new branch/project, secret/credential exposure, or persistent database migration.
- #563 remains OPEN / DRAFT / UNMERGED at frozen head `365e04dd1816a285bc2064d145c51d02e687231a`; untouched.
- Trial remains dynamically admin-configured, default **14 days**, never 10.
- WhatsApp service caps remain **300 / 1,000 / 2,000**; offer allowances **10 / 30 / 60**; prepaid top-up **100 units = 490 EGP / 30 SAR**. Marketing/offer messages remain prepaid and never unlimited.
- No Cloudflare/Semaphore retry or settings change; causes remain UNKNOWN pending Owner read-only logs.

---

# TEN-01 / ACC / API-Web LKG and rollback evidence — 2026-12-26

**Scope:** PR #568 documentation/evidence batch only. This record closes the automated synthetic tenant-isolation coverage slice (TEN-01) on the checked candidate while keeping all deployed/live acceptance gates separate. It does not authorize merge, Ready, deployment, provider changes, persistent-database migration, rollback, or production data access.

## 1. Exact-head CI evidence (pre-batch baseline)

- Repository: `AbdullahOmaar/ai-business-assistant`
- PR: #568 — Open / Draft / Unmerged at verification time.
- Branch: `aiba/plat-02-trial-01`
- Exact tested head: `382a584a1ccac593ae9eeb949b6ae0a90f87275e`
- Verify run: [51864122483](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51864122483) — COMPLETED / SUCCESS.
- All 13 jobs completed SUCCESS, including `backend-accounting`, `authenticated-api-smoke`, `secrets-scan`, and `all-checks-passed`. No skipped or pending job was reported in the run's 13-job result.
- Backend full regression: **1,742 passed, 2 skipped, 56 warnings**; source log: backend-accounting job `160345780642`.
- Authenticated API smoke: job `160345780757`, SUCCESS. Its terminal log line explicitly records: exact candidate API SHA; readiness; unauthenticated denial; two isolated identities/workspaces; bidirectional cross-tenant workspace denial; exact-origin CORS positive preflight/GET and lookalike-origin rejection; EGP draft create/edit/reload; invoice audit events; cross-tenant invoice/workspace/audit denial.
- The smoke job applied the candidate migration chain only to its disposable GitHub Actions PostgreSQL service. No persistent/shared/production database was migrated in this batch.
- GitHub Combined Status separately reports Semaphore push Pipeline FAILURE. It is not the required GitHub Verify aggregate. GitGuardian PASS and Cloudflare Pages FAILURE / Build failed with cause UNKNOWN were independently reported for this head by Rifaat; provider-side logs/root cause are not established in this record.

**Important:** the run above proves the exact pre-batch SHA only. It must not be transferred to the later documentation checkpoint SHA. A fresh Verify run is required on the final batch head.

## 2. TEN-01 — synthetic tenant-isolation coverage closure

**Disposition: CLOSED for automated source/test/CI coverage on the candidate; NOT CLOSED for live deployed tenant acceptance.**

Evidence already present in the candidate source:

| Coverage | Existing test / evidence | What it proves |
|---|---|---|
| Two synthetic tenants in both directions | `backend/tests/test_business_tenant_boundaries.py::test_synthetic_tenant_a_and_b_cannot_cross_read_or_mutate` | Separate synthetic principals create separate workspaces and customers; each tenant is denied reads and PATCH attempts against the other's workspace/customer; each owner can still read its own customer afterwards. |
| Foreign customer/product/invoice IDs | `test_owner_cannot_read_or_mutate_foreign_resource_ids_without_side_effects` in the same module | Tenant A owner cannot GET/PATCH/DELETE Tenant B customer/product or GET/PATCH/VOID Tenant B invoice through Tenant A's route. Denials preserve every persisted business-scoped row and audit count; Tenant B owner-positive reads and invoice/line snapshots remain unchanged. |
| Foreign references during invoice creation | `test_invoice_rejects_customer_and_product_ids_from_another_business` | Foreign customer/product IDs cannot be used to construct a tenant's invoice. |
| Sensitive reports, customer statement, purchase orders | `test_owner_cannot_cross_read_foreign_customer_statement_reports_or_purchase_orders` | Foreign customer statement and purchase-order operations are denied without persisted-row/audit side effects; reports and list results remain workspace-scoped, with owner-positive controls. |
| Non-member sensitive routes and role boundaries | `test_nonmember_cannot_access_remaining_sensitive_route_inventory_without_side_effects`; `test_staff_owner_only_route_matrix_and_allowed_read_reports` | Non-member denials and STAFF/OWNER authorization boundaries across the enumerated sensitive route inventory. |
| Authenticated PostgreSQL smoke | Verify run `51864122483`, job `160345780757` | Two isolated synthetic identities/workspaces; bidirectional workspace denial; cross-tenant invoice/workspace/audit denial; authenticated safe draft workflow and audit evidence on exact candidate SHA. |

No application code or migration was changed for TEN-01 in this documentation batch: the required automated coverage already existed and passed on the pre-batch exact head. This is an evidence-based closure of the **CI coverage slice**, not proof that every route in the complete route × role × tenant inventory has live coverage.

### Live tenant acceptance remains open

- Deployed authenticated Tenant A→B and Tenant B→A read/list/detail/export/mutation probes: **NOT RUN**.
- Live owner-positive controls and cache/session-refresh isolation on the deployed candidate: **NOT RUN**.
- Authenticated Preview access past normal SSO and immutable deployment identity: **BLOCKED / NOT VERIFIED**.
- Do not mark overall live tenant acceptance PASS from SQLite/PostgreSQL CI fixtures or a CI smoke job.

## 3. ACC evidence ledger

The aggregate ACC disposition remains **0 PASS / 1 FAIL / 5 BLOCKED / 3 NOT RUN**. TEN-01 adds a verified CI sub-result but does not promote any live acceptance row or change the aggregate.

| Evidence row | Current status | Evidence / reason |
|---|---|---|
| TEN-01 automated synthetic tenant isolation | **PASS — CI slice only** | Existing tenant boundary tests and exact-head authenticated PostgreSQL smoke passed on `382a584a1ccac593ae9eeb949b6ae0a90f87275e`; details in §2. |
| Authenticated 390×844 visual acceptance | **NOT RUN** | No genuine authenticated live screenshot/artifact on the candidate deployment. |
| Authenticated 1440×900 visual acceptance | **NOT RUN** | No genuine authenticated live screenshot/artifact on the same deployment identity as mobile. |
| Live Tenant A→B / B→A | **NOT RUN** | No authenticated deployed sessions or provider-correlated candidate runtime identity. |
| Published CSP / exact-origin CORS | **NOT VERIFIED LIVE** | CI policy and smoke checks pass; effective deployed headers/browser behavior not independently read on the protected Preview. |
| API LKG | **NOT VERIFIED** | No qualifying deployment ID + immutable URL + full SHA + prior owner acceptance + live health/readiness/version + compatibility + recovery-target evidence set. |
| Web LKG | **NOT VERIFIED** | No qualifying deployment ID + immutable URL + full SHA + prior owner acceptance + live HTTP/build fingerprint + compatibility + recovery-target evidence set. |
| Rollback readiness / execution | **NOT AUTHORIZED / NOT RUN** | No owner decision naming surface and exact target; no rollback or recovery action attempted. |
| Cloudflare Pages failure root cause | **FAIL / UNKNOWN** | Pages reports Build failed; first failing step, command, exit code and provider log remain unavailable. |

CI PASS is not deployed PASS. The separate Cloudflare Pages failure and Semaphore push failure remain visible; neither is hidden by green Verify.

## 4. API/Web LKG audit template — read-only

The canonical rules are in `docs/ROLLBACK_RUNBOOK.md` (“Known-good deployment (LKG) selection and evidence contract”) and `docs/PR563_LIVE_ACCEPTANCE_EXECUTION_CHECKLIST.md` §D/G/J. Apply independently to API and Web; do not infer one surface from the other.

| Required field | API | Web |
|---|---|---|
| Provider deployment ID | NOT VERIFIED | NOT VERIFIED |
| Immutable canonical deployment URL | NOT VERIFIED | NOT VERIFIED |
| Surface + environment + branch | NOT VERIFIED | NOT VERIFIED |
| Full 40-character source SHA | NOT VERIFIED | NOT VERIFIED |
| Successful terminal provider status | NOT VERIFIED | NOT VERIFIED |
| Prior Owner acceptance of exact SHA on same surface/environment (reference + timestamp) | NOT VERIFIED | NOT VERIFIED |
| Live runtime identity: `/version.commit` + `/health` + `/readyz` | NOT VERIFIED | N/A |
| Live canonical HTTP 200 + served build fingerprint matching full SHA | N/A | NOT VERIFIED |
| Compatibility / unresolved-incident review | NOT VERIFIED | NOT VERIFIED |
| Read-only confirmation exact recovery target remains available | NOT VERIFIED | NOT VERIFIED |
| LKG verdict | **NOT VERIFIED AS LKG** | **NOT VERIFIED AS LKG** |

A deployment qualifies only when every applicable row is independently evidenced. A green Verify, a recent deployment, a provider “Ready” label, or a version string alone is insufficient. Do not nominate the current PR head as an LKG merely because its CI is green.

## 5. Rollback decision and audit template — not executed

Fill this record only after a separate explicit Owner decision. This evidence template is not permission to perform a provider write.

| Field | Required value |
|---|---|
| Incident / reason / observed failure | [record evidence and timestamp] |
| Affected surface(s) | API / Web / both |
| Current deployment ID + immutable URL + full SHA | [read-only observed values] |
| Selected LKG deployment ID + immutable URL + full SHA | [must pass all LKG criteria in §4] |
| Compatibility assessment | [schema/API/client compatibility; no downgrade assumption] |
| Decision owner + timestamp | [explicit decision] |
| Exact authorized action and scope | [named surface and exact target only] |
| Before-action evidence | [identity, health/fingerprint, incident evidence] |
| After-action evidence | [same-surface identity, API health/readiness/version or Web HTTP/build fingerprint] |
| Result / operator / timestamp / artifact links | [observed result only] |

**Hard stops:** no rollback without explicit Owner authorization naming the surface and exact target; no blind repeated rollback; no Alembic downgrade; no database restore as a code-rollback substitute; no provider settings changes. Schema remains forward-only/additive. If identity or compatibility is ambiguous, stop and use an approved fix-forward path instead.

## 6. Explicitly not verified / not performed

- Authenticated live screenshots at **390×844** and **1440×900**: NOT RUN.
- Live deployed Tenant A/B cross-tenant acceptance: NOT RUN.
- Published CSP/CORS inspection on the deployed candidate: NOT VERIFIED.
- API/Web LKG: NOT VERIFIED.
- Rollback rehearsal or execution: NOT AUTHORIZED / NOT RUN.
- Cloudflare Pages root cause: UNKNOWN.
- Semaphore push-pipeline root cause: UNKNOWN.
- No merge, Ready transition, manual deploy/publish, provider settings change, secret access, persistent-database migration, or rollback was performed.

## 7. Invariants preserved

- Trial remains dynamically admin-configured, default **14 days**, never 10.
- WhatsApp service caps remain **300 / 1,000 / 2,000**.
- WhatsApp offers remain **10 / 30 / 60**.
- Prepaid top-up remains **100 units = 490 EGP / 30 SAR**.
- Marketing/offer messages are never unlimited; no prices, payment flow, checkout, or money movement invented.
- #563 remains frozen at `365e04dd1816a285bc2064d145c51d02e687231a`, Open/Draft/Unmerged HOLD.
- #568 remains Draft/Open/Unmerged on `aiba/plat-02-trial-01`.

---
