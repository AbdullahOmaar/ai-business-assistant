# S1-08A — deterministic LKG inventory and rollback preparation

**Scope:** repository-side preparation and read-only inventory only. This does
not authorize deployment, provider writes, rollback, database operations,
authenticated sessions, runtime probes, or live rehearsal.

Canonical policy: `docs/ROLLBACK_RUNBOOK.md`,
`docs/ROLLBACK_FORWARD_ONLY.md`, `docs/LKG_RELEASE_RECORD_TEMPLATE.md`,
and `docs/DEPLOYMENT_IDENTITY_ACCEPTANCE.md`.

## Candidate qualification — API and Web are independent

A candidate is eligible only when every item below is independently evidenced.
Missing, malformed, future-dated, ambiguous, or contradictory evidence is a
hard **STOP**; it is never treated as a warning or inferred from a green CI run.

1. **Origin and immutable deployment URL:** record `origin_url` separately
   from `immutable_url`. The origin is exactly `https://host[:port]` with no
   path, query, fragment, username, or password. It must equal the canonical
   origin parsed from the immutable deployment URL. Runtime probes must report
   the same surface-specific origin.
2. **Provider correlation:** record and cross-check repository, PR number,
   provider, project, deployment ID, immutable URL, origin, environment,
   source branch, and full 40-character source SHA. All values must describe
   the same deployment; no value may be inferred from a PR comment or short SHA.
3. **Terminal provider state:** provider result must be a successful terminal
   state. Pending, unknown, failed, cancelled, or timed-out means STOP.
4. **Prior Owner acceptance:** reference and timezone-aware, non-future time
   for the exact same SHA, surface, and environment.
5. **Runtime identity:** API requires HTTP 200 `/health=ok`, HTTP 200
   `/readyz=ready`, and `/version` full identity matching the candidate SHA
   prefix. Web requires HTTP 200 and served build fingerprint matching the
   candidate SHA prefix. Runtime origin must match the candidate origin.
   API-only fields cannot satisfy Web evidence and vice versa.
6. **Compatibility evidence:** record review reference, reviewer, review time,
   current and candidate schema revisions, API contract revision, data
   contract revision, and the reviewed dependent-release list. Compatibility
   must be explicitly true; missing/unknown revisions or dependents means STOP.
7. **Recovery target identity:** identify a separate inventory recovery-target
   record by candidate ID, deployment ID, immutable URL, surface, provider,
   project, environment, branch, and full SHA. Its availability, explicit
   read-access verification, evidence, and timezone-aware verification time
   must be present and must match the exact referenced record. Missing read
   access is an explicit STOP condition. A generic “available” flag without the target identity
   is insufficient.

Provider “Ready”, green GitHub Verify, a version prefix alone, recency, or a
URL without provider correlation never qualifies a candidate as LKG. Never
infer a full SHA from a prefix.

## Read-only inventory — 2026-12-26

Machine-readable record: `lkg-candidate-inventory-2026-12-26.json`.
The current Vercel API Ready Preview, Cloudflare Pages failure, and Vercel
quota failures remain **NOT VERIFIED AS LKG**. The record deliberately leaves
uncorrelated identity, compatibility, runtime, and recovery-target fields
unknown/null. No recovery target is asserted available. API and Web remain
independently **NOT VERIFIED AS LKG**; global decision is **STOP**.

## Deterministic decision and STOP conditions

1. Capture incident, timestamp, affected surface, current deployment ID, URL,
   and full SHA; preserve sanitized evidence only.
2. Stop release progression for the affected surface.
3. Qualify the API and Web LKG independently. Never substitute one surface for
   the other.
4. STOP on provider failure/unknown state, provider-correlation mismatch,
   origin/runtime identity mismatch, incompatible or unknown schema/API/data
   contract, missing/unreadable/mismatched recovery target, future or unknown
   evidence, or missing explicit approval.
5. If read access to the recovery target is missing or compatibility is unknown or unsafe, STOP and fix forward. No database
   downgrade, reverse migration, restore-overwrite, or migration-history edit.
6. Prepare incident, current and target identities, all evidence references,
   compatibility record, and the exact proposed surface/target/action.
7. **STOP — authorization boundary:** no provider action is permitted by this
   runbook, a Fast Path, a manager role, a release checklist, or S1-08A
   acceptance. Execution requires a separate, explicit, one-time Owner/Boss
   approval naming the exact surface, immutable target deployment ID/URL, and
   action. Approval for one surface/target/action grants no authority for any
   other surface, target, database operation, or future action.
8. Only after that separate approval may an authorized operator execute the
   named provider action. Verify the same surface and target afterward. On
   failed verification, STOP and escalate; never perform blind repeated
   rollbacks.

## Offline guard and tests

```bash
python scripts/validate_lkg_evidence.py
(cd backend && python -m pytest -q tests/test_validate_lkg_evidence.py)
```

The direct negative-test module lives in `backend/tests/`, matching the `backend-accounting` pytest root (`backend/` and `testpaths = ["tests"]`). Do not claim CI collection until the exact-head `backend-pytest-results/pytest.xml` artifact contains `tests.test_validate_lkg_evidence` and all three negative cases.

The canonical `scripts/validate_lkg_evidence.py` guard performs no network, provider, runtime, or database calls. Its direct tests exercise incomplete LKG evidence, provider-identity mismatch, and invalid rollback authorization through `validate_inventory()`. Repository presence alone is not CI proof; exact-head backend artifact collection is required.

## Hard boundaries

- No provider writes, manual deploy/publish, rollback, settings changes, live
  session, or runtime probes in S1-08A.
- No merge, Ready, force push, new branch, or permanent/production/unknown DB.
- Only job-owned ephemeral PostgreSQL is allowed for CI trials.
- Never mix API and Web identities or include secrets, credentials, cookies,
  database URLs, or customer data.

S1-08A is repository-side preparation only. S1-08B live LKG/rollback rehearsal
remains **NOT RUN / NOT AUTHORIZED** and requires its own Owner/Boss gate.
