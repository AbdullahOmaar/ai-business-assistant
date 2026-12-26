# EXEC-PULSE-20261226-0148B — TEN-01 / LKG / deployment-identity acceptance audit

**Purpose:** bounded repository/CI evidence batch on PR #568. This is not live acceptance or authorization to publish, deploy, merge, mark Ready, change providers, or touch a persistent database.

## 1. Written check and plan (pre-write baseline)

- Repository: `AbdullahOmaar/ai-business-assistant`.
- PR #568: OPEN / DRAFT / UNMERGED; branch `aiba/plat-02-trial-01`.
- Exact baseline SHA: `3cbf778963a540e01edc24969d910e9b6765b861`.
- Verify [run 51866624872](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51866624872): COMPLETED / SUCCESS, 13/13 jobs, including `backend-accounting`, `authenticated-api-smoke`, `secrets-scan`, and `all-checks-passed`.
- Exact-SHA check-runs: [all-checks-passed](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51866624872/job/160355484968) SUCCESS; [Cloudflare Pages](https://github.com/AbdullahOmaar/ai-business-assistant/runs/160353850945) FAILURE; GitGuardian Security Checks SUCCESS, **48 commits scanned without uncovering secrets**.
- Exact-SHA combined status: Semaphore push Pipeline FAILURE; provider failing task/root cause is not exposed in GitHub status metadata.
- PR #563 remains OPEN / DRAFT / UNMERGED at frozen SHA `365e04dd1816a285bc2064d145c51d02e687231a`; this batch does not modify it.

### Selected checks

1. Inventory existing TEN-01 synthetic tenant regressions and preserve the boundary between CI proof and live A/B.
2. Audit API and Web LKG requirements independently against `docs/ROLLBACK_RUNBOOK.md`; missing evidence remains NOT VERIFIED AS LKG.
3. Separate repository/CI exact-origin CSP/CORS evidence from provider-correlated deployment identity and published-header proof.
4. Add a backend CI contract test for the LKG boundary, named TEN-01 test inventory, evidence status separation, and approved commercial constants.
5. Commit the ledger and test together in one ordinary fast-forward commit on this branch; then inspect Verify/check-runs on the resulting exact SHA. No further writes while that Verify is pending.

### Stop conditions

No live sessions or customer data; no live endpoint probes without authorized read-only access; no Cloudflare/Semaphore retry, redeploy, provider setting change, or SSO/quota bypass. No migration is added. Existing approved migration-bearing CI jobs remain confined to disposable GitHub Actions PostgreSQL services. No payment, merge, Ready, publish, deploy, manual redeploy, force push, main write, deletion, secret/credential exposure, or new project/chat.

## 2. TEN-01 — automated synthetic isolation coverage

**PASS for the named repository/CI test slice only; live deployed Tenant A/B remains NOT RUN.**

`backend/tests/test_business_tenant_boundaries.py` contains:

- `test_synthetic_tenant_a_and_b_cannot_cross_read_or_mutate`: two isolated synthetic principals/workspaces; each tenant's own workspace/customer is accessible, while cross-tenant workspace/customer reads and customer PATCH attempts are denied in both directions.
- `test_owner_cannot_read_or_mutate_foreign_resource_ids_without_side_effects`: foreign customer/product/invoice IDs are denied; tenant rows and audit events are compared before/after; owner-positive access is checked.
- `test_invoice_rejects_customer_and_product_ids_from_another_business`: foreign customer/product references are rejected during invoice creation.
- `test_owner_cannot_cross_read_foreign_customer_statement_reports_or_purchase_orders`: additional tenant-scoped statement/report/purchase-order boundaries.
- The same module contains non-member, role-boundary, audit, and sensitive-route regressions.

Exact baseline backend job [160353846184](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51866624872/job/160353846184) completed SUCCESS: **1,742 passed, 2 skipped, 56 warnings**. Authenticated smoke [160353846194](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51866624872/job/160353846194) completed SUCCESS and logged two synthetic identities/workspaces, bidirectional cross-tenant workspace denial, exact-origin CORS positive preflight/GET, lookalike-origin rejection, and invoice/audit isolation checks. Its test data was confined to disposable CI PostgreSQL.

**Limitation:** that smoke also logged `isolated_demo_seed_failed` at `environment_validation`, reason `database_url_target_mismatch`; Demo sessions remained disabled. CI synthetic tests do not prove deployed Demo provisioning, live sign-in, or browser-session Tenant A/B acceptance.

## 3. Exact-origin CSP/CORS and deployment identity

| Evidence layer | API | Web | Verdict |
|---|---|---|---|
| Shared policy `backend/app/origin-policy.json` | Enumerated HTTPS API origins | Enumerated HTTPS Web/static connect-src origins | Repository evidence |
| API CORS implementation/tests | Exact-origin allow; unlisted/lookalike/wildcard rejection; fail-closed deployment mode | N/A | Repository/CI evidence |
| Static CSP test | Shared exact allowlist is comparison source | Vercel + Cloudflare static `connect-src` checked by `frontend/scripts/runtime-config-env.spec.mjs` | Repository/CI evidence |
| Authenticated smoke | Positive exact-origin preflight/GET and lookalike-origin rejection | CI candidate only | CI evidence; not published headers |
| Provider deployment ID + immutable URL + full 40-character SHA | NOT VERIFIED | NOT VERIFIED | No provider-correlated identity |
| Live runtime fingerprint | `/health`, `/readyz`, `/version.commit` against intended deployment NOT VERIFIED | Canonical HTTP 200 + served build fingerprint against intended deployment NOT VERIFIED | NOT VERIFIED |
| Effective published CSP | N/A | Actual deployed response CSP `connect-src` NOT VERIFIED | NOT VERIFIED |
| Deployed positive/negative CORS probes | NOT RUN | N/A | NOT RUN |

### Exact-head provider status

- Cloudflare Pages check [160353850945](https://github.com/AbdullahOmaar/ai-business-assistant/runs/160353850945) is attached to exact SHA `3cbf778963a540e01edc24969d910e9b6765b861`; GitHub reports **Build failed**. Provider build-step logs, first failing command, and exit code are not in the check result. Root cause **UNKNOWN**; no retry or settings change.
- GitGuardian Security Checks on the same SHA: **SUCCESS**, 48 commits scanned without uncovering secrets.
- Semaphore on the same SHA: **FAILURE**; failing provider task/step is not exposed. Root cause **UNKNOWN**; no retry.
- No Vercel check-run or provider-correlated API/Web deployment identity is established by the exact-SHA check-runs/status inspected here. Provider IDs, immutable URLs, full SHAs, and served fingerprints remain **NOT VERIFIED**.

Passing repository/CI policy tests does not mean published CSP/CORS headers were observed. A successful CI smoke does not mean a provider deployment is running that SHA.

## 4. API and Web LKG audit — independently NOT VERIFIED

Controlling criteria: “Known-good deployment (LKG) selection and evidence contract” in `docs/ROLLBACK_RUNBOOK.md`. API and Web require separate records.

| Required evidence | API | Web |
|---|---|---|
| Provider deployment ID | NOT VERIFIED | NOT VERIFIED |
| Immutable canonical URL | NOT VERIFIED | NOT VERIFIED |
| Surface, environment, branch | NOT VERIFIED | NOT VERIFIED |
| Full 40-character source SHA | NOT VERIFIED | NOT VERIFIED |
| Successful terminal provider deployment status | NOT VERIFIED | NOT VERIFIED |
| Prior Owner acceptance of that exact SHA on same surface/environment, with reference + timestamp | NOT VERIFIED | NOT VERIFIED |
| Runtime health/readiness/version matched to SHA | NOT VERIFIED | N/A |
| Canonical HTTP 200 + served build fingerprint matched to SHA | N/A | NOT VERIFIED |
| Compatibility + unresolved-incident review | NOT VERIFIED | NOT VERIFIED |
| Read-only confirmation exact recovery target remains available | NOT VERIFIED | NOT VERIFIED |
| LKG verdict | **NOT VERIFIED AS LKG** | **NOT VERIFIED AS LKG** |

A green Verify, recent deployment, provider “Ready” label, or version string alone is insufficient. Missing any required field means NOT VERIFIED AS LKG.

### Rollback decision/readiness record

- Incident/reason and affected surface: NOT PROVIDED.
- Current deployment ID/full SHA: NOT VERIFIED.
- Selected LKG deployment ID/full SHA: NOT VERIFIED.
- Evidence selected target satisfies all LKG criteria: NOT VERIFIED.
- Decision owner/timestamp and exact authorized recovery action: NOT PROVIDED.
- **Rollback: NOT AUTHORIZED / NOT RUN.** No provider rollback, redeploy, downgrade, restore, or provider setting change.

## 5. ACC and live acceptance — unchanged

**ACC remains exactly 0 PASS / 1 FAIL / 5 BLOCKED / 3 NOT RUN. Sprint 0 remains 0/10.** CI-only TEN-01 and origin-policy evidence do not promote the live acceptance aggregate.

- Authenticated 390×844: **NOT RUN**.
- Authenticated 1440×900: **NOT RUN**.
- Live Tenant A→B and B→A: **NOT RUN**.
- Published CSP/deployed exact-origin CORS: **NOT VERIFIED**.
- API LKG and Web LKG: **NOT VERIFIED AS LKG**.
- Rollback: **NOT RUN**.
- Cloudflare failure diagnosis: **FAIL / UNKNOWN**.
- Semaphore failure diagnosis: **FAIL / UNKNOWN**.
- Vercel provider-correlated API/Web identity: **NOT VERIFIED**.

## 6. Preserved product and execution invariants

- Trial: dynamic and admin-configured, default **14 days**, never 10.
- WhatsApp service caps: **300 / 1,000 / 2,000**.
- WhatsApp offer allowances: **10 / 30 / 60**.
- Prepaid top-up: **100 units = 490 EGP / 30 SAR**; marketing/offer messages remain prepaid and never unlimited.
- No price, checkout, payment, or commercial change is introduced.
- No secrets, credentials, cookies, tokens, database URLs, or runtime secret values are stored here.
- No persistent/shared/production database migration; no migration was added.
- PR #563 remains untouched and frozen at `365e04dd1816a285bc2064d145c51d02e687231a`.
- No merge, Ready, publish, deploy, manual redeploy, force push, main write, deletion, provider setting change, or new project/chat.

## 7. Checkpoint completion rule

This ledger records the pre-write exact-head evidence and intended checks. The resulting checkpoint commit SHA and its Verify/check-run conclusions must be read from GitHub after the commit; no predecessor-head result may be transferred to the new SHA. If Verify is pending, stop writes. If red, fix only the documented failure.
