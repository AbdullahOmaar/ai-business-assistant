# Recovery and rollback policy — forward-only

Status: policy documentation only. No rollback, restore, redeploy, migration, or provider action is executed or authorized by this document.

## Core rule

Database recovery is forward-only. Once a schema/data migration has been applied to a persistent environment, do not run a down migration, reverse destructive SQL, restore an older database snapshot over newer writes, or manually edit migration history to make application code fit the old schema.

Correct incompatibilities by preparing a reviewed, additive, backward-compatible forward change. Preserve existing records and audit history.

## Application recovery

- Prefer a previously verified application build only when it is compatible with the current schema and data contract.
- If the previous application build is not schema-compatible, keep the release gated and prepare a forward fix; do not deploy it merely because it was the previous build.
- Keep API and Web LKG identities separate. A rollback decision for one surface does not imply the other surface is safe to roll back.
- Any application redeploy or provider change requires its own explicit release authorization and provider/quota availability. This document does not authorize either.

## Database and migration recovery

1. Stop the release progression; capture the exact source SHA, migration revision, provider deployment IDs, and sanitized error evidence.
2. Determine whether the migration ran and on which identified database. If the database identity is unknown, stop; do not connect or retry.
3. Reproduce the issue on disposable PostgreSQL in CI using synthetic fixtures only.
4. Design a forward-only repair: additive column/table/index or compatible data correction with explicit preservation, idempotency, and audit semantics. Never assume a destructive inverse is safe.
5. Review generated SQL and lock/availability impact. Verify old and new application versions against the transitional schema where compatibility is required.
6. Apply only through a separately authorized, serialized migration process after all release gates. The CI migration test may use only its ephemeral PostgreSQL service; it must not point at persistent, shared, production, or unidentified databases.
7. Verify resulting schema revision, data invariants, health/readiness/version, and tenant-isolation tests. Record the new state as a new LKG; do not overwrite the historical record.

## Prohibited recovery shortcuts

- Alembic downgrade or any down/reverse migration against a persistent environment.
- DROP/TRUNCATE, destructive table/column removal, restore-overwrite, or audit-log rewriting.
- Force-pushing or rewriting Git history to hide a failed candidate.
- Manual deploy, provider setting changes, quota/billing changes, wildcard CORS/CSP, or security bypass.
- Re-running a migration against an unidentified or shared database.
- Declaring a prior application build safe without proving schema compatibility.

## Required recovery record

Record the failed and replacement SHAs, exact API and Web deployment identities, current schema revision, affected invariants, forward-fix commit, CI run on the exact replacement SHA, reviewer/owner decision, and post-fix LKG evidence. Preserve the original failure evidence and timestamps.
