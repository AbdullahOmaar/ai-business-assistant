# Production deployment and release runbook

Repository-wide CI, review, merge and deployment gates are defined in AGENTS.md.

## Hosting target
- Frontend: Cloudflare Pages.
- Backend: FastAPI/Python 3.12 on Vercel Functions; project Root Directory backend; backend/main.py imports app.main:app.
- Database: dedicated AIBA Neon PostgreSQL project, separate from اوس / Mister Supabase.
- Identity: Firebase Authentication.
- Durable orchestration: existing Vercel Workflows integration; PostgreSQL remains authoritative.
- Cloud Run, Cloud SQL and Cloud Tasks are retired by this pivot.

No sign-in, provisioning, secret configuration, migration, billing or deployment occurs in this runbook.

## Free and commercial eligibility
Neon Free advertises $0/no card, 100 CU-hours/project/month, 1 GB storage and 5 GB egress. Compute suspends after CU-hour/egress limit; storage writes fail at storage cap. Verify account quota. See https://neon.com/pricing.
Vercel Hobby Terms restrict use to personal/non-commercial. AIBA is a business service; Hobby is not compliant for live commercial traffic without written Vercel authorization or an eligible commercial plan. No such authorization or paid plan is assumed. See https://vercel.com/legal/terms.
Vercel account payment method requirement: UNVERIFIED. Do not add a card or enable billing.

## Environment names only
DATABASE_URL, FIREBASE_PROJECT_ID, FIREBASE_SERVICE_ACCOUNT_JSON, CORS_ALLOWED_ORIGINS, OPENAI_API_KEY, BYOK_MASTER_KEY, SENTRY_DSN, VERCEL_ENV, VERCEL_GIT_COMMIT_SHA, GITHUB_SHA. Configure values only in Vercel encrypted settings. Never put values in source, browser config, screenshots, logs or tickets. No auth/CORS/IAM/permission changes.

## Health and runtime
/health is liveness only. /readyz requires configured PostgreSQL session factory, trusted Firebase principal resolver and successful DB query. /version reports version/commit/environment. Keep functions stateless; no permanent poller or process-local durable work. Use Vercel Workflows and persistent PostgreSQL state. Verify actual root/runtime/region/quotas in account before accepting preview.

## Database
Record exact SHA, current Alembic revision and reviewed SQL. Validate against disposable PostgreSQL CI and non-production Neon branch only if within free quota. Apply migrations once via serialized controlled runner, never on startup/request. Verify resulting revision, health, readiness, version, authenticated smoke and tenant isolation. Use additive compatible migrations. Verify zero-cost recovery/restore; if unavailable, gate remains open; no paid upgrade.

## Frontend/CORS
Cloudflare Pages remains frontend. Keep exact HTTPS origins only in CORS and CSP. Any origin change needs explicit review and authenticated browser preflight. No wildcard or broad preview patterns. Public runtime config contains public Firebase web config and API base URL only, never backend credentials.

## Workflow
Use Vercel Workflows; persist tenant binding, state, checkpoints and audit in Neon. Prove duplicate delivery, retries/replay, approval pause/resume, external side-effect idempotency, tenant isolation and function-termination recovery. Vercel Queues is not assumed; plan/quota/no-card eligibility UNVERIFIED.

## Release gates
HOLD until exact-head required CI/provider checks pass or are explicitly adjudicated; full diff review and blocking threads resolved; Rifaat explicitly accepts exact final SHA; independent GitGuardian scan complete; authenticated live demo after login verified at 390x844 and 1440x900; health/readiness/version, tenant isolation and critical flows verified on deployed SHA; migration/recovery proven; and Vercel commercial eligibility resolved. Build success or HTTP 200 alone is not acceptance.

## Current status
Vercel project settings/sign-in NOT RUN / UNVERIFIED. Neon NOT PROVISIONED. Secrets NOT CONFIGURED. Cloudflare live origin NOT VERIFIED. Migrations, restore, authenticated demo, deployment and billing NOT RUN.

## Batched Vercel deployment guard

The frontend Vercel project (Root Directory `frontend`) and backend API project
(`ai-business-assistant-api`, Root Directory `backend`) both use the same
Git deployment allowlist in their respective `vercel.json` files:
`**: false`, with only `main: true` and `demo-preview: true`.
All other branches are prevented from creating Vercel deployments by the
project configuration. This is a deployment-cost guard, not a substitute for
CI or release acceptance.

The daily allowance is 100 deployments shared across these two projects on the
same repository; two independently triggered project deployments can consume
the allowance twice for one source change. Therefore, freeze and validate a
complete batch first, then move `demo-preview` forward exactly once by
fast-forwarding it to the frozen batch head after all required tests pass.
Do not advance `demo-preview` per commit or per subtask. `main` remains
explicitly enabled but protected by the existing merge/release gates.

Do not use Vercel Ignored Build Step as a quota-saving workaround: a cancelled
deployment still counts against the daily limit. No live deployment test is
authorized while the daily Vercel limit is exhausted. Once the limit is lifted,
the prepared acceptance test is one controlled step: fast-forward
`demo-preview` once to the frozen, fully tested batch head, then verify the
resulting preview deployment. Do not trigger that step until the separate
PR #563 acceptance path and its frozen-head requirements have been checked
for conflict and Rifaat has cleared any conflict.
