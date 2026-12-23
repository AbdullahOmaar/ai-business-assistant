# Cloud Run and Cloud SQL operations runbook

**Status:** proposed runbook for review. No production resources or billing have been activated.

## 1. Before any provisioning

- Obtain explicit owner authorization for the production Google Cloud billing account and a written budget ceiling. This is the sole owner-only billing gate; engineering must not activate billing or create paid resources.
- Confirm project, region, data residency, service ownership, and approved network path.
- Select Cloud SQL PostgreSQL sizing only after workload and connection-budget evidence. Do not assume a permanent zero-cost production database tier.
- Start Cloud Run API and worker services with minimum instances set to zero unless measured latency requirements justify otherwise; set a hard maximum instance count.
- Define budget alerts and usage alerts before resource creation.
- Confirm backup retention, point-in-time recovery, restore operator, and recovery objectives.
- Confirm approved stable frontend/API origins. Do not use wildcard CORS or broad preview-origin exceptions.

## 2. Release preflight

Record the following for each candidate release:
- PR number, source branch, exact source SHA, and immutable image digest;
- exact-head CI run and named job outcomes;
- Rifaat's acceptance tied to the same SHA;
- migration revision and reviewed migration SQL;
- database backup/recovery readiness;
- configured Cloud Run probes and runtime identity references;
- authenticated API smoke result and tenant-isolation result;
- stable authenticated live-demo evidence at 390×844 and 1440×900.

A missing item is a release blocker, not an inferred pass.

## 3. Deployment sequence

1. Build once and publish an immutable image identified by source SHA; record its digest.
2. Run image/dependency/security checks.
3. Deploy a no-traffic API revision with explicit environment, Secret Manager references, service identity, resource bounds, and probes.
4. Run the one-off migration job with the same image digest. Confirm the expected Alembic revision and capture the sanitized job result.
5. Verify liveness, readiness, version/source SHA, database connectivity, and authenticated API smoke.
6. Verify tenant isolation and critical workflow contracts.
7. Shift traffic only after every release gate passes; retain the previous revision.
8. Verify the deployed revision and source SHA from the live service after traffic shift.

Do not run migrations at application startup or independently from multiple replicas.

## 4. Rollback

- **Before traffic shift:** leave the previous revision serving traffic; stop the release and investigate.
- **After traffic shift:** route traffic to the previous known-good revision and verify its source SHA and readiness.
- **Database:** application rollback is not schema rollback. Keep schema changes backward-compatible. Restore a backup only through an owner-approved recovery decision and a rehearsed procedure.
- Preserve failed release metadata and sanitized diagnostics; do not publish credentials or customer data in incident notes.

## 5. Runtime and queue operations

Monitor:
- API 5xx rate, p95/p99 latency, cold starts, instance restarts, startup/readiness failures, and max-instance saturation;
- Cloud SQL CPU, storage, connection count, slow queries, lock waits, and backup completion;
- queue depth, oldest pending age, dispatch failures, retry exhaustion, expired leases, dead-letter count, and per-tenant fairness;
- downstream provider error/rate-limit classes without recording message bodies or recipient identifiers.

On queue backlog:
1. Check dispatcher health and outbox age.
2. Check Cloud Tasks delivery/retry metrics.
3. Check worker revision health and concurrency limits.
4. Check Cloud SQL connection saturation and lock contention.
5. Pause only the affected workload through an approved operational control; do not delete queued jobs to clear a dashboard.
6. Replay only after idempotency and tenant ownership are confirmed.

## 6. Logging and alerting

Use structured logs with timestamp, severity, service, revision, source SHA, request/correlation ID, route template, status, latency, and safe internal tenant correlation. Queue logs should use opaque job IDs, type, state, attempt, and safe error code.

Never log authorization headers, cookies, tokens, database URLs, secret values, full customer payloads, phone numbers, WhatsApp message bodies, or payment details.

Alert on sustained 5xx/latency, readiness failures, repeated restarts, database connection pressure/storage exhaustion, migration failure, oldest queue age, repeated lease expiry, retry exhaustion, and dead-letter growth. Test alert delivery before production acceptance.

## 7. Cost and capacity guardrails

- Bound Cloud Run maximum instances and worker concurrency.
- Calculate aggregate API/worker SQLAlchemy pool capacity against Cloud SQL connection limits before enabling autoscaling.
- Avoid minimum instances, high availability replicas, NAT, Redis, and paid add-ons until measured requirements and owner approval justify them.
- Set Cloud Logging retention and monitor log volume, egress, Cloud Tasks operations, Artifact Registry storage, Cloud SQL storage, and backups.
- Cloud Run has a limited free tier; Cloud SQL should be budgeted as a paid managed database for production planning. No zero-cost production promise is made.

## 8. Current status and owner boundary

This runbook is a design artifact only. Cloud Run, Cloud SQL, Cloud Tasks, Artifact Registry, Secret Manager bindings, service accounts, WIF, monitoring, backups, and budget alerts are **NOT PROVISIONED / NOT RUN**.

The owner-only next step is: authorize the production project's Google Cloud billing account and approve a budget ceiling. No billing link, payment, paid provisioning, or deployment is performed by this runbook.
