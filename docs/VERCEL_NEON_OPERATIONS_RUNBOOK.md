# Vercel + Neon operations runbook

**Status:** operational design only. No account sign-in, resource creation, secret configuration, migration, deployment, or billing action occurred.

## Preflight
- Confirm Vercel backend Root Directory is `backend`, Python runtime is supported, and `backend/main.py` resolves the FastAPI ASGI app.
- Confirm Neon project identity is the dedicated AIBA project, not اوس / Mister Supabase or an unrelated Supabase project.
- Verify Neon Free quota: 100 CU-hours/project/month, 1 GB storage and 5 GB egress; Neon advertises no card for Free, but confirm the current account flow.
- Resolve Vercel commercial eligibility before live use: Hobby is personal/non-commercial only. Do not launch AIBA business traffic on Hobby without written authorization or eligible plan.
- Do not add payment methods, enable billing, provision paid resources, or sign in during this pulse.

## Environment names
Use encrypted host settings only: `DATABASE_URL`, `FIREBASE_PROJECT_ID`, `FIREBASE_SERVICE_ACCOUNT_JSON`, `CORS_ALLOWED_ORIGINS`, `OPENAI_API_KEY`, `BYOK_MASTER_KEY`, `SENTRY_DSN`, `VERCEL_ENV`, `VERCEL_GIT_COMMIT_SHA`, `GITHUB_SHA`. Never store values in repository files, browser runtime config, logs, tickets or screenshots.

## Health and diagnostics
- `/health`: liveness only.
- `/readyz`: PostgreSQL and trusted Firebase identity readiness; fail closed if either is absent.
- `/version`: exact release metadata.
- Never treat `/health` alone or a preview build as readiness/acceptance.

## Database
Use the Neon pooled URL for application traffic. Keep function-instance pools small and test concurrency. Run Alembic migrations as a serialized release operation, not on startup/request. Verify revision before/after. Use additive schema changes; application rollback does not reverse migrations. Do not assume Neon Free includes production-grade PITR/restore retention; verify actual plan. If CU-hour or egress quota is exhausted, Neon suspends compute until next billing period. Surface designed temporary unavailability; never switch tenants to a fallback database.

## Workflow operations
Use Vercel Workflows for durable resumable steps and approval waits. Persist workflow state and tenant binding in Neon. Ensure duplicate starts, retries, replay, approval pause/resume and external effects are idempotent. Do not run persistent queue consumers in a Vercel Function or rely on request background tasks. Monitor workflow events, duration, retries, stuck runs and quota consumption.

## Release and rollback
1. Record PR, exact SHA, exact-head CI and Rifaat acceptance.
2. Verify candidate Vercel deployment is associated with that SHA.
3. Apply only reviewed compatible migrations through a controlled runner.
4. Verify `/health`, `/readyz`, `/version`, authenticated API smoke and tenant isolation.
5. Verify Cloudflare Pages integration and exact-origin browser preflight.
6. Verify authenticated live demo at 390×844 and 1440×900.
7. Keep previous known-good Vercel deployment available. Roll back app revision if needed; do not assume this reverses DB migration.

## Alerts and privacy
Monitor function errors/timeouts/invocations and Neon compute, storage, egress and connection usage. Alert before quota exhaustion where supported. Log only safe request IDs, route templates, status, latency, source SHA and non-sensitive error classes. Never log auth headers, cookies, tokens, database URLs, secret values, phone numbers, WhatsApp content, customer records or payment details.

## Current status
Vercel sign-in/project settings: **NOT RUN / UNVERIFIED**. Neon: **NOT PROVISIONED**. Secrets: **NOT CONFIGURED**. Cloudflare live origin: **NOT VERIFIED**. Migrations, restore drill, authenticated live demo, deployment and billing: **NOT RUN**.
