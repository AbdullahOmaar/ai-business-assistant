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


---

## 8. EXEC-PULSE-20261226-0158 — Phase 1 published-origin / deployment-identity evidence gap

**Ordered item:** Sprint 1 Phase 1 — close the repository-to-published-environment evidence gap for exact-origin CSP/CORS and API/Web deployment identity. This is a read-only acceptance specification and evidence inventory, not a live PASS.

### Exact-head snapshot before this checkpoint

- PR #568 is OPEN / DRAFT / UNMERGED on `aiba/plat-02-trial-01`; inspected head: `5a1dc0334ea788ab43f77dbb4e4bb871e8aa6032`.
- Verify run [51867949571](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51867949571) is **IN PROGRESS** on that exact head. Latest observed job snapshot: 11 completed jobs SUCCESS; `backend-accounting` IN PROGRESS; `all-checks-passed` not yet present. This is NOT GREEN.
- Cloudflare Pages: FAILURE / “Build failed”; first failing provider step, command, exit code, and root cause remain **UNKNOWN** because provider logs are not available in the read-only GitHub evidence.
- GitGuardian: SUCCESS, 49 commits scanned, no secrets uncovered.
- Semaphore combined status: FAILURE; provider task/root cause UNKNOWN from available status metadata.
- No Vercel check-run or provider-correlated API/Web deployment identity was visible in the exact-head checks inspected.
- This snapshot is historical to `5a1dc0334ea788ab43f77dbb4e4bb871e8aa6032`; it must not be transferred to a subsequent head.

### Repository evidence — not published evidence

- `backend/app/origin-policy.json` enumerates exact HTTPS Demo/Preview API and Web origins and static `connect-src` origins.
- `backend/app/cors.py` uses exact-origin matching and fail-closed deployment-mode validation; wildcard and unlisted/lookalike origins are rejected.
- `frontend/vercel.json` and `frontend/public/_headers` carry static CSP policy; the frontend unit test compares their `connect-src` sets against the shared policy.
- Backend origin-policy tests and authenticated CI smoke exercise positive exact-origin CORS and negative lookalike-origin behavior in CI.
- None of these repository/CI facts proves which provider deployment is currently served or what headers it publishes.

### Live acceptance record — separate API and Web rows required

For **each** API and Web surface, collect all fields below from the existing read-only provider deployment view and matching public GET responses. Keep the full SHA and immutable URL together; redact secrets and all credentials.

| Required field | API acceptance | Web acceptance |
|---|---|---|
| Provider project/service + deployment ID | Record exact values | Record exact values |
| Immutable canonical deployment URL | Record exact URL | Record exact URL |
| Environment + branch | Record exact values | Record exact values |
| Full 40-character source SHA | Must equal reviewed candidate SHA | Must equal the same reviewed candidate SHA |
| Provider terminal result | Must be successful/complete, not queued/building/failed | Must be successful/complete, not queued/building/failed |
| Runtime identity | `GET /version` commit equals first 12 chars of full SHA; record `version`, `environment`, `deploymentMode` | Canonical Web GET returns HTTP 200; served build-info commit equals first 12 chars of full SHA |
| Readiness | `GET /health` = 200/status ok and `GET /readyz` = 200/status ready | N/A |
| Runtime config | N/A | `GET /runtime-config.json`; API base is one exact policy-approved API origin; no secret values are recorded |
| Effective published CSP | N/A | Capture enforced response `Content-Security-Policy` from the actual canonical Web document; inspect actual `connect-src` |
| Published CORS positive control | Approved Web Origin GET/preflight returns exact byte-for-byte `Access-Control-Allow-Origin` | N/A |
| Published CORS negative control | Unlisted and lookalike origins receive no `Access-Control-Allow-Origin`; browser cannot read the response cross-origin | N/A |
| Evidence binding | Timestamp, request URL, HTTP status, provider deployment ID, full SHA, sanitized response/header excerpt | Same, plus viewport/browser metadata if a screenshot is later authorized |

### Exact-origin acceptance rule

- Compare the **effective enforced** published CSP `connect-src` against `'self'` plus the exact API aliases and static origins in `origin-policy.json`. No wildcard, suffix match, unlisted hostname, path, query, fragment, credentials, or broad scheme source is accepted.
- From the exact approved Web origin, test API preflight and GET. Require `Access-Control-Allow-Origin` to equal the request Origin byte-for-byte. Repeat with at least one unlisted origin and one lookalike origin; require the header to be absent. Record browser-enforced read denial for negative controls.
- Do not substitute static configuration inspection, GitHub CI, a provider bot comment, a branch URL, or a “Ready” badge for deployed headers/runtime identity.

### PASS / BLOCKED decision

**PASS for this Phase-1 item only if** both API and Web provider identities are bound to the same reviewed full SHA; both provider deployments have successful terminal results; API health/readiness/version and Web canonical HTTP 200/build fingerprint match that SHA; the actual published enforced CSP passes the exact-origin comparison; and deployed CORS positive and negative controls pass. Missing any field, SSO/quota restriction, unavailable provider logs, or inability to establish deployment-to-SHA identity means **BLOCKED / NOT VERIFIED**, not PASS. Do not promote ACC from this documentation or from repository/CI evidence.

### Owner-reserved blockers and safe unblocking

- **Cloudflare build diagnosis:** existing deployment build logs are not exposed in GitHub. Owner/operator must provide sanitized read-only logs for the already-existing failed deployment(s), including first failing step/command, exit code, build image/runtime, and relevant error excerpt. No retry or redeploy.
- **Vercel Preview identity:** Preview SSO/access and reported quota constraints prevent provider-correlated API/Web evidence. Owner/operator must supply read-only deployment details or an authorized read-only viewing session; do not bypass SSO or exhaust quota.
- **Live A/B and authenticated 390×844 / 1440×900:** remain separate owner-authorized live acceptance activities. This checkpoint does not create sessions, mutate tenants, or capture screenshots.

### Aggregate state preserved

- **ACC: 0 PASS / 1 FAIL / 5 BLOCKED / 3 NOT RUN.**
- **Sprint 0: 0/10.**
- Published CSP/deployed exact-origin CORS: **NOT VERIFIED**.
- API LKG and Web LKG: **NOT VERIFIED AS LKG**.
- Rollback: **NOT AUTHORIZED / NOT RUN**.
- Live Tenant A→B and B→A: **NOT RUN**.
- Authenticated 390×844 and 1440×900: **NOT RUN**.
- Commercial invariants unchanged: dynamic admin-configured 14-day trial (never 10); WhatsApp service caps 300 / 1,000 / 2,000; offers 10 / 30 / 60; prepaid top-up 100 = 490 EGP / 30 SAR; marketing/offer messages prepaid, never unlimited.
- No persistent/shared/production migration, secret/token exposure, provider write, deployment, manual redeploy, merge, Ready transition, main write, or deletion.


### CI follow-up — contract assertion correction

- Verify run [51867949571](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51867949571) later completed its backend job with **1 failed, 1,746 passed, 2 skipped, 56 warnings**. The sole failure was `test_acceptance_ledger_keeps_exact_head_ci_separate_from_live_acceptance`: it required the literal `Rollback: **NOT AUTHORIZED / NOT RUN**`, while the ledger expressed the same state with bold markup around the entire label. This was a documentation/contract-string mismatch, not a product/backend regression.
- Corrected the ledger to include the explicit required status phrase and clarified the procedure's wording for the effective enforced CSP response. The correction requires a fresh exact-head Verify; no result from `5a1dc0334ea788ab43f77dbb4e4bb871e8aa6032` or `541e40eac772d8baa59adc16494ebbd754c50c4d` is transferred.


---

## 9. EXEC-PULSE-20261226-0208 — exact-head red adjudication, CI-contract correction, provider build classification

### Exact-head Verify adjudication

- Candidate SHA: 3aca65e29e31c9f8cd6048c0eed53d515239b774; PR #568 remains OPEN / DRAFT / UNMERGED.
- Verify run [51868527511](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51868527511): **COMPLETED / FAILURE** on this exact SHA. 11 jobs SUCCESS; backend-accounting FAILURE; all-checks-passed FAILURE; zero pending jobs.
- Backend job [160359975535](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51868527511/job/160359975535): **1 failed, 1,746 passed, 2 skipped, 56 warnings**. Sole failure: test_exact_origin_and_read_only_deployment_acceptance_inventory_remains_present asserted the temporary historical text “backend-accounting IN PROGRESS” must remain in the ledger. The job log identifies this exact string assertion; no application/accounting test failed.
- Cloudflare Pages check-run 160359920284: **FAILURE**, summary “Build failed”. The GitHub check links to the existing provider dashboard, but the provider build log/first failing command is not exposed in GitHub. Root cause remains **UNKNOWN**.
- GitGuardian check-run 160359812349: **SUCCESS**, 51 commits scanned without uncovered secrets.
- Semaphore combined status: ci/semaphoreci/push: Pipeline **FAILURE**. Exact pipeline URL: https://abdullahomar.semaphoreci.com/workflows/0ee5104b-c263-4d42-94c0-079f4fe7a4ad?pipeline_id=db96ffbb-6870-434a-929a-4857f51aec0e. The Semaphore project page is not accessible through the read-only connector, so the failed block/job/command is **UNKNOWN**.

### Provider build configuration classification (repository evidence only)

- .semaphore/semaphore.yml defines one block, **Frontend regression and production build**, with one job, **Install, test, and build frontend**. Its commands are checkout, Node 22.19.0, cd frontend, npm ci, then npm run build. frontend/package.json defines that script as npm test && ng build. This identifies the intended Semaphore execution path, but does not identify which command failed; without provider task logs, do not classify it as an npm, test, or Angular-build failure.
- frontend/vercel.json explicitly sets buildCommand to node scripts/write-build-info.mjs && ng build, which differs from the package build script because it does not invoke npm test. It sets output directory dist/ai-business-assistant/browser.
- frontend/public/_headers is the tracked Cloudflare Pages response-header file, not a Pages build configuration. The inspected repository tree contains no tracked wrangler.toml or Cloudflare Pages build configuration specifying the provider's build command/root/output. The check-run failure summary provides no first failing command. Therefore the Cloudflare dual-build root cause cannot be derived from repository config alone; retain **UNKNOWN** until the owner/operator supplies sanitized read-only logs/config from the existing failed build. No retry/redeploy.
- Do not assume Cloudflare uses the Vercel command or package script unless the existing provider configuration/log confirms it.

### LKG / rollback proof audit

- docs/ROLLBACK_RUNBOOK.md defines five independent LKG gates: immutable provider identity, prior Owner acceptance of the same SHA on the same surface/environment, runtime identity/readiness, compatibility, and read-only recoverability. API and Web are selected independently.
- The runbook explicitly requires an incident/reason, current and target deployment IDs/full SHAs, evidence satisfying all five gates, decision owner/time, and exact authorized recovery action. Provider-side rollback is not authorized by acceptance-only work.
- docs/ROLLBACK_FORWARD_ONLY.md prohibits persistent down/reverse migrations, destructive restore-overwrite, and recovery against unidentified databases; it confines CI migration reproduction to disposable PostgreSQL and requires separate authorization for any persistent migration.
- No API or Web deployment meets the LKG evidence gates. **API LKG: NOT VERIFIED AS LKG; Web LKG: NOT VERIFIED AS LKG; rollback: NOT AUTHORIZED / NOT RUN.** This is a runbook/policy proof, not proof that an LKG exists.

### Corrective action and unchanged acceptance state

- Replace the stale assertion about a transient in-progress CI state with assertions against the terminal exact-head run and the stable acceptance boundaries. Preserve the earlier 11-success/1-in-progress observation as historical only.
- Add contract coverage for the Semaphore command path and the five LKG/forward-only rollback controls.
- ACC remains **0 PASS / 1 FAIL / 5 BLOCKED / 3 NOT RUN**; Sprint 0 remains **0/10**. Published CSP/CORS, API/Web LKG, live A/B, authenticated 390×844/1440×900 remain unverified/not run. No provider action, persistent migration, merge, Ready transition, deploy, main write, force push, or PR #563 change.
- Commercial invariants unchanged: dynamic admin-configured 14-day trial (never 10); WhatsApp service caps 300 / 1,000 / 2,000; offers 10 / 30 / 60; prepaid top-up 100 = 490 EGP / 30 SAR; marketing/offer messages prepaid, never unlimited.


---

## 10. EXEC-PULSE-20261226-0228 — exact-head CI revalidation and live-acceptance handoff

### Exact-head CI evidence (repository/CI layer only)

- PR #568 remains **OPEN / DRAFT / UNMERGED** on `aiba/plat-02-trial-01`; exact head: `cf7e5f12f164b20cb649d47eaeb41be6d97a8a71`.
- Verify run [51870741862](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51870741862) completed **SUCCESS, 13/13 jobs** on that exact full SHA. All selected jobs completed: `detect-changes`, `backend-accounting`, `frontend-unit-tests`, `release-chain`, `answer-eval`, `frontend-dependency-audit`, `project-knowledge`, `authenticated-api-smoke`, `frontend-production-build`, `backend-container`, `backend-dependency-audit`, `secrets-scan`, and `all-checks-passed`. Aggregate job [160368659044](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51870741862/job/160368659044) is SUCCESS.
- Backend regression job [160367158203](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51870741862/job/160367158203) completed SUCCESS. Authenticated smoke job [160367158291](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51870741862/job/160367158291) completed SUCCESS and logged exact candidate API SHA/readiness, unauthenticated denial, two isolated synthetic identities/workspaces, bidirectional cross-tenant workspace denial, exact-origin CORS positive preflight/GET and lookalike-origin rejection, invoice/audit checks, and cross-tenant denial.
- **Important CI limitation:** the authenticated smoke log also records `isolated_demo_seed_failed` at `environment_validation`, reason `database_url_target_mismatch`; Demo sessions remained disabled. The smoke's synthetic CI assertions are not evidence that live Demo provisioning or authenticated Preview sessions work.
- Migration-bearing jobs ran their migration steps only against disposable GitHub Actions PostgreSQL service containers. This is CI-only; no persistent, shared, production, Neon, or unidentified database migration is evidenced.
- GitGuardian check [160367076435](https://github.com/AbdullahOmaar/ai-business-assistant/runs/160367076435): **SUCCESS**, 52 commits scanned without uncovering secrets.
- Cloudflare Pages check [160367147930](https://github.com/AbdullahOmaar/ai-business-assistant/runs/160367147930): **FAILURE / Build failed**, linked deployment `a7f43493-8f75-496c-9296-066161bb0715`. The visible GitHub check exposes only the short commit prefix `cf7e5f1`; provider build logs, first failing command, exit code and full provider-side SHA remain unavailable. Root cause **UNKNOWN**.
- Semaphore combined status remains **FAILURE** on this exact head; pipeline: https://abdullahomar.semaphoreci.com/workflows/86ba85a8-5ed5-4015-beae-2af37c3bcbdf?pipeline_id=e7806c06-abbb-4c37-a1e6-83495d2b18f6. Failed task/step and root cause remain **UNKNOWN**. No retry was initiated.

### TEN-01 — CI evidence versus deployed A/B proof

- **CI PASS for the named synthetic regression slice only:** the existing tenant-boundary module includes bidirectional synthetic Tenant A/B cross-read/mutation denial, foreign-resource-ID denial with before/after side-effect checks, foreign customer/product invoice-reference rejection, and additional statement/report/purchase-order boundaries. The exact-head backend regression and authenticated smoke jobs completed SUCCESS.
- **Live deployed Tenant A→B and B→A: NOT RUN.** No authenticated Preview session or deployed two-tenant evidence was created by this checkpoint. The smoke's `database_url_target_mismatch` left Demo sessions disabled. Do not promote CI synthetic coverage to live acceptance.

### API/Web deployment identity and LKG — separate live records

The existing read-only procedures remain controlling: `docs/DEPLOYMENT_IDENTITY_ACCEPTANCE.md`, `docs/ROLLBACK_RUNBOOK.md`, and `docs/ROLLBACK_FORWARD_ONLY.md`.

| Required live proof | API | Web |
|---|---|---|
| Provider project/service, deployment ID, immutable canonical URL | NOT VERIFIED | NOT VERIFIED |
| Environment, branch, full 40-character source SHA | NOT VERIFIED | NOT VERIFIED |
| Successful terminal provider deployment state | NOT VERIFIED | NOT VERIFIED |
| Prior Owner acceptance of same SHA on same surface/environment, with reference + timestamp | NOT VERIFIED | NOT VERIFIED |
| Runtime identity | `GET /version.commit` must match first 12 chars of full SHA | Served build-info fingerprint must match first 12 chars of full SHA |
| Liveness/readiness or canonical response | `GET /health` 200/status ok and `GET /readyz` 200/status ready | Canonical Web GET HTTP 200 |
| Runtime config / effective published security policy | N/A | `GET /runtime-config.json` must reference one exact policy-approved API origin; inspect actual enforced CSP `connect-src` |
| Deployed CORS controls | Approved-origin preflight + GET echo exact Origin; unlisted + lookalike origins omit `Access-Control-Allow-Origin` and browser read is denied | N/A |
| Compatibility and read-only recovery-target availability | NOT VERIFIED | NOT VERIFIED |
| LKG verdict | **NOT VERIFIED AS LKG** | **NOT VERIFIED AS LKG** |

A candidate becomes LKG only after all five runbook gates are independently evidenced for that surface: immutable identity, prior same-surface/environment Owner acceptance, matching runtime evidence, compatibility review, and read-only recoverability. API and Web are separate decisions; a green Verify, provider “Ready” badge, recent deployment, or matching version string alone is insufficient. Missing any field means **NOT VERIFIED AS LKG**. Rollback remains **NOT AUTHORIZED / NOT RUN**.

### Live acceptance execution criteria and owner-reserved inputs

No live action was performed. Once the owner supplies an authorized read-only path, execute only against existing deployments and the exact approved origins; do not bypass SSO, create sessions, mutate tenants, change settings, retry builds, or redeploy.

1. **Provider identity first:** obtain the provider project/service, deployment ID, immutable canonical URL, environment, branch, full 40-character SHA, terminal state and timestamp independently for API and Web. The full SHA must equal the reviewed candidate SHA. For the failed Cloudflare build, obtain sanitized existing build logs showing initialization, install, build command, first failing step, exit code, build image/runtime and sanitized error excerpt. For Vercel, obtain read-only deployment metadata or an owner-authorized read-only viewing session; SSO/quota are not to be bypassed.
2. **API GET-only proof:** on the identified canonical deployment, record HTTP status and sanitized non-sensitive fields from `GET /health`, `GET /readyz`, and `GET /version`. Require 200/status ok, 200/status ready, and `version.commit` matching the first 12 characters of the provider-correlated full SHA. Record environment and deploymentMode; unknown/missing identity fails.
3. **Web GET-only proof:** require canonical document HTTP 200; fetch `/runtime-config.json` and confirm `apiBaseUrl` is exactly one policy-approved API origin; capture the actual enforced `Content-Security-Policy` response header and compare its effective `connect-src` against the shared exact-origin policy. No wildcard, unlisted host, suffix match, broad scheme, path or credential-bearing origin.
4. **Published CORS controls:** from the approved Web origin, run preflight and GET and require byte-for-byte `Access-Control-Allow-Origin` echo. Repeat with at least one unlisted and one lookalike origin; require the header absent and browser JavaScript unable to read the response cross-origin. Preserve sanitized evidence only.
5. **Independent LKG decision:** complete all five LKG gates separately for API and Web, including prior Owner acceptance reference/timestamp for the exact same SHA, surface and environment, compatibility/incident review, and read-only confirmation that the exact provider recovery target remains available. Do not execute rollback or redeploy.
6. **Separate live visual/A-B gates:** only with separately authorized authenticated synthetic identities, capture genuine 390×844 and 1440×900 screenshots tied to the same verified deployment identity; execute the approved bidirectional Tenant A/B read/list/detail/mutation negative controls, owner-positive controls, cache/fresh-session checks and cleanup. These are separate live acceptance items, not implied by the read-only identity checks.

**Owner inputs required to unblock:** sanitized read-only Cloudflare build logs for the existing failed deployment; read-only Vercel API/Web deployment metadata or an authorized read-only session past SSO; and, for the later authenticated visual/A/B gate only, separately delivered synthetic identities through a secure channel. No credentials, cookies, tokens, customer data or database URLs belong in this repository or chat.

### Aggregate and invariant preservation

- ACC remains **0 PASS / 1 FAIL / 5 BLOCKED / 3 NOT RUN**. Sprint 0 remains **0/10**.
- Published CSP/deployed CORS: **NOT VERIFIED**. API LKG and Web LKG: **NOT VERIFIED AS LKG**. Live Tenant A→B and B→A: **NOT RUN**. Authenticated 390×844 and 1440×900: **NOT RUN**. Rollback: **NOT AUTHORIZED / NOT RUN**.
- PR #563 remains untouched and frozen at `365e04dd1816a285bc2064d145c51d02e687231a`. PR #568 remains Draft/Open/Unmerged. No merge, Ready, publish, deploy, manual redeploy, provider write, force push, main write, deletion, payment, secret exposure, or persistent migration.
- Commercial invariants unchanged: dynamic admin-configured **14-day** trial (never 10); WhatsApp service caps **300 / 1,000 / 2,000**; offers **10 / 30 / 60**; prepaid top-up **100 units = 490 EGP / 30 SAR**; marketing/offer messages prepaid, never unlimited.


---

## 11. EXEC-PULSE-20261226-0228B — TEN-01 CI strengthening, LKG/rollback audit, source header inventory

### Starting-head evidence (independently rechecked before this checkpoint)

- Starting PR #568 head: `f997cfbe7626222709fb790c29f9d3f2f03d95d1`; Verify run [51871532991](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51871532991) is **COMPLETED / SUCCESS, 13/13 jobs** on that exact SHA. All 13 jobs, including `backend-accounting` and `all-checks-passed`, completed SUCCESS.
- GitGuardian check [160369643328](https://github.com/AbdullahOmaar/ai-business-assistant/runs/160369643328): **SUCCESS**, 53 commits scanned without secrets.
- Cloudflare Pages check [160369717190](https://github.com/AbdullahOmaar/ai-business-assistant/runs/160369717190): **FAILURE / Build failed**, deployment `cd325686-03f7-455c-a932-d16c4374f0c7`; provider logs/first failing command unavailable, root cause **UNKNOWN**.
- Semaphore combined status: **FAILURE**; pipeline https://abdullahomar.semaphoreci.com/workflows/0ee50827-251b-4b4e-8b26-619b2f8de76a?pipeline_id=c9630a23-d775-4035-82a1-02f217835110. Failed task/root cause **UNKNOWN**.

### TEN-01 — expanded CI-only synthetic coverage

- The focused in-memory SQLite fixture now tests both directions: each tenant's positive customer list, cross-tenant workspace/list/detail denial, workspace/customer PATCH denial (403), foreign customer ID through the caller's own tenant route (404), and unchanged full business-row snapshots for both tenants after the denials.
- The broader existing `test_business_tenant_boundaries.py` continues to cover foreign resource IDs, invoices, customer/product references, statements, reports, purchase orders and audit/data-integrity boundaries. The route-role matrix verifies the registered route inventory and unauthenticated/non-member/cross-tenant/STAFF denial behavior with full-row snapshots. This is synthetic local/CI evidence only.
- The focused fixture writes only to in-memory SQLite. Workflow migration/schema checks, if selected by the stacked PR diff, remain confined to job-owned disposable CI PostgreSQL; no persistent/shared/production/unidentified database is permitted.
- Required exact-head CI: focused fixture, full route-role matrix, extended route snapshot matrix, Demo seed tests, backend suite, and `frontend/scripts/runtime-config-env.spec.mjs`. Do not credit coverage until Verify completes on the resulting full SHA.

### LKG and rollback readiness audit

- The five LKG gates remain independent for API and Web: immutable provider identity; prior Owner acceptance of the same full SHA/surface/environment; matching runtime identity/readiness; compatibility/incident review; and read-only recoverability of the exact target.
- Neither API nor Web has the complete provider-correlated deployment ID, canonical URL, full SHA, successful terminal deployment state, prior Owner acceptance reference/time, matching live runtime fingerprint, compatibility decision, and recoverability evidence. API LKG and Web LKG therefore remain **NOT VERIFIED AS LKG**.
- **Readiness-audit finding:** the previous `docs/ROLLBACK_RUNBOOK.md` contained legacy text permitting a persistent Alembic downgrade and referring to migration execution from the Vercel build environment. That contradicted `docs/ROLLBACK_FORWARD_ONLY.md`. The runbook is corrected in this checkpoint: persistent recovery is forward-only; no persistent down/reverse migration or build-time DB recovery; CI-only migrations use disposable job-owned PostgreSQL; any persistent migration/recovery requires separate explicit owner authorization.
- Rollback remains **NOT AUTHORIZED / NOT RUN**. No rollback, redeploy, migration, provider action or database access was executed.

### Deployment identity and exact-origin headers — source evidence only

- `backend/app/origin-policy.json` is the shared exact-origin source. The current `frontend/vercel.json` and `frontend/public/_headers` CSP `connect-src` lists `'self'`, both exact Demo/Preview API aliases and the four exact static origins from that policy. Tracked additional headers are X-Frame-Options DENY, X-Content-Type-Options nosniff, strict-origin Referrer-Policy and a restrictive Permissions-Policy.
- `frontend/scripts/runtime-config-env.spec.mjs` compares both provider-side static CSP configurations to the shared policy and rejects wildcard/non-exact sources. Backend CORS tests independently check exact allowlisted origins and reject unlisted/lookalike origins on preflight and GET.
- These are repository/CI checks only. Actual published enforced CSP, CDN overrides, deployed API CORS responses, provider project/deployment IDs, canonical URLs, full source SHAs and live runtime fingerprints remain **NOT VERIFIED**.

### Live acceptance and aggregate state (unchanged)

- Live Tenant A→B and B→A: **NOT RUN**. Authenticated 390×844 and 1440×900: **NOT RUN**. API/Web LKG: **NOT VERIFIED AS LKG**. Published CSP/deployed CORS: **NOT VERIFIED**. Rollback: **NOT AUTHORIZED / NOT RUN**.
- Owner-reserved inputs remain sanitized read-only Cloudflare build logs for the existing failed deployment, read-only Vercel API/Web deployment identity past SSO/quota, and separately authorized synthetic identities for later live A/B and visual acceptance. Do not bypass access controls or create sessions.
- ACC remains **0 PASS / 1 FAIL / 5 BLOCKED / 3 NOT RUN**. Sprint 0 remains **0/10**.
- PR #563 remains untouched, OPEN/DRAFT/UNMERGED at `365e04dd1816a285bc2064d145c51d02e687231a`. PR #568 remains Draft/Open/Unmerged. No merge, Ready, manual deploy, force-push, main write, secret change, payment, persistent migration, or provider setting change.
- Commercial invariants unchanged: dynamic admin-configured **14-day** trial (never 10); WhatsApp service caps **300 / 1,000 / 2,000**; offers **10 / 30 / 60**; prepaid top-up **100 units = 490 EGP / 30 SAR**; marketing/offer messages prepaid, never unlimited.


---

## 12. EXEC-PULSE-20261226-0313 — deployment-identity / exact-origin evidence closure

### Exact candidate and independent CI/provider status

- PR #568 candidate and branch head: `3c009d6062a231e1499b2f50e90ef367d58d52f2`, `aiba/plat-02-trial-01`; PR remains OPEN / DRAFT / UNMERGED.
- Verify run [51874876680](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51874876680): **COMPLETED / SUCCESS, 13/13** on that exact SHA, including `backend-accounting`, `authenticated-api-smoke`, and `all-checks-passed`.
- GitGuardian [160380374314](https://github.com/AbdullahOmaar/ai-business-assistant/runs/160380374314): **SUCCESS**, 56 commits scanned without uncovering secrets.
- Cloudflare Pages [160380465855](https://github.com/AbdullahOmaar/ai-business-assistant/runs/160380465855): **FAILURE / Build failed**, existing deployment ID `6b01b214-e07d-47b3-bb41-a5b749dabc4d`. Provider logs/first failing command/exit code are inaccessible through current read-only evidence; cause **UNKNOWN**. No retry/redeploy.
- Semaphore combined status on this exact SHA: [Pipeline FAILURE](https://abdullahomar.semaphoreci.com/workflows/065c3004-519e-4d7a-a129-f12b8154bb3d?pipeline_id=0fe22644-a9ef-4020-ac48-8a6ba4942274); failing task/step and cause **UNKNOWN**. This is separate from Verify and does not change its 13/13 verdict. No retry.
- PR #563 remains untouched, OPEN / DRAFT / UNMERGED at frozen head `365e04dd1816a285bc2064d145c51d02e687231a`.

### API and Web identity — separate records, no inferred PASS

- **API — Vercel:** deployment ID **NOT VERIFIED**; immutable canonical URL **NOT VERIFIED**; provider environment/branch/full SHA **NOT VERIFIED**; `GET /version`, `GET /health`, and `GET /readyz` fingerprint/readiness **NOT RUN**. API identity verdict: **BLOCKED / NOT VERIFIED**.
- **Web — Cloudflare Pages:** existing failed deployment ID `6b01b214-e07d-47b3-bb41-a5b749dabc4d`; immutable canonical served URL **NOT VERIFIED**; provider environment/branch/full SHA **NOT VERIFIED**; terminal result **FAILURE**; served build fingerprint and canonical HTTP 200 **NOT RUN**. Web identity verdict: **BLOCKED / NOT VERIFIED**.
- GitHub's check being attached to the candidate SHA is not equivalent to a provider-reported full source SHA. Source configuration and CI checks are not live deployment evidence.

### Exact-origin published-header contract

- Repository evidence: shared exact-origin policy, backend CORS tests, and frontend Vercel/Cloudflare static CSP tests exist. Tracked Web security headers include CSP, X-Frame-Options, X-Content-Type-Options, Referrer-Policy, and Permissions-Policy.
- Required live proof is pinned in `docs/DEPLOYMENT_IDENTITY_ACCEPTANCE.md`: actual enforced CSP `connect-src` exact-match; inspect the four additional effective response headers; positive preflight/GET exact byte-for-byte CORS echo; unlisted/lookalike negative controls with absent ACAO and browser read denial; bind results to provider deployment ID, canonical URL, provider full SHA, timestamp, and HTTP status.
- Actual published CSP/security headers and deployed exact-origin CORS: **NOT VERIFIED**. No source/CI evidence is promoted to live PASS.

### Acceptance and policy boundaries preserved

- API LKG and Web LKG: **NOT VERIFIED AS LKG**; rollback: **NOT AUTHORIZED / NOT RUN**.
- Live Tenant A→B and B→A: **NOT RUN**.
- Authenticated 390×844 and 1440×900: **NOT RUN**.
- ACC remains **0 PASS / 1 FAIL / 5 BLOCKED / 3 NOT RUN**; Sprint 0 remains **0/10**.
- No new feature, migration, provider write, deploy, manual redeploy, publish, merge, Ready transition, main write, force push, secret/credential exposure, or deletion. PR #563 remains frozen and untouched.
- Commercial invariants unchanged: dynamic admin-configured **14-day** trial (never 10); WhatsApp service caps **300 / 1,000 / 2,000**; offers **10 / 30 / 60**; prepaid top-up **100 units = 490 EGP / 30 SAR**; marketing/offer messages prepaid, never unlimited.


**Explicit current status fields:** Semaphore push Pipeline: **FAILURE**; Semaphore cause: **UNKNOWN**. API deployment ID: **NOT VERIFIED**. Cloudflare deployment ID: `6b01b214-e07d-47b3-bb41-a5b749dabc4d` (failed build only). Rollback: **NOT AUTHORIZED / NOT RUN**. Sprint 0 remains **0/10**.


---

## 13. EXEC-PULSE-20261226-0623 — S1-08A seven-gate re-review and acceptance-evidence validator hardening

### S1-08A seven-gate re-review (repository-only)

| Research gate | Re-review result | Correction in this checkpoint |
|---|---|---|
| Canonical `origin_url` | PASS after prior batch; HTTPS canonical origin is separate from immutable URL and must match its host | Retained strict origin/immutable URL equality |
| Provider correlation | PASS after prior batch for repository, PR, provider, project, deployment, environment, branch, URL and full SHA | Added explicit surface binding to correlation |
| Recovery-target identity | NEEDS HARDENING | Recovery target must also match candidate environment, in addition to surface/provider/project and its exact inventory record |
| Compatibility evidence | NEEDS HARDENING | Added incident-review reference/reviewer/time, explicit `incident_clear=true`, and a typed unresolved-incidents list |
| Negative tests | PASS, expanded | Added recovery-environment and incident-review negative cases |
| STOP | PASS | Global decision remains STOP; every defined unknown/failure/identity/compatibility/recovery/approval blocker remains STOP |
| Rollback-authority wording | PASS | Explicit one-time Owner/Boss approval for one exact surface, target and action; manager/Fast Path/checklist does not grant authority; persistent DB recovery remains prohibited |

API and Web remain independently **NOT VERIFIED AS LKG**. This code does not create provider evidence or promote any candidate.

### Acceptance-evidence validator — next no-owner batch

The offline `scripts/acceptance_evidence.py` validator is hardened to require:
- Exact Verify run ID/URL, full head SHA, successful conclusion, and successful `backend-accounting` plus `all-checks-passed` job verdicts.
- Separate API and Web deployment IDs, provider/project/surface, immutable URL and canonical origin, environment, branch, repository, PR, full SHA, successful terminal state, timezone-aware timestamp, and a field-by-field provider-correlation record.
- API health/readiness/version identity, exact positive CORS origin, and both unlisted + lookalike negative controls with absent ACAO and browser read denial.
- Web canonical HTTP 200, build fingerprint, exact runtime-config API base, secret-exclusion assertion, exactly one enforced CSP `connect-src` equal to the supplied exact allowlist, and effective security-header values.
- Caller-supplied freshness window; no invented freshness policy. Missing evidence returns **NOT VERIFIED**; observed mismatch/failure returns **FAIL**.

Synthetic unit fixtures are deliberately labeled test-only; no live result is asserted. Run:
```bash
python -m pytest -q backend/tests/test_acceptance_evidence_validator.py
python -m pytest -q backend/tests/test_acceptance_evidence_contract.py
python scripts/lkg_inventory_validator.py
python -m unittest discover -s tests -p 'test_lkg_inventory_validator.py' -v
```

### Execution and evidence boundary

This is offline validator/test/documentation work only. No live HTTP probe, provider access, browser session, tenant mutation, database operation, migration, deployment, publish, or rollback is performed. Cloudflare/Semaphore provider diagnosis, Vercel Preview identity, S1-08B/S1-09B, live Tenant A/B, authenticated 390×844/1440×900, and live LKG/rollback remain blocked or NOT RUN.


### Exact-head correction — Verify #51896903845

The first Verify attempt on `91f528b8823c7689a4389a359110fe098ccea100` exposed two failures in the new LKG positive fixtures: the fixtures did not include the newly required provider-correlation `surface` field. The production validator behavior was correct; both synthetic complete-candidate tests failed for incomplete test evidence. Corrected the fixtures, and tightened the unresolved-incidents list to require an empty list (not merely a list type). This is a test/contract correction only; it does not add provider evidence or alter the live STOP decision. The correction is committed separately by normal fast-forward and requires fresh exact-head Verify.


### Exact-head correction — Verify #51897025343

The second Verify attempt on `d066c3304d9275f081b05cc312a6222e3f333e9b` confirmed the two complete LKG candidate fixtures now pass. One remaining LKG negative-test assertion still expected the old diagnostic key after the validator deliberately made the unresolved-incidents requirement stricter; the test is aligned to the new diagnostic. The same correction also distinguishes missing provider/project/surface identity (NOT VERIFIED) from an observed wrong identity (FAIL), rejects a negative CORS control that reuses the approved origin, and treats duplicate CSP `connect-src` directives as a failure. All are offline validator/test changes only.


### Exact-head correction — Verify #51897187930

The backend job reached the changed acceptance test module and failed during collection because its test bootstrap added `backend/scripts` rather than the repository-level `scripts` directory to `sys.path`. This was a test import-path defect; the disposable PostgreSQL migration/schema checks had passed, and no database outside the job-owned ephemeral service was used. Corrected the test root to the repository root. A fresh Verify on the resulting exact SHA is required; prior results do not transfer.
