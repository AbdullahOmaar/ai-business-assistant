# Execution checkpoint — 2026-12-25 19:38 EET

**Branch:** `aiba/plat-02-trial-01`  
**Parent SHA:** `4d30e7a9a655f66331a182337f45e51b712c395c`  
**Scope:** read-only verification plus this documentation checkpoint. No functional source changes, migrations, provider writes, payment actions, deployment, merge, or PR state changes.

## Frozen PR and CI evidence

- PR #563 remains Open / Draft / Unmerged / HOLD at `365e04dd1816a285bc2064d145c51d02e687231a`. This branch was not modified.
- PR #568 remains Open / Draft / Unmerged, with base `aiba/platform-tenant-identity-theme` and head `4d30e7a9a655f66331a182337f45e51b712c395c`.
- Verify run #4828 (`51822224593`) for the exact parent SHA completed successfully. `all-checks-passed`, `backend-accounting`, `backend-container`, frontend unit tests and frontend production build succeeded. `answer-eval` and both dependency-audit jobs were skipped. Separate provider checks remain non-green: Cloudflare Pages failed, and the Semaphore push pipeline status is failure. These are not the Verify workflow conclusion.

## Vercel deployment guard — exact branch scope

On `aiba/plat-02-trial-01`:

- `frontend/vercel.json` contains `git.deploymentEnabled` with `**: false`, `main: true`, and `demo-preview: true`; the existing frontend build command/output configuration remains present.
- `backend/vercel.json` contains the same three-rule allowlist. The backend project Root Directory is documented as `backend`.
- `docs/PRODUCTION_DEPLOYMENT.md` records the two-project shared daily allowance, batch-only release process, one fast-forward of `demo-preview` after the frozen batch passes tests, and the prohibition on using Ignored Build Step to save quota.

Vercel Git Configuration documentation says unspecified branches default to enabled, minimatch patterns apply to multiple branches, and when multiple rules match, any matching `true` enables deployment. The `**` rule is therefore important for slash-containing branch names; the exact `main` and `demo-preview` exceptions remain enabled. Reference: https://vercel.com/docs/project-configuration/git-configuration

**Important boundary:** these files are present on this work-branch head only. A read-only comparison found that frozen PR #563 branch does not contain either deployment guard file/key, and current `main` also has no deployment guard in `frontend/vercel.json` and no `backend/vercel.json`. PR #563 is frozen and was not touched. Thus this checkpoint proves the work-branch configuration, not a retroactive lock on #563 or a lock already active on `main`. `main` currently remains deployment-enabled by Vercel documented default; if the guard files are eventually propagated to `main`, the explicit `main: true` rule preserves production deployment.

No Vercel deployment was manually initiated in this pulse. The available GitHub connection does not expose Vercel project usage/deployment inventory, so the exact Vercel daily-consumption counter is **NOT independently verified**. No claim of zero quota consumption is made. Vercel account/project settings and effective Root Directory values remain unverified.

## CAPS-01B — blocked before implementation

Issue #566 already defines the commercial values and requires a written counting contract before arithmetic is connected:

- Service: Basic / Growth / Pro = 300 / 1,000 / 2,000.
- Offers: Basic / Growth / Pro = 10 / 30 / 60, separate from service.
- Top-up: 100 units = EGP 490 / SAR 30.
- All are configurable defaults with tenant/plan and country/currency scope, effective dates, versioning and immutable audit. No unlimited tier, provider activation, real paid sends, payment collection or money movement.

The current code has separate service/offer reservation categories and tenant-scoped idempotency. However, inspected `whatsapp_api.py` call sites are service/system replies; no authoritative offer sender/event path was found. Issue #566 requires the offer event and counting unit to be specified before implementation and sequences this work after PR #563 own acceptance gates. Therefore no ordinary assistant reply was relabelled as an offer, no campaign sender was invented, and no CAPS code or migration was changed.

**Named blockers:** (1) PR #563 remains HOLD; (2) no approved server-authoritative offer-send event/dispatch path; (3) no approved counting unit/event and reset/rollover semantics.

## SUB-01 — existing foundation; lifecycle decisions still required

- `platform_plan_assignments` and `platform_plan_audit_events` remain the canonical assignment/history and audit stores. No second subscription table is proposed.
- Trial duration resolves tenant override > selected published plan limit > 14-day default. The default remains 14 days, never 10. Existing assignment timestamps remain snapshots.
- The current work branch already prevents a second historical `trialing` assignment under a tenant Business row lock and records the assignment/audit event atomically.
- The assignment endpoint still lacks an explicit old-state-to-new-state transition matrix and a defined expected-current/idempotency contract for stale or repeated administrative writes. Expired assignments can become ineffective by date without materializing an `expired` status.

**Named owner decisions/blockers:** allowed transitions (especially `paused → active` and renewal after expiry); whether expiry is materialized or derived; retry/idempotency and stale-write semantics. Grace/extension remains disabled and owner-reserved. No new subscription table, migration, or implementation was added.

## SUB-02 — specification not found

Repository issue search for `SUB-02` returned zero matching issues. The available research plan names SUB-05 as a later task, not SUB-02. No SUB-02 contract or acceptance criteria were found in the inspected repository sources. Implementation is blocked until its exact issue/specification is identified; no adjacent subscription feature was guessed.

## Identity and migrations

- `tenant_identity_profiles` remains the canonical tenant identity table/model.
- The inspected migration file `0039_tenant_identity_profiles.py` creates that same canonical table; no second identity table was introduced.
- Migration 0039 was not executed or modified in this pulse. It is not treated as permission to run against any database; the stated rejection of 0039 as-is remains respected.
- No migration was run against permanent, production, shared, or unknown-identity databases. No temporary PostgreSQL migration trial was initiated in this documentation-only checkpoint.

## Actions and remaining evidence

- No changes to PR #563, no merge/Ready transition, no production/live deployment, no `demo-preview` movement, no provider writes, no payments, no secret or settings changes.
- This is a documentation-only checkpoint. Functional CAPS-01B and further SUB-01/SUB-02 implementation remain blocked by the named contracts/dependencies above.
- Exact Vercel quota consumption, actual Vercel account settings, and effective project Root Directories remain NOT VERIFIED.
- New exact-head Verify evidence is required for this checkpoint commit; the parent run #4828 is not evidence for the new commit.