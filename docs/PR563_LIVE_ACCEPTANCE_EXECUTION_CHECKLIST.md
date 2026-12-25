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
