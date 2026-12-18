# Issue #242 — Initial bundle recovery

**Status:** In progress  
**Owner:** Project Master (single writer)  
**Branch:** `aiba/issue-242-initial-bundle-recovery`  
**Base:** `cc0b951f0069adcc1eed11a8912c71a6cc10d056` (`main`, verified 2026-12-18)  
**Frozen branch:** `master/nov-2026-phase-1-runtime-qa` (preserved; no writes)

## Plan (before code)
1. Reproduce the current production-build initial total on the exact base SHA and retain the complete chunk table.
2. Trace the largest initial chunks to statically imported feature code and identify safe Angular `@defer` / dynamic-import boundaries. Keep startup, sign-in, first workspace navigation, PWA, RTL/LTR, and permission checks intact.
3. Apply only evidence-led lazy-loading/code-splitting changes; do not alter the 700 kB warning / 1 MB error budgets.
4. Rebuild and compare before/after using the same Angular production build command and the same CI runner/environment; target initial total <=700 kB.
5. Run frontend tests, production build, dependency audit, and exact-head GitHub Actions; review the full diff and update the existing task ledger.
6. Reassess #481 against current main and preserve/record it without merging stale work. Keep #552 open and unmerged; record owner decision and live Odoo cashier proof as outstanding.
7. Open one PR, complete maintainer self-review and required checks, merge only when all gates pass, then verify main CI and automatic deployment. Live screenshots at 390/1440 remain external evidence if browser access is unavailable.

## Acceptance
- Baseline and candidate initial-bundle totals captured from the same build process; candidate <=700 kB. No budget increase.
- Startup/authentication, lazy feature entry, PWA, route state, permission guards, and Arabic/English RTL/LTR regressions covered by existing or focused tests.
- Exact PR-head required checks green; no skipped required check treated as PASS.
- Full diff self-review and merge readiness documented.
- Merge SHA and main CI verified. Deployment and live UI are reported separately; no live claim without deployed-SHA and browser evidence.
- #481 disposition documented; #552 explicitly remains unmerged pending owner financial authorization and live Odoo cashier acceptance.
