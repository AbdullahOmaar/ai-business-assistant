# CAPS-01B / SUB-01 — approved-defaults implementation plan

**Status:** decision packet + implementation plan; execution begins only after this checkpoint is committed and Verify is green.
**Branch:** `aiba/plat-02-trial-01` (PR #568, CI-evidence-only).
**Frozen base:** PR #563 remains `365e04dd1816a285bc2064d145c51d02e687231a`; never modify it.
**No-go actions:** merge, Ready, main writes, force push, deployment, provider writes, payment, migrations, wildcard origins, paid hosting upgrade.

## 1. Decision boundary

The manager's 2026-12-25 decision authorizes the following defaults as dynamic,
admin-configurable values per tenant and plan version:

- Trial: 14 days by default; dynamic admin override; 10 days is prohibited.
- WhatsApp service monthly caps: Basic 300 / Growth 1,000 / Pro 2,000.
- WhatsApp offers monthly allowances: Basic 10 / Growth 30 / Pro 60, separate from service.
- Top-up package default: 100 messages for EGP 490 or SAR 30.
- Marketing/offer messaging is prepaid, not unlimited.
- Unknown plan tier, inactive assignment, or unresolved entitlement: fail closed.

These are product defaults, not fixed per-tenant constants. Existing plan/tenant
configuration remains the source of effective values; admin edits are audited
and versioned according to existing plan/override mechanisms.

Owner-reserved — record only, do not implement or decide in this batch:
final commercial prices, taxes, payment provider/credentials, wallet allocation
and financial policy, trial extension/grace policy, and public/commercial launch.
No checkout, collection, top-up sale, provider activation, or money movement.

## 2. Pre-implementation findings

- The current billing primitive already separates service and offer counters,
  reserves atomically, supports idempotency, and only allows prepaid-credit
  fallback for offers.
- No trusted offer/campaign dispatch event exists in current server call sites.
  Ordinary assistant replies are service messages. Do not invent a campaign
  sender or allow a client category to relabel service traffic. The named
  blocker is `CAPS-01B-OFFER-DISPATCH-EVENT`.
- Plan limits and tenant overrides already resolve dynamically. Published plan
  versions are immutable; draft plan changes are audited.
- Trial assignment already uses tenant override > selected published plan >
  14-day fallback, persists UTC start/end snapshots, and prevents a second
  trial assignment.
- Assignment mutation currently replaces the current row but lacks a formal
  transition matrix, request idempotency, and expected-current-assignment guard.
- CORS is assembled in `backend/app/main.py` from `app.cors.cors_settings()`
  and `load_origin_policy()`. Treat that origin policy as the single source;
  no duplicated allowlist and no wildcard. Existing exact origins only.

## 3. Implementation plan

### 3.1 Plan path reconciliation

- Restore the formerly referenced path as a small index linking the canonical
  documents in `docs/CAPS_01B_SUB_01_RESEARCH_PLAN.md`,
  `docs/TRIAL_01_PLAN.md`, and `docs/PRODUCTION_DEPLOYMENT.md`.
- Do not maintain a second substantive copy.
- Add a path check to the docs/acceptance tests where practical.

### 3.2 CAPS-01B

- Preserve existing dynamic plan-version limits and per-tenant overrides.
- Ensure all unknown tiers and inactive/missing plan assignments reject sends.
- Keep service and offers counters separate; top-up fallback remains offers-only.
- Do not connect `category="offer"` until a trusted server-side offer event
  exists. No campaign sender or event definition is invented in this change.
- Preserve reservation/idempotency and compensation semantics: compensate only
  on explicit provider rejection; ambiguous outcomes retain the reservation.
- Tests: exact Basic/Growth/Pro values, tenant override precedence, separate
  counters, unknown tier rejection, inactive assignment rejection, replay
  idempotency, cross-tenant isolation, service cannot spend prepaid credit,
  offer included allowance before credit, and no provider call on fail-closed.

### 3.3 SUB-01

Use only `platform_plan_assignments` and
`platform_plan_audit_events`; no second subscription table and no migration.

Approved default transition contract for existing assignments:
- trialing -> active, paused, expired
- active -> paused, expired
- paused -> active (only while its existing validity window remains live), expired
- expired -> terminal; a paid renewal is a new paid assignment, never a second trial.

Pause does not freeze the trial clock. Expiry is derived from the existing
UTC `trial_ends_at` / `ends_at` during entitlement reads; no background
mutation or scheduler is introduced. Grace and trial extension remain disabled.

Mutation safety:
- serialize per tenant using the existing Business-row lock;
- require an expected current assignment ID on a transition;
- accept an idempotency key for each lifecycle request, with duplicate request
  returning the original outcome and no duplicate audit/history;
- stale expected assignment returns 409;
- reject illegal transitions and preserve one-current-assignment invariant;
- audit actor, reason, before/after status and assignment identity.
- No new table or schema migration. If existing storage cannot safely support
  idempotency, stop and report the exact gap rather than add a migration.

### 3.4 Exact-origin CORS

- Keep `app.cors` as the sole origin-policy source consumed by main.py.
- Validate each configured origin as an exact HTTPS origin; reject wildcard,
  URL paths, credentials, and broad preview patterns for deployed contexts.
- Keep positive preflight for explicitly configured origin and negative
  preflight for an unlisted origin. No wildcard fallback.
- Do not alter provider settings or environment values. Live preflight remains
  NOT RUN until a valid deployment is available.

### 3.5 SUB-02

- Produce a draft spec strictly from existing code and docs.
- Separate observed implementation from inferred domain boundaries.
- Mark all missing product rules/acceptance criteria as TBD / Owner decision.
- No commercial assumptions, no new schema, no implementation for SUB-02.

## 4. Acceptance evidence

- Backend unit/API tests for allowed and rejected CAPS-01B/SUB-01 paths.
- Exact-origin positive and unlisted-origin negative CORS tests from one source.
- No wildcard in CORS configuration or tests.
- No migration files added; no provider writes or deploys.
- Verify CI green on the exact final PR #568 head after each committed checkpoint.
- PR #563 SHA remains byte-for-byte frozen.

## 5. Owner-reserved decisions

Final prices, tax, payment provider, wallet allocation, financial ledger policy,
grace/extension, and launch are documented only. No implementation, test
fixture that simulates a real payment, or provider side effect is authorized.

## 6. SUB-02 draft status

No authoritative SUB-02 issue/spec was found in the repository search. A
separate evidence-based draft will list only existing code/docs and explicitly
leave its product purpose, state transitions, commercial rules, actors,
acceptance criteria, dependencies, and rollout policy as TBD.

**This plan is not an acceptance claim.** Unexecuted tests and all live
acceptance remain NOT RUN / BLOCKED until directly evidenced.


## 2026-12-25 manager decision implementation checkpoint

- Approved dynamic defaults are as stated above: 14-day trial (never 10);
  service caps 300/1,000/2,000; offers 10/30/60; top-up 100 for EGP 490 /
  SAR 30; marketing is prepaid, never unlimited; unknown tier fails closed.
- No assignment now fails closed for WhatsApp sending as well as an unknown
  assigned tier. Legacy no-assignment fallback to Basic is removed.
- Lifecycle transitions use the existing assignment + audit tables, a tenant
  row lock, expected current assignment ID, and audit-backed idempotency.
  No migration or new table is required.
- Exact-origin CORS continues to use `app.cors` + `origin-policy.json` as
  the single source. Positive and negative preflight tests use the shared
  policy; wildcard values are rejected.
- `CAPS-01B-OFFER-DISPATCH-EVENT` remains BLOCKED: no trusted server-side
  campaign/offer event exists in current code. No sender or commercial event
  was invented. Ordinary assistant replies remain service traffic.
- Owner-reserved values and operations remain documentation-only.


## 2026-12-26 bundled implementation check — CAPS-01B / SUB-01

### Pre-change source check

- The WhatsApp send path resolves the tenant plan tier before reserving allowance or calling the transport. Every current call site uses the default `service` category; no trusted server-side offer/campaign dispatch event exists. Offer dispatch therefore remains blocked and no client-selectable offer path is added.
- `resolve_plan_tier()` still contained a legacy no-assignment fallback to Basic, which contradicted the approved fail-closed rule. This is the narrow CAPS-01B source correction in this batch: no active assignment now rejects sending; paused/expired/future assignments and unsupported plan keys already reject sending.
- Dynamic limits already resolve tenant override > active published plan > approved product default. Service and offer counters remain separate and atomic. Offer prepaid credit remains offer-only; ambiguous delivery failures retain reservations, and compensation is limited to explicit provider rejection.
- SUB-01 already uses the existing assignment and audit tables, a tenant-row lock, expected current assignment ID, idempotency key, the approved transition matrix, UTC validity checks, and terminal expiry. A replay-key validation gap was found: a key could be replayed with a different expected assignment ID and still return the earlier response. The batch binds the stored idempotency request to that expected assignment ID.
- No new table, migration, payment flow, provider action, or deployment is required or introduced.

### Implementation checkpoint and acceptance plan

1. Remove the legacy Basic fallback and add a resolver regression test proving an unassigned tenant is denied. Channel transport tests stub a Basic tier only to isolate their separate link/webhook behavior; the resolver's production contract is tested directly.
2. Bind SUB-01 lifecycle idempotency replay to the exact expected current assignment ID and test that a mismatched replay returns HTTP 409 while a same-request replay remains idempotent.
3. Preserve dynamic approved values exactly: trial 14 days by default and configurable except 10; service 300/1,000/2,000; offers 10/30/60; top-up 100 for EGP 490 / SAR 30. Marketing/offer traffic remains prepaid and never unlimited. No final commercial prices beyond these defaults are decided.
4. Keep SUB-02 at specification-only status. No invented price, checkout, payment collection, wallet crediting, or money movement.
5. Run the focused billing, WhatsApp channel, and plan lifecycle API suites, then rely on fresh exact-head Verify. No migration files are added; any migration-bearing CI work remains confined to the already-approved ephemeral CI PostgreSQL service.
6. Push one normal fast-forward checkpoint to `aiba/plat-02-trial-01` only. PR #568 remains Draft/Open/Unmerged; PR #563 remains frozen at `365e04dd1816a285bc2064d145c51d02e687231a`. No Ready, merge, manual deploy/publish, provider writes, wildcard origins, or secrets.
