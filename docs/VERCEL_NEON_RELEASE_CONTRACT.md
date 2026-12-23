# Vercel + Neon release contract

**Status:** engineering target for review. No sign-in, provisioning, secret configuration, migration, billing or deployment performed.

## Topology
- Cloudflare Pages serves the Angular frontend.
- Vercel Functions serve FastAPI/Python 3.12. Backend project Root Directory is `backend`; `backend/main.py` imports `app.main:app`.
- A dedicated Neon managed PostgreSQL project is the application database, separate from اوس / Mister Supabase.
- Firebase Authentication remains the identity provider.
- Existing Vercel Workflows integration handles durable orchestration; PostgreSQL remains authoritative for tenant/job state.

## Free-tier and commercial eligibility
Neon advertises a $0 Free plan with no credit card, 100 CU-hours/project/month, 1 GB Postgres storage/project and 5 GB egress/project. Compute is suspended after CU-hour or egress exhaustion; storage-increasing writes fail at the storage cap. Verify account-specific quotas before use. Source: https://neon.com/pricing

Vercel Hobby is restricted to personal or non-commercial use by its Terms of Service. AIBA is a business application, so Hobby is not a compliant live-commercial production plan. Use Hobby only for non-commercial engineering preview/testing unless Vercel provides written authorization or an eligible commercial plan is approved. Payment-method requirements for the existing account are UNVERIFIED; do not add a card or enable billing. Source: https://vercel.com/legal/terms

## Runtime contract
- Use the checked-in FastAPI ASGI entrypoint; verify Vercel project root/runtime in the separate authorized dashboard flow.
- Keep requests stateless; do not depend on process memory or a resident worker.
- `/health` is process liveness only.
- `/readyz` fails closed until PostgreSQL and trusted Firebase verification are configured and the database query succeeds.
- `/version` is the source-SHA check after any separately authorized deployment.
- Use Vercel Workflows for durable resumable orchestration. Do not hold long-running work inside HTTP requests.

## Configuration names only
`DATABASE_URL` (Neon pooled endpoint), `FIREBASE_PROJECT_ID`, `FIREBASE_SERVICE_ACCOUNT_JSON`, `CORS_ALLOWED_ORIGINS`, `OPENAI_API_KEY`, `BYOK_MASTER_KEY`, `SENTRY_DSN`, `VERCEL_ENV`, `VERCEL_GIT_COMMIT_SHA`, and `GITHUB_SHA`.

Values belong only in the Vercel encrypted environment store. Never place credentials in Git, browser config, screenshots, logs, or tickets. Do not change auth, CORS, IAM, repository permissions, or security allowlists.

## Release sequence
1. Verify Vercel project root/runtime and commercial eligibility without changing billing/payment methods.
2. Verify Neon free quota and dedicated AIBA project identity.
3. Configure only approved secret references through the authorized operator workflow.
4. Run exact-SHA CI, migration compatibility and tenant-isolation tests.
5. Apply reviewed Alembic migrations once through a controlled serialized runner; never on function startup.
6. Verify `/health`, `/readyz`, `/version`, authenticated API smoke and Cloudflare browser integration.
7. Verify authenticated live behavior at 390×844 and 1440×900 only after a separately authorized deployment.

A successful preview or build is not production acceptance. Hobby's non-commercial restriction blocks live AIBA business use unless separately resolved.
