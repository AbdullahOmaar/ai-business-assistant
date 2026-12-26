# Rollback runbook (3A-702 — Phase 2 A2)

A rollback undoes a bad deploy. It is not a fix, and it is not a data
restore: the faulty change stays out until it is fixed on a branch and
merged through QA, and lost data is recovered by the backup/restore
drill program (`docs/BACKUP_RESTORE_DRILL.md`), never by rolling back
code.

## When to roll back

Roll back when one of these is true after a deploy, and the deploy is
the cause:

- `scripts/production_smoke.py` exits non-zero against production
  (a flow failed, or the versions diverged);
- Sentry shows a sharp error-rate rise or a new crash in the deployed
  release;
- a wrong release was deployed (the live `/version` is not the
  intended release);
- a security incident requires the release off production now.

Do not roll back on a hunch. The smoke verdict and Sentry are the
evidence; a single transient connection drop is not — the smoke
script retries transport failures before it fails.

## Who decides, who runs it

- **Decision:** the manager. The person on call executes; the manager
  is notified the moment the decision is taken.
- **Notify:** `#ops-room` (coordination floor) and `#ci-alerts`, plus
  the manager directly. One message, this shape:

  > Rollback: <project> <release> → <previous release>. Reason:
  > <smoke FAIL / Sentry spike / wrong release>. Decided by <name>
  > at <time>. Verification after: <smoke result>.

- A rollback is recorded in `docs/RELEASE_EVIDENCE_REGISTER.md` the
  same day, with what was rolled back, why, and the smoke result
  after it.

## Deploy rollback — two paths

**Fast path — Vercel instant rollback.** Revert the deployment to
the previous production deployment in the Vercel dashboard. Use this
when production is broken now. It is the fastest way back to a known
good state, but it leaves main ahead of production — so it must be
followed by the repo path the same day.

**Repo path — revert-merge PR.** `git revert <merge-commit>` of the
faulty merge, opened as a PR and merged through QA like any other
change (PASS + green CI). Grouped deploys roll back as a group: revert
the whole group, never one part of it. After either path, main and
production must agree again — that is what the smoke script verifies.

## Database migration recovery — forward-only

Persistent database recovery is **forward-only** and follows
`docs/ROLLBACK_FORWARD_ONLY.md`. An application rollback never authorizes
a schema downgrade. Never run `alembic downgrade`, a down/reverse migration,
destructive inverse SQL, restore-overwrite, or manual migration-history edits
against a persistent, shared, production, or unidentified database.

- Reproduce migration and compatibility issues only against disposable CI
  PostgreSQL with synthetic fixtures. CI migration jobs must use only their
  job-owned ephemeral PostgreSQL service; they must not inherit or target a
  persistent `DATABASE_URL`.
- Correct incompatibilities through a reviewed additive, backward-compatible
  forward migration or application fix, preserving existing records and audit
  history. Verify old/new application compatibility where required.
- A migration applied to a persistent environment is not reversed as part of
  application rollback. Any persistent migration or recovery action requires
  its own explicit owner authorization and a separately reviewed procedure.
- Do not run migrations from a hosting build environment or use a provider's
  build-time database connection as a recovery mechanism.

## Verification after a rollback

1. Run `scripts/production_smoke.py` — exit 0 is required before
   anyone calls the rollback done.
2. `/version` must report the rolled-back release on the affected
   surface, and `/readyz` must be ready.
3. Record the rollback row in the evidence register the same day.

If the smoke still fails after the rollback, the fault is not the
deploy — escalate to the manager with the smoke output; do not roll
back further blindly.

## Known-good deployment (LKG) selection and evidence contract

A previous deployment is not "known good" merely because it exists or is marked successful by the hosting provider. Select an LKG independently for each affected surface (API and Web); do not assume one surface's deployment is the other's recovery target.

A deployment qualifies as LKG only when all of the following are recorded and independently verified:

1. **Immutable identity:** provider deployment ID, canonical deployment URL, surface (API or Web), full 40-character source commit SHA, environment, and successful terminal deployment status.
2. **Known accepted baseline:** the exact SHA was previously accepted by the owner for the same surface and environment. Record the acceptance/checkpoint reference and timestamp; a green build alone is not owner acceptance.
3. **Runtime evidence:** for API, the live `/health` and `/readyz` checks passed and `/version.commit` matched the first 12 characters of the recorded full SHA. For Web, the canonical origin returned HTTP 200 and its served build fingerprint matched the recorded SHA. Record timestamp and evidence artifact/run ID.
4. **Compatibility:** no known unresolved incident, security issue, data-contract incompatibility, or dependent release that makes the candidate unsafe to restore. A code rollback does not restore data.
5. **Recoverability:** the provider's existing rollback/redeploy target is identifiable and available. Confirm the target by read-only metadata only; do not change provider settings as part of LKG selection.

If any item is missing, label the candidate **NOT VERIFIED AS LKG** and STOP. Never promote a deployment to LKG based solely on recency, provider "Ready" status, a successful build, a matching version string without immutable deployment metadata, or an undocumented verbal claim.

### Rollback decision and execution record

Before any rollback, record: incident/reason; affected surface(s); current deployment ID + full SHA; selected LKG deployment ID + full SHA; evidence that the LKG meets all five criteria; decision owner and timestamp; and the exact recovery action authorized. A rollback is a provider-side state change and is **not authorized** by an acceptance-only checkpoint. Execute only after explicit owner authorization for the named surface and target. Never make repeated rollback attempts blindly.

After an authorized rollback, verify the affected surface against the LKG deployment ID/full SHA and repeat its applicable read-only health/readiness/version or Web build-fingerprint checks. Record results and time in `docs/RELEASE_EVIDENCE_REGISTER.md`. If verification fails, STOP and escalate; do not roll back further by guesswork.

### PR #563 acceptance-window constraint

For PR #563 while it remains HOLD, LKG work is identification and read-only evidence only. No rollback, redeploy, merge, migration, database access, provider setting change, or production write is permitted by the acceptance plan. The existing rule that code rollback does not reverse database migrations remains unchanged.

