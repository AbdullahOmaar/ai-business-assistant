# Migration execution checkpoint — 2026-12-23

## Authorization and hard stop

Boss decision seq 57941 authorizes migration execution only after the target database identity is independently verified. No database identity evidence is currently available from Vercel or Neon. Therefore **0039–0043 have NOT been executed by this checkpoint**. Do not run Alembic, connect to a database, create a snapshot, or infer the target from repository configuration.

Required identity evidence (non-secret identifiers only): provider, project, branch, database name, demo/production classification, current Alembic revision, existing table inventory, and read-only confirmation that the DATABASE_URL binding in the existing Vercel API project resolves to the intended Neon database separate from Supabase. Never print or store the connection URL, credentials, host connection string, or secret values.

## Source review — code only, not live database evidence

| Revision | Source effect | Risk / preflight required | Downgrade |
|---|---|---|---|
| 0039_tenant_identity_profiles | Creates tenant_identity_profiles with business_id PK/FK, cascading tenant delete, profile fields and checks. No backfill. | Additive table creation; brief catalog/metadata locks expected. Verify businesses table exists and count existing profile rows (expected 0 before first application). Tenant isolation tests must pass. | Drops table and saved profiles; destructive. Use forward-only rollback (roll back app, retain schema). |
| 0040_legacy_core_access | Adds businesses.legacy_core_access default false; selects every business with no current plan assignment; sets marker true; inserts missing invoices.enabled, inventory.enabled, accounting.enabled settings as true. | **Permission widening risk unresolved.** This can grant module settings to every unassigned workspace where keys are absent. Must prove current effective permissions for every candidate workspace before running. Obtain candidate workspace count and identifiers, count existing settings per key, and compare effective permissions before/after. Confirm idempotency under interruption/retry; current code recomputes candidates and skips existing keys, but a partially completed run and duplicate setting keys need explicit DB constraints review. Row-by-row SELECTs plus bulk insert may be slow and hold locks; estimate from actual candidate count and indexes. | No-op intentionally; forward-only. |
| 0041_whatsapp_billing | Creates four tenant-scoped tables and indexes for counters, reservations, credit accounts/events. No rows or prices/caps are inserted. | Schema-only/additive. Table/index creation locks only the new tables; duration depends on catalog/DDL. Verify no application feature activation, no billing/pricing/cap values. | Drops tables/indexes and data; destructive. Forward-only rollback. |
| 0042_default_trial_plan | Adds platform_plans.is_default_trial with default false and a partial unique index where true. | Schema-only. Existing rows receive false, so existing duplicate plans do **not** violate the partial index as currently written. Reassess if any default-true data or altered default is proposed. Index creation may briefly block writes to platform_plans. No trial duration is set. | Drops index/column. Forward-only rollback. |
| 0043_tenant_queue | Creates tenant_copy_operations, durable_queue_jobs, durable_queue_steps and indexes; empty initially. Tenant FKs cascade on tenant delete; steps cascade on job delete. | Schema-only/additive. Review DDL locks and tenant isolation; verify queue/tenant-copy workers remain disabled until separately approved. | Drops tables/indexes and history. Forward-only rollback. |

Order: 0039 → 0040 → 0041 → 0042 → 0043.

## Mandatory trial and per-step evidence

1. Verify target identity first; stop if any identity field is missing or points to production/shared/real customer data.
2. Trial on a temporary database or separate Neon branch, using the same PostgreSQL major version and candidate app code. Run migration upgrade one revision at a time plus app tests and tenant-isolation tests.
3. Before any persistent demo DB operation, take and verify a restorable snapshot/backup. Prepare a forward-only recovery plan: stop immediately on error, preserve schema/data, roll back application code if needed, and repair only with a reviewed forward migration. Do not run destructive downgrade.
4. For each revision capture before/after: Alembic current revision; relevant table row counts; businesses candidate count; existing setting counts by key; rows inserted/updated; plan rows with is_default_trial=true; queue/tenant-copy row counts; index/constraint presence. No connection strings or secrets in evidence.
5. Execute only on a proven isolated demo DB after backup, one revision at a time, verifying after each. Any error or unexpected count means immediate stop.
6. 0040 must not expand effective workspace permissions beyond the pre-migration state. If the proof cannot be made, split/rework it or stop for Boss decision.
7. 0041 and 0042 are schema-only: no price/cap population, billing activation, or commercial trial activation. Trial remains 14 days, dynamic/admin-configurable only under separate product decision. WhatsApp commercial limits/prices remain separately governed and are not set by these migrations.

## Current verified status

- Repository branch: aiba/platform-tenant-identity-theme; PR #563 remains OPEN/DRAFT/UNMERGED.
- Source files for 0039–0043 were inspected on the branch. This is not evidence of a live database revision or table inventory.
- Vercel API project DATABASE_URL binding: NOT ACCESSIBLE / NOT VERIFIED.
- Neon provider/project/branch/database identity: NOT ACCESSIBLE / NOT VERIFIED.
- Neon vs Supabase separation: NOT VERIFIED live.
- Current Alembic revision and existing table counts: NOT RUN.
- Snapshot/backup: NOT RUN.
- Temporary DB trial and app/tenant-isolation tests for migration batch: NOT RUN.
- Persistent migrations 0039–0043: NOT EXECUTED.
- No production/shared database operation is authorized.

## CI checkpoint at source review

At SHA 85b11a398c23fb1bbcd328592709239aeff7f8b4, Actions run 51226978261 failed. Exact-head logs identify:
- Python CORS policy calls urlsplit(...).origin, but urllib.parse.SplitResult has no origin attribute; backend test collection and app import fail.
- Frontend generated origin-policy.ts is emitted with literal backslash-n separators, leaving the TypeScript module invalid.
- runtime-config-env.spec.mjs contains literal escaped newlines in inserted test source, causing JSON/syntax parse failure.
- Answer evaluation also failed; inspect its log independently after the structural failures are fixed.

Do not claim green CI until a new exact head passes all required jobs. This file is a state checkpoint, not migration authorization or a claim that any migration has run.

## Acceptance/CI continuation checkpoint — 2026-12-23 02:34 UTC

- Latest branch head: ae3c8242beb1710a90b07d341d99fde2072ea665.
- Commit 08aa8343b614a974cf340819466ee781219b1cb8 repaired Python SplitResult origin handling and escaped newline generation/test-source defects.
- Actions run 51228709672 on 08aa834...: answer-eval SUCCESS; authenticated-api-smoke SUCCESS; backend-container SUCCESS; backend-dependency-audit SUCCESS; frontend-dependency-audit SUCCESS; project-knowledge SUCCESS; release-chain SUCCESS; secrets-scan SUCCESS; detect-changes SUCCESS. frontend-production-build FAILURE (deployment mode typed as literal development, triggering TS2367 against demo/production). frontend-unit-tests FAILURE (Node ESM could not resolve extensionless ./origin-policy import). backend-accounting was still in progress at last job poll; overall run not green.
- Commit ae3c824... addresses the two frontend failures by typing DEPLOYMENT_MODE as the deployment-mode union and importing origin-policy.ts with its extension. No exact-head Actions run had appeared yet at checkpoint time; do not infer green.
- Cloudflare Pages check for 08aa834... was build-in-progress with deployment ID c735af98-c52c-4960-9d99-06835eb1bee5. This is build status, not served-content acceptance. No served runtime-config/CSP/API checks on 08aa834... or ae3c824... have been completed.
- PR description update was attempted but GitHub required an approval which was declined; this tracked state file is the durable checkpoint.
- Migration identity remains NOT VERIFIED: no Vercel read-only project setting access for DATABASE_URL binding metadata, and no Neon read-only project/branch/database access. Need temporary Viewer-equivalent access or owner-supplied non-secret evidence showing provider, project, branch, DB name, demo/production designation, current Alembic revision, table inventory, and binding target identity. Do not provide connection strings/values. No DB connection, backup, trial or migration execution.
- HOLD: no Ready/merge/deploy pending green exact-head CI, served Preview proof, Rifaat acceptance and authenticated 390x844/1440x900 screenshots. No new features.

## AIBA bundled pulse checkpoint — 2026-12-23 03:17 UTC

- Fix batch committed and pushed to the sole work branch: afd9c84040bfaac28798ca7476d9afa8c133d80c (parent d7132c32bb5bf09bcad4288011beb6e94293a7f7).
- Files changed: frontend/scripts/write-build-info.mjs; frontend/src/app/runtime-config.ts; frontend/scripts/runtime-config-env.mjs; frontend/scripts/runtime-config-env.spec.mjs; backend/app/cors.py; backend/tests/test_api_docs_gating.py; frontend/src/app/runtime-config.spec.ts; frontend/tools/live-release-smoke.mjs.
- Scope: explicit fail-closed deployment mode in Vercel preview/production and main Cloudflare branch; exact demo API alias validation from shared JSON policy; production exact custom origin; runtime validator uses generated origin policy; generated TypeScript mode has explicit union type; Node/Angular module import remains extensionless; shared probe header used by live browser runner; API docs subprocess test explicitly runs development mode; test fixtures aligned to exact-origin semantics.
- No main write, no force push, no merge, no deployment, no secrets.
- Exact-head CI for afd9c840... had not appeared in commit workflow-run listing at checkpoint time. Prior run 51230714863 applies only to d7132c3 and failed. Do not infer green.
- Branch inventory: current read enumerated 44 branch names, but full per-branch commit timestamp, compare-to-main counts, PR mapping, deployment linkage and session linkage have not all been collected. No branch merged or deleted. Full inventory remains outstanding for Boss/Rifaat before any branch action.
- Cloudflare build for d7132c3 failed (deployment 774d8336-3dbe-4581-9f27-8cea4ef4be86). No build/deployment result yet for afd9c840...; no served runtime config/CSP/API proof.
- Migration identity remains blocked. Need temporary read-only Viewer-equivalent access to existing Vercel API project and intended Neon project, or owner-supplied non-secret provider/project/branch/database and binding evidence plus current Alembic revision/table inventory. No database connection, backup, trial, or migration execution.
- NOT RUN: live runtime-config; CSP; API health/readyz/version; browser CORS; demo login/session; 390x844 and 1440x900 authenticated screenshots; hosted tenant A/B isolation; --skip-write no-POST proof; read-only smoke; synthetic session; migration target identity/backup/trial; complete branch inventory; Hobby terms primary-source verification.
- HOLD: PR #563 remains Draft/Open/Unmerged. No Ready/merge/deploy until green exact-head CI, live proof at both viewport sizes, and explicit Rifaat acceptance.

## AIBA pulse 05:18 EET — follow-up checkpoint

- Current PR #563 head: aa4257e0fc4655a295625240108ecb693f69c0ed; parent 3c66513e36f2caa697cc40c0d898b0794000a622; base main 8ca100e394bdfcecd7991cbe249ce349340cc40a.
- Fix: Node 22 ESM runtime now imports generated `origin-policy.mjs` with an explicit extension; generator emits matching `origin-policy.d.mts` declaration for Angular/TypeScript. No TS suppression, no relaxed origin rules. Generated module derives values from backend/app/origin-policy.json.
- CI run 51236420446 on 3c66513: frontend-unit-tests failed exactly with ERR_MODULE_NOT_FOUND for extensionless ./origin-policy imported by runtime-config.ts; 975/976 tests passed. frontend-production-build, backend-accounting, answer-eval and all other listed jobs succeeded; backend-accounting was success, docs-gating subprocess included in that successful job. Run 51236040605 on afd9c84 was cancelled, backend-accounting cancelled, frontend-unit-tests failed, build succeeded, answer-eval succeeded. Therefore no claim that afd9c84 CI completed green.
- Run 51238435069 was created for exact head aa4257e0... and was queued at checkpoint time. It must finish and be read by exact SHA before acceptance.
- 3c66513 did have Actions run 51236420446. Earlier report that no run existed was premature because the workflow had not yet surfaced when first queried. This run is PR event, not evidence of paths-filter omission.
- Current branch list API returned 48 names on one page (page 1: 48, page 2: empty); earlier 44-name inventory was incomplete, not evidence four branches were added. Current work branch compares 663 ahead / 0 behind main and PR reports 152 changed files. This is a material scope anomaly requiring file-by-file classification; no merging or deleting branches.
- Branch-level full timestamps, compare-to-main, PR/deployment/session linkage remain incomplete. No branch merged/deleted.
- --skip-write source currently exits before demo-session POST and returns explicit skipped flows; tests include an assertion that all requests are GET and no /api/v1/demo/session URL occurs. This is source/test evidence only; test result on new head pending.
- Cloudflare deployment/content for aa4257e0... not yet verified. Prior 3c66513 check did not provide accessible served content.
- Migration identity remains BLOCKED: no non-secret platform evidence tying Vercel API DATABASE_URL to the intended Neon project/branch/database. No migration executed.
- NOT RUN: exact-head CI completion; Cloudflare deployment and served runtime config/CSP/API; health/readyz/version and frontend/backend commit linkage; browser CORS; demo login/session; authenticated 390x844/1440x900 screenshots; tenant A/B hosted isolation; live skip-write request capture; Neon identity/backup/trial/migrations; full branch inventory; Vercel terms primary-source check.
- HOLD: PR remains Draft/Open/Unmerged; no Ready/merge/deploy absent green exact-head CI, live acceptance, and explicit Rifaat acceptance.
