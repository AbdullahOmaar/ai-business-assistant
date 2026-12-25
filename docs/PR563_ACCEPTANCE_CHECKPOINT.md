# PR #563 acceptance checkpoint — 2026-12-23 06:33 EET

## Current branch and CI
- Canonical branch: `aiba/platform-tenant-identity-theme`.
- Prior exact-head CI run `51247009570` on `39dbc244858745a1f6c9670e636f6ca3b44f1098`: all 13 jobs completed successfully, including `all-checks-passed`.
- Follow-up head: `bd5da5a3fe43a08d13a35058980da1d04b709605`.
- CI run `51249123178` on the follow-up head: 11 jobs observed successful; `backend-accounting` remained in progress at the last poll; aggregate `all-checks-passed` not yet observed.

## Cloudflare Preview
- Preview run `51249123172` checked out exact PR head `bd5da5a3fe43a08d13a35058980da1d04b709605` and failed the enforced CSP gate.
- Served enforced `connect-src` omitted `https://ai-business-assistant-api.vercel.app`; wildcard sources were empty.
- Checked-in `frontend/public/_headers` and `frontend/vercel.json` both contain the exact API origin.
- Failure-path diagnostic artifact: `aiba-pr-preview-readonly-acceptance`, 1,380 bytes, run `51249123172`, artifact ID `17627867531`, SHA-256 `b8759eb820d1c515b993c86931fac31a4aa14befa3bef379f2957c534d1090fe`.
- Diagnostic includes response metadata (Cloudflare server/ray/cache/ETag/last-modified where supplied) and explicitly records deployment SHA as UNVERIFIED.
- Cloudflare Pages deployment-to-SHA linkage and effective header source remain UNVERIFIED. No hosting setting was changed and no deployment was initiated.

## Downstream acceptance status
The preview smoke stops at the enforced CSP gate. The artifact explicitly records:
- runtime-config: NOT RUN (CSP gate blocker)
- API `/health`, `/readyz`, `/version`: NOT RUN (CSP gate blocker)
- browser CORS: NOT RUN (CSP gate blocker)
- `--skip-write` zero-write network request capture: NOT RUN (CSP gate blocker); runner issued zero writes before stopping
- screenshots 390×844 and 1440×900: NOT RUN (CSP gate blocker)
- authenticated login / synthetic session: NOT RUN; no synthetic write attempted

## HOLD
- PR remains Draft/Open/Unmerged.
- No Ready, merge, deploy, main write, hosting setting change, migration execution, or branch deletion.
- Migrations 0039–0043 remain blocked and NOT RUN.
- Branch inventory currently shows 48 remote branches. PR history identifies merged and closed-unmerged branches, but deployment/session linkage is incomplete; no merge/delete action is authorized by this checkpoint.
- Sprint 0 remains 0/10 until live acceptance evidence is complete.


## EXEC-PULSE-20261223-1958 — acceptance preparation checkpoint

- Branch: `aiba/platform-tenant-identity-theme`.
- PR #563: **OPEN / DRAFT / UNMERGED / HOLD**. Base `main`: `8ca100e394bdfcecd7991cbe249ce349340cc40a`.
- Latest GitHub head at checkpoint: `c436e72dad721e97877dcbacb5eda9c25232e252`.
- The following changes are committed and pushed to this same branch only:
  - Added a separate PR Preview isolated-demo browser acceptance job, gated by explicit `AIBA_ISOLATED_DEMO_AUTHORIZED=true`; it additionally checks API `deploymentMode=demo` before opening the browser path.
  - Added a separate synthetic authenticated browser runner with a narrow request allowlist for demo-session bootstrap and Firebase token exchange/refresh. Other non-read requests are blocked and recorded. It captures authenticated 390×844 and 1440×900 screenshots only after login succeeds.
  - Kept `preview-readonly-smoke.mjs --skip-write` as a separate read-only path. Its existing zero-write request-capture regression test remains in place.
  - Added synthetic tenant A/B API boundary coverage using an in-memory SQLite database; cross-tenant reads and mutations must return 403, and both original customer records must remain unchanged.
  - Added a shared exact demo API-origin resolver and CSP connect-src builder. Runtime config and generated CSP consume the same validated API origin; wildcard/path/scheme/credential/mismatch cases are rejected by tests.
  - Added a read-only Cloudflare Pages deployment metadata lookup. It requires a successful Preview deployment whose full commit hash exactly equals the PR head; missing metadata, failed deployment or SHA mismatch fail closed.
- **Tests not yet run on this head:** frontend Node tests, backend pytest tenant-boundary test, workflow syntax/contract validation, exact-head GitHub CI and browser acceptance. The committed tests are not reported as passing until CI executes them.
- **Current exact-head CI state:** GitHub Actions workflow-run lookup returned no run for this SHA at the time of this checkpoint. Combined commit status: Semaphore pipeline **PENDING**. No green CI conclusion is claimed.
- **Live/Preview acceptance:** NOT RUN on this head. No Cloudflare deployment SHA has been read from the provider; no authenticated screenshots or browser CORS proof exist. No production request or write was made.
- **Known external prerequisites, names only:** repository variable `AIBA_ISOLATED_DEMO_AUTHORIZED=true`; Cloudflare API token secret `CLOUDFLARE_API_TOKEN`; variables `CF_ACCOUNT_ID` and `CF_PAGES_PROJECT_NAME`. Their presence/permissions are **NOT VERIFIED**. No values or secrets were read or changed.
- No production deployment, provider setting change, migration, Ready transition, merge or main write. Existing product constants unchanged: 14-day dynamic trial; WhatsApp service caps 300/1,000/2,000; offers 10/30/60; top-up 100 = 490 EGP / 30 SAR.


## EXEC-PULSE-20261223-2118B — isolated-demo spec-contract blocker checkpoint

- PR #563 remains **OPEN / DRAFT / UNMERGED / HOLD**. Branch: `aiba/platform-tenant-identity-theme`.
- Pre-checkpoint HEAD: `a244664e4eca5acfba20b971288c9e5cd6e80897`. This evidence block records only that exact SHA; it does not imply that the results below apply to a later commit.
- Production gate contract is intentionally strict: authorization signal exactly `'true'`, API `deploymentMode='demo'`, and API `environment='preview'`. The existing spec still exercises the legacy bare-`'demo'` argument and fails with **`false !== true`** at `frontend/scripts/isolated-demo-acceptance.spec.mjs:6`. This is a test/contract mismatch. The spec is not edited, and the production gate is not widened; accepting bare `'demo'` would violate the required contract.
- Exact-head GitHub Actions run `51417545840` on `a244664e4eca5acfba20b971288c9e5cd6e80897`: **COMPLETED / FAILURE**. `frontend-unit-tests` **FAILURE** (job `158877563761`); `all-checks-passed` **FAILURE** (job `158881077163`); `backend-accounting` **SUCCESS** (job `158877563943`).
- Exact-head live smoke run `51417545995` on the same SHA: **COMPLETED / FAILURE**. `pr-preview-readonly-acceptance` **FAILURE** (job `158877378153`); `live-browser-acceptance` **SKIPPED** (job `158877380562`); `pr-preview-isolated-demo-acceptance` **SKIPPED** (job `158877381298`).
- Other exact-SHA status evidence: Cloudflare Pages **FAILURE** (as reported in the execution pulse); Vercel API **SUCCESS**; Vercel Web **FAILURE**; Semaphore pipeline **FAILURE**. Combined commit-status contexts independently show the Semaphore failure and Vercel API/Web states on this SHA.
- This checkpoint makes no claim that the read-only acceptance failure is caused by the isolated-demo spec mismatch; the two results are recorded separately.
- No spec edit, gate widening, feature work, provider write, deployment, migration, main write, Ready transition or merge. PR remains HOLD.


## EXEC-DECISION-20261225-0613 — post-window acceptance sequence (HOLD)

This is the single ordered execution contract for the next authorized acceptance window. It is a read-only acceptance plan until a separate explicit deployment authorization exists. It does not authorize Ready, merge, deployment, migrations, provider configuration changes, database access, or application-data writes.

0. **Reconfirm the control plane.** Read PR #563 and the branch head. Require PR OPEN / DRAFT / UNMERGED / HOLD, branch `aiba/platform-tenant-identity-theme`, and the exact head recorded in this checkpoint. STOP on any unexpected PR state, base change, branch change, or head movement.
1. **Confirm the external rate-limit window has elapsed.** Use the current Cairo time and a fresh provider response. STOP if the reset time is uncertain or the provider still returns rate limiting. Do not infer availability from elapsed time alone.
2. **Check deployment eligibility without initiating deployment.** Inspect existing CI and deployment records for the exact head, and verify required read-only metadata access is already available. STOP on missing credentials/metadata, failed or pending required checks, or any need to change provider settings. No deployment is started in this step.
3. **One explicitly authorized API deployment attempt only.** This step is NOT AUTHORIZED by this checkpoint. It may occur only after a separate owner authorization naming the exact target and SHA. If authorized, make one attempt; STOP on failure and do not retry.
4. **Read deployment metadata.** Read the resulting deployment record without changing provider state. Require successful deployment status, a deployment ID, and full 40-character source SHA exactly equal to the authorized candidate SHA. STOP on missing, failed, ambiguous, or mismatched metadata.
5. **Read `/health`.** Require HTTP success and `status=ok`. STOP on transport failure or any other response.
6. **Read `/readyz`.** Require HTTP success and `status=ready`. This is a read-only endpoint check; do not configure or connect a database from this procedure. STOP if not ready.
7. **Read `/version`.** Require `commit` to equal the expected first 12 characters of the exact candidate SHA and require `deploymentMode=demo` for this isolated-demo acceptance path. STOP on mismatch or missing fields.
8. **Read `/runtime-config.json`.** Require the exact approved API origin and complete expected public runtime configuration. Do not print credentials or secret values. STOP on redirect, missing configuration, wildcard, or origin mismatch.
9. **Run browser CORS positive and negative probes.** From the approved preview origin, require the allowed-origin `/version` fetch to succeed. From a deliberately unapproved origin, require the browser to deny JavaScript access to the same API response. Record both outcomes. STOP unless both behave as expected. Do not change CORS settings.
10. **Capture authenticated visual acceptance.** Only through the separately gated synthetic demo path; require successful synthetic login and screenshots at 390×844 and 1440×900. STOP if login or either screenshot is unavailable. Do not use a real customer identity.
11. **Verify tenant A/B isolation evidence.** Require the exact-head isolated backend contract tests to pass: cross-tenant reads and mutations are denied and both tenants' original records remain unchanged. This is CI evidence only; do not connect to or mutate a live database. STOP on missing or failed evidence.
12. **Verify rollback/LKG readiness.** Identify the previous known-good deployment separately for each affected surface (API and Web), validate it against the LKG criteria in `docs/ROLLBACK_RUNBOOK.md`, and record its immutable deployment ID and full source SHA. STOP if no qualifying LKG exists or if its recovery path cannot be confirmed without changing provider settings.

**Global STOP rules:** any SHA/deployment-ID mismatch; a failed or pending required CI gate; rate limiting; missing read-only metadata; health/readiness/version/runtime-config failure; either CORS probe failing; absent authenticated screenshots; tenant-isolation test failure; or no verified LKG. On STOP: preserve evidence, keep PR HOLD, make no second deployment attempt, do not mark Ready, do not merge, do not deploy further, do not run migrations, do not change provider settings, and do not perform database or application-data writes.

**Scope guard:** trial remains dynamic 14 days (never 10); WhatsApp service caps remain 300/1,000/2,000; offers remain 10/30/60; top-up remains 100 = 490 EGP / 30 SAR. No product behavior or commercial constants are changed by this acceptance batch.

