# Issue #242 — Initial bundle recovery

**Status:** Candidate validated on exact PR head; awaiting final documentation-only CI and merge  
**Owner:** Project Master (single writer)  
**Branch:** `aiba/issue-242-initial-bundle-recovery`  
**Base:** `cc0b951f0069adcc1eed11a8912c71a6cc10d056` (`main`, verified 2026-12-18)  
**Frozen branch:** `master/nov-2026-phase-1-runtime-qa` (preserved; no writes)

## Baseline — exact current-main build

- Source SHA: `cc0b951f0069adcc1eed11a8912c71a6cc10d056` (`main`).
- GitHub Actions run: [48291476059](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/48291476059), job `frontend-production-build`, 2026-12-09.
- Command: `npx ng build` after the repository's `npm test` build script; the same production Angular configuration and hosted runner will be used for the candidate.
- Initial total: **759.48 kB raw / 166.39 kB estimated transfer**, 59.48 kB above the existing 700 kB warning threshold; the 1 MB error threshold remains unchanged.
- Largest initial chunks: main 343.16 kB; shared chunk 148.38 kB; global styles 76.14 kB; shared chunk 39.11 kB; polyfills 34.59 kB; shared chunk 33.48 kB. Remaining 16 initial chunks total approximately 82.70 kB.
- This is the measured baseline for the same SHA used to create the working branch; the older 656.24 kB measurement belongs to a different SHA and is not used as the comparison baseline.

## Plan (before code)
1. Reproduce the current production-build initial total on the exact base SHA and retain the complete chunk table.
2. Trace the largest initial chunks to statically imported feature code and identify safe Angular `@defer` / dynamic-import boundaries. Keep startup, sign-in, first workspace navigation, PWA, RTL/LTR, and permission checks intact.
3. Apply only evidence-led lazy-loading/code-splitting changes; defer rarely visited standalone surfaces behind their existing activation/permission guards; remove confirmed unused root imports; do not alter the 700 kB warning / 1 MB error budgets.
4. Rebuild and compare before/after using the same Angular production build command and the same CI runner/environment; target initial total <=700 kB.
5. Run frontend tests, production build, dependency audit, and exact-head GitHub Actions; review the full diff and update the existing task ledger.
6. #481 was closed as superseded after verifying all three CSS fixes already exist on current main; its branch remains preserved. Keep #552 open and unmerged; record owner financial authorization and live Odoo cashier proof as outstanding.
7. Open one PR, complete maintainer self-review and required checks, merge only when all gates pass, then verify main CI and automatic deployment. Live screenshots at 390/1440 remain external evidence if browser access is unavailable.

## Implemented candidate scope (validated on exact PR head)

- `AttendancePageComponent` loads only when a public attendance token is present.
- `ExperienceCenterComponent` loads only when the user opens the Experience Center.
- `PaymentsWorkspaceComponent` and `TaxesWorkspaceComponent` load only when their corresponding tabs are selected; the owner-only tax guard is unchanged.
- `InvoiceDetailDrawerComponent` loads only when an invoice detail drawer is opened.
- The remaining inline customer, product, and invoice workspaces are now deferred as whole tab surfaces, so their large template code and tab-only controls do not ship in the startup shell.
- The mobile-only app header is code-split and fetched when its placeholder enters the phone viewport (max-width 760px); a compact placeholder retains the page and workspace names while loading, and a localized status fallback appears if the chunk fails. Desktop keeps the original header hidden and does not fetch this mobile-only component.
- Extracted the Experience Center disabled-response classifier into a tiny side-effect-free utility so handling a demo API response does not eagerly import the deferred page module.
- Consolidated a duplicate `1.17.0` release-history entry that caused the release-history uniqueness regression.
- Moved the root shell's CSV serializer to a dynamic import used only after an owner starts a current-list export; the payments and reports surfaces retain their own feature-local use of the same safe serializer.
- Removed two unused root imports (`AbaMetricCardComponent`, `AbaQuickAccessCardComponent`) identified by Angular NG8113 warnings.
- Added source regression assertions for each deferred boundary, the mobile header split, CSV on-demand loading, and designed placeholder/error states.

## Exact-head validation — 2026-12-18

- Candidate SHA: `7f6f4924612470616c3b4a4dd79ee4a34bb45be9`.
- Workflow: [50390654697](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/50390654697) — **success**, exact candidate SHA.
- Frontend regression suite: **962 passed / 0 failed**.
- Production build: **Initial total 689.49 kB raw / 152.16 kB estimated transfer**; no initial-budget warning. This is **69.99 kB (9.2%) lower** than the exact-main baseline of 759.48 kB, using the same `frontend-production-build` workflow and `npx ng build` command. Existing 700 kB warning and 1 MB error budgets are unchanged.
- `release-chain`, `project-knowledge`, `secrets-scan`, `frontend-unit-tests`, `frontend-production-build`, and `all-checks-passed`: success. Backend jobs and dependency audits were correctly skipped by the workflow's path selector because this is a frontend-only code change with no backend or dependency-manifest changes.
- Preview evidence for this candidate: Cloudflare Pages branch preview deployed successfully; Vercel Web and API preview statuses are Ready. These are previews, not production proof.
- Browser limitation: direct browser access to the preview and current production domains failed in this session; Vercel account tools returned 403 invalidToken. No screenshot, deployed production SHA, production alias, or live user journey is claimed here.

## Release-version constraint

The repository release-chain check requires all checked-in version surfaces to agree. Keep frontend package/lock, backend version, Service Worker semantic version, and the latest release-guide `version`/`apiVersion` at **1.17.0** for this web-only performance release. The build-info script rotates the Service Worker cache with the exact commit SHA. The final merge title must include `[release-web]` only; do not change or deploy the API and do not run migrations.

## Acceptance
- [x] Baseline and candidate initial-bundle totals captured from the same build process; candidate <=700 kB. No budget increase.
- [x] Frontend regression suite 962/962 and focused lazy-boundary, placeholder, CSV and mobile-header guards pass. Manual browser journey/PWA verification remains pending.
- [x] Exact PR-head GitHub Actions `all-checks-passed` is green. Jobs skipped by the selector are recorded as skipped, not passed.
- [ ] Full final diff self-review and merge readiness packet (in progress).
- [ ] Merge SHA and main CI verified. Deployment and live UI are reported separately; no live claim without deployed-SHA and browser evidence.
- #481 disposition documented; #552 explicitly remains unmerged pending owner financial authorization and live Odoo cashier acceptance.
