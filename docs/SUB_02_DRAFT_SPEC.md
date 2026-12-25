# SUB-02 — evidence-only draft specification

**Status:** DRAFT / UNCONFIRMED. No authoritative SUB-02 issue or product
specification was found in the repository as of 2026-12-25.
**Purpose:** record existing subscription-related code and documents without
inventing product behavior. This is not an implementation authorization.

## Observed repository evidence

- `backend/app/models/platform_plans.py`: plan versions, plan feature/limit
  rows, tenant feature/limit overrides, `platform_plan_assignments`, and
  `platform_plan_audit_events`.
- `backend/app/platform_plans_api.py`: Platform Admin plan creation/update,
  publish/default-trial selection, tenant plan assignment, entitlement reads,
  and tenant feature/limit overrides. Mutations require Platform Super Admin
  and record audit events.
- `backend/app/platform_plan_resolution.py`: current/active assignment
  resolution, feature/limit override precedence, and dynamic trial duration
  resolution (tenant override > assigned plan > 14-day default).
- `backend/app/core_features_api.py`: workspace creation assigns the selected
  default trial and persists the trial end in the existing assignment table.
- `backend/app/whatsapp_billing.py`: WhatsApp plan tier and category-specific
  allowance resolution; an unknown assigned tier fails closed.
- `docs/TRIAL_01_PLAN.md`: current TRIAL-01 implementation and approved
  14-day dynamic default.
- `docs/CAPS_01B_SUB_01_RESEARCH_PLAN.md`: CAPS-01B and SUB-01 findings,
  boundaries, and owner-reserved items.

## Existing behavior (observed, not a SUB-02 requirement)

- Plan catalogue entries are versioned; published versions are immutable.
- Plan limits/features are stored separately from tenant overrides.
- A tenant has at most one current assignment, with historical assignment rows.
- Assignment and override mutations are audited.
- Trial duration is dynamically resolved and the resulting end timestamp is
  stored on the assignment.
- The existing trial policy prevents a second trial assignment.
- Read-only plan state can be queried without mutating assignment/audit data.
- No payment provider, checkout, payment collection, or automatic paid
  conversion is established by these artifacts.

## SUB-02 requirements — intentionally unspecified

The repository evidence does not establish any of the following. Each remains
TBD; do not infer it from SUB-01, SUB-05, plan table names, or UI labels:

1. Product objective and user/business problem.
2. Actors and permissions beyond the existing Platform Admin gates.
3. The business entity or event that starts/completes SUB-02.
4. State names, transition matrix, pause/resume/expiry/renewal semantics.
5. Whether SUB-02 concerns billing cycles, invoices, entitlements, renewals,
   wallet allocation, customer notifications, or another domain.
6. Counting units, effective dates, time zone, proration, carryover, grace,
   retries, idempotency, refunds, or reversal rules.
7. Commercial terms, price, tax, payment provider, wallet policy, or launch.
8. Required API/UI surfaces and Arabic/English behavior.
9. Data ownership, migration need, compatibility, and rollback constraints.
10. Acceptance criteria, negative cases, security/tenant-isolation tests,
    operational evidence, dependencies, and delivery order.
11. Owner-reserved approvals and whether any external provider side effects
    are permitted.

## Safe handling until a real SUB-02 source is supplied

- Keep this document as a draft evidence register only.
- Do not create tables, columns, endpoints, UI, jobs, migrations, provider
  writes, payments, or commercial behavior under the SUB-02 label.
- To turn this into a real spec, attach the authoritative issue/spec and
  approved acceptance criteria. Until then SUB-02 is NOT SPECIFIED / BLOCKED.
