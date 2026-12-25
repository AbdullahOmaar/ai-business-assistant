# CAPS-01B / SUB-01 Research Plan

**Status:** preparation checkpoint only — no commercial activation, provider integration, payment, deployment, or production database work.
**Branch:** `aiba/plat-02-trial-01`
**Stacking:** Draft PR #568 targets the frozen PR #563 branch only to collect CI evidence. Do not merge, publish, deploy, or mark Ready.

## Guardrails and fixed product values

- Trial remains dynamically configured with a 14-day default. Never use 10 days.
- WhatsApp service caps remain Basic/Growth/Pro = 300 / 1,000 / 2,000.
- WhatsApp offers allowances remain Basic/Growth/Pro = 10 / 30 / 60, separate from service caps.
- Top-up remains 100 units = EGP 490 / SAR 30.
- Resolution order remains tenant override > assigned published plan > product default.
- No unlimited tier, automatic paid conversion, checkout, payment collection, real provider sends, or money movement.
- Temporary CI PostgreSQL is permitted as an isolated test database. Permanent, production, shared, or unknown-identity databases are forbidden.
- No second subscription table. Reuse `platform_plan_assignments` and `platform_plan_audit_events`.

## CAPS-01B — offer-category entitlement wiring

### Verified current code

- `backend/app/whatsapp_billing.py` already maintains distinct `service` and `offer` usage categories, distinct configured caps, tenant-scoped reservations, idempotency keys, and prepaid-credit fallback only for offers.
- `reserve_message()` resolves the category-specific cap and reserves the included allowance atomically. Service sends cannot consume prepaid credits.
- `backend/app/whatsapp_api.py::_send_text()` accepts only `service` or `offer`, defaults to `service`, and forwards the selected category to the reservation layer.
- All current `_send_text()` call sites are service/system replies (assistant response, pipeline/voice fallback, link welcome/intro and text-only responses). No offer sender, campaign dispatch path, or server-side call using `category="offer"` was found in this branch.
- Therefore the accounting primitive exists, but actual offer-category wiring is not complete. Do not relabel assistant replies or accept a client-supplied category as a shortcut.

### Safe implementation sequence

1. Identify or define the real server-authoritative offer-send entry point and its approved business event. Do not invent a new campaign workflow in this batch.
2. Define the counting event/unit before connecting it to arithmetic (for example, the policy must explicitly distinguish reservation/attempt from confirmed delivery). This remains an open product contract under issue #566.
3. Derive `category="offer"` only from that trusted server-side offer event. Keep ordinary assistant/service replies on the default service category.
4. Use a stable tenant-scoped idempotency key for the offer-send operation. Duplicate retries must not double-consume either counter or prepaid credit.
5. Preserve current failure semantics: compensate only on explicit provider rejection that guarantees non-delivery; retain reservation when delivery outcome is ambiguous.
6. Keep separate service and offer usage, remaining allowance, reservation and credit reporting. No service-to-offer or offer-to-service conversion.

### Required tests before acceptance

- Server-derived offer category; client input cannot promote a service send to offer or bypass the service cap.
- Service and offer caps remain independent at their exact configured values.
- Concurrent reservations at the cap boundary; duplicate/replayed offer event; cross-tenant idempotency isolation.
- Explicit provider rejection compensates once; ambiguous timeout retains reservation.
- Offer included allowance is consumed before prepaid credit; service never consumes prepaid credit.
- Month-boundary behavior and reset semantics only after the counting/reset policy is approved.
- Admin plan/tenant override precedence, versioning/effective dating/audit, and no silent changes to existing tenant snapshots.

### Explicitly out of scope / unresolved

- No offer sender was found, so the actual source event and dispatch owner must be established before wiring.
- The exact counting event, unit, reset/rollover, retry and reversal policy must be approved before implementation.
- Payment-provider adapter cryptographic verification, real top-up activation, provider credentials, and money movement remain separate Owner-reserved work.
- Existing credit-event amount snapshot and immutable-ledger hardening are not silently bundled into CAPS-01B.

## SUB-01 — subscription state machine

### Verified current code

- Canonical storage already exists: `platform_plan_assignments` for current/history rows and `platform_plan_audit_events` for actor/reason/details.
- Assignment statuses are constrained to `trialing`, `active`, `paused`, and `expired`.
- `assign_platform_plan()` locks the tenant Business row, makes the previous current assignment historical, inserts a new current assignment, and appends an audit event. A partial unique index enforces one current assignment per tenant.
- Trial assignment uses the dynamic resolver and 14-day fallback, and a historical `trialing` assignment blocks a second trial.
- The entitlement resolver checks status and date windows and fails closed for explicit inactive assignments. An assignment whose date window has elapsed can become ineffective without its stored status being materialized as `expired`.
- The current admin assignment endpoint accepts a target status but does not enforce an explicit old-state → new-state transition matrix. Assignment rows do not currently carry an idempotency key or optimistic expected-current-assignment version.

### Safe implementation sequence

1. Keep `platform_plan_assignments` and `platform_plan_audit_events` canonical; do not create a parallel subscription model/table.
2. Specify the allowed transition matrix for `trialing`, `active`, `paused`, and `expired` before adding transition enforcement.
3. Specify whether expiry is materialized by a scheduled worker, a read-time transition, or remains a derived effective state; do not introduce an unapproved scheduler or background write.
4. Define retry/idempotency behavior and stale-write protection. Prefer an expected current assignment identity/version contract; add schema only if a proven gap requires it and after checking migration parity.
5. Serialize transitions on the tenant Business row, validate the current state, append one audit event with actor/reason and before/after state, and preserve assignment history.
6. Preserve the one-time dynamic trial rule and 14-day default. No automatic charge, payment, checkout, or paid conversion.
7. Keep tenant reads and mutations isolated; Platform Admin authorization remains mandatory for lifecycle changes.

### Required tests before acceptance

- Approved transition matrix, including rejected illegal transitions and terminal/renewal behavior.
- Retry/idempotency and stale expected-current-assignment handling; no duplicate history/audit events.
- Concurrent transitions for one tenant and independent transitions for different tenants.
- Cross-tenant read/mutate denial.
- Trial duration precedence, exact 14-day fallback, one-trial-only across history, UTC boundaries.
- Paused/expired/future assignments fail closed; legacy tenants without assignments retain the explicitly approved compatibility policy.
- Audit actor, reason, before/after state, and no payment/provider side effects.

### Owner decisions required before lifecycle implementation

- Exact allowed transition matrix, including whether `paused → active` is permitted and whether an expired tenant may receive a new assignment.
- Expiry materialization timing/mechanism versus derived-only expiry.
- Idempotency and stale-write contract for repeated admin requests.
- Any grace/extension policy remains disabled/unset unless explicitly approved.

## Batch order

1. Finish the PLAT-02 / TRIAL-01 / CAPS-01 Verify evidence and repair only documented CI failures on this branch.
2. CAPS-01B: establish the trusted offer-send event and counting contract, then wire the existing offer accounting primitive with focused tests.
3. SUB-01: obtain the lifecycle decisions above, then implement transitions using the existing assignment and audit tables.
4. SUB-05 remains after SUB-01 in the previously agreed research order.

**No acceptance is claimed by this plan.** All unexecuted tests and live checks remain NOT RUN until supported evidence is recorded.
