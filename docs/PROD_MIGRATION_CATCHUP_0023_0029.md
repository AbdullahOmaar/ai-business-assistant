# Production migration catch-up 0023–0029 — operator runbook

## Why this exists

Live incident 2026-11-30: the production database schema is stuck at
migration **0022** (`0022_payroll_payments`), while the deployed API code
is current (1.17.0). Every endpoint that reads an object added by
migrations 0023–0028 returns 500, and the UI shows the
«تعذر الاتصال بخادم البيانات» banner. This PR adds migration **0029**
(`products.reorder_point` repair + the check constraint no migration
ever created), so the catch-up target is head **0029**.

**Merge alone does NOT heal production.** The merge only puts the
migration files on main. Somebody with production access (Sanad's
route — the new Vercel account / Neon `DATABASE_URL`) must run the
steps below. Until step 3 shows `alembic_version = 0029`, prod is
still broken, no matter what is merged.

## What the gap is (verified against main)

| Migration | Adds |
|---|---|
| 0023 `customer_orders` | tables `customer_orders`, `customer_order_lines` |
| 0024 `inventory_count_transfers` | tables `stock_count_sessions`, `stock_count_lines`, `stock_transfers`; column `products.reorder_point NUMERIC(14,3) NULL`; widens `ck_stock_movements_type` with `'transfer'` |
| 0025 `scheduled_summaries` | columns `notifications.read_at`, `notifications.payload` |
| 0026 `durable_engine` | tables `durable_runs`, `model_routing_policies`, `model_lifecycle_policies`; seeds policy v1 |
| 0027 `byok_keys` | tables `byok_keys`, `model_tier_models`; columns `durable_runs.key_id`, `durable_runs.cost_basis` (server default); seeds the tier → model mapping |
| 0028 `ledger_schema` | tables `ledger_accounts`, `journal_entries`, `journal_lines` |
| 0029 `reorder_point_repair` | **only if missing:** `products.reorder_point` + check constraint `ck_products_reorder_point_nonnegative` |

The catch-up is additive-only: new tables, nullable columns (or one
server-defaulted column), two seed INSERTs, one widened check
constraint. No existing row is modified, no data is deleted. Each
migration has a guarded downgrade (see "Rollback" below).

### Endpoints the gap breaks (mapped from the code)

All under `/api/v1/businesses/{business_id}`:

- **0023** — `GET /orders`, `GET /orders/{id}` (and order writes)
- **0024** — `GET /products`, `GET /products/{id}`, `PATCH /products/{id}`,
  `GET /count-sessions`, `GET /transfers`, `GET /low-stock`, the
  assistant brief (reads `reorder_point` thresholds)
- **0025** — `GET /summaries` (bell badge counts `read_at IS NULL`),
  `POST /summaries/read-all`, `GET /summaries/{id}.csv`,
  `GET /notifications`
- **0026** — `GET /durable-runs`, `GET /durable-runs/model-routing`,
  `GET /durable-runs/model-lifecycle`, `GET /durable-runs/{run_id}`
- **0027** — `GET /byok-keys`, `GET /byok-keys/model-tiers`
  (and the durable-runs routes above, via `durable_runs.key_id` /
  `cost_basis`)
- **0028** — no direct HTTP route yet: the ledger tables are written
  by the posting hooks (invoice / payment / expense writes) and read
  by the cutover flow, so a missing ledger schema surfaces as 500s
  on financial writes / cutover instead of one GET.

Sanad reported **8** endpoints returning 500 live. The exact 8 are his
observed list (most likely the routes the UI calls on first load);
the map above is the full set the gap can break — confirm the 8
against it during step 4 rather than treating the count as exact.

## Root cause: why prod stopped at 0022 (repo evidence)

The migration hook is **dashboard-only, not in the repo**:

- `backend/scripts/apply_migrations.py` is designed to be prepended
  to the Vercel API project's Build Command
  (`python scripts/apply_migrations.py && <existing build command>`).
  It fails the build on any migration error, so a bad migration
  blocks the deploy instead of shipping beside it.
- There is **no `vercel.json` for the backend** in the repo (only
  `frontend/vercel.json`), and `backend/Dockerfile` runs plain
  `uvicorn` with no migration step. The app does **not** auto-run
  migrations at startup.
- The hook **was** set on the OLD Vercel project (manager, 2026-11-23
  ~20:55 EET — TASKS.md: migration 0011 applied, build log verified).
- Timeline after that: 0022 merged 2026-11-27 12:17 EET; the old
  project was paused 2026-11-27; 0023 merged 2026-11-27 20:35 EET
  (after the pause); 0024–0028 all merged 2026-11-28–29. The project
  then moved to a **new Vercel account**, whose API project serves
  current code (1.17.0, verified live) — but there is **no record
  anywhere in the repo of the Build Command step being repeated on
  the new project**, and a per-project dashboard setting does not
  carry over to a new account/project on its own.
- Conclusion: the new project's builds ship code but never run
  migrations, so the schema froze at 0022. **The dashboard setting
  on the new project cannot be verified from the repo** — step 1
  below is Sanad confirming it there. If it turns out the new
  project DOES run migrations, the same step must find why they
  stopped (a failed migration would fail the build — check the
  build logs of the deploys since the move).

## Step 0 — verify DATABASE_URL points at production FIRST

Before running anything, confirm the target is the production Neon
database — never run a migration against a URL you have not checked.
Do not print the URL value anywhere (logs, tickets, chat).

```sh
# From a shell that has the production DATABASE_URL (Vercel dashboard
# env, or the operator's secure store):
cd backend
python -m alembic current
```

- Expected before the fix: `0022_payroll_payments (head)` — or an
  older revision if prod is even further behind.
- If `alembic current` reports **0029** already, stop: the catch-up
  is done; go to step 4.
- If it reports a revision **above 0022 but below 0029**, the same
  `upgrade head` in step 2 still applies (it is idempotent for the
  migrations already applied).
- If the command fails to connect, stop and fix the connection first
  — do not guess a URL.

## Step 1 — fix the Build Command on the NEW Vercel API project

In the new Vercel account, open the API project → Settings → General
→ Build Command, and make sure it starts with the migration step:

```sh
python scripts/apply_migrations.py && <existing build command>
```

(If the project root is the repo root rather than `backend/`, use
`cd backend && python scripts/apply_migrations.py && cd .. &&
<existing build command>` — see `docs/RELEASE_MIGRATION.md`.)

**This is the actual fix for the drift.** Without it, the next
deploy repeats the incident: new code, old schema. Do step 1 before
or with step 2 — never after "we'll remember it later".

## Step 2 — apply the catch-up

Either of these, in this order of preference:

**A. Deploy from main (preferred).** Merge this PR with
`[release-api]` in the merge title (the repo's Vercel
release-marker convention — without it the API project skips the
build), then deploy from main. The build runs step 1's command and
applies 0023–0029. Watch the build log: it must show the upgrade
reaching `0029_reorder_point_repair` and ending with
"database is at head". A failed migration fails the build — that is
the intended fail-closed behaviour; do not redeploy past it, report
the log instead.

**B. Run the migration directly (only if a deploy cannot run it).**
From a machine with the production `DATABASE_URL`:

```sh
cd backend
python scripts/apply_migrations.py
```

The script prints `alembic current` before and after, runs
`alembic upgrade head`, and exits non-zero on any failure. It never
prints the URL.

## Step 3 — verify the version

```sh
cd backend
python -m alembic current
```

Expected: `0029_reorder_point_repair (head)`. If it shows anything
else, the catch-up did not complete — do not proceed to step 4,
report the `alembic current` output and the build/migration log.

## Step 4 — spot-check the 8 endpoints

Authenticated, against the production API, for one business:

1. `GET /api/v1/businesses/{id}/products` → 200 (was 500)
2. `GET /api/v1/businesses/{id}/orders` → 200
3. `GET /api/v1/businesses/{id}/count-sessions` → 200
4. `GET /api/v1/businesses/{id}/transfers` → 200
5. `GET /api/v1/businesses/{id}/low-stock` → 200
6. `GET /api/v1/businesses/{id}/summaries` → 200
7. `GET /api/v1/businesses/{id}/durable-runs` → 200
8. `GET /api/v1/businesses/{id}/byok-keys` → 200

Then open the web app and confirm the
«تعذر الاتصال بخادم البيانات» banner is gone. Any endpoint still
500ing after step 3 shows 0029 means a different defect — report
the endpoint + the API log line, do not re-run migrations.

## Rollback

Only as a last resort, and only if the catch-up itself broke
something that was working before (it should not — additive-only):

```sh
cd backend
python -m alembic downgrade 0028_ledger_schema   # drops the 0029 objects
```

Each of 0023–0028 has its own downgrade. Note that downgrading
after the app has written rows into the new tables **loses that
data** — prefer a forward fix. Never downgrade below 0022 on
production without the manager's decision.

## Regression guard

`backend/tests/test_products_reorder_point_repair.py` builds the
schema ONLY by running the Alembic migrations on a scratch
PostgreSQL database (never `create_all`): it proves a database at
0022 upgraded to head gains every 0023–0029 object, reproduces the
500 on a diverged database, proves 0029 repairs it, and guards the
whole migrated schema against the models. CI runs it whenever
`DATABASE_URL` is set (the backend job always sets it).
