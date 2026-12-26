# S1-06 — rendered visual smoke CI

Date: 2026-12-26. PR #568, branch `aiba/plat-02-trial-01`.

## Pre-change check

- Exact baseline: `78dc2d1ba5f4fb527cd405abb2fd261420be767b`.
- Verify run `51887349901`: COMPLETED / SUCCESS, 13/13 jobs including `all-checks-passed`.
- Backend regression on that exact baseline: 1,785 passed, 2 skipped, 56 warnings.
- The existing `frontend/tools/visual-regression/capture.mjs` captured Arabic mobile 390×844, English mobile 390×844, and Arabic desktop 1440×900, but its README explicitly kept the harness outside CI.
- The existing frontend CI ran source tests and production compilation; the authenticated smoke job exercised API contracts, not browser rendering or screenshot artifacts.

## Implementation scope

- Harden the existing capture harness to assert a visible/non-empty Angular app root, no uncaught page errors, no horizontal overflow, and non-empty screenshots.
- Restrict browser network requests to the local static capture server. External origins are blocked and their origins are recorded in the manifest; no live API, login, session, or provider access is attempted.
- Run the capture harness after the exact-SHA frontend production build using ephemeral Playwright 1.57.0 + Chromium tooling. Do not add a runtime dependency or modify package manifests/lockfiles.
- Upload the three screenshots and manifest as a GitHub Actions artifact. Do not add a committed visual baseline or nondeterministic pixel-diff CI gate; reviewers inspect the artifact and may compare baselines manually on the same rendering environment.

## Acceptance

1. The exact-candidate Verify run completes with all 13 jobs SUCCESS, including `all-checks-passed`.
2. The frontend production-build job runs the visual capture step successfully on the same full SHA.
3. The artifact contains all three named PNGs and `manifest.json`; each image corresponds to its stated viewport and locale.
4. A failed render, uncaught browser error, horizontal overflow, or missing/empty screenshot fails the CI job.

## Explicit limits and controls

- Signed-out login surfaces only; authenticated workspace views remain NOT RUN.
- This does not prove live/demo deployment, authenticated 390×844 or 1440×900 acceptance, live tenant A/B, provider SHA identity, published CSP/CORS, LKG, or rollback.
- No application behavior, API, migration, database schema, payment, pricing, secrets, provider settings, deployment, publish, Ready transition, merge, main, or PR #563 changes.
- Any migration/schema checks selected by the broad workflow-change fallback use disposable GitHub Actions PostgreSQL only; no persistent/shared/production database is targeted.

## Checkpoint state

Implementation is prepared in the same candidate commit as this record. Exact-head Verify and artifact evidence must be read after push; predecessor results do not transfer.

# Frozen neighboring work

PR #563 remains OPEN / DRAFT / UNMERGED at `365e04dd1816a285bc2064d145c51d02e687231a` and is not modified by this batch.


## First exact-head CI attempt and targeted correction

- Verify run `51888810552` on `e1bc0fb054462b84af4e717d938f5e4801d65327`: COMPLETED / FAILURE. All jobs except `frontend-production-build` succeeded; `all-checks-passed` correctly failed because that required job failed.
- Backend regression: 1,785 passed, 2 skipped, 56 warnings. Angular production compilation succeeded.
- The Playwright install step failed before capture: `ubuntu-latest` resolved to `ubuntu26.04-x64`, unsupported by Playwright 1.57.0 for Chromium. The screenshot capture was skipped; no artifact was created. This does not indicate a visual assertion failure.
- The only corrective source change is to pin the existing `frontend-production-build` job to `ubuntu-24.04`, where Playwright 1.57.0 supports Chromium. No app code, dependency manifest/lockfile, screenshot assertions, or other CI job changes.
- A fresh exact-head Verify and artifact inspection are required; run 51888810552 remains a failed historical attempt and is not retried.


## Second exact-head CI attempt and targeted correction

- Verify run `51889574719` on `972db7f9b4802ef4898711ed927cbe00b892c77a`: COMPLETED / FAILURE. The `ubuntu-24.04` runner successfully installed Playwright 1.57.0 + Chromium, and the Angular production build succeeded.
- The visual capture timed out waiting for `app-root`. Exact-source inspection confirms the Angular root component selector is `aba-root` (`frontend/src/app/app.component.ts` and `frontend/src/index.html`); the harness had used the wrong selector.
- Only the capture harness selector is corrected from `app-root` to `aba-root`. All other render, overflow, same-origin, screenshot and artifact checks are retained.
- Backend regression: 1,785 passed, 2 skipped, 56 warnings. No screenshot was produced in this attempt; a fresh Verify is required to establish visual capture success.


## Third exact-head CI attempt and targeted correction

- Verify run `51890239619` on `173430895b89d4331b8413a15af8780533afeed3`: COMPLETED / FAILURE. Runner/Chromium installation and Angular build succeeded; the capture reached the rendered-content check.
- For Arabic mobile, the browser reported body text length 536 and document width 390 at viewport width 390 (no overflow), while the root host's own `getClientRects()` was empty. The Angular root host is layout-only; its rendered descendants own the visible boxes.
- The harness now checks for at least one visible descendant inside `aba-root` and measures text within that root. No application UI/CSS behavior changed; overflow, browser-error, same-origin, screenshot-size and artifact assertions remain.
- Backend regression: 1,785 passed, 2 skipped, 56 warnings. No screenshots were produced in this attempt; fresh exact-head Verify and artifact inspection remain mandatory.
