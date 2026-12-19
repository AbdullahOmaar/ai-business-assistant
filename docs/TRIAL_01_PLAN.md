# TRIAL-01 — 14-day tenant trial lifecycle

Status: planned and audited; implementation branch is stacked on PLAT-02 while PR #563 awaits exact-head CI and authenticated acceptance.

- Tracking: #565
- Parent: #556
- Depends on: #559 / PLAT-01 and #560 / PR #563
- Implementation branch: `aiba/trial-01-14-day-lifecycle`
- Branch base: `e967407bee74ed3a5525302287eb2dfcffd38c9b` (PLAT-02 candidate; not main)

## Current implementation audit

The existing `PlatformPlanAssignment` model has `status`, `starts_at`, `ends_at`, and `trial_ends_at`. The Platform Admin assignment endpoint requires an administrator to supply a future `trial_ends_at` manually. The entitlement resolver stops returning an active assignment once that timestamp passes.

The current model/API do not provide a canonical trial-start timestamp, an automatic fixed 14-day duration, one-time/idempotent tenant activation, a tenant-facing trial status/countdown, expiry/grace UX, reminders/activation telemetry, or a user-selected conversion path. The Platform Admin UI exposes a manual trial-end date only.

## Delivery design

1. The first eligible owner activation starts one 14-calendar-day trial in UTC. The start/end are server-generated, immutable and idempotent; repeat login, refresh, retry or duplicate requests cannot restart it.
2. Trial activation is tenant-scoped and tied to a published plan. Existing tenants and existing explicit assignments are not silently changed. No automatic module enablement or backfill.
3. Additive schema only. Store enough lifecycle and idempotency/audit data to prove a single trial per tenant. Keep the current plan catalogue as the only source of feature and limit entitlements.
4. Authenticated API enforces tenant membership and owner activation. Platform Admin override/extension remains super-admin-only, reasoned and audited. No cross-tenant reads or writes.
5. Expiry is server-authoritative. It never charges or automatically converts. The user can request/select a published plan and complete conversion through an admin/human-confirmed path.
6. Grace is an explicit state/policy, not an invented constant. Initial grace is disabled/zero until the Owner sets a duration and exception policy.
7. Arabic/English onboarding and status UI must work in RTL/LTR at mobile and desktop widths. Reuse existing components, design tokens, Platform Admin and localization dictionaries. Unavailable actions render designed «قريبًا / Coming soon» states.
8. Test UTC boundary behavior, exactly 14 days, idempotent retries, one trial per tenant, cross-tenant isolation, owner/staff roles, admin override, expiry, legacy compatibility, and no-charge invariants.

## Release gate

Full backend/frontend CI, migration/schema drift, dependency/security scans, exact-head GitHub Actions `all-checks-passed`, authenticated preview acceptance, then stable-live deployed-SHA verification and screenshots at 390×844 and 1440×900 after login. No merge/deploy claim from preview alone.

## Owner-reserved

Grace duration and exception policy; published package prices; paid conversion/checkout/payment; paid provider spend; public launch. No secrets, money movement or destructive production operation.
