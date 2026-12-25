"""3A-376 part 3: the full route x role x tenant denial matrix (issue #276).

Every business-scoped and platform-admin route is fired as four actors —
unauthenticated, authenticated non-member, the owner of ANOTHER business
(cross-tenant), and a STAFF member of the target business — against a
two-business fixture seeded with real records. Denied requests must return
the pinned status AND leave every business-scoped row of BOTH businesses
byte-identical (the full-row snapshot discipline of
test_extended_route_snapshot_matrix.py, generalized to the whole API).
STAFF-allowed rows pin the documented membership-level surface.

A second test enumerates the live route table from the routers and asserts
it equals this registry exactly: a route added without a matrix entry (or
removed without updating it) fails the suite, so the matrix cannot
silently rot again. Excluded from the matrix, with their own coverage:
the three public operational routes (health/readyz/version), POST
/businesses (no tenant exists yet; principal-only) and POST
/invitations/accept (token-based, covered by
test_membership_invitations_api.py).
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import (
    api,
    api_versions,
    assistant_api,
    bulk_api,
    byok_keys,
    byok_keys_api,
    core_features_api,
    demo_auth_api,
    durable_runs_api,
    employee_payroll_api,
    extended_api,
    hr_api,
    inventory_api,
    mcp_api,
    orders_api,
    org_api,
    platform_admin_api,
    purchasing_api,
    summaries_api,
    whatsapp_api,
)
from app.main import app
from app.models import (
    AttendanceRecord,
    Base,
    Business,
    BusinessMembership,
    ByokKey,
    DurableRun,
    MembershipRole,
    WhatsAppLink,
)
from app.security import AuthenticatedPrincipal

# staff: "allow" = membership suffices (expect 200/201); "deny" = owner-only
# or platform-grant-only (expect 403). Non-member and cross-tenant actors
# are denied (403) on EVERY row; unauthenticated is 401 on every row.
MATRIX = [
    # method, path template, staff expectation
    ("GET", "/api/v1/businesses", "allow"),
    ("GET", "/api/v1/businesses/{business_id}", "allow"),
    # PLAT-02: tenant identity is a membership-scoped read.
    ("GET", "/api/v1/businesses/{business_id}/identity", "allow"),
    # D6: session activation is membership-level (any member may
    # activate a business they belong to); the switch itself is
    # audited, so the allow rows assert 2xx only, not no-side-effects.
    ("POST", "/api/v1/businesses/{business_id}/session/active", "allow"),
    # D7: the resolved feature states are a membership-level read —
    # the UI reads them instead of re-implementing the resolver.
    ("GET", "/api/v1/businesses/{business_id}/features", "allow"),
    # SUB-01 read-only plan/trial snapshot; membership-scoped, no writes.
    ("GET", "/api/v1/businesses/{business_id}/plan-state", "allow"),
    ("PATCH", "/api/v1/businesses/{business_id}", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/memberships", "deny"),
    ("PATCH", "/api/v1/businesses/{business_id}/memberships/{membership_id}", "deny"),
    ("DELETE", "/api/v1/businesses/{business_id}/memberships/{membership_id}", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/invitations", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/invitations", "deny"),
    ("DELETE", "/api/v1/businesses/{business_id}/invitations/{invitation_id}", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/dashboard", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/profit-loss", "allow"),
    ("POST", "/api/v1/businesses/{business_id}/customers", "allow"),
    ("POST", "/api/v1/businesses/{business_id}/suppliers", "allow"),
    ("POST", "/api/v1/businesses/{business_id}/products", "allow"),
    ("POST", "/api/v1/businesses/{business_id}/invoices", "allow"),
    ("POST", "/api/v1/businesses/{business_id}/invoices/{invoice_id}/duplicate", "allow"),
    ("POST", "/api/v1/businesses/{business_id}/invoices/issue", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/invoices/{invoice_id}/issue", "deny"),
    ("PATCH", "/api/v1/businesses/{business_id}/invoices/{invoice_id}", "allow"),
    ("POST", "/api/v1/businesses/{business_id}/invoices/{invoice_id}/void", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/stock-movements", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/payments", "deny"),
    # Wave B batch 1 (LEDG-026): later allocation of an unapplied
    # receipt remainder — owner-only, like the receipt itself.
    ("POST", "/api/v1/businesses/{business_id}/payments/{payment_id}/allocations", "deny"),
    # Wave B batch 2 (LEDG-028): period locks — lock and unlock are
    # owner-only (unlock owner-only per manager decision #251 (د)).
    ("POST", "/api/v1/businesses/{business_id}/ledger/period-locks", "deny"),
    ("DELETE", "/api/v1/businesses/{business_id}/ledger/period-locks/{period}", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/expenses", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/expenses", "allow"),
    ("POST", "/api/v1/businesses/{business_id}/cashbox/entries", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/cashbox/balance", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/cashbox/entries", "allow"),
    ("POST", "/api/v1/businesses/{business_id}/cashbox/close", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/cashbox/closings", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/suppliers", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/purchase-orders", "allow"),
    ("POST", "/api/v1/businesses/{business_id}/purchase-orders", "allow"),
    ("POST", "/api/v1/businesses/{business_id}/purchase-orders/{order_id}/duplicate", "allow"),
    ("POST", "/api/v1/businesses/{business_id}/purchase-orders/{order_id}/approve", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/purchase-orders/{order_id}/receive", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/purchase-orders/{order_id}", "allow"),
    ("PUT", "/api/v1/businesses/{business_id}/purchase-orders/{order_id}", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/purchase-orders/{order_id}/cancel", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/purchase-orders/{order_id}/receipts", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/purchase-orders/{order_id}/activity", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/inventory/movements", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/sales-returns", "allow"),
    ("POST", "/api/v1/businesses/{business_id}/sales-returns", "allow"),
    ("POST", "/api/v1/businesses/{business_id}/sales-returns/{return_id}/approve", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/sales-returns/{return_id}/credit-note", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/credit-notes", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/recurring-invoices", "allow"),
    ("POST", "/api/v1/businesses/{business_id}/recurring-invoices", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/pricing-rules", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/notifications", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/notifications", "allow"),
    ("PUT", "/api/v1/businesses/{business_id}/settings/{setting_key}", "deny"),
    ("DELETE", "/api/v1/businesses/{business_id}/settings/{setting_key}", "deny"),
    # Slice 4: the settings list is a read (any member) — writes stay
    # owner-only above.
    ("GET", "/api/v1/businesses/{business_id}/settings", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/reports/summary", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/reports/tax-summary", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/reports/receivables-aging", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/reports/payables-aging", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/reports/data-integrity", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/exports/{entity_type}.csv", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/imports/{entity_type}.csv/preview", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/imports/{entity_type}.csv", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/customers", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/customers/{customer_id}", "allow"),
    ("PATCH", "/api/v1/businesses/{business_id}/customers/{customer_id}", "allow"),
    ("DELETE", "/api/v1/businesses/{business_id}/customers/{customer_id}", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/products", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/products/{product_id}", "allow"),
    ("PATCH", "/api/v1/businesses/{business_id}/products/{product_id}", "deny"),
    ("DELETE", "/api/v1/businesses/{business_id}/products/{product_id}", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/payments", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/invoices", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/invoices/{invoice_id}", "allow"),
    # 3A-923 C4: customer orders mirror invoices — create / read /
    # replace / convert are member-level; confirm and cancel are
    # owner-only (the commercial commitment, like issue / void).
    ("POST", "/api/v1/businesses/{business_id}/orders", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/orders", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/orders/{customer_order_id}", "allow"),
    ("PATCH", "/api/v1/businesses/{business_id}/orders/{customer_order_id}", "allow"),
    ("POST", "/api/v1/businesses/{business_id}/orders/{customer_order_id}/confirm", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/orders/{customer_order_id}/cancel", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/orders/{customer_order_id}/convert", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/assistant/insights", "allow"),
    ("POST", "/api/v1/businesses/{business_id}/assistant/chat", "allow"),
    # Slice 1 (assistant execution): proposals are creatable/readable by
    # any member; approve/execute/cancel are owner/party-only; opt-outs
    # are owner-only to write, readable by any member. The DELETE
    # opt-out row sits here (early) so it fires before DELETE
    # /businesses in the positive pass.
    ("POST", "/api/v1/businesses/{business_id}/assistant/proposals", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/assistant/proposals/{proposal_id}", "allow"),
    ("POST", "/api/v1/businesses/{business_id}/assistant/proposals/{proposal_id}/approve", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/assistant/proposals/{proposal_id}/execute", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/assistant/proposals/{proposal_id}/cancel", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/assistant/confirmation-opt-outs", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/assistant/confirmation-opt-outs", "allow"),
    ("DELETE", "/api/v1/businesses/{business_id}/assistant/confirmation-opt-outs/{action}", "deny"),
    # Slice 4 (assistant persistence + morning brief): conversations
    # are business-visible bookkeeping (any member lists/resumes, so
    # an owner can open a staff requester's thread); the brief is a
    # read-only report from real records.
    ("GET", "/api/v1/businesses/{business_id}/assistant/brief", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/assistant/conversations", "allow"),
    ("POST", "/api/v1/businesses/{business_id}/assistant/conversations", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/assistant/conversations/{conversation_id}", "allow"),
    ("POST", "/api/v1/businesses/{business_id}/assistant/conversations/{conversation_id}/messages", "allow"),
    # W-foundation (WhatsApp channel): link-code creation and the
    # caller's link list are member operations; revoking a link is
    # the link owner's or a business owner's — the seeded link
    # belongs to owner-a, so STAFF is denied.
    ("POST", "/api/v1/businesses/{business_id}/assistant/whatsapp/link-codes", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/assistant/whatsapp/links", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/assistant/whatsapp/status", "allow"),
    ("DELETE", "/api/v1/businesses/{business_id}/assistant/whatsapp/links/{link_id}", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/customers/{customer_id}/statement", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/audit-events", "deny"),
    # 3A-958 D1: the business-level audit export mirrors the list
    # endpoint — owner-only, same filters, a pure read.
    ("GET", "/api/v1/businesses/{business_id}/audit-events/export.csv", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/operations/health", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/employees", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/employees", "deny"),
    ("PATCH", "/api/v1/businesses/{business_id}/employees/{employee_id}", "deny"),
    # 3A-920 step 6: the driver trips table reads payroll-grade data
    # (wage snapshots) — owner-only like the rest of this surface.
    ("GET", "/api/v1/businesses/{business_id}/employees/{employee_id}/driver-trips", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/payroll", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/employees/{employee_id}/payroll", "deny"),
    ("PATCH", "/api/v1/businesses/{business_id}/payroll/{payroll_id}", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/payroll/{payroll_id}/approve", "deny"),
    # 3A-920 step 5: partial salary payments are payroll data too —
    # owner-only. The row sits between approve and pay on purpose: in
    # the positive pass it records a 1.00 partial payment against the
    # freshly approved record, and the pay row then settles the rest.
    ("POST", "/api/v1/businesses/{business_id}/payroll/{payroll_id}/payments", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/payroll/{payroll_id}/pay", "deny"),
    # 3A-920 step 4: proposed driver entitlements are payroll data —
    # owner-only like the rest of the payroll surface.
    ("GET", "/api/v1/businesses/{business_id}/transport-entitlements", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/transport-entitlements/{invoice_id}/confirm", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/transport-entitlements/{invoice_id}/dismiss", "deny"),
    # 3A-255 C5: inventory count sessions, transfers and the low-stock
    # signal. Opening / counting / closing a session and recording a
    # transfer are owner-only (every quantity change is an auditable
    # adjustment); reads and the low-stock list are member-level.
    # Placement is deliberate: the inventory rows sit AFTER the
    # assistant cluster and BEFORE the bulk rows (the count session
    # must open while Product Bulk is still active — the bulk rows
    # deactivate it). The 5-minute proposal TTL no longer constrains
    # this placement: execute/cancel check the requester identity
    # before expiry (see test_expired_proposal_denies_stranger_before_
    # revealing_expiry), so a late execute row answers 403 either way.
    ("POST", "/api/v1/businesses/{business_id}/count-sessions", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/count-sessions", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/count-sessions/{count_session_id}", "allow"),
    ("POST", "/api/v1/businesses/{business_id}/count-sessions/{count_session_id}/count", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/count-sessions/{count_session_id}/close", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/transfers", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/transfers", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/transfers/{transfer_id}", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/low-stock", "allow"),
    # 3A-256 C6: scheduled summaries — generation, listing, detail,
    # read-all and CSV download are member-level: the summary is data
    # the member can already read, generation is idempotent and
    # audited, and in-app delivery involves no downstream provider.
    # The generate row fires FIRST: the detail/csv rows need its id.
    ("POST", "/api/v1/businesses/{business_id}/summaries/generate", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/summaries", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/summaries/{summary_id}", "allow"),
    ("POST", "/api/v1/businesses/{business_id}/summaries/read-all", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/summaries/{summary_id}.csv", "allow"),
    # 3A-960 D2: durable runs — starting a run, listing runs, reading
    # a run, and the routing + lifecycle reads are member-level;
    # changing the routing and approving a run are owner-only, and
    # cancelling is the requester or an owner (the seeded run's
    # requester is owner-a, so STAFF is denied on both).
    # Wave A batch 3 (DRN-017): the audit-preparation start is the
    # same member-level shape as month-end.
    ("POST", "/api/v1/businesses/{business_id}/durable-runs/month-end", "allow"),
    ("POST", "/api/v1/businesses/{business_id}/durable-runs/audit-preparation", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/durable-runs", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/durable-runs/model-routing", "allow"),
    ("PUT", "/api/v1/businesses/{business_id}/durable-runs/model-routing", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/durable-runs/model-lifecycle", "allow"),
    ("GET", "/api/v1/businesses/{business_id}/durable-runs/{run_id}", "allow"),
    ("POST", "/api/v1/businesses/{business_id}/durable-runs/{run_id}/approve", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/durable-runs/{run_id}/cancel", "deny"),
    # 3A-961 D5: BYOK keys — adding, listing, reading, rotating,
    # revoking, verifying and toggling are owner-only; the tier ->
    # model mapping is a member-level read (no key material). The
    # positive pass fires them in dependency order: the add row
    # creates the key, the {key_id} rows use its id, rotate returns
    # a new id the revoke row then uses.
    ("POST", "/api/v1/businesses/{business_id}/byok-keys", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/byok-keys", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/byok-keys/model-tiers", "allow"),
    ("POST", "/api/v1/businesses/{business_id}/byok-keys/toggle", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/byok-keys/{key_id}", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/byok-keys/{key_id}/verify", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/byok-keys/{key_id}/rotate", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/byok-keys/{key_id}/revoke", "deny"),
    # D4: the MCP endpoint — membership suffices at the HTTP layer
    # (member-level reads); the JSON-RPC guards (master switch,
    # per-tool role, rate) live inside the dispatch and are covered
    # by test_mcp_server.py. The matrix fires it with an empty body:
    # a designed JSON-RPC invalid-request error in an HTTP 200.
    ("POST", "/api/v1/businesses/{business_id}/mcp", "allow"),
    # 3A-257 C7: HR — the shift, QR link management, attendance
    # decisions, absence recording and the whole leave surface are
    # owner-only (decisions are the owner's; staff never see HR
    # data). Placement is deliberate: the block sits AFTER the
    # employee rows (the leave/absence bodies need the seeded
    # employee) and the positive pass seeds hr.enabled=true plus
    # two pending attendance records for business A — the approve
    # row consumes the first, the reject row the second (special
    # handling below swaps the id), and the leave create row's
    # response feeds the approve row (the reject row creates its
    # own fresh request first, same pattern).
    ("GET", "/api/v1/businesses/{business_id}/hr/attendance/qr", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/hr/attendance/qr/regenerate", "deny"),
    ("PUT", "/api/v1/businesses/{business_id}/hr/shift", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/hr/shift", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/hr/leave", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/hr/leave", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/hr/leave/balances", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/hr/leave/{request_id}/approve", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/hr/leave/{request_id}/reject", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/hr/attendance/absences", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/hr/attendance", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/hr/absence-summary", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/hr/attendance/{record_id}/approve", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/hr/attendance/{record_id}/reject", "deny"),
    ("GET", "/api/v1/platform-admin/access", "deny"),
    ("GET", "/api/v1/platform-admin/system-status", "deny"),
    ("GET", "/api/v1/platform-admin/overview", "deny"),
    ("GET", "/api/v1/platform-admin/businesses", "deny"),
    ("GET", "/api/v1/platform-admin/businesses/{business_id}", "deny"),
    # PLAT-02 identity reads are platform-admin-only; updates are bootstrap-super-admin-only.
    ("GET", "/api/v1/platform-admin/businesses/{business_id}/identity", "deny"),
    ("PATCH", "/api/v1/platform-admin/businesses/{business_id}/identity", "deny"),
    ("PATCH", "/api/v1/platform-admin/businesses/{business_id}/status", "deny"),
    ("GET", "/api/v1/platform-admin/audit-events", "deny"),
    ("GET", "/api/v1/platform-admin/audit-events/export.csv", "deny"),
    ("GET", "/api/v1/platform-admin/users", "deny"),
    ("POST", "/api/v1/platform-admin/users/{user_uid}/roles", "deny"),
    ("GET", "/api/v1/platform-admin/role-audit-events", "deny"),
    # C8 Part 2 (3A-686): bulk operations are owner-only; the positive
    # pass fires them on dedicated seeds (fresh draft invoice / draft
    # purchase order / second customer / second product).
    ("POST", "/api/v1/businesses/{business_id}/invoices/bulk-void", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/purchase-orders/bulk-cancel", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/customers/bulk-deactivate", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/products/bulk-deactivate", "deny"),
    # B3 (3A-721): business deletion + the verifiable full export are
    # owner-only; the positive pass fires the delete LAST (it
    # soft-deletes business A).
    ("GET", "/api/v1/businesses/{business_id}/export", "deny"),
    ("DELETE", "/api/v1/businesses/{business_id}", "deny"),
    # C8 Part 1 (3A-392): org structure — writes owner-only, reads any member.
    ("POST", "/api/v1/businesses/{business_id}/departments", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/departments", "allow"),
    ("PATCH", "/api/v1/businesses/{business_id}/departments/{department_id}", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/teams", "deny"),
    ("GET", "/api/v1/businesses/{business_id}/teams", "allow"),
    ("PATCH", "/api/v1/businesses/{business_id}/teams/{team_id}", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/employees/{employee_id}/assign", "deny"),
    ("POST", "/api/v1/businesses/{business_id}/memberships/{membership_id}/assign", "deny"),
]

EXCLUDED_FROM_MATRIX = {
    ("GET", "/health"),
    ("GET", "/readyz"),
    ("GET", "/version"),
    ("POST", "/api/v1/businesses"),
    ("POST", "/api/v1/invitations/accept"),
    # Public by design (the demo account's shared credentials are
    # intentional); covered by test_demo_auth_api.py.
    ("POST", "/api/v1/demo/session"),
    # Not business-scoped: the caller deletes their OWN account
    # (B3); covered by test_business_deletion_export.py.
    ("DELETE", "/api/v1/me"),
    # 3A-257 C7: the public QR attendance surface — not
    # business-scoped by path; the unguessable per-business token
    # IS the capability (rate-limited, tenant-scoped by the token).
    # Covered by test_hr_api.py.
    ("GET", "/api/v1/attendance/{token}"),
    ("POST", "/api/v1/attendance/{token}/check-in"),
    ("POST", "/api/v1/attendance/{token}/leave-requests"),
    # D7: API version discovery — public, like the root /version
    # endpoint; covered by test_api_contracts.py.
    ("GET", "/api/v2/version"),
}


def _live_route_table() -> set[tuple[str, str]]:
    table: set[tuple[str, str]] = set()
    for router in (
        app.router,
        api_versions.router,
        core_features_api.router,
        api.router,
        extended_api.router,
        assistant_api.router,
        platform_admin_api.router,
        employee_payroll_api.router,
        bulk_api.router,
        purchasing_api.router,
        demo_auth_api.router,
        org_api.router,
        orders_api.router,
        inventory_api.router,
        summaries_api.router,
        durable_runs_api.router,
        byok_keys_api.router,
        mcp_api.router,
        hr_api.router,
        hr_api.public_router,
        whatsapp_api.router,
    ):
        for route in router.routes:
            if isinstance(route, APIRoute):
                for method in route.methods - {"HEAD", "OPTIONS"}:
                    table.add((method, route.path))
    return table


def test_route_table_matches_matrix_registry():
    """The registry IS the route table (minus the named exclusions)."""
    live = _live_route_table()
    registered = {(method, path) for method, path, _staff in MATRIX} | EXCLUDED_FROM_MATRIX
    assert live == registered, (
        f"routes without a matrix entry: {sorted(live - registered)}; "
        f"registry entries with no live route: {sorted(registered - live)}"
    )


def test_full_route_role_tenant_denial_matrix():
    import os
    import tempfile
    import time

    from cryptography.fernet import Fernet

    # 3A-961 D5: BYOK rows need a master key to encrypt the seeded
    # key (and the add row encrypts through the API). Generated per
    # run, synthetic keys only; saved + restored like the other vars.
    previous_master_key = os.environ.get("BYOK_MASTER_KEY")
    previous_firebase_project = os.environ.get("FIREBASE_PROJECT_ID")
    os.environ["BYOK_MASTER_KEY"] = Fernet.generate_key().decode()

    # 3A-960 D2: the durable steps open their own session from
    # DATABASE_URL (they may run in a different process from the
    # API), so this pass uses a FILE db the steps can see — an
    # in-memory db would be invisible to them. Same shape as the
    # positive pass below: on CI DATABASE_URL already points at the
    # disposable PostgreSQL and startup wires the app to it, so the
    # file db stands only locally. Both vars are saved + restored.
    tmp = tempfile.mkdtemp(prefix="aiba-matrix-denial-test-")
    db_path = os.path.join(tmp, "matrix.db")
    previous_database_url = os.environ.get("DATABASE_URL")
    previous_workflow_data_dir = os.environ.get("WORKFLOW_LOCAL_DATA_DIR")
    os.environ["WORKFLOW_LOCAL_DATA_DIR"] = os.path.join(tmp, "workflow-data")
    existing_url = (previous_database_url or "").strip()
    use_env_db = bool(existing_url)
    if use_env_db:
        engine = create_engine(existing_url)
    else:
        engine = create_engine(
            f"sqlite+pysqlite:///{db_path}",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
    Base.metadata.create_all(engine)
    previous_factory = getattr(app.state, "session_factory", None)
    previous_resolver = getattr(app.state, "principal_resolver", None)
    app.state.session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    # Distinct owner subject for this test: CI shares one PostgreSQL
    # database across tests, so the positive pass (same subject) would
    # otherwise see this test's business in its workspace list.
    subject = {"value": "matrix-owner-a-denial"}
    authenticated = {"value": True}

    def resolver(request):
        if not authenticated["value"]:
            return None
        return AuthenticatedPrincipal(subject["value"])

    app.state.principal_resolver = resolver
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            # Startup configures the real Firebase verifier; restore this test's
            # explicit synthetic principal only after lifespan startup completes.
            app.state.principal_resolver = resolver
            # DATABASE_URL is set only AFTER entry: startup runs the
            # app's production handlers, and a sqlite DATABASE_URL
            # would fail their PostgreSQL-only check. (The workflow
            # steps read DATABASE_URL from the live env. With an env
            # database the URL already points at it — leave it alone.)
            if not use_env_db:
                os.environ["DATABASE_URL"] = f"sqlite:///{db_path}"
            # Match the positive matrix: pin the synthetic Firebase project
            # only after startup, then restore the caller environment below.
            os.environ["FIREBASE_PROJECT_ID"] = "test-project"

            def as_user(value: str) -> None:
                subject["value"] = value
                authenticated["value"] = True

            # --- Seed business A (owner-a) with real records -------------------
            as_user("matrix-owner-a-denial")
            business_a = client.post(
                "/api/v1/businesses", json={"name": "Matrix A", "currency_code": "EGP"}
            )
            assert business_a.status_code == 201, business_a.text
            a_id = business_a.json()["id"]
            # This suite tests role/tenant authorization, not new-tenant plan
            # provisioning. Mark its synthetic owner workspace as a migration-
            # grandfathered fixture so the legacy module grants below are valid.
            with app.state.session_factory() as session:
                session.get(Business, UUID(a_id)).legacy_core_access = True
                session.commit()
            # 3A-960 D2: the durable engine switch is ON for business A —
            # the month-end row fires as STAFF and must reach the engine
            # (a 409 here would fail the allow expectation).
            switch = client.put(
                f"/api/v1/businesses/{a_id}/settings/durable_engine.enabled",
                json={"setting_value": "true"},
            )
            assert switch.status_code == 200, switch.text
            # 3A-257 C7: HR is ON for business A — the denied HR rows
            # must meet authorization (403), never the switch's 422.
            switch = client.put(
                f"/api/v1/businesses/{a_id}/settings/hr.enabled",
                json={"setting_value": "true"},
            )
            assert switch.status_code == 200, switch.text
            # The denial matrix verifies authorization, so keep invoice
            # capability enabled to ensure permission checks run first.
            switch = client.put(
                f"/api/v1/businesses/{a_id}/settings/invoices.enabled",
                json={"setting_value": "true"},
            )
            assert switch.status_code == 200, switch.text
            switch = client.put(
                f"/api/v1/businesses/{a_id}/settings/inventory.enabled",
                json={"setting_value": "true"},
            )
            assert switch.status_code == 200, switch.text
            switch = client.put(
                f"/api/v1/businesses/{a_id}/settings/accounting.enabled",
                json={"setting_value": "true"},
            )
            assert switch.status_code == 200, switch.text
            customer_id = client.post(
                f"/api/v1/businesses/{a_id}/customers", json={"name": "Customer A"}
            ).json()["id"]
            supplier_id = client.post(
                f"/api/v1/businesses/{a_id}/suppliers", json={"name": "Supplier A"}
            ).json()["id"]
            product_id = client.post(
                f"/api/v1/businesses/{a_id}/products",
                json={
                    "name": "Product A", "unit_price": "10.00",
                    "is_stock_tracked": True, "opening_quantity": "10",
                },
            ).json()["id"]
            draft_invoice = client.post(
                f"/api/v1/businesses/{a_id}/invoices",
                json={
                    "invoice_number": "INV-DRAFT",
                    "currency_code": "EGP",
                    "customer_id": customer_id,
                    "lines": [{"product_id": product_id, "quantity": "1", "unit_price": "10.00"}],
                },
            )
            assert draft_invoice.status_code == 201, draft_invoice.text
            draft_invoice_id = draft_invoice.json()["id"]
            issued_invoice = client.post(
                f"/api/v1/businesses/{a_id}/invoices",
                json={
                    "invoice_number": "INV-ISSUED",
                    "currency_code": "EGP",
                    "customer_id": customer_id,
                    "lines": [{"product_id": product_id, "quantity": "1", "unit_price": "10.00"}],
                },
            ).json()
            issued_invoice_id = issued_invoice["id"]
            issue = client.post(
                f"/api/v1/businesses/{a_id}/invoices/{issued_invoice_id}/issue", json={}
            )
            assert issue.status_code == 200, issue.text
            issued_detail = client.get(f"/api/v1/businesses/{a_id}/invoices/{issued_invoice_id}")
            issued_line_id = issued_detail.json()["lines"][0]["id"]
            purchase_order = client.post(
                f"/api/v1/businesses/{a_id}/purchase-orders",
                json={
                    "supplier_id": supplier_id,
                    "order_number": "PO-A",
                    "currency_code": "EGP",
                    "lines": [{"product_id": product_id, "quantity": "1", "unit_cost": "5.00"}],
                },
            )
            assert purchase_order.status_code == 201, purchase_order.text
            purchase_order_id = purchase_order.json()["id"]
            customer_order = client.post(
                f"/api/v1/businesses/{a_id}/orders",
                json={
                    "order_number": "ORD-MATRIX",
                    "currency_code": "EGP",
                    "customer_id": customer_id,
                    "lines": [{"product_id": product_id, "quantity": "1", "unit_price": "10.00"}],
                },
            )
            assert customer_order.status_code == 201, customer_order.text
            customer_order_id = customer_order.json()["id"]
            # 3A-255 C5: one open count session and one transfer, so the
            # count-session-id and transfer-id rows fire on real rows.
            count_session = client.post(
                f"/api/v1/businesses/{a_id}/count-sessions", json={"note": "Matrix count"},
            )
            assert count_session.status_code == 201, count_session.text
            count_session_id = count_session.json()["id"]
            transfer = client.post(
                f"/api/v1/businesses/{a_id}/transfers",
                json={"product_id": product_id, "quantity": "1",
                      "from_name": "Warehouse", "to_name": "Store"},
            )
            assert transfer.status_code == 201, transfer.text
            transfer_id = transfer.json()["id"]
            # 3A-256 C6: one delivered summary, so the summary-id rows fire
            # on a real row.
            summary = client.post(
                f"/api/v1/businesses/{a_id}/summaries/generate", json={},
            )
            assert summary.status_code == 200, summary.text
            assert summary.json()["generated"] is True, summary.text
            summary_id = summary.json()["summary"]["id"]
            employee = client.post(
                f"/api/v1/businesses/{a_id}/employees",
                json={"name": "Employee A", "monthly_salary": "1000"},
            )
            assert employee.status_code == 201, employee.text
            employee_id = employee.json()["id"]
            payroll = client.post(
                f"/api/v1/businesses/{a_id}/employees/{employee_id}/payroll",
                json={"period": "2026-01"},
            )
            assert payroll.status_code == 201, payroll.text
            payroll_id = payroll.json()["id"]
            with app.state.session_factory() as session:
                session.add(
                    BusinessMembership(
                        business_id=UUID(a_id),
                        user_subject="matrix-staff-a",
                        role=MembershipRole.STAFF,
                    )
                )
                session.commit()
                # Scoped by business: CI shares one database across
                # tests, so an unscoped lookup returns the other
                # test's (older) membership and the PATCH 404s.
                staff_membership_id = str(
                    session.query(BusinessMembership)
                    .filter_by(
                        user_subject="matrix-staff-a",
                        business_id=UUID(a_id),
                    )
                    .first()
                    .id
                )

            # --- Assistant execution proposals (Slice 1) ------------------------
            # P1 needs a second approval (expense.create, requested by
            # owner-a); P2 is a plain cancellable proposal. The opt-out lets
            # the DELETE opt-out row exercise a real row in the positive pass.
            p1_response = client.post(
                f"/api/v1/businesses/{a_id}/assistant/proposals",
                json={"action": "expense.create", "payload": {
                    "category": "ops", "description": "matrix expense",
                    "amount": "1.00", "currency_code": "EGP",
                    "incurred_at": "2026-01-01T00:00:00Z",
                }},
            )
            assert p1_response.status_code == 201, p1_response.text
            p1 = p1_response.json()
            p2_response = client.post(
                f"/api/v1/businesses/{a_id}/assistant/proposals",
                json={"action": "customer.create",
                      "payload": {"name": "Matrix Proposal Customer 2"}},
            )
            assert p2_response.status_code == 201, p2_response.text
            # P2 exists (a plain cancellable proposal) but the denial
            # pass never references it — only P1's id/hash are used.
            opt_out_response = client.post(
                f"/api/v1/businesses/{a_id}/assistant/confirmation-opt-outs",
                json={"action": "payment.record"},
            )
            assert opt_out_response.status_code == 201, opt_out_response.text

            # Slice 4: one persisted conversation, so the conversation-id
            # routes have a real row in the denial/positive passes.
            conversation_response = client.post(
                f"/api/v1/businesses/{a_id}/assistant/conversations",
                json={"title": "Matrix conversation"},
            )
            assert conversation_response.status_code == 201, conversation_response.text
            conversation_id = conversation_response.json()["id"]

            # W-foundation: one WhatsApp link owned by owner-a, so the
            # DELETE links row fires on a real row (staff must not revoke
            # another member's link; the owner positive pass revokes it).
            with app.state.session_factory() as session:
                wa_link = WhatsAppLink(
                    business_id=UUID(a_id),
                    user_subject="matrix-owner-a-denial",
                    phone_e164="+201000000001",
                    wa_id="201000000001",
                    status="linked",
                    linked_at=datetime.now(UTC),
                )
                session.add(wa_link)
                session.commit()
                wa_link_id = str(wa_link.id)

            # --- Business B: the cross-tenant actor's own workspace ------------
            as_user("matrix-owner-b")
            business_b = client.post(
                "/api/v1/businesses", json={"name": "Matrix B", "currency_code": "EGP"}
            )
            assert business_b.status_code == 201, business_b.text
            b_id = business_b.json()["id"]

            # 3A-960 D2: one durable run row, so the run-id rows fire on a
            # real row. It is parked before the workflow starts (no Vercel
            # run id): the GET sync is a no-op and the approve/cancel rows
            # meet a running run. Its requester is owner-a, so STAFF may
            # neither approve nor cancel it.
            with app.state.session_factory() as session:
                durable_run = DurableRun(
                    business_id=UUID(a_id), period="2026-01",
                    requester_subject="matrix-owner-a-denial", requester_role="owner",
                )
                session.add(durable_run)
                session.commit()
                durable_run_id = str(durable_run.id)

            # 3A-961 D5: one active BYOK key, so the {key_id} rows
            # fire on a real row. Seeded directly (the add row is
            # denied for every actor this pass fires, so the API
            # cannot create it here).
            with app.state.session_factory() as session:
                matrix_key = "sk-test-matrix-key-0000000001"
                byok_key = ByokKey(
                    business_id=UUID(a_id), provider="openai", status="active",
                    key_ciphertext=byok_keys.encrypt_key(matrix_key),
                    key_fingerprint=byok_keys.fingerprint_key(matrix_key),
                    key_last4=matrix_key[-4:],
                )
                session.add(byok_key)
                session.commit()
                byok_key_id = str(byok_key.id)

            random_id = str(uuid4())
            ids = {
                "business_id": a_id,
                "customer_id": customer_id,
                "supplier_id": supplier_id,
                "product_id": product_id,
                "invoice_id": draft_invoice_id,
                "payment_id": random_id,
                "order_id": purchase_order_id,
                "customer_order_id": customer_order_id,
                "count_session_id": count_session_id,
                "transfer_id": transfer_id,
                "summary_id": summary_id,
                "run_id": durable_run_id,
                "key_id": byok_key_id,
                "record_id": random_id,
                "request_id": random_id,
                "return_id": random_id,
                "employee_id": employee_id,
                "payroll_id": payroll_id,
                "membership_id": staff_membership_id,
                "invitation_id": random_id,
                "department_id": random_id,
                "team_id": random_id,
                "entity_type": "customers",
                "setting_key": "matrix_key",
                "user_uid": "some-uid",
                "proposal_id": p1["id"],
                "conversation_id": conversation_id,
                "link_id": wa_link_id,
                "action": "payment.record",
                "period": "2026-11",
            }
            bodies = {
                ("POST", "/api/v1/businesses/{business_id}/invitations"): {"email": "inv@example.com"},
                ("POST", "/api/v1/businesses/{business_id}/assistant/proposals"): {
                    "action": "customer.create",
                    "payload": {"name": "Matrix Proposal Customer"},
                },
                ("POST", "/api/v1/businesses/{business_id}/assistant/proposals/{proposal_id}/approve"): {
                    "payload_hash": p1["payload_hash"],
                },
                ("POST", "/api/v1/businesses/{business_id}/assistant/confirmation-opt-outs"): {
                    "action": "payment.record",
                },
                ("DELETE", "/api/v1/businesses/{business_id}"): {"confirm_name": "Matrix A"},
                ("PATCH", "/api/v1/businesses/{business_id}"): {"name": "Renamed"},
                ("PATCH", "/api/v1/platform-admin/businesses/{business_id}/identity"): {
                    "display_name_ar": "مصفوفة", "display_name_en": "Matrix",
                    "brand_mark": "monogram", "theme_preset": "modern-hybrid",
                    "show_platform_name": True, "expected_version": 0,
                    "reason": "Route authorization matrix test",
                },
                ("PATCH", "/api/v1/businesses/{business_id}/memberships/{membership_id}"): {"role": "staff"},
                ("POST", "/api/v1/businesses/{business_id}/customers"): {"name": "Probe"},
                ("POST", "/api/v1/businesses/{business_id}/suppliers"): {"name": "Probe"},
                ("POST", "/api/v1/businesses/{business_id}/products"): {"name": "Probe", "unit_price": "1.00"},
                ("POST", "/api/v1/businesses/{business_id}/invoices"): {
                    "invoice_number": "INV-PROBE", "currency_code": "EGP", "customer_id": customer_id,
                    "lines": [{"product_id": product_id, "quantity": "1", "unit_price": "1.00"}],
                },
                ("POST", "/api/v1/businesses/{business_id}/orders"): {
                    "order_number": "ORD-PROBE", "currency_code": "EGP", "customer_id": customer_id,
                    "lines": [{"product_id": product_id, "quantity": "1", "unit_price": "1.00"}],
                },
                ("PATCH", "/api/v1/businesses/{business_id}/orders/{customer_order_id}"): {
                    "order_number": "ORD-PROBE-EDIT", "currency_code": "EGP", "customer_id": customer_id,
                    "lines": [{"product_id": product_id, "quantity": "1", "unit_price": "1.00"}],
                },
                # 3A-255 C5: the count and transfer bodies must be VALID —
                # the denial rows expect 403 (owner-only), not a 422 from
                # body validation, for every denied actor.
                ("POST", "/api/v1/businesses/{business_id}/count-sessions/{count_session_id}/count"): {
                    "counts": [{"product_id": product_id, "counted_quantity": "10"}],
                },
                ("POST", "/api/v1/businesses/{business_id}/transfers"): {
                    "product_id": product_id, "quantity": "1",
                    "from_name": "Warehouse", "to_name": "Store",
                },
                ("POST", "/api/v1/businesses/{business_id}/invoices/issue"): {
                    "invoice_number": "INV-PROBE-ISSUE", "currency_code": "EGP", "customer_id": customer_id,
                    "lines": [{"product_id": product_id, "quantity": "1", "unit_price": "1.00"}],
                },
                ("POST", "/api/v1/businesses/{business_id}/invoices/{invoice_id}/issue"): {},
                ("POST", "/api/v1/businesses/{business_id}/invoices/{invoice_id}/duplicate"): {},
                ("PATCH", "/api/v1/businesses/{business_id}/invoices/{invoice_id}"): {
                    "invoice_number": "INV-PROBE-EDIT", "currency_code": "EGP", "customer_id": customer_id,
                    "lines": [{"product_id": product_id, "quantity": "1", "unit_price": "1.00"}],
                },
                ("POST", "/api/v1/businesses/{business_id}/invoices/{invoice_id}/void"): {},
                ("POST", "/api/v1/businesses/{business_id}/stock-movements"): {
                    "product_id": product_id, "movement_type": "adjustment", "quantity_delta": "1",
                },
                ("POST", "/api/v1/businesses/{business_id}/payments"): {
                    "amount": "1.00", "currency_code": "EGP", "idempotency_key": "matrix-probe",
                    "customer_id": customer_id, "allocations": [],
                },
                # Wave B batch 1 (LEDG-026): the denial pass expects
                # 403 (owner-only), not a 422 — the body is valid
                # against the issued invoice (the payment id is a
                # random uuid, so no row is touched either way).
                ("POST", "/api/v1/businesses/{business_id}/payments/{payment_id}/allocations"): {
                    "invoice_id": issued_invoice_id, "amount": "1.00",
                },
                # Wave B batch 2 (LEDG-028): the denial pass expects
                # 403 (owner-only), not a 422 — the period label is
                # valid; no lock row is created for any denied actor.
                ("POST", "/api/v1/businesses/{business_id}/ledger/period-locks"): {
                    "period": "2026-11",
                },
                ("POST", "/api/v1/businesses/{business_id}/expenses"): {
                    "category": "ops", "description": "probe", "amount": "1.00",
                    "currency_code": "EGP", "incurred_at": "2026-01-01T00:00:00Z",
                },
                ("POST", "/api/v1/businesses/{business_id}/departments"): {"name": "Probe"},
                ("PATCH", "/api/v1/businesses/{business_id}/departments/{department_id}"): {"name": "Renamed"},
                ("POST", "/api/v1/businesses/{business_id}/teams"): {"name": "Probe", "department_id": random_id},
                ("PATCH", "/api/v1/businesses/{business_id}/teams/{team_id}"): {"name": "Renamed"},
                ("POST", "/api/v1/businesses/{business_id}/employees/{employee_id}/assign"): {"department_id": random_id},
                ("POST", "/api/v1/businesses/{business_id}/memberships/{membership_id}/assign"): {"department_id": random_id},
                ("POST", "/api/v1/businesses/{business_id}/cashbox/entries"): {
                    "kind": "deposit", "amount": "10.00", "currency_code": "EGP",
                    "reason": "probe",
                },
                ("POST", "/api/v1/businesses/{business_id}/cashbox/close"): {
                    "currency_code": "EGP", "counted_amount": "10.00",
                    "handed_by": "probe", "received_by": "probe",
                },
                ("POST", "/api/v1/businesses/{business_id}/invoices/bulk-void"): {
                    "ids": [random_id],
                },
                ("POST", "/api/v1/businesses/{business_id}/purchase-orders/bulk-cancel"): {
                    "ids": [random_id],
                },
                ("POST", "/api/v1/businesses/{business_id}/customers/bulk-deactivate"): {
                    "ids": [random_id],
                },
                ("POST", "/api/v1/businesses/{business_id}/products/bulk-deactivate"): {
                    "ids": [random_id],
                },
                ("POST", "/api/v1/businesses/{business_id}/purchase-orders"): {
                    "supplier_id": supplier_id, "order_number": "PO-PROBE", "currency_code": "EGP",
                    "lines": [{"product_id": product_id, "quantity": "1", "unit_cost": "1.00"}],
                },
                ("POST", "/api/v1/businesses/{business_id}/purchase-orders/{order_id}/receive"): {
                    "lines": [{"line_id": random_id, "quantity": "1"}],
                },
                ("POST", "/api/v1/businesses/{business_id}/purchase-orders/{order_id}/duplicate"): {},
                ("PUT", "/api/v1/businesses/{business_id}/purchase-orders/{order_id}"): {
                    "supplier_id": supplier_id, "order_number": "PO-PROBE-EDIT", "currency_code": "EGP",
                    "lines": [{"product_id": product_id, "quantity": "1", "unit_cost": "1.00"}],
                },
                ("POST", "/api/v1/businesses/{business_id}/sales-returns"): {
                    "invoice_id": issued_invoice_id,
                    "lines": [{"invoice_line_id": issued_line_id, "quantity": "1"}],
                },
                ("POST", "/api/v1/businesses/{business_id}/recurring-invoices"): {
                    "interval_days": 30, "next_run_at": "2026-02-01T00:00:00Z",
                },
                ("POST", "/api/v1/businesses/{business_id}/pricing-rules"): {
                    "name": "probe", "rule_type": "tax", "rate": "5",
                },
                ("POST", "/api/v1/businesses/{business_id}/notifications"): {
                    "kind": "business", "title": "t", "body": "b", "deduplication_key": "matrix-probe",
                },
                ("PUT", "/api/v1/businesses/{business_id}/settings/{setting_key}"): {"setting_value": "x"},
                # 3A-960 D2: the denied rows need VALID bodies — the denial
                # rows expect 403 (owner-only), not a 422 from body
                # validation, for every denied actor.
                ("POST", "/api/v1/businesses/{business_id}/durable-runs/month-end"): {"period": "2026-01"},
                # Wave A batch 3 (DRN-017): the audit-preparation start
                # is member-level ("allow") but fires through the same
                # body — the staff pass expects a 201, not a 422.
                ("POST", "/api/v1/businesses/{business_id}/durable-runs/audit-preparation"): {"period": "2026-01"},
                ("PUT", "/api/v1/businesses/{business_id}/durable-runs/model-routing"): {
                    "model_tier": "standard", "monthly_budget_cents": 10000,
                },
                ("POST", "/api/v1/businesses/{business_id}/durable-runs/{run_id}/approve"): {
                    "decision": "approved",
                },
                # 3A-961 D5: the denied rows need VALID bodies — the
                # denial rows expect 403 (owner-only), not a 422 from
                # body validation, for every denied actor.
                ("POST", "/api/v1/businesses/{business_id}/byok-keys"): {
                    "provider": "openai", "key": "sk-test-matrix-key-0000000001",
                },
                ("POST", "/api/v1/businesses/{business_id}/byok-keys/toggle"): {
                    "enabled": True,
                },
                ("POST", "/api/v1/businesses/{business_id}/byok-keys/{key_id}/rotate"): {
                    "key": "sk-test-matrix-key-0000000002",
                },
                # 3A-257 C7: the denied HR rows need VALID bodies —
                # the denial rows expect 403 (owner-only), not a 422
                # from body validation, for every denied actor.
                ("PUT", "/api/v1/businesses/{business_id}/hr/shift"): {
                    "start_time": "09:00", "end_time": "17:00",
                },
                ("POST", "/api/v1/businesses/{business_id}/hr/leave"): {
                    "employee_id": employee_id, "leave_type": "unpaid",
                    "start_date": "2026-03-02", "end_date": "2026-03-03",
                },
                ("POST", "/api/v1/businesses/{business_id}/hr/attendance/absences"): {
                    "employee_id": employee_id, "date": "2026-01-05",
                },
                ("PATCH", "/api/v1/businesses/{business_id}/customers/{customer_id}"): {"name": "Probe 2"},
                ("PATCH", "/api/v1/businesses/{business_id}/products/{product_id}"): {"unit_price": "2.00"},
                ("POST", "/api/v1/businesses/{business_id}/assistant/chat"): {"message": "hi"},
                ("POST", "/api/v1/businesses/{business_id}/assistant/conversations"): {"title": "Matrix probe"},
                ("POST", "/api/v1/businesses/{business_id}/assistant/conversations/{conversation_id}/messages"): {"role": "user", "content": "matrix hello"},
                ("POST", "/api/v1/businesses/{business_id}/employees"): {"name": "Probe", "monthly_salary": "1000"},
                ("PATCH", "/api/v1/businesses/{business_id}/employees/{employee_id}"): {"name": "Probe 2"},
                ("POST", "/api/v1/businesses/{business_id}/employees/{employee_id}/payroll"): {"period": "2026-02"},
                ("PATCH", "/api/v1/businesses/{business_id}/payroll/{payroll_id}"): {"allowances": "1.00"},
                ("POST", "/api/v1/businesses/{business_id}/payroll/{payroll_id}/payments"): {"amount": "1.00"},
                # Wave A GUARD-004: the pay call carries the record's
                # period as its typed confirmation (the seeded record
                # is period 2026-01 — see the seeding above).
                ("POST", "/api/v1/businesses/{business_id}/payroll/{payroll_id}/pay"): {"confirm_period": "2026-01"},
                ("PATCH", "/api/v1/platform-admin/businesses/{business_id}/identity"): {
                    "display_name_ar": "مصفوفة", "display_name_en": "Matrix",
                    "brand_mark": "monogram", "theme_preset": "modern-hybrid",
                    "show_platform_name": True, "expected_version": 0,
                    "reason": "Route authorization matrix test",
                },
                ("PATCH", "/api/v1/platform-admin/businesses/{business_id}/status"): {
                    "is_active": False, "reason": "matrix probe",
                },
                ("POST", "/api/v1/platform-admin/users/{user_uid}/roles"): {
                    "role": "platform_viewer", "active": True, "reason": "matrix probe",
                },
            }

            def snapshot() -> tuple:
                with app.state.session_factory() as session:
                    rows = []
                    for table in Base.metadata.sorted_tables:
                        if "business_id" in table.c:
                            statement = table.select().where(
                                table.c.business_id.in_([UUID(a_id), UUID(b_id)])
                            )
                        elif table.name == "businesses":
                            statement = table.select().where(
                                table.c.id.in_([UUID(a_id), UUID(b_id)])
                            )
                        else:
                            continue
                        primary_key = list(table.primary_key.columns)
                        if primary_key:
                            statement = statement.order_by(*primary_key)
                        rows.append(
                            (table.name, tuple(tuple(row) for row in session.execute(statement).all()))
                        )
                    return tuple(rows)

            def fire(method: str, template: str):
                url = template
                for key, value in ids.items():
                    url = url.replace("{" + key + "}", str(value))
                kwargs = {}
                if template.endswith(
                    ("/imports/{entity_type}.csv", "/imports/{entity_type}.csv/preview")
                ):
                    kwargs = {
                        "content": "name\nProbe\n",
                        "headers": {"content-type": "text/csv", "Idempotency-Key": str(uuid4())},
                    }
                elif method in ("POST", "PATCH", "PUT"):
                    kwargs = {"json": bodies.get((method, template), {})}
                if method == "DELETE" and (method, template) in bodies:
                    # httpx delete() takes no json kwarg; request() does.
                    return client.request(method, url, json=bodies[(method, template)])
                return getattr(client, method.lower())(url, **kwargs)

            def assert_denied(actor_label: str, method: str, template: str, expected: int) -> None:
                before = snapshot()
                response = fire(method, template)
                assert response.status_code == expected, (
                    f"{actor_label} {method} {template}: expected {expected}, "
                    f"got {response.status_code}: {response.text}"
                )
                assert snapshot() == before, (
                    f"{actor_label} {method} {template} changed business rows or AuditEvent"
                )

            for method, template, staff_expectation in MATRIX:
                # Unauthenticated: 401, no side effects.
                authenticated["value"] = False
                assert_denied("unauthenticated", method, template, 401)
                if (method, template) == ("GET", "/api/v1/businesses"):
                    # The workspace list is scoped to the CALLER's memberships:
                    # there is no tenant to deny — the security property is that
                    # each actor sees exactly their own workspaces, never A's.
                    for actor, expected_ids in (
                        ("matrix-outsider", []),
                        ("matrix-owner-b", [b_id]),
                        ("matrix-staff-a", [a_id]),
                    ):
                        as_user(actor)
                        before = snapshot()
                        response = fire(method, template)
                        assert response.status_code == 200, response.text
                        assert [row["id"] for row in response.json()] == expected_ids, (
                            f"{actor} workspace list leaked or lost a workspace: {response.text}"
                        )
                        assert snapshot() == before
                    continue
                # Non-member: 403, no side effects.
                as_user("matrix-outsider")
                assert_denied("non-member", method, template, 403)
                # Cross-tenant: the owner of business B against business A: 403.
                as_user("matrix-owner-b")
                assert_denied("cross-tenant", method, template, 403)
                # STAFF of business A: pinned per the documented access model.
                as_user("matrix-staff-a")
                if staff_expectation == "deny":
                    assert_denied("staff", method, template, 403)
                else:
                    response = fire(method, template)
                    assert response.status_code in (200, 201), (
                        f"staff {method} {template}: expected success, "
                        f"got {response.status_code}: {response.text}"
                    )
                    if (method, template) in (
                        ("POST", "/api/v1/businesses/{business_id}/durable-runs/month-end"),
                        # Wave A batch 3 (DRN-017): the audit run parks
                        # at its own approval hook the same way.
                        ("POST", "/api/v1/businesses/{business_id}/durable-runs/audit-preparation"),
                    ):
                        # The run's steps keep writing after the 201; wait
                        # for the park (collect + build done) before the
                        # next row's snapshots, or its writes straddle
                        # them on a shared database (CI) and look like a
                        # leak. Staff may read a run (GET row is "allow").
                        deadline = time.time() + 30
                        while time.time() < deadline:
                            parked = client.get(
                                f"/api/v1/businesses/{a_id}/durable-runs/{response.json()['id']}"
                            )
                            assert parked.status_code == 200, parked.text
                            body = parked.json()
                            assert body["status"] not in ("failed", "cancelled")
                            if (
                                body["status"] == "waiting_for_approval"
                                and body["steps_completed"] == 2
                            ):
                                break
                            time.sleep(0.2)
                        else:
                            raise AssertionError(
                                "durable run did not reach the approval park "
                                f"in 30s: {body!r}"
                            )
    finally:
        # Shutdown (close_runtime) already deletes the session factory
        # when a database engine exists (CI) — a bare `del` here would
        # raise KeyError on the second delete. Guard both deletes.
        if previous_factory is None:
            if hasattr(app.state, "session_factory"):
                del app.state.session_factory
        else:
            app.state.session_factory = previous_factory
        if previous_resolver is None:
            if hasattr(app.state, "principal_resolver"):
                del app.state.principal_resolver
        else:
            app.state.principal_resolver = previous_resolver
        if previous_database_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous_database_url
        if previous_workflow_data_dir is None:
            os.environ.pop("WORKFLOW_LOCAL_DATA_DIR", None)
        else:
            os.environ["WORKFLOW_LOCAL_DATA_DIR"] = previous_workflow_data_dir
        if previous_firebase_project is None:
            os.environ.pop("FIREBASE_PROJECT_ID", None)
        else:
            os.environ["FIREBASE_PROJECT_ID"] = previous_firebase_project
        if previous_master_key is None:
            os.environ.pop("BYOK_MASTER_KEY", None)
        else:
            os.environ["BYOK_MASTER_KEY"] = previous_master_key


def test_owner_positive_matrix():
    """3A-417 / B1 (3A-703): the positive mirror of the denial matrix.

    Every route in the registry is fired as the actor who SHOULD pass —
    the OWNER of the target business for business routes, a configured
    platform super admin for platform routes — and must succeed (2xx).
    The denial matrix proves everyone else is refused; this set proves
    the same routes actually work for their owner, so authorization is
    symmetric. Stateful clusters fire in dependency order (a draft is
    patched before it is issued, a purchase order is approved before
    it is received) and DELETE rows fire last.
    """
    import json
    import os
    import tempfile
    import time
    from types import SimpleNamespace

    import firebase_admin.auth
    import httpx
    from cryptography.fernet import Fernet

    from app import platform_admin_api
    from app.models import PurchaseOrderLine

    # 3A-960 D2: the durable steps open their own session from
    # DATABASE_URL (they may run in a different process from the
    # API), so the positive pass uses a FILE db the steps can see —
    # an in-memory db would be invisible to them. Both vars are
    # saved + restored: other tests rely on DATABASE_URL being
    # unset, and the workflow world is process-global (its data dir
    # is fixed at first creation).
    # CI exception (2026-11-29): when DATABASE_URL is already set
    # (the disposable PostgreSQL), startup wires the app to it — so
    # this pass uses that database instead of a sqlite file, or the
    # API writes and the steps' reads split across two databases
    # (the D2 fixture failed exactly that way on 160bc13). Locally
    # DATABASE_URL is unset and the file db stands.
    tmp = tempfile.mkdtemp(prefix="aiba-matrix-test-")
    db_path = os.path.join(tmp, "matrix.db")
    previous_database_url = os.environ.get("DATABASE_URL")
    previous_workflow_data_dir = os.environ.get("WORKFLOW_LOCAL_DATA_DIR")
    os.environ["WORKFLOW_LOCAL_DATA_DIR"] = os.path.join(tmp, "workflow-data")
    existing_url = (previous_database_url or "").strip()
    use_env_db = bool(existing_url)
    if use_env_db:
        engine = create_engine(existing_url)
    else:
        engine = create_engine(
            f"sqlite+pysqlite:///{db_path}",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
    Base.metadata.create_all(engine)
    previous_factory = getattr(app.state, "session_factory", None)
    previous_resolver = getattr(app.state, "principal_resolver", None)
    previous_super_admins = os.environ.get("PLATFORM_SUPER_ADMIN_UIDS")
    previous_master_key = os.environ.get("BYOK_MASTER_KEY")
    previous_async_client = httpx.AsyncClient
    # 3A-961 D5: BYOK rows need a master key to encrypt through the
    # API. Generated per run, synthetic keys only; saved + restored
    # like the other vars.
    os.environ["BYOK_MASTER_KEY"] = Fernet.generate_key().decode()
    # 3A-961 D5: the verify row calls the provider (GET /v1/models)
    # behind an explicit owner click — the positive pass must not
    # make a live provider call. The fake answers the models list,
    # and a canned chat completion in case the runner env sets
    # OPENAI_API_KEY and the chat row takes the provider path.
    class _FakeProviderResponse:
        status_code = 200

        def __init__(self, payload):
            self._payload = payload

        def json(self):
            return self._payload

    class _FakeProviderClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, **kwargs):
            return _FakeProviderResponse({"data": [{"id": "gpt-4.1-mini"}]})

        async def post(self, url, **kwargs):
            return _FakeProviderResponse({
                "choices": [{"message": {"content": json.dumps(
                    {"answer": "stubbed provider answer", "source_ids": []}
                )}}]
            })

    httpx.AsyncClient = _FakeProviderClient
    previous_firebase_project = os.environ.get("FIREBASE_PROJECT_ID")
    previous_firebase_app = platform_admin_api.get_firebase_admin_app
    previous_list_users = firebase_admin.auth.list_users
    previous_get_user = firebase_admin.auth.get_user
    app.state.session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    subject = {"value": "matrix-owner-a"}
    app.state.principal_resolver = lambda request: AuthenticatedPrincipal(subject["value"])
    os.environ["PLATFORM_SUPER_ADMIN_UIDS"] = "matrix-super-admin"
    platform_admin_api.get_firebase_admin_app = lambda: object()
    firebase_admin.auth.list_users = lambda **kwargs: SimpleNamespace(users=[], next_page_token=None)
    firebase_admin.auth.get_user = lambda uid, app=None: SimpleNamespace(
        uid=uid, display_name="Some User", email="some@example.test",
        email_verified=True, disabled=False,
        user_metadata=SimpleNamespace(creation_timestamp=None, last_sign_in_timestamp=None),
    )
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            # Keep the synthetic test principal isolated from startup's Firebase resolver.
            app.state.principal_resolver = lambda request: AuthenticatedPrincipal(subject["value"])
            # Both vars are set only AFTER entry: startup runs the
            # app's production handlers, and a sqlite DATABASE_URL
            # would fail their PostgreSQL-only check, while a set
            # FIREBASE_PROJECT_ID would let startup overwrite the
            # fixture's principal resolver. (The workflow steps read
            # DATABASE_URL from the live env; the platform rows read
            # the project id at request time. With an env database
            # the URL already points at it — leave it alone.)
            if not use_env_db:
                os.environ["DATABASE_URL"] = f"sqlite:///{db_path}"
            os.environ["FIREBASE_PROJECT_ID"] = "test-project"

            def as_user(value: str) -> None:
                subject["value"] = value

            # --- Seed business A (owner-a) with real records -------------------
            as_user("matrix-owner-a")
            business_a = client.post(
                "/api/v1/businesses", json={"name": "Matrix A", "currency_code": "EGP"}
            )
            assert business_a.status_code == 201, business_a.text
            a_id = business_a.json()["id"]
            # This positive route matrix verifies that an authorized owner can
            # reach enabled surfaces. Its synthetic fixture is grandfathered;
            # default-closed behavior is covered by dedicated entitlement tests.
            with app.state.session_factory() as session:
                session.get(Business, UUID(a_id)).legacy_core_access = True
                session.commit()
            base = f"/api/v1/businesses/{a_id}"
            # 3A-960 D2: the durable engine switch is ON for business A —
            # the month-end row must reach the engine (a 409 here would
            # fail the positive expectation).
            switch = client.put(
                f"{base}/settings/durable_engine.enabled",
                json={"setting_value": "true"},
            )
            assert switch.status_code == 200, switch.text
            # 3A-257 C7: HR is ON for business A — the HR rows must
            # reach the real surface, not the switch's designed 422.
            switch = client.put(
                f"{base}/settings/hr.enabled",
                json={"setting_value": "true"},
            )
            assert switch.status_code == 200, switch.text
            # Invoice routes in this matrix verify role/tenant authorization,
            # so enable the feature explicitly rather than relying on its
            # deliberately closed default.
            switch = client.put(
                f"{base}/settings/invoices.enabled",
                json={"setting_value": "true"},
            )
            assert switch.status_code == 200, switch.text
            switch = client.put(
                f"{base}/settings/inventory.enabled",
                json={"setting_value": "true"},
            )
            assert switch.status_code == 200, switch.text
            switch = client.put(
                f"{base}/settings/accounting.enabled",
                json={"setting_value": "true"},
            )
            assert switch.status_code == 200, switch.text
            customer_id = client.post(f"{base}/customers", json={"name": "Customer A"}).json()["id"]
            supplier_id = client.post(f"{base}/suppliers", json={"name": "Supplier A"}).json()["id"]
            product_id = client.post(
                f"{base}/products",
                json={"name": "Product A", "unit_price": "10.00",
                      "is_stock_tracked": True, "opening_quantity": "10"},
            ).json()["id"]

            def make_invoice(number: str) -> str:
                response = client.post(
                    f"{base}/invoices",
                    json={"invoice_number": number, "currency_code": "EGP",
                          "customer_id": customer_id,
                          "lines": [{"product_id": product_id, "quantity": "1", "unit_price": "10.00"}]},
                )
                assert response.status_code == 201, response.text
                return response.json()["id"]

            draft_a_id = make_invoice("INV-DRAFT-A")
            draft_b_id = make_invoice("INV-DRAFT-B")
            issued_id = make_invoice("INV-ISSUED")
            issue = client.post(f"{base}/invoices/{issued_id}/issue", json={})
            assert issue.status_code == 200, issue.text
            # A second issued invoice stays issued for the sales-return rows:
            # the first one is voided by its own matrix row before they fire.
            return_invoice_id = make_invoice("INV-ISSUED-RETURN")
            issue = client.post(f"{base}/invoices/{return_invoice_id}/issue", json={})
            assert issue.status_code == 200, issue.text
            return_line_id = client.get(f"{base}/invoices/{return_invoice_id}").json()["lines"][0]["id"]

            def make_purchase_order(number: str) -> str:
                response = client.post(
                    f"{base}/purchase-orders",
                    json={"supplier_id": supplier_id, "order_number": number,
                          "currency_code": "EGP",
                          "lines": [{"product_id": product_id, "quantity": "1", "unit_cost": "5.00"}]},
                )
                assert response.status_code == 201, response.text
                return response.json()["id"]

            po_a_id = make_purchase_order("PO-A")
            po_b_id = make_purchase_order("PO-B")

            def make_order(number: str) -> str:
                response = client.post(
                    f"{base}/orders",
                    json={"order_number": number, "currency_code": "EGP",
                          "customer_id": customer_id,
                          "lines": [{"product_id": product_id, "quantity": "1", "unit_price": "10.00"}]},
                )
                assert response.status_code == 201, response.text
                return response.json()["id"]

            # 3A-923 C4: two draft customer orders — one feeds the
            # confirm/cancel rows, one the convert row (each consumes its
            # own order, and the loop's order is not guaranteed).
            order_a_id = make_order("ORD-A")
            order_b_id = make_order("ORD-B")
            # C8 Part 2: dedicated seeds for the bulk rows -- a draft invoice
            # and a draft purchase order nothing else touches, plus a second
            # customer and product: the bulk rows are POSTs, so they fire
            # BEFORE the single DELETE rows, and deactivating the shared
            # customer/product would 404 those rows.
            bulk_invoice_id = make_invoice("INV-BULK")
            bulk_po_id = make_purchase_order("PO-BULK")
            bulk_customer_id = client.post(
                f"{base}/customers", json={"name": "Customer Bulk"}
            ).json()["id"]
            bulk_product_id = client.post(
                f"{base}/products",
                json={"name": "Product Bulk", "unit_price": "10.00",
                      "is_stock_tracked": True, "opening_quantity": "10"},
            ).json()["id"]
            with app.state.session_factory() as session:
                from sqlalchemy import select as _select

                po_a_line_id = str(
                    session.scalars(
                        _select(PurchaseOrderLine).where(
                            PurchaseOrderLine.purchase_order_id == UUID(po_a_id)
                        )
                    ).first().id
                )
                session.add(
                    BusinessMembership(
                        business_id=UUID(a_id),
                        user_subject="matrix-staff-a",
                        role=MembershipRole.STAFF,
                    )
                )
                # A second owner: payroll approval enforces separation of
                # duties — the creator of a payroll cannot approve it.
                session.add(
                    BusinessMembership(
                        business_id=UUID(a_id),
                        user_subject="matrix-owner-a2",
                        role=MembershipRole.OWNER,
                    )
                )
                session.commit()
                # Scoped by business: CI shares one database across
                # tests, so an unscoped lookup returns the other
                # test's (older) membership and the PATCH 404s.
                staff_membership_id = str(
                    session.query(BusinessMembership)
                    .filter_by(
                        user_subject="matrix-staff-a",
                        business_id=UUID(a_id),
                    )
                    .first()
                    .id
                )
            employee_id = client.post(
                f"{base}/employees", json={"name": "Employee A", "monthly_salary": "1000"}
            ).json()["id"]
            department_id = client.post(
                f"{base}/departments", json={"name": "Matrix Dept"}
            ).json()["id"]
            team_id = client.post(
                f"{base}/teams",
                json={"name": "Matrix Team", "department_id": department_id},
            ).json()["id"]
            payroll_id = client.post(
                f"{base}/employees/{employee_id}/payroll", json={"period": "2026-01"}
            ).json()["id"]
            # 3A-920 step 4: two issued invoices carrying a transport block
            # raise two PROPOSED driver entitlements — one feeds the
            # confirm row, one the dismiss row (each consumes its own
            # proposal, and the loop's order is not guaranteed).
            client.put(f"{base}/settings/transport.enabled", json={"setting_value": "true"})
            driver_id = client.post(
                f"{base}/employees",
                json={"name": "Driver A", "monthly_salary": "1000",
                      "is_driver": True, "wage_basis": "per_trip", "trip_wage": "10.00"},
            ).json()["id"]

            def make_proposed_invoice(number: str) -> str:
                response = client.post(
                    f"{base}/invoices",
                    json={"invoice_number": number, "currency_code": "EGP",
                          "customer_id": customer_id,
                          "lines": [{"product_id": product_id, "quantity": "1", "unit_price": "10.00"}],
                          "driver_employee_id": driver_id, "transport_trips": 1},
                )
                assert response.status_code == 201, response.text
                invoice_id = response.json()["id"]
                issue = client.post(f"{base}/invoices/{invoice_id}/issue", json={})
                assert issue.status_code == 200, issue.text
                return invoice_id

            proposed_confirm_id = make_proposed_invoice("INV-TRANSPORT-CONFIRM")
            proposed_dismiss_id = make_proposed_invoice("INV-TRANSPORT-DISMISS")

            # Assistant execution proposals (Slice 1): P1 needs a second
            # approval (expense.create, requested by owner-a); P2 is a plain
            # cancellable proposal. The opt-out lets the DELETE opt-out row
            # exercise a real row.
            p1_response = client.post(
                f"{base}/assistant/proposals",
                json={"action": "expense.create", "payload": {
                    "category": "ops", "description": "matrix expense",
                    "amount": "1.00", "currency_code": "EGP",
                    "incurred_at": "2026-01-01T00:00:00Z",
                }},
            )
            assert p1_response.status_code == 201, p1_response.text
            p1 = p1_response.json()
            p2_response = client.post(
                f"{base}/assistant/proposals",
                json={"action": "customer.create",
                      "payload": {"name": "Matrix Proposal Customer 2"}},
            )
            assert p2_response.status_code == 201, p2_response.text
            p2 = p2_response.json()
            opt_out_response = client.post(
                f"{base}/assistant/confirmation-opt-outs",
                json={"action": "payment.record"},
            )
            assert opt_out_response.status_code == 201, opt_out_response.text

            # Slice 4: one persisted conversation, so the conversation-id
            # routes have a real row in the positive pass.
            conversation_response = client.post(
                f"{base}/assistant/conversations",
                json={"title": "Matrix conversation"},
            )
            assert conversation_response.status_code == 201, conversation_response.text
            conversation_id = conversation_response.json()["id"]

            # W-foundation: one WhatsApp link owned by owner-a; the
            # positive pass revokes it as its owner (DELETE rows fire last).
            with app.state.session_factory() as session:
                wa_link = WhatsAppLink(
                    business_id=UUID(a_id),
                    user_subject="matrix-owner-a",
                    phone_e164="+201000000001",
                    wa_id="201000000001",
                    status="linked",
                    linked_at=datetime.now(UTC),
                )
                session.add(wa_link)
                session.commit()
                wa_link_id = str(wa_link.id)

            # 3A-960 D2: one durable run row, so the run-id rows have a
            # real row even before the month-end row overwrites the id
            # with the run it starts (same shape as the denial pass).
            with app.state.session_factory() as session:
                durable_run = DurableRun(
                    business_id=UUID(a_id), period="2026-01",
                    requester_subject="matrix-owner-a", requester_role="owner",
                )
                session.add(durable_run)
                session.commit()
                durable_run_id = str(durable_run.id)

            # 3A-257 C7: two pending attendance records for the
            # seeded employee — the approve row decides today's, the
            # reject row yesterday's (special handling swaps the id).
            with app.state.session_factory() as session:
                today = datetime.now(UTC).date()
                hr_approve_record = AttendanceRecord(
                    business_id=UUID(a_id), employee_id=UUID(employee_id),
                    work_date=today, status="pending", source="qr",
                    check_in_at=datetime.now(UTC),
                )
                hr_reject_record = AttendanceRecord(
                    business_id=UUID(a_id), employee_id=UUID(employee_id),
                    work_date=today - timedelta(days=1), status="pending",
                    source="qr", check_in_at=datetime.now(UTC),
                )
                session.add(hr_approve_record)
                session.add(hr_reject_record)
                session.commit()
                hr_approve_record_id = str(hr_approve_record.id)
                hr_reject_record_id = str(hr_reject_record.id)

            ids = {
                "business_id": a_id,
                "customer_id": customer_id,
                "supplier_id": supplier_id,
                "product_id": product_id,
                "invoice_id": draft_a_id,
                "payment_id": str(uuid4()),
                "order_id": po_a_id,
                "customer_order_id": order_a_id,
                # 3A-255 C5: the positive fixture seeds nothing for
                # inventory — these are filled from the loop responses
                # (open, then transfer) before the id rows fire.
                "count_session_id": str(uuid4()),
                "transfer_id": str(uuid4()),
                "summary_id": str(uuid4()),
                "run_id": durable_run_id,
                "key_id": str(uuid4()),
                "record_id": hr_approve_record_id,
                "request_id": str(uuid4()),
                "return_id": str(uuid4()),
                "employee_id": employee_id,
                "payroll_id": payroll_id,
                "membership_id": staff_membership_id,
                "invitation_id": str(uuid4()),
                "department_id": department_id,
                "team_id": team_id,
                "entity_type": "customers",
                "setting_key": "matrix_key",
                "user_uid": "some-uid",
                "proposal_id": p1["id"],
                "conversation_id": conversation_id,
                "link_id": wa_link_id,
                "action": "payment.record",
                "period": "2026-11",
            }
            bodies = {
                ("POST", "/api/v1/businesses/{business_id}/invitations"): {"email": "inv@example.com"},
                ("DELETE", "/api/v1/businesses/{business_id}"): {"confirm_name": "Matrix A"},
                ("PATCH", "/api/v1/businesses/{business_id}"): {"name": "Renamed"},
                ("PATCH", "/api/v1/businesses/{business_id}/memberships/{membership_id}"): {"role": "staff"},
                ("POST", "/api/v1/businesses/{business_id}/customers"): {"name": "Probe"},
                ("POST", "/api/v1/businesses/{business_id}/suppliers"): {"name": "Probe"},
                ("POST", "/api/v1/businesses/{business_id}/products"): {"name": "Probe", "unit_price": "1.00"},
                ("POST", "/api/v1/businesses/{business_id}/invoices"): {
                    "invoice_number": "INV-PROBE", "currency_code": "EGP", "customer_id": customer_id,
                    "lines": [{"product_id": product_id, "quantity": "1", "unit_price": "1.00"}],
                },
                ("POST", "/api/v1/businesses/{business_id}/orders"): {
                    "order_number": "ORD-PROBE", "currency_code": "EGP", "customer_id": customer_id,
                    "lines": [{"product_id": product_id, "quantity": "1", "unit_price": "1.00"}],
                },
                ("PATCH", "/api/v1/businesses/{business_id}/orders/{customer_order_id}"): {
                    "order_number": "ORD-PROBE-EDIT", "currency_code": "EGP", "customer_id": customer_id,
                    "lines": [{"product_id": product_id, "quantity": "1", "unit_price": "1.00"}],
                },
                # 3A-255 C5: the session opens on the two stock-tracked
                # products (A + Bulk), so the count covers both; Bulk's
                # system quantity is its untouched opening 10 (variance 0)
                # and A's variance posts as one adjustment on close.
                ("POST", "/api/v1/businesses/{business_id}/count-sessions/{count_session_id}/count"): {
                    "counts": [
                        {"product_id": product_id, "counted_quantity": "10"},
                        {"product_id": bulk_product_id, "counted_quantity": "10"},
                    ],
                },
                ("POST", "/api/v1/businesses/{business_id}/transfers"): {
                    "product_id": product_id, "quantity": "1",
                    "from_name": "Warehouse", "to_name": "Store",
                },
                ("POST", "/api/v1/businesses/{business_id}/invoices/issue"): {
                    "invoice_number": "INV-PROBE-ISSUE", "currency_code": "EGP", "customer_id": customer_id,
                    "lines": [{"product_id": product_id, "quantity": "1", "unit_price": "1.00"}],
                },
                ("POST", "/api/v1/businesses/{business_id}/invoices/{invoice_id}/issue"): {},
                ("POST", "/api/v1/businesses/{business_id}/invoices/{invoice_id}/duplicate"): {},
                ("PATCH", "/api/v1/businesses/{business_id}/invoices/{invoice_id}"): {
                    "invoice_number": "INV-PROBE-EDIT", "currency_code": "EGP", "customer_id": customer_id,
                    "lines": [{"product_id": product_id, "quantity": "1", "unit_price": "1.00"}],
                },
                ("POST", "/api/v1/businesses/{business_id}/invoices/{invoice_id}/void"): {"reason": "Matrix void"},
                ("POST", "/api/v1/businesses/{business_id}/stock-movements"): {
                    "product_id": product_id, "movement_type": "adjustment", "quantity_delta": "1",
                },
                ("POST", "/api/v1/businesses/{business_id}/payments"): {
                    "amount": "1.00", "currency_code": "EGP", "idempotency_key": "matrix-probe",
                    "customer_id": customer_id, "allocations": [],
                },
                # Wave B batch 1 (LEDG-026): the positive pass allocates
                # the 1.00 remainder of the payment above to the
                # still-issued return invoice (10.00 EGP, customer A).
                # The return invoice stays issued (its own matrix row
                # voids the probe invoice, not this one), so the row
                # posts a real allocation.
                ("POST", "/api/v1/businesses/{business_id}/payments/{payment_id}/allocations"): {
                    "invoice_id": return_invoice_id, "amount": "1.00",
                },
                # Wave B batch 2 (LEDG-028): the positive pass locks
                # 2026-11 as the owner; the DELETE row fires last and
                # unlocks the same period, so it must find the lock.
                ("POST", "/api/v1/businesses/{business_id}/ledger/period-locks"): {
                    "period": "2026-11",
                },
                ("POST", "/api/v1/businesses/{business_id}/expenses"): {
                    "category": "ops", "description": "probe", "amount": "1.00",
                    "currency_code": "EGP", "incurred_at": "2026-01-01T00:00:00Z",
                },
                ("POST", "/api/v1/businesses/{business_id}/departments"): {"name": "Probe"},
                ("PATCH", "/api/v1/businesses/{business_id}/departments/{department_id}"): {"name": "Renamed"},
                ("POST", "/api/v1/businesses/{business_id}/teams"): {"name": "Probe", "department_id": department_id},
                ("PATCH", "/api/v1/businesses/{business_id}/teams/{team_id}"): {"name": "Renamed"},
                ("POST", "/api/v1/businesses/{business_id}/employees/{employee_id}/assign"): {"department_id": department_id},
                ("POST", "/api/v1/businesses/{business_id}/memberships/{membership_id}/assign"): {"department_id": department_id},
                ("POST", "/api/v1/businesses/{business_id}/cashbox/entries"): {
                    "kind": "deposit", "amount": "10.00", "currency_code": "EGP",
                    "reason": "probe",
                },
                ("POST", "/api/v1/businesses/{business_id}/cashbox/close"): {
                    "currency_code": "EGP", "counted_amount": "10.00",
                    "handed_by": "probe", "received_by": "probe",
                },
                # Wave A GUARD-002/GUARD-005: the void reason and the
                # typed bulk confirmation (the item count) travel in
                # the body; the deny bodies stay bare (a non-owner
                # still gets 403 before any guard runs).
                ("POST", "/api/v1/businesses/{business_id}/invoices/bulk-void"): {
                    "ids": [bulk_invoice_id], "confirm": "1", "reason": "Matrix void",
                },
                ("POST", "/api/v1/businesses/{business_id}/purchase-orders/bulk-cancel"): {
                    "ids": [bulk_po_id], "confirm": "1",
                },
                ("POST", "/api/v1/businesses/{business_id}/customers/bulk-deactivate"): {
                    "ids": [bulk_customer_id], "confirm": "1",
                },
                ("POST", "/api/v1/businesses/{business_id}/products/bulk-deactivate"): {
                    "ids": [bulk_product_id], "confirm": "1",
                },
                ("POST", "/api/v1/businesses/{business_id}/purchase-orders"): {
                    "supplier_id": supplier_id, "order_number": "PO-PROBE", "currency_code": "EGP",
                    "lines": [{"product_id": product_id, "quantity": "1", "unit_cost": "1.00"}],
                },
                ("POST", "/api/v1/businesses/{business_id}/purchase-orders/{order_id}/receive"): {
                    "lines": [{"line_id": po_a_line_id, "quantity": "1"}],
                },
                ("POST", "/api/v1/businesses/{business_id}/purchase-orders/{order_id}/duplicate"): {},
                ("PUT", "/api/v1/businesses/{business_id}/purchase-orders/{order_id}"): {
                    "supplier_id": supplier_id, "order_number": "PO-PROBE-EDIT", "currency_code": "EGP",
                    "lines": [{"product_id": product_id, "quantity": "1", "unit_cost": "1.00"}],
                },
                ("POST", "/api/v1/businesses/{business_id}/sales-returns"): {
                    "invoice_id": return_invoice_id, "reason": "matrix probe",
                    "lines": [{"invoice_line_id": return_line_id, "quantity": "1"}],
                },
                ("POST", "/api/v1/businesses/{business_id}/recurring-invoices"): {
                    "interval_days": 30, "timezone": "UTC", "next_run_at": "2026-02-01T00:00:00Z",
                },
                ("POST", "/api/v1/businesses/{business_id}/pricing-rules"): {
                    "name": "probe", "rule_type": "tax", "rate": "5",
                },
                ("POST", "/api/v1/businesses/{business_id}/notifications"): {
                    "kind": "business", "title": "t", "body": "b", "deduplication_key": "matrix-probe",
                },
                ("PUT", "/api/v1/businesses/{business_id}/settings/{setting_key}"): {"setting_value": "x"},
                # 3A-960 D2: the durable bodies (same values as the denial
                # pass — the positive rows must succeed on them).
                ("POST", "/api/v1/businesses/{business_id}/durable-runs/month-end"): {"period": "2026-01"},
                # Wave A batch 3 (DRN-017): the audit-preparation start
                # takes the same period body.
                ("POST", "/api/v1/businesses/{business_id}/durable-runs/audit-preparation"): {"period": "2026-01"},
                ("PUT", "/api/v1/businesses/{business_id}/durable-runs/model-routing"): {
                    "model_tier": "standard", "monthly_budget_cents": 10000,
                },
                ("POST", "/api/v1/businesses/{business_id}/durable-runs/{run_id}/approve"): {
                    "decision": "approved",
                },
                # 3A-961 D5: the BYOK bodies (same values as the denial
                # pass — the positive rows must succeed on them).
                ("POST", "/api/v1/businesses/{business_id}/byok-keys"): {
                    "provider": "openai", "key": "sk-test-matrix-key-0000000001",
                },
                ("POST", "/api/v1/businesses/{business_id}/byok-keys/toggle"): {
                    "enabled": True,
                },
                ("POST", "/api/v1/businesses/{business_id}/byok-keys/{key_id}/rotate"): {
                    "key": "sk-test-matrix-key-0000000002",
                },
                # 3A-257 C7: the HR bodies (same values as the denial
                # pass — the positive rows must succeed on them; the
                # leave is unpaid so approval never meets a balance).
                ("PUT", "/api/v1/businesses/{business_id}/hr/shift"): {
                    "start_time": "09:00", "end_time": "17:00",
                },
                ("POST", "/api/v1/businesses/{business_id}/hr/leave"): {
                    "employee_id": employee_id, "leave_type": "unpaid",
                    "start_date": "2026-03-02", "end_date": "2026-03-03",
                },
                ("POST", "/api/v1/businesses/{business_id}/hr/attendance/absences"): {
                    "employee_id": employee_id, "date": "2026-01-05",
                },
                ("PATCH", "/api/v1/businesses/{business_id}/customers/{customer_id}"): {"name": "Probe 2"},
                ("PATCH", "/api/v1/businesses/{business_id}/products/{product_id}"): {"unit_price": "2.00"},
                ("POST", "/api/v1/businesses/{business_id}/assistant/chat"): {"message": "hi"},
                ("POST", "/api/v1/businesses/{business_id}/assistant/conversations"): {"title": "Matrix probe"},
                ("POST", "/api/v1/businesses/{business_id}/assistant/conversations/{conversation_id}/messages"): {"role": "user", "content": "matrix hello"},
                ("POST", "/api/v1/businesses/{business_id}/assistant/proposals"): {
                    "action": "customer.create",
                    "payload": {"name": "Matrix Proposal Customer"},
                },
                ("POST", "/api/v1/businesses/{business_id}/assistant/proposals/{proposal_id}/approve"): {
                    "payload_hash": p1["payload_hash"],
                },
                ("POST", "/api/v1/businesses/{business_id}/assistant/confirmation-opt-outs"): {
                    "action": "payment.record",
                },
                ("POST", "/api/v1/businesses/{business_id}/employees"): {"name": "Probe", "monthly_salary": "1000"},
                ("PATCH", "/api/v1/businesses/{business_id}/employees/{employee_id}"): {"name": "Probe 2"},
                ("POST", "/api/v1/businesses/{business_id}/employees/{employee_id}/payroll"): {"period": "2026-02"},
                ("PATCH", "/api/v1/businesses/{business_id}/payroll/{payroll_id}"): {"allowances": "1.00"},
                ("POST", "/api/v1/businesses/{business_id}/payroll/{payroll_id}/payments"): {"amount": "1.00"},
                # Wave A GUARD-004: the pay call carries the record's
                # period as its typed confirmation (the seeded record
                # is period 2026-01 — see the seeding above).
                ("POST", "/api/v1/businesses/{business_id}/payroll/{payroll_id}/pay"): {"confirm_period": "2026-01"},
                ("PATCH", "/api/v1/platform-admin/businesses/{business_id}/identity"): {
                    "display_name_ar": "مصفوفة", "display_name_en": "Matrix",
                    "brand_mark": "monogram", "theme_preset": "modern-hybrid",
                    "show_platform_name": True, "expected_version": 1,
                    "reason": "Positive owner route matrix test",
                },
                ("PATCH", "/api/v1/platform-admin/businesses/{business_id}/status"): {
                    "is_active": False, "reason": "matrix probe",
                },
                ("POST", "/api/v1/platform-admin/users/{user_uid}/roles"): {
                    "role": "platform_viewer", "active": True, "reason": "matrix probe",
                },
            }

            def fire(method: str, template: str):
                url = template
                for key, value in ids.items():
                    url = url.replace("{" + key + "}", str(value))
                kwargs = {}
                if template.endswith(
                    ("/imports/{entity_type}.csv", "/imports/{entity_type}.csv/preview")
                ):
                    kwargs = {
                        "content": "name\nProbe\n",
                        "headers": {"content-type": "text/csv"},
                    }
                elif method in ("POST", "PATCH", "PUT"):
                    kwargs = {"json": bodies.get((method, template), {})}
                if template.endswith(("/stock-movements", "/receive", "/imports/{entity_type}.csv")):
                    # These endpoints require a canonical UUID Idempotency-Key
                    # header (3A-342); denied actors never reach the check.
                    kwargs["headers"] = {"Idempotency-Key": str(uuid4())}
                if method == "DELETE" and (method, template) in bodies:
                    # httpx delete() takes no json kwarg; request() does.
                    return client.request(method, url, json=bodies[(method, template)])
                return getattr(client, method.lower())(url, **kwargs)

            def assert_positive(actor_label: str, method: str, template: str):
                response = fire(method, template)
                assert 200 <= response.status_code < 300, (
                    f"{actor_label} {method} {template}: expected success, "
                    f"got {response.status_code}: {response.text}"
                )
                return response

            business_rows = [
                (m, t) for m, t, _s in MATRIX if not t.startswith("/api/v1/platform-admin")
            ]
            platform_rows = [
                (m, t) for m, t, _s in MATRIX if t.startswith("/api/v1/platform-admin")
            ]
            delete_rows = [(m, t) for m, t in business_rows if m == "DELETE"]
            ordered_business = [(m, t) for m, t in business_rows if m != "DELETE"] + delete_rows

            as_user("matrix-owner-a")
            for method, template in ordered_business:
                if (method, template) == ("GET", "/api/v1/businesses"):
                    response = assert_positive("owner", method, template)
                    assert [row["id"] for row in response.json()] == [a_id], response.text
                    continue
                if (method, template) == ("DELETE", "/api/v1/businesses/{business_id}"):
                    # The PATCH row above renamed the business ("Renamed");
                    # the delete confirmation must use the CURRENT name.
                    current = client.get(f"/api/v1/businesses/{a_id}")
                    assert current.status_code == 200, current.text
                    bodies[(method, template)] = {"confirm_name": current.json()["name"]}
                if (method, template) == ("PATCH", "/api/v1/businesses/{business_id}/invoices/{invoice_id}"):
                    ids["invoice_id"] = draft_b_id
                if (method, template) == ("POST", "/api/v1/businesses/{business_id}/invoices/{invoice_id}/void"):
                    ids["invoice_id"] = issued_id
                if (method, template) == ("POST", "/api/v1/businesses/{business_id}/transport-entitlements/{invoice_id}/confirm"):
                    ids["invoice_id"] = proposed_confirm_id
                if (method, template) == ("POST", "/api/v1/businesses/{business_id}/transport-entitlements/{invoice_id}/dismiss"):
                    ids["invoice_id"] = proposed_dismiss_id
                if (method, template) == ("POST", "/api/v1/businesses/{business_id}/orders/{customer_order_id}/convert"):
                    ids["customer_order_id"] = order_b_id
                if (method, template) == ("PUT", "/api/v1/businesses/{business_id}/purchase-orders/{order_id}"):
                    ids["order_id"] = po_b_id
                if (method, template) == ("POST", "/api/v1/businesses/{business_id}/purchase-orders/{order_id}/cancel"):
                    ids["order_id"] = po_b_id
                if (method, template) in (
                    ("POST", "/api/v1/businesses/{business_id}/payroll/{payroll_id}/approve"),
                    ("POST", "/api/v1/businesses/{business_id}/payroll/{payroll_id}/pay"),
                ):
                    # Separation of duties: payroll is approved (and paid) by
                    # a different owner than its creator.
                    as_user("matrix-owner-a2")
                if (method, template) == ("POST", "/api/v1/businesses/{business_id}/assistant/proposals/{proposal_id}/approve"):
                    # Separation of duties: P1 was requested by owner-a, so
                    # a different owner (a2) approves it.
                    as_user("matrix-owner-a2")
                if (method, template) == ("POST", "/api/v1/businesses/{business_id}/assistant/proposals/{proposal_id}/cancel"):
                    # P1 is executed by now; cancel P2 instead, as its
                    # requester (owner-a).
                    as_user("matrix-owner-a")
                    ids["proposal_id"] = p2["id"]
                if (method, template) == ("POST", "/api/v1/businesses/{business_id}/hr/leave/{request_id}/reject"):
                    # The approve row consumed the created request;
                    # the reject row decides its own fresh one.
                    fresh = client.post(
                        f"{base}/hr/leave",
                        json={"employee_id": employee_id, "leave_type": "unpaid",
                              "start_date": "2026-04-06", "end_date": "2026-04-07"},
                    )
                    assert fresh.status_code == 201, fresh.text
                    ids["request_id"] = fresh.json()["id"]
                if (method, template) == ("POST", "/api/v1/businesses/{business_id}/hr/attendance/{record_id}/reject"):
                    # The approve row consumed today's record; the
                    # reject row decides yesterday's seeded one.
                    ids["record_id"] = hr_reject_record_id
                if (method, template) == ("POST", "/api/v1/businesses/{business_id}/durable-runs/{run_id}/cancel"):
                    # Approve consumed the parked run; cancel a second one
                    # (its steps are still in flight, so it is running).
                    second = client.post(
                        f"/api/v1/businesses/{a_id}/durable-runs/month-end",
                        json={"period": "2026-02"},
                    )
                    assert second.status_code == 201, second.text
                    ids["run_id"] = second.json()["id"]
                response = assert_positive("owner", method, template)
                if (method, template) == ("POST", "/api/v1/businesses/{business_id}/payroll/{payroll_id}/pay"):
                    as_user("matrix-owner-a")
                if (method, template) == ("POST", "/api/v1/businesses/{business_id}/invitations"):
                    invitation_id = response.json().get("id")
                    if invitation_id:
                        ids["invitation_id"] = invitation_id
                if (method, template) == ("GET", "/api/v1/businesses/{business_id}/invitations"):
                    rows = response.json()
                    items = rows.get("items", rows) if isinstance(rows, dict) else rows
                    if items:
                        ids["invitation_id"] = items[0]["id"]
                if (method, template) == ("POST", "/api/v1/businesses/{business_id}/sales-returns"):
                    ids["return_id"] = response.json()["id"]
                # Wave B batch 1 (LEDG-026): the payment exists only
                # after its POST row fires — the allocations row below
                # uses its id.
                if (method, template) == ("POST", "/api/v1/businesses/{business_id}/payments"):
                    ids["payment_id"] = response.json()["id"]
                # 3A-255 C5: the session and the transfer exist only after
                # their POST rows fire — the id rows below use these.
                if (method, template) == ("POST", "/api/v1/businesses/{business_id}/count-sessions"):
                    ids["count_session_id"] = response.json()["id"]
                if (method, template) == ("POST", "/api/v1/businesses/{business_id}/transfers"):
                    ids["transfer_id"] = response.json()["id"]
                # 3A-256 C6: the summary exists only after its generate row
                # fires — the id rows below use this.
                if (method, template) == ("POST", "/api/v1/businesses/{business_id}/summaries/generate"):
                    generated = response.json().get("summary")
                    if generated:
                        ids["summary_id"] = generated["id"]
                # 3A-960 D2: the run exists only after the month-end row
                # fires — the id rows below use it, and the approve row
                # needs it parked at its approval hook first.
                # Wave A batch 3 (DRN-017): the audit-preparation row
                # fires the same way (it comes right after month-end in
                # MATRIX, so it overwrites run_id with the audit run —
                # the approve row below approves that parked run).
                if (method, template) in (
                    ("POST", "/api/v1/businesses/{business_id}/durable-runs/month-end"),
                    ("POST", "/api/v1/businesses/{business_id}/durable-runs/audit-preparation"),
                ):
                    ids["run_id"] = response.json()["id"]
                    deadline = time.monotonic() + 30
                    while True:
                        parked = client.get(
                            f"/api/v1/businesses/{a_id}/durable-runs/{ids['run_id']}"
                        )
                        assert parked.status_code == 200, parked.text
                        if parked.json()["status"] == "waiting_for_approval":
                            break
                        assert parked.json()["status"] not in ("failed", "cancelled"), parked.text
                        assert time.monotonic() < deadline, (
                            f"durable run never parked: {parked.text}"
                        )
                        time.sleep(0.2)
                # 3A-961 D5: the key exists only after the add row
                # fires — the id rows below use it, and the rotate row
                # returns a NEW id the revoke row then uses.
                if (method, template) == ("POST", "/api/v1/businesses/{business_id}/byok-keys"):
                    ids["key_id"] = response.json()["id"]
                if (method, template) == ("POST", "/api/v1/businesses/{business_id}/byok-keys/{key_id}/rotate"):
                    ids["key_id"] = response.json()["id"]
                # 3A-257 C7: the leave request exists only after its
                # create row fires — the approve row below uses it.
                if (method, template) == ("POST", "/api/v1/businesses/{business_id}/hr/leave"):
                    ids["request_id"] = response.json()["id"]

            as_user("matrix-super-admin")
            for method, template in platform_rows:
                assert_positive("platform-super-admin", method, template)
    finally:
        # Shutdown (close_runtime) already deletes the session factory
        # when a database engine exists (CI) — a bare `del` here would
        # raise KeyError on the second delete. Guard both deletes.
        if previous_factory is None:
            if hasattr(app.state, "session_factory"):
                del app.state.session_factory
        else:
            app.state.session_factory = previous_factory
        if previous_resolver is None:
            if hasattr(app.state, "principal_resolver"):
                del app.state.principal_resolver
        else:
            app.state.principal_resolver = previous_resolver
        if previous_database_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous_database_url
        if previous_workflow_data_dir is None:
            os.environ.pop("WORKFLOW_LOCAL_DATA_DIR", None)
        else:
            os.environ["WORKFLOW_LOCAL_DATA_DIR"] = previous_workflow_data_dir
        if previous_super_admins is None:
            os.environ.pop("PLATFORM_SUPER_ADMIN_UIDS", None)
        else:
            os.environ["PLATFORM_SUPER_ADMIN_UIDS"] = previous_super_admins
        if previous_firebase_project is None:
            os.environ.pop("FIREBASE_PROJECT_ID", None)
        else:
            os.environ["FIREBASE_PROJECT_ID"] = previous_firebase_project
        if previous_master_key is None:
            os.environ.pop("BYOK_MASTER_KEY", None)
        else:
            os.environ["BYOK_MASTER_KEY"] = previous_master_key
        httpx.AsyncClient = previous_async_client
        platform_admin_api.get_firebase_admin_app = previous_firebase_app
        firebase_admin.auth.list_users = previous_list_users
        firebase_admin.auth.get_user = previous_get_user
