# PR #563 — Tenant identity acceptance pack

Snapshot: 2026-12-22 10:55 EET  
Repository: `AbdullahOmaar/ai-business-assistant`  
PR: `#563` — `aiba/platform-tenant-identity-theme` → `main`  
Current branch head at this snapshot: `4e064124b16d999b00342a442f67db7fa012871d` (new documentation commit will require its own exact-head verification)

## Written check and plan

1. Verify the exact candidate SHA and terminal result of GitHub Actions.
2. Verify every job, especially the previously running backend regression job, and retain test-result artifact evidence.
3. Recheck external status contexts independently; a provider check is not a live browser acceptance.
4. Inventory the live acceptance gaps for authenticated tenant identity, responsive layouts, RTL/LTR, runtime configuration, and deployment provenance.
5. Record product-policy guardrails without expanding this identity PR into trial, billing, WhatsApp, or provider activation work.
6. Keep the PR Draft and unmerged until every required external check, Rifaat acceptance, and authenticated live 390×844 / 1440×900 evidence is complete.

## Exact-candidate CI evidence

GitHub Actions run `51013933982` (workflow run #4583) completed `success` on `b3f7a1fc73e337e74296bde0740313aee1db650c`. All selected jobs and `all-checks-passed` succeeded. The WhatsApp policy test commit and acceptance-pack refresh are later commits and are NOT covered by that run. Run `51015466290` (#4584) on the later branch head was cancelled during rapid successive pushes; it is not a pass.

Selected jobs, all successful:
- `detect-changes`
- `project-knowledge` (executed; not skipped)
- `frontend-dependency-audit`
- `frontend-unit-tests`
- `answer-eval`
- `release-chain`
- `frontend-production-build`
- `secrets-scan`
- `backend-container`
- `backend-dependency-audit`
- `authenticated-api-smoke`
- `backend-accounting`
- `all-checks-passed`

Backend-accounting log evidence:
- Exact checkout ref: `b2400f6b63579debed6c1f4f4a7e7a1eda5cbb0c`.
- Disposable PostgreSQL became healthy.
- Migrations and schema-drift validation completed successfully.
- Full backend regression: **1,626 passed, 2 skipped, 54 warnings**.
- Backend pytest artifact: `backend-pytest-results`, artifact ID `17525729443`.
- The separate changed-backend-test-modules step was skipped after the full backend regression step succeeded.

## External checks — separate from GitHub Actions

Latest combined commit status observed for the candidate SHA:
- `Vercel – ai-business-assistant-api`: SUCCESS.
- `Vercel – ai-business-assistant-web`: SUCCESS.
- `ci/semaphoreci/push: Pipeline`: FAILURE.

Semaphore pipeline `49406118-f85b-4a47-a3c8-78f2ccf532d5` remains **FAILURE / root cause UNKNOWN**. The available pipeline UI/API did not provide a readable failed job, block, command output, or exit code. The checked-in Semaphore YAML contains frontend checkout, `npm ci`, and `npm run build`, but that is not evidence that either command caused this failure. Do not guess.

Vercel SUCCESS is provider check status only. It does not prove that the deployed runtime configuration is valid, that the candidate SHA is serving the stable alias, or that an authenticated user journey works.

## Live acceptance matrix

| Acceptance | Status | Evidence required to close |
|---|---|---|
| Exact-candidate GitHub Actions | PASS | Run 51011959448 terminal success on candidate SHA |
| Vercel Web/API status contexts | PASS (check status only) | Separate authenticated browser and deployment-SHA proof still required |
| Semaphore pipeline | BLOCKED / UNKNOWN | Readable failed-job diagnostics and successful rerun |
| Stable deployed candidate SHA | NOT RUN | Stable alias reports the exact accepted SHA |
| Authenticated post-login tenant identity journey | NOT RUN | Real browser journey against the verified deployment |
| Mobile viewport 390×844 | NOT RUN | Screenshot after login, with no clipping/overflow |
| Desktop viewport 1440×900 | NOT RUN | Screenshot after login |
| Arabic RTL and English LTR | NOT RUN | Both locales verified in the same authenticated release |
| Tenant A/B isolation in live UI | NOT RUN | Synthetic tenants prove no cross-tenant identity read/write |
| Platform Admin authorization, audit, preview/reset | NOT RUN | Authenticated owner/admin journey and audit evidence |
| Unreleased feature fallback | NOT RUN | Designed localized «قريبًا / Coming soon», no raw API/deferred-chunk errors |
| Rifaat explicit acceptance | NOT RECEIVED | Explicit acceptance on the final exact head |

CI's authenticated API smoke is a candidate-container/API test; it is not a substitute for the live post-login browser checks above.

## Runtime configuration handling

Only environment-variable names and placeholder state are recorded here. Never commit or reproduce actual values:
- `AIBA_RUNTIME_API_BASE_URL`
- `AIBA_RUNTIME_FIREBASE_API_KEY`
- `AIBA_RUNTIME_FIREBASE_AUTH_DOMAIN`
- `AIBA_RUNTIME_FIREBASE_PROJECT_ID`
- `AIBA_RUNTIME_FIREBASE_APP_ID`
- `AIBA_RUNTIME_SENTRY_DSN`
- `AIBA_RUNTIME_SENTRY_ENVIRONMENT`

The tracked `frontend/public/runtime-config.json` contains empty placeholders only. `write-build-info.mjs` injects deployment runtime configuration during build from the named environment variables. No direct successful fetch of the current stable web alias's `/runtime-config.json` has been obtained. A historical live smoke run against base `8ca100e...` recorded HTTP 403 on the Pages web shell and service worker, while API health/readiness and API version returned 200; its demo-auth check also failed because token/business were missing. This is historical base-SHA evidence, not a current-head runtime-config fetch. Current runtime-config live injection remains **NOT VERIFIED**. No API keys, Firebase values, Sentry DSNs, tokens, passwords, or OAuth material belong in this document or repository.

## Product-policy guardrails (not implemented by this PR)

- Product direction: one sellable ERP platform; Platform Admin provisions isolated tenant copies with per-copy identity, theme, plan, limits, and entitlements.
- Trial default: **14 days**, configurable by the administrator per tenant/copy. Never silently substitute a 10-day default. Trial lifecycle work is separate from PR #563.
- WhatsApp service caps: Basic **300**, Growth **1,000**, Pro **2,000**.
- WhatsApp offers allowances: Basic **10**, Growth **30**, Pro **60**. Keep offers and service as distinct counters.
- Top-up pack: **100 units for EGP 490 / SAR 30**.
- All commercial values are dynamic configuration, not hardcoded policy. No unlimited tier.
- No real provider activation, outbound sends, payment collection, checkout, or money movement without separate explicit owner approval.

Trial duration is 14 days by default and Platform Admin configurable per tenant/copy; no 10-day value is permitted. `backend/app/whatsapp_billing.py` defines `TRIAL_DAYS = 14`; the platform plan resolver applies tenant override, plan value, then default. This is code-level evidence, not proof of a live tenant configuration.

## Scope and execution guardrails

- One writer, one active branch, branch + PR only; never push directly to `main`.
- Keep PR #563 Draft, open, unmerged, and undeployed until all release gates pass.
- Ready-made libraries and shared components first; no duplicate system or feature registry.
- No auth rewrite or wholesale `auth.service.ts` rewrite.
- No wildcard CORS, speculative preview/CORS patch, CI-time `npm audit fix`, hand-assembled lockfile, or duplicate Dockerfile.
- Use the existing container backend and managed-PostgreSQL deployment path.
- No public security-detail comments or issues.
- Any unreleased capability must show a designed localized «قريبًا / Coming soon» state, never a raw error.
- Do not claim live, merged, released, or accepted without direct evidence.

## Current code-review findings

- Tenant identity API regression tests include synthetic Alpha/Beta tenants, foreign-tenant read/write denial, platform-super-admin denial, audit reason, optimistic version conflicts, and reset-to-default behavior. Backend-wide suite passed on b3f7a1f; this is CI/API evidence, not authenticated live two-tenant browser proof.
- WhatsApp billing implementation defines exact defaults: service 300 / 1,000 / 2,000; offers 10 / 30 / 60; top-up 100; EGP 49,000 minor units / SAR 3,000 minor units. Counters are distinct, reservations idempotent, and plan/tenant overrides resolve dynamically. Existing tests exercise caps and PostgreSQL isolation/concurrency. A follow-on test was added to assert the owner defaults and that tenant overrides do not leak to a second tenant; it has NOT RUN on CI yet.
- Feature gating uses the existing feature registry and plan resolver. `docs/FEATURE_GATING_ACCEPTANCE.md` and `docs/PLATFORM_FEATURE_ENTITLEMENT_MATRIX.md` specify designed localized «قريبًا / Coming soon» for disabled navigation/direct routes and no raw API/deferred-chunk error. Frontend source/tests assert those states; authenticated rendered acceptance remains NOT RUN.
- Platform Admin currently exposes business directory/detail/status, identity editing, plan catalogue/assignment and overrides. No verified one-click atomic tenant-copy provisioning workflow was found in the reviewed route inventory. Treat that requested provisioning UX/API as a missing feature, not as delivered.
- The deployment runbook specifies exact CORS origins (no wildcard) and a container backend with PostgreSQL. Do not revive preview/CORS patching or modify paused Vercel team configuration.

## Next independent review order

1. Tenant isolation and server-side authorization/audit invariants.
2. Runtime configuration and deployment provenance (private review; do not publish sensitive configuration details).
3. Arabic/English identity consistency, responsive behavior, keyboard/focus, contrast, and reduced motion.
4. Existing shared-component/library reuse and bundle/performance regression.
5. API, migration, frontend, and synthetic multi-tenant regression coverage.
6. Live acceptance at both required viewports after login.
