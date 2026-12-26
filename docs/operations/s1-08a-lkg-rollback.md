# S1-08A — deterministic LKG inventory and rollback preparation

**Scope:** repository-side preparation and read-only inventory only. This does
not authorize deployment, provider writes, rollback, database operations,
authenticated sessions, or live rehearsal.

Canonical policy: `docs/ROLLBACK_RUNBOOK.md`,
`docs/ROLLBACK_FORWARD_ONLY.md`, `docs/LKG_RELEASE_RECORD_TEMPLATE.md`,
and `docs/DEPLOYMENT_IDENTITY_ACCEPTANCE.md`.

## Candidate qualification

Evaluate API and Web independently. A candidate qualifies only with all of:
1. Provider deployment ID and immutable canonical HTTPS URL.
2. Surface, environment, source branch, and provider-correlated full 40-char SHA.
3. Successful terminal provider deployment state.
4. Prior Owner acceptance reference and timezone-aware timestamp for the exact
   same SHA, surface, and environment.
5. Runtime identity: API HTTP 200 /health=ok, /readyz=ready, /version commit
   equals SHA prefix; Web HTTP 200 and served build fingerprint equals SHA prefix.
6. Explicit compatibility review covering schema, API/data contract, security,
   and dependent releases.
7. Timestamped read-only evidence that the exact recovery target remains available.

Missing, malformed, mismatched, or contradictory evidence means **NOT VERIFIED
AS LKG**. Provider Ready, green GitHub Verify, recency, or a version string alone
never qualifies a candidate. Never infer a full SHA from a prefix.

Run the offline guard and tests:
```bash
python scripts/lkg_inventory_validator.py
python -m unittest discover -s tests -p 'test_lkg_inventory_validator.py' -v
```
No network, provider, or database calls are made. The guard rejects any
candidate marked VERIFIED AS LKG while mandatory evidence is incomplete.

## Read-only inventory — 2026-12-26

Machine-readable record: `lkg-candidate-inventory-2026-12-26.json`.
- Vercel API Ready Preview is recorded from PR comment 8072002696, but no
  provider-correlated full SHA, prior Owner acceptance, runtime checks,
  compatibility review, or recovery-target evidence is available.
- Cloudflare Pages Web build failed; PR comment 8072001925 identifies
  deployment 28d5c5d3-0023-476d-82ba-92e8da1d36be. Root cause/log unavailable.
- Vercel Web and API attempts hit api-deployments-free-per-day quota in comments
  8072002287 and 8072008405; no deployment identity was supplied.

API and Web verdicts: **NOT VERIFIED AS LKG**. This is a point-in-time record,
not a live provider query.

## Deterministic rollback decision

1. Capture incident, timestamp, affected surface, current deployment ID, URL,
   and full SHA; preserve sanitized evidence.
2. Stop progression for the affected release.
3. Select and qualify LKG independently for each affected surface.
4. Verify schema/API compatibility. If unknown or unsafe, STOP and fix forward.
5. Confirm exact provider recovery target availability by read-only evidence.
6. Prepare incident, current/target identities, evidence, compatibility,
   decision owner/time, and exact surface/target/action.
7. **STOP:** no provider action until explicit Owner authorization names the
   surface, exact deployment target, and action.
8. After separately authorized execution, verify that same surface and target.
   API: health/readiness/version. Web: HTTP 200/build fingerprint. If failed,
   stop and escalate; no blind repeated rollback.

## Hard boundaries

- No provider writes, manual deploy/publish, rollback, settings changes, live
  session, or runtime probes in S1-08A.
- No merge, Ready, force push, new branch, or permanent/production/unknown DB.
- Database recovery is forward-only: no downgrade, reverse migration,
  restore-overwrite, DROP/TRUNCATE, or migration-history edits.
- Only job-owned ephemeral PostgreSQL is allowed for CI trials.
- Never mix API and Web identities or include secrets, credentials, cookies,
  database URLs, or customer data.

S1-08A closes after this procedure, inventory, automated rejection tests, and
terminal-green exact-head Verify are committed. Live LKG/rollback rehearsal is
S1-08B: **NOT RUN / NOT AUTHORIZED**.
