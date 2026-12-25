# PR #563 live acceptance execution checklist

Status: **execution procedure only — NOT evidence of a live PASS**  
Scope: acceptance, hosting and demo verification for PR #563; no feature work.  
Canonical Sprint 1: **20 tasks / 5 phases / 133 points**.  
Frozen candidate: PR #563 head `365e04dd1816a285bc2064d145c51d02e687231a`.  
Working checkpoint branch: `aiba/plat-02-trial-01` (PR #568).  
This document contains no credentials, tokens, provider secrets or customer data.

## Global execution guard

1. Record the UTC/EET timestamp, exact URL, provider deployment ID, environment, branch and full 40-character source SHA before testing.
2. Confirm the tested deployment is the intended PR #563 Preview candidate. If deployment-to-SHA identity cannot be proven, stop and mark the test **BLOCKED**.
3. Use only the already-authorized synthetic A/B identities and synthetic sentinel records through the normal authenticated application/API. Do not use direct SQL, database consoles, service-role credentials or provider-setting changes.
4. Keep browser sessions separate. Never paste tokens, passwords, cookies, authorization headers or full HAR files into chat or commit them. Redact personal data and secrets from evidence.
5. Do not treat a plan, local test, CI result, skipped job, unauthenticated shell, or a screenshot before successful login as live acceptance.
6. No deploy, rollback, migration, merge, Ready transition, branch force, production/provider write or security weakening is authorized by this checklist.

## A. Authenticated visual acceptance — 390×844 and 1440×900

Run only after an authorized authenticated Preview session is available.

### Mobile 390×844

1. Open a clean browser profile with viewport exactly **390 CSS px × 844 CSS px**, device scale factor recorded.
2. Navigate to the approved HTTPS Preview origin. Record final URL and redirect chain; it must remain on the approved origin.
3. Complete the normal authorized sign-in flow with the synthetic test identity. Do not use a public/anonymous shell as a substitute.
4. Wait for the authenticated app shell and tenant-scoped data to finish loading; record the visible signed-in identity/tenant marker without exposing email or tokens.
5. Exercise the acceptance-critical navigation and one read-only tenant-owned view. Confirm no uncaught error, blank screen, horizontal overflow, clipped primary action, or cross-tenant content.
6. Capture a full viewport screenshot at 390×844. Preserve the original image; do not crop, mock, annotate over, or reconstruct it.
7. Record screenshot artifact link/hash, UTC timestamp, exact URL, deployment ID, full SHA, browser/version, viewport and reviewer.

**PASS only if:** login completed; authenticated tenant context is visible; required shell/content is usable at the exact viewport; no critical console/network error or horizontal overflow; screenshot and deployment identity are linked. Otherwise FAIL or BLOCKED with the exact reason.

### Desktop 1440×900

1. Use the same approved deployment and same test identity/session where possible; set viewport exactly **1440 CSS px × 900 CSS px** and record device scale factor.
2. Reload the canonical Preview URL and confirm the authenticated session remains valid and the tenant marker is unchanged.
3. Exercise the same acceptance-critical navigation and read-only tenant-owned view.
4. Capture the full viewport at 1440×900 and record the same metadata as mobile.
5. Compare deployment ID and full SHA with the mobile capture; they must match.

**PASS only if:** authenticated journey succeeds, content/layout is usable at 1440×900, no critical console/network error, and the screenshot is tied to the same verified deployment identity. A mobile-only or desktop-only capture is not a combined PASS.

## B. Tenant A/B live isolation — application/API only

Prerequisite: two pre-provisioned synthetic identities, each mapped server-side to its own active tenant/workspace. Credentials must be delivered through an authorized secure channel and must never enter this repository.

1. Start separate clean browser profiles: one for Tenant A and one for Tenant B. Sign in through the approved demo entry flow using the respective slot; confirm each profile displays its own tenant marker.
2. In A, create one uniquely named synthetic sentinel through the normal UI/API. Record its opaque record ID and request/correlation ID; do not put real data in it.
3. In A, verify positive controls: list/search/detail the sentinel and, if supported by the acceptance scenario, update a harmless field. Record successful status and the same tenant context.
4. In B, attempt the corresponding list/search/detail access using the A sentinel's opaque ID through the normal UI/API. Expected result: **403 or non-enumerating 404**, with no record body, name, count, or metadata disclosure.
5. In B, attempt a harmless mutation against the A sentinel. Expected result: **403/404** and no state change. Re-read from A to prove the sentinel is unchanged.
6. Create a B-owned sentinel and repeat steps 3–5 in the opposite direction (B → A).
7. Repeat the cross-tenant negative checks after a hard refresh and a fresh authenticated session to detect stale client cache/session leakage.
8. Delete both sentinels through the normal application workflow. Verify from each owning tenant that its sentinel is absent; verify the opposite tenant still cannot enumerate it.
9. Save a sanitized evidence table: direction, operation, route/template (no tokens), request ID, HTTP status, whether a body was returned, owner-side before/after state, timestamp and SHA.

**PASS only if:** both tenants can use their own records; every cross-tenant read/list/search/detail/export/mutation probe is denied without metadata leakage; owner records remain unchanged after denied mutations; cache/session refresh does not leak; cleanup is verified. Any successful cross-tenant response is FAIL/P0. Missing identities, inaccessible Preview or unverified deployment identity is BLOCKED, not PASS.

## C. Published exact-origin CSP/CORS — positive and negative controls

Prerequisite: Boss-approved exact origin string including scheme, host and any non-default port. No wildcard, inferred subdomain, path, query or fragment.

1. Record the approved origin exactly as `https://host[:port]`; compare it byte-for-byte with the browser's actual Preview origin.
2. Fetch the deployed Web document's response headers read-only. Inspect the effective enforced `Content-Security-Policy` (not only a report-only policy). Record `connect-src`, source URL, status, deployment ID and SHA. Expected: required API origin is present exactly; no wildcard or unapproved origin.
3. From the approved browser origin, issue the acceptance-critical API request and its preflight where applicable. Record request method, requested headers, response status and CORS response headers. Expected: exact approved origin is echoed/allowed and browser JavaScript can read the allowed response.
4. Repeat from a controlled unapproved HTTPS origin (a distinct test origin, not a production customer origin). Expected: preflight/actual request is rejected or unreadable by the browser; no permissive `Access-Control-Allow-Origin: *` and no reflection of the unapproved origin.
5. Test a near-match origin (for example, an extra subdomain or different port) as a negative control. Expected: rejected.
6. Preserve sanitized request/response headers and browser console evidence. Do not include cookies, authorization values or secrets.

**PASS only if:** the effective published CSP and both positive/negative CORS controls match the approved exact-origin matrix. A checked-in header file or unit test alone is not published-origin PASS. Missing approved origin, protected Preview access, or unavailable deployed headers is BLOCKED.

## D. API/Web Last-Known-Good (LKG) identification — read-only

Identify API and Web independently. Do not perform rollback or redeploy.

For each candidate deployment, collect:

- surface (API or Web), provider deployment ID, canonical deployment URL, environment, branch and full 40-character source SHA;
- terminal provider deployment status and deployment timestamp;
- prior owner-accepted checkpoint for that same surface/environment and its timestamp;
- API: live `/health`, `/readyz`, and `/version` response evidence; `/version` commit must match the candidate's recorded SHA according to the endpoint's documented format;
- Web: canonical origin HTTP 200 and served build fingerprint/build-info matching the candidate SHA;
- compatibility review: no known incident, security issue, incompatible data contract or dependent release;
- confirmation that the provider still exposes the exact deployment as a read-only recovery target.

**LKG PASS:** all fields above are evidenced and the exact SHA was previously owner-accepted for that surface/environment. A successful build, newest deployment, provider "Ready" label, version string alone, or verbal assertion is insufficient.

**Otherwise:** label the candidate **NOT VERIFIED AS LKG** and stop. Record missing fields explicitly. API LKG and Web LKG may be different deployments/SHAs.

No rollback rehearsal, instant rollback, redeploy, migration, provider setting mutation or database restore is part of this task. Any such action requires a separate explicit owner authorization naming the surface and target.

## E. Evidence manifest and verdict

Create one immutable evidence directory/artifact with this index (fill only from observed results):

| Evidence | Required fields | Verdict |
|---|---|---|
| Deployment identity | provider ID, URL, env, branch, full SHA, timestamp | PASS / BLOCKED |
| Mobile | authenticated 390×844 screenshot + metadata | PASS / FAIL / BLOCKED |
| Desktop | authenticated 1440×900 screenshot + metadata; same deployment | PASS / FAIL / BLOCKED |
| Tenant A→B | read/list/detail + mutation denial, owner control, request IDs | PASS / FAIL / BLOCKED |
| Tenant B→A | reverse checks and owner control | PASS / FAIL / BLOCKED |
| Cache/session | hard refresh + fresh-session isolation evidence | PASS / FAIL / BLOCKED |
| CSP | effective published enforced header and exact connect-src | PASS / FAIL / BLOCKED |
| CORS positive | approved-origin preflight + actual request/browser read | PASS / FAIL / BLOCKED |
| CORS negative | unapproved + near-match rejection | PASS / FAIL / BLOCKED |
| API LKG | all read-only identity, health/readiness/version, acceptance and compatibility fields | PASS / NOT VERIFIED |
| Web LKG | all read-only identity, HTTP/build fingerprint, acceptance and compatibility fields | PASS / NOT VERIFIED |
| Rollback authority | owner decision naming surface and target (only if a later rollback is proposed) | NOT AUTHORIZED by this checklist |

Final integrated PASS requires every applicable row above to pass on the same approved Preview candidate, except API/Web LKG which are independently identified and evidenced. Any missing screenshot, unauthenticated capture, SHA mismatch, skipped test, inaccessible provider, or unapproved origin prevents integrated PASS. Keep all unrun items **NOT RUN**; do not convert them to BLOCKED or PASS without evidence.

## Current known blockers at authoring time

- PR #563 Preview runtime-config origin resolution was blocked by Vercel Deployment Protection redirecting the unauthenticated request to SSO; exact-origin acceptance was skipped. No bypass or protection change is allowed.
- Cloudflare Pages provider build logs are not available through the current read-only GitHub connection; provider failure cause remains UNKNOWN.
- Authenticated 390×844 and 1440×900 screenshots, live A/B isolation, published CSP/CORS, and API/Web LKG evidence remain **NOT RUN / NOT VERIFIED**.
- This checklist is a ready-to-execute procedure, not proof that any live acceptance step has run or passed.


---

## F. CI-only exact-origin regression evidence (not published-origin acceptance)

### Source and test contract

The candidate branch contains `backend/tests/test_cors_origin_policy.py`. Its four tests cover:

- Demo mode uses only the exact shared `demoPreview.webOrigins` allowlist; wildcard entries are forbidden.
- Every configured web origin passes a CORS preflight and receives an exact `Access-Control-Allow-Origin` value equal to the requesting origin.
- Unlisted provider aliases, suffix/lookalike hosts, nested subdomains, HTTP variants, paths and query variants are rejected (HTTP 400) without an `Access-Control-Allow-Origin` response header.
- Production mode requires an exact HTTPS custom-domain origin and fails closed when deployment mode is missing.

The test constructs an isolated FastAPI/Starlette CORS test client. It is a deterministic application-policy regression test; it does **not** contact Vercel/Cloudflare and does **not** prove the deployed response headers.

Targeted reproduction command (from `backend/`):

```bash
python -m pytest tests/test_cors_origin_policy.py -q
```

### Observed CI evidence on the parallel preparation branch

- Branch: `aiba/plat-02-trial-01` (PR #568; Draft/Open; CI evidence only).
- Exact tested SHA: `f1974b642473ceaf02700001c8c401524f118d82`.
- Verify workflow run: [51843518298](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51843518298) — **COMPLETED / SUCCESS**.
- Backend job: `backend-accounting`, job ID `160279629748`; exact-SHA checkout succeeded; step `Run full backend regression suite` succeeded.
- Pytest summary in the job log: **1,739 passed, 2 skipped** (194.44 seconds). The workflow ran `python -m pytest -q` from `backend/`; `backend/pyproject.toml` sets `testpaths = ["tests"]`, so the exact-origin test module above is part of that full-suite collection.
- `all-checks-passed` succeeded. `answer-eval`, `backend-dependency-audit`, and `frontend-dependency-audit` were explicitly skipped by change selection; do not describe them as passed.
- Separate Semaphore push status remains **FAILURE**. Cloudflare Pages remains **FAILURE**. Neither is overridden by GitHub Verify success.

**Interpretation:** CI proves the checked-in exact-origin CORS policy tests pass in the candidate's backend regression suite. It does not prove the published Preview CSP, deployed CORS headers, an accepted-origin browser read, or rejection from an actual unapproved browser origin. Those remain **NOT RUN** until the protected Preview can be inspected through an authorized read-only path.

## G. Rollback / API-Web LKG evidence packet — read-only, not executed

Authoritative procedure: `docs/ROLLBACK_RUNBOOK.md` (sections “Known-good deployment (LKG) selection and evidence contract” and “PR #563 acceptance-window constraint”). Evidence fields are also defined in `docs/RELEASE_EVIDENCE_REGISTER.md`.

| Surface | Required live identity and health evidence | Current verdict |
|---|---|---|
| API | Provider deployment ID + immutable URL; environment; branch; full source SHA; successful terminal status; same-surface/environment prior owner acceptance; live `/health`, `/readyz`, and `/version.commit` matching the candidate; compatibility review; read-only recovery-target availability | **NOT VERIFIED AS LKG** |
| Web | Provider deployment ID + immutable URL; environment; branch; full source SHA; successful terminal status; same-surface/environment prior owner acceptance; canonical HTTP 200; served build fingerprint matching the SHA; compatibility review; read-only recovery-target availability | **NOT VERIFIED AS LKG** |

Missing evidence at this checkpoint: the current provider deployment IDs and immutable URLs for both surfaces; full deployed source SHAs and terminal deployment metadata; owner-accepted LKG checkpoint references for each surface; live API health/readiness/version responses; live Web build fingerprint; and read-only confirmation that the exact recovery targets remain available. The GitHub deployment inventory endpoint was not available through the connected read-only action in this execution. No deployment identity or LKG target is inferred from a green CI check.

**Stop rule:** until every field is independently evidenced for each surface, API LKG and Web LKG remain **NOT VERIFIED**. No rollback, redeploy, migration, database restore, provider setting change, or provider write is performed or authorized by this packet. A later rollback requires a separate explicit Boss decision naming the surface and exact target.

## H. Current gate disposition after this CI-only evidence

- CI exact-origin application-policy regression: **PASS in CI** on #568 SHA above.
- Published exact-origin CSP/CORS: **NOT RUN**; protected Preview access remains blocked by Vercel SSO.
- Authenticated 390×844 and 1440×900 screenshots: **NOT RUN**.
- Live Tenant A→B and B→A isolation: **NOT RUN**.
- API LKG: **NOT VERIFIED**.
- Web LKG: **NOT VERIFIED**.
- Cloudflare Pages root cause: **UNKNOWN / BLOCKED** pending owner-authorized read-only provider build logs.
- Overall PR #563 live acceptance: **NOT ACCEPTED**. Keep #563 Draft/Open/HOLD at its frozen SHA.


---

## I. Exact-head CI acceptance checkpoint — 2026-12-25 22:48 EET

**Scope:** acceptance evidence only; no feature work. This section supersedes older CI-head references above while preserving them as history.

- PR #568 branch: `aiba/plat-02-trial-01`; source SHA tested: `fecab9138c0030527dca53efdc463d2a18e041fb`.
- Verify run [51844741547](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51844741547): **COMPLETED / SUCCESS**.
- Aggregate `all-checks-passed`, job ID `160285028052`: **SUCCESS**.
- `backend-accounting`, job ID `160283553780`: **SUCCESS**; full backend regression: **1,739 passed, 2 skipped, 56 warnings**. This run includes the backend test suite containing `tests/test_cors_origin_policy.py`; the suite result is CI evidence for the checked-in application-origin policy, not published CSP/CORS evidence.
- `authenticated-api-smoke`, job ID `160283553857`: **SUCCESS**. The log confirms exact candidate SHA binding, readiness, unauthenticated denial, two isolated synthetic identities/workspaces, EGP draft create/edit/reload, invoice audit events, and cross-tenant invoice/workspace/audit denial.
- `frontend-unit-tests` `160283553800`, `frontend-production-build` `160283553923`, `backend-container` `160283553912`, `release-chain` `160283553855`, `secrets-scan` `160283553889`, `project-knowledge` `160283553899`, and `detect-changes` `160283453442`: **SUCCESS**.
- `answer-eval` `160283555421`, `backend-dependency-audit` `160283555497`, and `frontend-dependency-audit` `160283556432`: **SKIPPED**, not passed.
- Semaphore status ID `62561167085`: **FAILURE** (generic provider message; no underlying job/step cause available here).
- Cloudflare Pages check ID `160283526630`: **FAILURE**; original provider build cause remains **UNKNOWN** pending owner-authorized read-only Cloudflare build logs.

### Isolated migration boundary observed in CI

The Verify run executed `python -m alembic upgrade head` in `backend-accounting` against its disposable GitHub Actions PostgreSQL service. The authenticated smoke job separately executed candidate migrations against its disposable PostgreSQL service before running the synthetic smoke. Job logs show the migration chain advancing through the candidate's current head (including the Demo-only default-trial seed migration). This is within Boss's approved **ephemeral CI-only trial** boundary. It is not evidence of, or authorization for, any persistent Demo, shared, unknown-identity, or Production database migration. No provider/database outside those ephemeral CI services was used by these jobs.

### Acceptance interpretation

**Advanced / CI PASS only:**
1. Backend regression, including checked-in exact-origin policy tests.
2. Candidate API readiness/version-SHA smoke and synthetic cross-tenant denial paths.
3. Frontend unit suite and production build.

**Still NOT PROVEN by this run:**
- Deployment or runtime identity on Vercel Preview; no authenticated Preview access past SSO.
- Authenticated browser acceptance/screenshots at 390×844 and 1440×900.
- Live Tenant A→B and B→A using deployed authenticated sessions.
- Published enforced CSP and deployed positive/negative exact-origin CORS behavior.
- API and Web LKG identity/health/fingerprint/owner acceptance evidence.
- Rollback readiness or execution; rollback remains unauthorized.
- Cloudflare build root cause; Semaphore failure cause.

CI is not live acceptance. Overall #563 remains **OPEN / DRAFT / HOLD / NOT ACCEPTED** at frozen SHA `365e04dd1816a285bc2064d145c51d02e687231a`. PR #568 remains **OPEN / DRAFT / UNMERGED**. No feature scope was added.


---

## J. Execution-ready LKG, forward-only recovery, and evidence order — 2026-12-25

**Documentation-only preparation on PR #568. This section is a procedure and candidate register, not live acceptance, not an LKG designation, and not rollback authorization. PR #563 remains frozen.**

### J1. Candidate SHA register — candidates are NOT verified LKG

| Candidate / purpose | Surface and environment | SHA | Current evidence | Verdict |
|---|---|---|---|---|
| PR #563 frozen acceptance candidate | API + Web Preview identity must be established independently | `365e04dd1816a285bc2064d145c51d02e687231a` | GitHub Verify passed on this source SHA; Preview deployment IDs/immutable URLs, terminal provider status, live API health/version, Web fingerprint, same-surface owner acceptance, compatibility and recovery-target availability are not established in this packet | **NOT VERIFIED AS LKG** |
| PR #568 CI/tooling head | CI evidence branch only; not a deploy candidate | `a6b9f35dc91cfc501ee58e68c6b76f9e4714a684` | Verify passed on this SHA; no deployment/live acceptance evidence; PR is explicitly CI/tooling-only | **NOT AN LKG CANDIDATE** |

No qualifying API LKG SHA or Web LKG SHA is currently established. Do not substitute the green Verify result, latest commit, or a successful provider build for prior owner acceptance of the same SHA on the same surface and environment. A future candidate may be recorded only after all five LKG contract groups in `docs/ROLLBACK_RUNBOOK.md` are evidenced independently for API and Web.

### J2. Forward-only recovery sequence — preparation only

1. **Freeze and identify:** record incident, affected surface, current deployment ID/URL/full SHA, environment, and observed failure. Stop if deployment identity is ambiguous.
2. **Select an eligible recovery target:** identify an existing provider deployment read-only. Require immutable deployment ID/URL, full SHA, successful terminal status, prior owner acceptance for the same surface/environment, passing surface-specific live health/fingerprint evidence, compatibility review, and read-only confirmation that the exact target remains available. Otherwise mark **NOT VERIFIED AS LKG** and stop.
3. **Keep database schema forward-only:** migrations remain additive/expand-first. A code recovery does not downgrade migrations, restore a database, or reverse data. Do not run Alembic downgrade. The older compatible application must remain compatible with the expanded schema.
4. **Choose the recovery path only after separate owner authorization:** if an exact eligible provider target exists, the owner must authorize the named surface and exact deployment ID/SHA before any provider-side rollback. If no eligible target exists, use a fix-forward code change on an authorized branch/PR, with CI and acceptance; do not force-move refs or rewrite history.
5. **Verify after the authorized action:** API requires deployment identity plus `/health`, `/readyz`, and `/version.commit` matching the recorded target. Web requires canonical HTTP 200 and served build fingerprint matching the target SHA. Record before/after evidence and timestamp.
6. **Stop on failure:** if any post-action check fails or identity differs, stop and escalate. No blind second rollback, migration downgrade, database restore, or provider-setting change.

**Authority boundary:** this checklist authorizes no rollback, redeploy, provider write, migration, database action, merge, Ready transition, or Production action. A separate explicit owner decision naming the surface and exact target is mandatory before provider recovery.

### J3. Ordered live acceptance and evidence capture

Execute only after an owner-approved, supported read-only Vercel Preview path past normal SSO is available, the deployment identity is proven, and authorized synthetic identities are supplied through a secure channel.

| Order | Evidence / action | Required artifact and PASS condition |
|---:|---|---|
| 1 | Deployment identity | API and Web recorded separately: provider ID, immutable URL, Preview environment, branch, full 40-character SHA, terminal status, timestamp. Both must match the explicitly authorized candidate; otherwise STOP. |
| 2 | API runtime | Sanitized `/version`, `/health`, `/readyz` responses from the identified API deployment. Require Preview + demo mode + exact full commit SHA and healthy/ready results. |
| 3 | Web runtime and policy | Served runtime-config exact API origin; actual enforced CSP response header with exact `connect-src`, no wildcard/unapproved origin. |
| 4 | CORS positive and negative | Approved-origin preflight and actual browser-readable request; unapproved and near-match origin negative controls. Preserve sanitized Origin, URL, status, relevant CORS headers and browser result. |
| 5 | Authenticated mobile visual | Login with authorized synthetic identity; viewport exactly **390×844 CSS px**; capture full viewport without crop/reconstruction. Record URL, deployment ID, full SHA, browser/version, device scale factor, timestamp and artifact hash/link. Require correct tenant marker, usable primary controls, no blocking error or horizontal overflow. |
| 6 | Authenticated desktop visual | Same approved deployment and identity; viewport exactly **1440×900 CSS px**. Capture same metadata. Deployment ID and SHA must match the mobile capture. |
| 7 | Tenant A positive control | Separate clean authenticated profile for A; create/read A-owned synthetic sentinel through normal UI/API. Record opaque ID, request ID and owner-side state. |
| 8 | Tenant A → B denial | In B profile, attempt A sentinel list/search/detail and harmless mutation. Require non-enumerating 403/404, no metadata/body disclosure, and unchanged A owner-side state. |
| 9 | Tenant B positive control | Create/read B-owned synthetic sentinel through normal UI/API; record opaque ID, request ID and owner-side state. |
| 10 | Tenant B → A denial | In A profile, attempt B sentinel list/search/detail and harmless mutation. Require non-enumerating 403/404, no metadata/body disclosure, and unchanged B owner-side state. |
| 11 | Cache/session and cleanup | Repeat negative checks after hard refresh and a fresh authenticated session. Delete both synthetic sentinels through the normal application workflow and verify owner-side absence. No real customer data or direct SQL. |
| 12 | API and Web LKG | Complete J1 evidence contract independently for each surface. If any field is absent, record **NOT VERIFIED AS LKG**. |
| 13 | Integrated verdict | Link every artifact to the same approved candidate SHA and timestamp window. Missing, skipped, inaccessible or mismatched evidence remains BLOCKED/NOT RUN; no inferred PASS. |

**Evidence hygiene:** never store credentials, passwords, cookies, authorization headers, tokens, secret values, or real customer data in the repository or artifacts. Screenshots must be genuine authenticated captures; synthetic CI tests and unauthenticated shells are not substitutes.

### J4. Current blockers carried forward

- Cloudflare Pages provider build log and exact failing step: **UNKNOWN / BLOCKED** pending owner-authorized read-only access to the existing deployment logs.
- Vercel Preview past SSO and exact deployment identity: **BLOCKED** pending supported owner-authorized read-only access; no protection bypass.
- Authenticated 390×844 and 1440×900 captures: **NOT RUN**.
- Live Tenant A→B and B→A denial with owner-side before/after state: **NOT RUN**.
- Published enforced CSP and deployed exact-origin CORS positive/negative browser evidence: **NOT RUN**.
- API LKG and Web LKG: **NOT VERIFIED**; no qualifying accepted deployment SHA is established.
- Rollback: **NOT AUTHORIZED / NOT EXECUTED**.

**Commercial invariants:** trial remains dynamically admin-configured at **14 days** (never 10); WhatsApp service caps **300 / 1,000 / 2,000**; offer allowances **10 / 30 / 60**; prepaid top-up **100 = 490 EGP / 30 SAR**.


---

## J2. Sprint 1 Phase 1 — Task 3 deployment/SHA inventory (partial; GitHub evidence only)

**Checkpoint scope:** read-only inventory from public GitHub PR/check metadata. This section does not assert provider-side runtime verification. Exact PR heads were re-read before this checkpoint:
- #563, branch `aiba/platform-tenant-identity-theme`: `365e04dd1816a285bc2064d145c51d02e687231a` (OPEN / DRAFT / UNMERGED; frozen).
- #568, branch `aiba/plat-02-trial-01`: `3e6e7eaf2f21d5d77f4671f9ed56be0ff5dfb3b4` (OPEN / DRAFT / UNMERGED; CI-evidence only).

| Surface / PR | Provider evidence | Environment / branch mapping | Source SHA mapping | URL / terminal state | Inventory verdict |
|---|---|---|---|---|---|
| Cloudflare Pages Web / #563 | Deployment `579421ae-92be-4e69-8616-74b9f4f23132`; GitHub bot comment [7857430636](https://github.com/AbdullahOmaar/ai-business-assistant/pull/563#issuecomment-7857430636) | PR #563 context; branch `aiba/platform-tenant-identity-theme` | Bot reports `365e04d`, matching the prefix of frozen full SHA above; provider-side full SHA not exposed | [Cloudflare log page](https://dash.cloudflare.com/?to=/32f70300440eb1d46232e314ce407fa8/pages/view/ai-business-assistant-web/579421ae-92be-4e69-8616-74b9f4f23132); **Build failed** | PARTIAL — deployment ID/status and short-SHA prefix observed; full provider SHA and canonical served URL/runtime identity UNKNOWN |
| Cloudflare Pages Web / #568 | Deployment `076c7cc5-ecc8-4300-942c-2e6e6f36c9cf`; GitHub bot comment [8072001925](https://github.com/AbdullahOmaar/ai-business-assistant/pull/568#issuecomment-8072001925) | PR #568 context; branch `aiba/plat-02-trial-01` | Bot reports `72733a7`, matching the prefix of current full head above; provider-side full SHA not exposed | [Cloudflare log page](https://dash.cloudflare.com/?to=/32f70300440eb1d46232e314ce407fa8/pages/view/ai-business-assistant-web/076c7cc5-ecc8-4300-942c-2e6e6f36c9cf); **Build failed** | PARTIAL — deployment ID/status and short-SHA prefix observed; full provider SHA and canonical served URL/runtime identity UNKNOWN |
| Vercel API / #568 | Bot comment [8072008405](https://github.com/AbdullahOmaar/ai-business-assistant/pull/568#issuecomment-8072008405) | Project `ai-business-assistant-api`; candidate branch/environment not independently mapped | UNKNOWN | [Vercel rate-limit details](https://vercel.com/abdullahomarrefaat?upgradeToPro=build-rate-limit); deployment failure says `api-deployments-free-per-day` | BLOCKED — no candidate deployment ID/full SHA/immutable URL |
| Vercel Web / #568 | Bot comment [8072002287](https://github.com/AbdullahOmaar/ai-business-assistant/pull/568#issuecomment-8072002287) | Project `ai-business-assistant-web`; candidate branch/environment not independently mapped | UNKNOWN | [Vercel rate-limit details](https://vercel.com/abdullahomarrefaat?upgradeToPro=build-rate-limit); deployment failure says `api-deployments-free-per-day` | BLOCKED — no candidate deployment ID/full SHA/immutable URL |

**Uncorrelated provider observation — excluded from candidate mapping:** Vercel bot comment [8072002696](https://github.com/AbdullahOmaar/ai-business-assistant/pull/568#issuecomment-8072002696) lists API deployment `CJHEP35meF3q7QwPjDKsvqEMta7w` as Ready and Preview URL `https://ai-business-assistant-api-git-aiba-pl-f1d6f3-abdullahomarrefaat.vercel.app`. That comment does not establish its branch or source SHA as the current #568 head; therefore it is not assigned to either candidate and is not live acceptance evidence.

**Task 3 disposition: PARTIAL / BLOCKED — 0 points credited.** Remaining required evidence: owner/provider corroboration of full 40-character SHA, immutable canonical deployment URL, environment, branch, timestamp and terminal state for each API/Web/Pages deployment; Vercel API/Web candidate deployment IDs; and live runtime fingerprints. Do not infer these from GitHub check status, a short SHA, or an unrelated Ready deployment.

**Next unblock:** authorized read-only provider metadata/log access for the existing deployments only. No provider writes, redeploys, project creation, settings changes or credentials are requested.

**CI selection correction (verified on this stacked PR):** a documentation-only commit on `aiba/plat-02-trial-01` does **not** guarantee docs-only job selection. PR #568 is stacked on #563, so its aggregate PR diff against the base includes the accumulated backend/frontend source and migration-bearing paths. The selector selected `backend-accounting` and `authenticated-api-smoke` for head `72733a70a40c1093b8fa6d63b1ba2d3cb5c46de6`; their migration steps executed successfully against disposable CI PostgreSQL only, within the explicit ephemeral-CI trial boundary. Never claim a docs-only push avoids migrations on this stacked PR. Do not run permanent, production, shared, or unknown-identity database migrations.

**Unchanged release guard:** #563 stays frozen at `365e04dd1816a285bc2064d145c51d02e687231a`; #568 remains Draft/Open/Unmerged and CI-evidence only. No Ready, merge, deploy, provider write, persistent database write, or rollback is authorized.


---

## K. Exact-head checkpoint — 2026-12-26 00:03 EET

**This section supersedes stale #568 head and CI references above for the current checkpoint.** GitHub read confirms:
- #563: OPEN / DRAFT / UNMERGED; frozen head `365e04dd1816a285bc2064d145c51d02e687231a`.
- #568: OPEN / DRAFT / UNMERGED; branch `aiba/plat-02-trial-01`; exact head `72733a70a40c1093b8fa6d63b1ba2d3cb5c46de6`; base is the frozen #563 head above.

### Verify on the exact #568 head
- Workflow run [51854675026](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51854675026): **COMPLETED / SUCCESS** on exact head `72733a70a40c1093b8fa6d63b1ba2d3cb5c46de6`.
- Aggregate [all-checks-passed job 160317218632](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51854675026/job/160317218632): **SUCCESS**.
- All 13 Verify jobs completed SUCCESS: detect-changes, answer-eval, backend-accounting, frontend-production-build, frontend-unit-tests, backend-container, project-knowledge, secrets-scan, frontend-dependency-audit, authenticated-api-smoke, backend-dependency-audit, release-chain, all-checks-passed. This is **13/13 on the same exact SHA**.
- Backend job [160315489428](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51854675026/job/160315489428): **1,739 passed, 2 skipped, 56 warnings**.
- Authenticated API smoke [160315489625](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51854675026/job/160315489625): SUCCESS. Log reports exact candidate SHA, readiness, unauthenticated denial, two isolated synthetic identities/workspaces, bidirectional cross-tenant workspace denial, exact-origin CORS positive preflight/GET and lookalike-origin rejection, EGP draft create/edit/reload, invoice audit events, and cross-tenant invoice/workspace/audit denial. This is isolated CI evidence, **not live deployed tenant A/B acceptance**.
- The disposable CI PostgreSQL migration steps completed SUCCESS in both `backend-accounting` and `authenticated-api-smoke`. The smoke log shows migrations through `0044_demo_default_trial_plan`, including `0041_whatsapp_billing` and `0043_tenant_queue`. These were temporary CI databases only; no persistent, production, shared, or unknown-identity database migration is evidenced or authorized.
- Separate Semaphore status for this exact SHA remains **FAILURE** (status ID `62564152599`): [pipeline](https://abdullahomar.semaphoreci.com/workflows/2e23b23a-2992-4ae6-8490-8a10a2d150de?pipeline_id=657267e8-c3c8-4fff-915d-83849b2fea38). Exact failing task/step and root cause remain **UNKNOWN**; no Semaphore provider logs available in this evidence set.

### Hosting and live-acceptance evidence — keep separate from Verify
- Cloudflare Pages #563: deployment `579421ae-92be-4e69-8616-74b9f4f23132`, GitHub status **Build failed**. Full provider build log, failing command, exit code and root cause: **UNKNOWN**.
- Cloudflare Pages #568: deployment `118639fa-2f07-4070-9f84-b1d6af2318e2`, bot comment reports latest commit prefix `72733a7` and **Build failed**. Full provider build log and root cause: **UNKNOWN**. The GitHub bot's log link is [Cloudflare deployment logs](https://dash.cloudflare.com/?to=/32f70300440eb1d46232e314ce407fa8/pages/view/ai-business-assistant-web/118639fa-2f07-4070-9f84-b1d6af2318e2).
- Vercel API and Web deployment comments report free daily limit `api-deployments-free-per-day`; no candidate API/Web deployment with provider-correlated full SHA and immutable URL is established. The separate Ready API deployment comment is not correlated to this exact head and is excluded.
- Vercel Preview SSO: existing #563 Preview read-only acceptance check [160148136537](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51802316048/job/160148136537) failed at protected Preview origin resolution / SSO; exact-origin live acceptance did not proceed. No SSO bypass or protection change.
- Authenticated browser screenshots at **390×844** and **1440×900**: **NOT RUN**.
- Live deployed Tenant A→B and B→A isolation: **NOT RUN**. Synthetic cross-tenant tests above are CI-only.
- Published CSP and deployed CORS positive/negative browser verification: **NOT RUN**. CI CORS tests do not establish published headers.
- API LKG: **NOT VERIFIED**. Web LKG: **NOT VERIFIED**. No exact deployment identity plus same-surface owner acceptance/health/fingerprint contract is complete.
- Rollback: **NOT AUTHORIZED / NOT RUN**.

**Verdict:** #568 Verify is green 13/13 on the exact head, but #563 live acceptance remains **NOT ACCEPTED / HOLD**. Do not mark #568 Ready, merge, publish, or deploy. No new feature work. Commercial invariants unchanged: dynamic 14-day trial (never 10); WhatsApp service caps 300/1,000/2,000; offers 10/30/60; prepaid top-up 100 = 490 EGP / 30 SAR; free-only/no card.


### K1. Documentation checkpoint head succession
- The 13/13 Verify result in K is specifically for predecessor SHA `72733a70a40c1093b8fa6d63b1ba2d3cb5c46de6`, run `51854675026`.
- The evidence refresh commit `4d29ff33a449c686cdc6e5e02ef7c09966834afb` advanced the PR branch. Verify run `51855574164` was observed on that exact SHA; it was still IN PROGRESS at the last check (backend-accounting full regression in progress; other selected jobs mostly complete). Do not transfer predecessor 13/13 to that SHA.
- This file is part of the current branch history; its own next commit will advance the head again. The live exact head is always the GitHub PR #568 head ref above. No merge/Ready/publish/deploy.
