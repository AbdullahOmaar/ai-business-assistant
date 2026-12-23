# Cloud Run + managed PostgreSQL release contract

**Status:** engineering design for review; not implemented or provisioned.  
**Scope:** backend runtime and durable job execution only. The frontend remains on Cloudflare Pages. This document does not authorize billing, paid resources, production data changes, or deployment.

## 1. Target topology

- **Frontend:** existing Cloudflare Pages deployment and stable origin. Keep the current exact-origin CORS policy; this design does not change CORS, authentication, IAM, or repository permissions.
- **API:** stateless FastAPI container on Cloud Run, listening on `0.0.0.0:$PORT`.
- **Database:** managed PostgreSQL on Cloud SQL, reached through the Cloud SQL connector or supported Unix-socket integration. PostgreSQL is the durable source of truth for tenant, plan, workflow, outbox, and audit state.
- **Dispatch:** Cloud Tasks delivers authenticated work requests to a separately bounded worker service. PostgreSQL retains authoritative job state and idempotency.
- **Schema release:** one Cloud Run Job per release, using the exact same immutable image digest as the API revision.
- **Artifacts:** Artifact Registry stores immutable images identified by source SHA and digest.

No Cloud resources, services, queues, databases, service accounts, secrets, or billing links are created by this design.

## 2. Container contract

The production image must:
- run as a fixed non-root UID/GID;
- write only to an explicitly writable temporary directory;
- contain no credentials, environment-specific secrets, or service-account key files;
- honor Cloud Run's injected `PORT` and bind to `0.0.0.0`;
- handle SIGTERM by stopping new work claims, completing or releasing in-flight leases safely, and closing database pools;
- emit structured logs to stdout/stderr.

Probe contract:
- `/health`: process liveness only; it must not fail solely because PostgreSQL is temporarily unavailable.
- `/readyz`: readiness, including required database and identity/runtime dependencies; fail closed when the service cannot safely serve authenticated requests.
- Configure Cloud Run startup, liveness, and readiness probes explicitly. A Dockerfile HEALTHCHECK is not a substitute for platform probe configuration.

## 3. Configuration and secret references

Use names/references only in deployment configuration; never commit values.

| Purpose | Runtime reference |
|---|---|
| Database | `DATABASE_URL` or Cloud SQL connector settings, with credential material from Secret Manager |
| Identity | `FIREBASE_PROJECT_ID`; use the Cloud Run service identity / ADC, not a long-lived JSON key |
| Exact web origins | `CORS_ALLOWED_ORIGINS`; preserve explicit HTTPS origins only |
| AI provider | `OPENAI_API_KEY` via Secret Manager |
| BYOK encryption | `BYOK_MASTER_KEY` via Secret Manager |
| Error reporting | `SENTRY_DSN` via Secret Manager where enabled |
| Environment/release | `AIBA_ENVIRONMENT`, `GITHUB_SHA`, immutable image digest |
| Queue | Cloud Tasks queue and worker target identifiers; no credential values in source |

Use distinct least-privilege identities for API runtime, worker runtime, and release/migration execution. GitHub Actions should obtain short-lived credentials through GitHub OIDC and Workload Identity Federation. Do not create or store service-account JSON keys.

## 4. Release sequence and invariants

1. A reviewed commit lands on `main` through the approved PR process. This design does not relax current acceptance gates.
2. CI builds one image and records its immutable digest, source SHA, dependency/security results, and provenance.
3. Deploy the API revision with no production traffic.
4. Execute the one-off migration Cloud Run Job against the intended database using the same image digest.
5. Verify migration result, `/health`, `/readyz`, `/version`, and an authenticated API smoke tied to the exact source SHA.
6. Verify tenant isolation and the release's required workflows against the candidate revision.
7. Shift traffic only after all gates pass; retain the previous known-good revision for rollback.

Never run Alembic migrations independently in every API replica or on every process startup. Migrations must be serialized as a release operation.

## 5. Database migration contract

- PostgreSQL is authoritative; SQLite remains a test fixture, not a production substitute.
- Use additive expand/contract changes. Do not drop or rewrite production data as part of this rollout.
- Review generated SQL and migration ordering before release.
- Make application versions compatible with the schema during rollout and rollback.
- Establish backup retention and point-in-time recovery requirements before production provisioning.
- Rehearse restore and recovery against a non-production database before accepting a destructive or data-transforming migration.
- Record migration revision, image digest, source SHA, start/end outcome, and operator identity without logging connection strings or data.

## 6. Rollback contract

- If candidate probes, smoke tests, or authenticated acceptance fail, do not shift traffic.
- If failure occurs after traffic shift, route traffic back to the last known-good Cloud Run revision/image digest.
- Application rollback does not reverse database migrations. Schema changes must remain backward-compatible across the rollback window.
- Restore from backup only under an explicit owner-approved recovery decision and a rehearsed procedure.

## 7. Acceptance evidence required before implementation

- Rifaat's design review and explicit acceptance of the exact source SHA.
- Verified service boundaries, service-account scopes, Secret Manager references, and network/database connectivity design.
- Load/concurrency test showing aggregate SQLAlchemy pool capacity stays within Cloud SQL connection limits.
- Exact-origin browser/API integration test, authenticated API smoke, and tenant-isolation test.
- Successful migration rehearsal, backup/restore rehearsal, and rollback rehearsal.
- Budget ceiling and owner authorization for the production project's billing account before any paid resource is provisioned.

**Not authorized by this document:** billing activation, paid resource creation, production database creation/migration, public launch, traffic shift, or deployment.
