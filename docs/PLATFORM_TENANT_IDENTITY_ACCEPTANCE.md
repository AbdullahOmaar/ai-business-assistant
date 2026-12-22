# PR #563 — Tenant identity acceptance pack

Snapshot: 2026-12-22 11:00 EET  
Repository: `AbdullahOmaar/ai-business-assistant`  
PR: `#563` — `aiba/platform-tenant-identity-theme` → `main`  
Candidate code head at snapshot: `0b614b8e70abb86b7035ff3d54e576ef376543be`. A documentation refresh after this snapshot must receive its own exact-head CI verification.

## Written check and execution plan

1. Verify the exact PR head, GitHub Actions run, job conclusions, and external status contexts.
2. Keep results tied to the exact SHA; never carry checks across commits.
3. Review tenant membership, Platform Admin authorization, immutable/audited writes, and cross-tenant resource boundaries.
4. Check runtime-config injection using environment-variable names and empty tracked placeholders only. Never copy actual values.
5. Keep the release blocked until GitHub Actions, Semaphore, Vercel Web/API, Rifaat acceptance, and authenticated live 390×844 and 1440×900 evidence all pass on the final candidate.
6. Do not make auth rewrites, wildcard CORS changes, preview/CORS workarounds, lockfile hand assembly, or provider/team/account setting changes.

## Exact-head CI history

- Run `51013933982` succeeded on older SHA `b3f7a1fc73e337e74296bde0740313aee1db650c`; it is historical and does not validate later commits.
- Run `51016666768` ran on `40b974d311374b81f617df1c0feff529266f1fac`. All listed jobs except backend-accounting completed successfully; backend-accounting was cancelled after a subsequent push. It is not a terminal green run.
- Run `51017370528` was created for the code head `0b614b8e70abb86b7035ff3d54e576ef376543be`; latest poll showed `pending` and no jobs yet. It is not a pass.
- The new tenant-identity/audit atomicity regression test added in `0b614b8...` has NOT RUN in a completed CI job.

No current candidate has a fully terminal green GitHub Actions result.

## External checks and comparison

For code head `0b614b8...`, latest combined commit status:
- `Vercel – ai-business-assistant-api`: FAILURE; provider target identifies build-rate limit.
- `Vercel – ai-business-assistant-web`: FAILURE; provider target identifies build-rate limit.
- `ci/semaphoreci/push: Pipeline`: FAILURE; branch pipeline `c44af2d7-df4c-4368-8e34-1957ce0a3ea2`, workflow `40f403a3-c48d-47d4-bdd2-6f7aa79ddda2`.

Base/main SHA `8ca100e394bdfcecd7991cbe249ce349340cc40a` also reports Semaphore FAILURE (pipeline `374c3844-d0d2-4dd7-9a33-51a74d14e240`, workflow `9d535859-586e-44f2-aa18-f46fcd3fc2e8`) and Vercel Web/API build-rate-limit failures. This establishes failure statuses on both branch and main, but does NOT prove a common Semaphore root cause.

Semaphore root cause remains **UNKNOWN / UNVERIFIED**. The Semaphore workflow UI and detailed pipeline API were inaccessible through available read-only tools. No failed job, step, command output, or exit code was retrieved. The checked-in YAML contains frontend checkout and build commands; that alone is not evidence of cause. Do not blame any command by inference.

A separate GitHub Actions run on main (run `50417605855`) failed its frontend dependency audit. Its actual log shows `npm audit --audit-level=high` exited 1 after reporting seven vulnerabilities (six moderate, one high), including a high-severity `parse5` advisory; `npm ci --no-audit --no-fund` completed. This is a GitHub Actions dependency-audit failure, NOT the Semaphore root cause. No CI-time audit fix was run.

## Runtime configuration — no values

Tracked `frontend/public/runtime-config.json` was read and contains empty placeholders only. `write-build-info.mjs` uses the following environment-variable names at build time:
- `AIBA_RUNTIME_API_BASE_URL`
- `AIBA_RUNTIME_FIREBASE_API_KEY`
- `AIBA_RUNTIME_FIREBASE_AUTH_DOMAIN`
- `AIBA_RUNTIME_FIREBASE_PROJECT_ID`
- `AIBA_RUNTIME_FIREBASE_APP_ID`
- `AIBA_RUNTIME_SENTRY_DSN`
- `AIBA_RUNTIME_SENTRY_ENVIRONMENT`

The helper validates an exact HTTPS persistent custom origin and Firebase all-or-none configuration. No current stable deployment fetch of `/runtime-config.json`, deployed SHA proof, or authenticated live browser journey has been obtained. Runtime-config live injection is **NOT RUN / UNVERIFIED**. No actual key, DSN, token, password, or environment value is included here.

Historical smoke against the base SHA recorded Pages web shell/service-worker HTTP 403 and API health/readiness/version HTTP 200; demo-auth lacked a test token/business. This is historical evidence only, not current-head proof.

## Code review and regression evidence

- Existing tenant identity API tests use synthetic Alpha/Beta tenants and cover membership-scoped reads, foreign-tenant denial, super-admin-only writes, required audit reason, optimistic version conflict, safe preset validation, and reset-to-default.
- Existing business boundary tests exercise non-member denials across customers, products, invoices, payments, expenses, reports and feature endpoints; foreign resource IDs are denied without tenant-row or audit side effects.
- Existing Platform Admin tests cover deny-by-default, role permission matrix, workspace status audit, role grant/revoke audit, audit atomicity and rollback for status/role operations.
- Added test `test_identity_and_audit_roll_back_together_when_audit_commit_fails` in `backend/tests/test_tenant_identity_profiles_api.py`. It asserts the identity profile and its audit row both remain absent when the audit commit fails. This test is **NOT RUN** until a successful current-head CI job reports it.
- WhatsApp implementation has dynamic resolution through plan limits and per-tenant overrides, with separate service/offer counters and idempotent reservations. Defaults in code are service 300 / 1,000 / 2,000, offers 10 / 30 / 60, top-up 100, EGP 49,000 minor units / SAR 3,000 minor units, and trial 14 days. A regression test asserts these defaults and that Alpha overrides do not leak to Beta; this test is also NOT RUN on a terminal current-head CI run.
- Feature registry/plan resolver and acceptance specs define designed localized «قريبًا / Coming soon» states for disabled navigation and direct routes. Rendered authenticated acceptance is NOT RUN.
- Platform Admin currently has business directory/detail/status, tenant identity editing, plan catalogue/assignment and overrides. No one-click atomic tenant-copy provisioning workflow was found in the reviewed route inventory. Provisioning remains a missing feature; no endpoint was added because its complete lifecycle and security/ownership contract needs a separate scoped design.

## Product invariants

- Multi-tenant SaaS ERP: Platform Admin provisions isolated tenant copies; per-copy identity, theme, plan, features and limits are dynamically administered.
- Free trial default is **14 days**, configurable per tenant/copy; never 10.
- WhatsApp service caps: Basic 300 / Growth 1,000 / Pro 2,000.
- WhatsApp offers allowances: Basic 10 / Growth 30 / Pro 60; separate counter from service.
- Top-up: 100 units for 490 EGP / 30 SAR.
- These are dynamic admin defaults/configuration, not per-tenant hardcoded commercial policy. No unlimited tier.
- No provider activation, outbound messages, payment collection, checkout, upgrades, or money movement.

## Acceptance matrix

| Gate | Status |
|---|---|
| Current-head GitHub Actions | PENDING / NOT GREEN |
| Current-head Semaphore | FAILURE; root cause UNKNOWN |
| Current-head Vercel API | FAILURE — build-rate limit |
| Current-head Vercel Web | FAILURE — build-rate limit |
| Runtime-config fetched from stable live deployment | NOT RUN |
| Exact deployed candidate SHA | NOT VERIFIED |
| Authenticated post-login tenant identity journey | NOT RUN |
| Tenant A/B isolation in live UI | NOT RUN |
| Arabic RTL / English LTR visual acceptance | NOT RUN |
| Mobile 390×844 screenshot after login | NOT RUN |
| Desktop 1440×900 screenshot after login | NOT RUN |
| «قريبًا» rendered disabled-feature acceptance | NOT RUN |
| Rifaat explicit acceptance | NOT RECEIVED |

## Execution guardrails

- One writer, one branch, branch + PR only; never push to main.
- PR #563 stays Draft, open, unmerged and undeployed until every gate passes.
- Reuse ready-made libraries and shared components.
- No auth rewrite or wholesale `auth.service.ts` rewrite.
- No wildcard CORS, speculative preview/CORS patch, CI-time `npm audit fix`, hand-assembled lockfile, duplicate Dockerfile, or paused Vercel team patch.
- Use container backend + managed PostgreSQL deployment path and exact CORS origins.
- No public security-detail issue/comment/review.
- Unlaunched features show designed localized «قريبًا / Coming soon», never raw errors.
- Never claim live, merged, released, or accepted without direct evidence.


## 2026-12-22 execution update (11:32 EET pulse)

- The earlier exact-head GitHub Actions run `51022892092` completed **SUCCESS** on `18b1f3f705e6fa2e61540fb692414c0c60647ba9`; backend regression reported **1,629 passed, 2 skipped**. This result does not transfer to later commits.
- Follow-up workspace onboarding changes initialize the default tenant identity profile in the same transaction as workspace creation, verified creator membership and the creation event. A regression test checks the defaults and a simulated commit-failure rollback.
- Current candidate at the time of this update: `2798a92b5bc983046c653ae988b1cfc6b0439d0b`. Its new GitHub Actions run `51024505461` is **PENDING**; no current-head CI conclusion is claimed here.
- External checks on that candidate: Semaphore **FAILURE** (root cause **UNKNOWN / UNVERIFIED**; pipeline logs/failed-step exit code were not retrievable); Vercel API and Web **FAILURE** with build-rate-limit status. No deployment retry or configuration workaround was attempted.
- Runtime-config source review: tracked `frontend/public/runtime-config.json` contains empty placeholders only. The build helper reads only the `AIBA_RUNTIME_*` environment-variable names already listed above; no runtime values were read or copied. Stable live `/runtime-config.json` fetch remains **NOT RUN**.
- Remaining release gates: current-head exact CI, external CI resolution, stable deployed-SHA proof, authenticated post-login demo, live Tenant A/B acceptance, 390×844 and 1440×900 screenshots, RTL/LTR rendered acceptance, live designed «قريبًا» acceptance, and Rifaat acceptance are all **NOT RUN / NOT RECEIVED**.
