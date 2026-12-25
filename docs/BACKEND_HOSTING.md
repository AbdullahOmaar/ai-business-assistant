# Backend hosting contract — Vercel + Neon

**Target:** FastAPI on Vercel Functions, managed PostgreSQL on Neon, Angular frontend on Cloudflare Pages. This supersedes Cloud Run/Cloud SQL. The Neon project must be dedicated to AIBA and separate from اوس / Mister Supabase.

## Vercel backend
- Project Root Directory: backend. Existing backend/main.py is the ASGI entrypoint importing app.main:app.
- Python 3.12+; verify actual project runtime, root, region, function build and deployment settings during the separately authorized sign-in flow. No sign-in or dashboard changes here.
- Functions are request-scoped. No permanent polling worker, process-memory durability, or critical background work after response.
- Use existing Vercel Workflows for durable orchestration and PostgreSQL-backed state.

## Free-tier/commercial gate
Neon Free advertises $0/no card, 100 CU-hours per project/month, 1 GB storage and 5 GB egress. Compute suspends at CU-hour/egress exhaustion; writes requiring more storage fail at storage cap. Verify current account quota before use.
Vercel Hobby is restricted to personal/non-commercial use by its Terms. AIBA is a business service, so Hobby is not eligible for live commercial production absent written Vercel authorization or a compliant plan. Hobby may be used only for non-commercial engineering previews/testing. Existing account card requirement is UNVERIFIED; do not add a card or enable billing.

## Runtime environment names only
DATABASE_URL (Neon pooled PostgreSQL), FIREBASE_PROJECT_ID, FIREBASE_SERVICE_ACCOUNT_JSON, CORS_ALLOWED_ORIGINS, OPENAI_API_KEY, BYOK_MASTER_KEY, SENTRY_DSN, VERCEL_ENV, VERCEL_GIT_COMMIT_SHA, GITHUB_SHA. Values belong only in the host encrypted environment store. Never commit values. Do not change auth, CORS, IAM, permissions or allowlists.

## Health/lifecycle
- /health: process liveness only.
- /readyz: fail closed until PostgreSQL session factory, trusted Firebase resolver and DB query succeed.
- /version: verify source SHA/environment after separately authorized deployment.
- Local embedded queue is not the production worker on Vercel; use managed Vercel Workflows.
- Long-running/resumable work must not occupy HTTP requests; verify function duration and workflow quotas for the actual plan.

## Neon/migrations
Use Neon pooled endpoint for app traffic; direct endpoint only for controlled migration when required. Keep SQLAlchemy pool small per function instance and prove aggregate connection budget. Run Alembic once through a serialized controlled release runner, never on startup/request. Additive expand/contract migrations only; app rollback does not reverse schema. Verify free-plan recovery/branch capabilities; do not assume PITR/restore features.

No Neon resource, Vercel setting, secret, domain, payment method, billing or deployment is created or changed by this document.
