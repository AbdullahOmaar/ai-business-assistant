"""Operator tool: run the 3C-2 write-confirmation live acceptance
(Phase 3), extended in 3C-3 with invoice posting, purchase orders
and stock moves.

Usage:
    python scripts/odoo_write_confirm_spike.py \\
        --access-file /home/hatch/workspace/odoo-demo/API-ACCESS-WRITE-4.md \\
        --database-url "postgresql+psycopg://root@/hasso_write_spike_3c3?host=<redacted>"

The access-file form reads the provisioned write key in-process
(the D4 study's pattern); the API key is never printed. The Hasso
side is a throwaway PostgreSQL database: --database-url, or the
DATABASE_URL environment variable. The needed tables (businesses,
business_settings, business_memberships, audit_events,
odoo_write_proposals) are created if absent (acceptance use only —
this script never runs migrations).

The 3C-1 operator script (``odoo_write_spike.py``) is superseded
and was deleted in 3C-3: direct writes without a proposal are
refused by design in 3C-2, so it could no longer run as-is. This
script is the 3C-2 replacement, extended in 3C-3 with the
invoice-post, purchase-order and stock-move steps.

Steps, in order, against a FRESH Odoo instance (synthetic data
only). Subjects: staff-1 proposes, owner-1 approves (both are
business members; owner-1 holds the OWNER role).
  1. key-off: with every capability key OFF, proposing a partner
     create is refused before any Odoo call, and the Odoo partner
     count is unchanged.
  2. key-on, no approval: a proposed partner create cannot
     execute without the second approval, and the Odoo partner
     count is unchanged.
  3. approved execute: the same proposal executes — one partner
     created, read back field by field.
  4. idempotent replay: executing the same proposal again returns
     the SAME Odoo id and creates no second row.
  5. conflict: a partner update proposed with the row's current
     write_date, then the row changed externally (direct Odoo
     write, simulating another user), is refused with a designed
     error; the row keeps the external value; the approval is not
     burned — re-proposing with the fresh write_date executes.
  6. draft invoice through the flow: proposed, approved, executed
     — state draft, move_type out_invoice, total 300.
  7. invoice post through the flow (3C-3): the step-6 invoice,
     proposed with its write_date, approved, executed via
     ``action_post`` — state posted, move_type out_invoice.
  8. purchase order through the flow (3C-3): a draft order for a
     live supplier, one line, total 100 — state draft.
  9. stock move through the flow (3C-3): a move for a live
     storable product between live locations — Odoo confirms +
     assigns it on create (live probe: 5/5 moves land in
     ``assigned`` even with ``state='draft'`` passed explicitly),
     so the read-back asserts ``assigned``; the move reserves
     stock — a real effect covered by the approval.
  10. no other data touched: partner delta == 1, move delta == 1,
     purchase-order delta == 1, stock-move delta == 1, and the
     audit events are exactly the executed writes, in order,
     with the approver as actor.

Exit codes: 0 = every step passed; 1 = any step failed.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import time
from decimal import Decimal
from uuid import UUID

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.models import (
    AuditEvent,
    Base,
    Business,
    BusinessMembership,
    BusinessSetting,
    Department,
    OdooWriteProposal,
    Team,
)
from app.models.base import MembershipRole
from app.odoo_client import OdooClient, OdooError
from app.odoo_settings import (
    CAPABILITY_INVOICE_CREATE,
    CAPABILITY_INVOICE_POST,
    CAPABILITY_PARTNER_CREATE,
    CAPABILITY_PARTNER_UPDATE,
    CAPABILITY_PURCHASE_CREATE,
    CAPABILITY_STOCK_MOVE_CREATE,
    odoo_connection_config,
)
from app.odoo_write import (
    OdooWriteConflictError,
    OdooWriteDisabledError,
    OdooWriteProposalError,
    approve_proposal,
    execute_proposal,
    propose_write,
)

_SPIKE_TABLES = [
    Business.__table__,
    BusinessSetting.__table__,
    Department.__table__,
    Team.__table__,
    BusinessMembership.__table__,
    AuditEvent.__table__,
    OdooWriteProposal.__table__,
]

STAFF = "staff-1"
OWNER = "owner-1"


def _read_access_file(path: str) -> dict[str, str]:
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    return {
        "url": re.search(r"Base URL: (\S+)", text).group(1),
        "database": re.search(r"Database: (\S+)", text).group(1),
        "username": re.search(r"Username \(login\): (\S+)", text).group(1),
        "api_key": re.search(r"API key: (\S+)", text).group(1),
    }


def _ensure_setting(session, *, business_id: UUID, key: str, value: str) -> None:
    row = session.scalar(
        select(BusinessSetting).where(
            BusinessSetting.business_id == business_id,
            BusinessSetting.setting_key == key,
        )
    )
    if row is None:
        session.add(
            BusinessSetting(
                business_id=business_id, setting_key=key, setting_value=value
            )
        )
    else:
        row.setting_value = value


def _odoo_client(session, business_id: UUID) -> OdooClient:
    return OdooClient(odoo_connection_config(session, business_id=business_id))


def _fail(message: str) -> int:
    print(f"FAILED: {message}", file=sys.stderr)
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--access-file", required=True)
    parser.add_argument("--database-url", default=os.environ.get("DATABASE_URL", ""))
    parser.add_argument("--key-env", default="ODOO_WRITE_API_KEY_3")
    args = parser.parse_args()
    access = _read_access_file(args.access_file)
    os.environ[args.key_env] = access["api_key"]
    database_url = args.database_url
    if not database_url:
        print("pass --database-url or set DATABASE_URL", file=sys.stderr)
        return 2
    engine = create_engine(database_url)
    Base.metadata.create_all(engine, tables=_SPIKE_TABLES)
    session = sessionmaker(bind=engine)()

    business = Business(name="3C-3 Spike Co", currency_code="USD")
    session.add(business)
    session.flush()
    business_id = business.id
    for key, value in {
        "odoo.link": "true",
        "odoo.write.partner.create": "false",
        "odoo.write.partner.update": "false",
        "odoo.write.invoice.create": "false",
        "odoo.write.invoice.post": "false",
        "odoo.write.purchase.create": "false",
        "odoo.write.stock.move.create": "false",
        "odoo.url": access["url"],
        "odoo.database": access["database"],
        "odoo.username": access["username"],
        "odoo.api_key_env": args.key_env,
    }.items():
        _ensure_setting(session, business_id=business_id, key=key, value=value)
    for subject, role in ((OWNER, MembershipRole.OWNER), (STAFF, MembershipRole.STAFF)):
        session.add(
            BusinessMembership(
                business_id=business_id, user_subject=subject, role=role
            )
        )
    session.commit()

    client = _odoo_client(session, business_id)
    partners_before = client.execute_kw("res.partner", "search_count", [[]])
    moves_before = client.execute_kw("account.move", "search_count", [[]])
    orders_before = client.execute_kw("purchase.order", "search_count", [[]])
    stock_moves_before = client.execute_kw("stock.move", "search_count", [[]])
    print(
        f"baseline: partners={partners_before} moves={moves_before} "
        f"orders={orders_before} stock_moves={stock_moves_before}"
    )

    # 1. key-off: proposing is refused before any Odoo call.
    try:
        propose_write(
            session,
            business_id=business_id,
            capability=CAPABILITY_PARTNER_CREATE,
            payload={"name": "Must Not Exist"},
            requester_subject=STAFF,
        )
    except OdooWriteDisabledError as exc:
        print(f"step 1 key-off refusal: OK ({exc})")
    except OdooError as exc:
        return _fail(f"step 1 wrong error: {exc}")
    else:
        return _fail("step 1: propose was not refused")
    if client.execute_kw("res.partner", "search_count", [[]]) != partners_before:
        return _fail("step 1: partner count moved while keys off")

    # Keys on for the rest of the run.
    for key in (
        "odoo.write.partner.create",
        "odoo.write.partner.update",
        "odoo.write.invoice.create",
        "odoo.write.invoice.post",
        "odoo.write.purchase.create",
        "odoo.write.stock.move.create",
    ):
        _ensure_setting(session, business_id=business_id, key=key, value="true")
    session.commit()

    # 2. no approval: execution refused, count unchanged.
    proposal_id = propose_write(
        session,
        business_id=business_id,
        capability=CAPABILITY_PARTNER_CREATE,
        payload={
            "name": "3C-2 Spike Customer",
            "email": "spike3c2@example.test",
            "phone": "01000000002",
        },
        requester_subject=STAFF,
    )
    try:
        execute_proposal(
            session, business_id=business_id, proposal_id=proposal_id, client=client
        )
    except OdooWriteProposalError as exc:
        print(f"step 2 unapproved execution refused: OK ({exc})")
    else:
        return _fail("step 2: unapproved execute was not refused")
    if client.execute_kw("res.partner", "search_count", [[]]) != partners_before:
        return _fail("step 2: partner count moved without approval")

    # 3. approved execute: one partner, read back field by field.
    approve_proposal(
        session,
        business_id=business_id,
        proposal_id=proposal_id,
        approver_subject=OWNER,
    )
    partner_id = execute_proposal(
        session, business_id=business_id, proposal_id=proposal_id, client=client
    )
    session.commit()
    rows = client.execute_kw(
        "res.partner",
        "search_read",
        [[["id", "=", partner_id]]],
        {"fields": ["name", "email", "phone", "city", "write_date"]},
    )
    if len(rows) != 1:
        return _fail(f"step 3: read-back found {len(rows)} rows")
    back = rows[0]
    if (
        back["name"] != "3C-2 Spike Customer"
        or back["email"] != "spike3c2@example.test"
        or back["phone"] != "01000000002"
    ):
        return _fail(f"step 3: read-back mismatch: {back}")
    print(f"step 3 approved execute + read-back: OK (id {partner_id})")

    # 4. idempotent replay: same proposal, same id, no second row.
    replay_id = execute_proposal(
        session, business_id=business_id, proposal_id=proposal_id, client=client
    )
    session.commit()
    if replay_id != partner_id:
        return _fail(f"step 4: replay returned a different id {replay_id}")
    if client.execute_kw("res.partner", "search_count", [[]]) != partners_before + 1:
        return _fail("step 4: replay created a second row")
    print(f"step 4 idempotent replay: OK (same id {replay_id})")

    # 5. conflict: propose update, mutate externally, execute refused.
    write_date = back["write_date"]
    update_id = propose_write(
        session,
        business_id=business_id,
        capability=CAPABILITY_PARTNER_UPDATE,
        payload={
            "odoo_id": partner_id,
            "fields": {"city": "Alexandria"},
            "expected_write_date": write_date,
        },
        requester_subject=STAFF,
    )
    approve_proposal(
        session,
        business_id=business_id,
        proposal_id=update_id,
        approver_subject=OWNER,
    )
    # External actor: a direct Odoo write through the same client,
    # simulating another user changing the row outside Hasso.
    # write_date has SECOND precision: the mutation must land in a
    # later second than the proposal's write_date, or the conflict
    # is invisible (two writes in the same second carry the same
    # write_date). Sleep past the next second boundary first.
    time.sleep(1.1)
    if not client.execute_write(
        "res.partner", "write", [[partner_id], {"city": "Cairo"}]
    ):
        return _fail("step 5: external mutation did not apply")
    try:
        execute_proposal(
            session, business_id=business_id, proposal_id=update_id, client=client
        )
    except OdooWriteConflictError as exc:
        print(f"step 5 conflict refusal: OK ({exc})")
    else:
        return _fail("step 5: conflicted execute was not refused")
    rows = client.execute_kw(
        "res.partner",
        "search_read",
        [[["id", "=", partner_id]]],
        {"fields": ["city", "write_date"]},
    )
    if rows[0]["city"] != "Cairo":
        return _fail(f"step 5: row changed despite refusal: {rows[0]}")
    fresh_write_date = rows[0]["write_date"]
    if fresh_write_date == write_date:
        return _fail("step 5: external mutation did not move write_date")
    # Re-propose with the fresh state: executes.
    update2_id = propose_write(
        session,
        business_id=business_id,
        capability=CAPABILITY_PARTNER_UPDATE,
        payload={
            "odoo_id": partner_id,
            "fields": {"city": "Alexandria"},
            "expected_write_date": fresh_write_date,
        },
        requester_subject=STAFF,
    )
    approve_proposal(
        session,
        business_id=business_id,
        proposal_id=update2_id,
        approver_subject=OWNER,
    )
    execute_proposal(
        session, business_id=business_id, proposal_id=update2_id, client=client
    )
    session.commit()
    rows = client.execute_kw(
        "res.partner",
        "search_read",
        [[["id", "=", partner_id]]],
        {"fields": ["city"]},
    )
    if rows[0]["city"] != "Alexandria":
        return _fail(f"step 5: re-proposed update read-back: {rows[0]}")
    print("step 5 re-propose with fresh write_date: OK (city Alexandria)")

    # 6. draft invoice through the flow.
    invoice_id_proposal = propose_write(
        session,
        business_id=business_id,
        capability=CAPABILITY_INVOICE_CREATE,
        payload={
            "partner_id": partner_id,
            "lines": [
                {"name": "Spike service", "quantity": "2", "price_unit": "150"},
            ],
            "ref": "3C2-SPIKE",
        },
        requester_subject=STAFF,
    )
    approve_proposal(
        session,
        business_id=business_id,
        proposal_id=invoice_id_proposal,
        approver_subject=OWNER,
    )
    invoice_id = execute_proposal(
        session, business_id=business_id, proposal_id=invoice_id_proposal, client=client
    )
    session.commit()
    rows = client.execute_kw(
        "account.move",
        "search_read",
        [[["id", "=", invoice_id]]],
        {"fields": ["state", "move_type", "amount_total", "invoice_line_ids"]},
    )
    if len(rows) != 1:
        return _fail(f"step 6: invoice read-back found {len(rows)} rows")
    back = rows[0]
    if back["state"] != "draft" or back["move_type"] != "out_invoice":
        return _fail(f"step 6: invoice state/type: {back}")
    if Decimal(str(back["amount_total"])) != Decimal(300):
        return _fail(f"step 6: amount_total {back['amount_total']}")
    line_rows = client.execute_kw(
        "account.move.line",
        "search_read",
        [[["id", "in", back["invoice_line_ids"]]]],
        {"fields": ["name", "quantity", "price_unit"]},
    )
    if len(line_rows) != 1 or line_rows[0]["name"] != "Spike service":
        return _fail(f"step 6: line read-back: {line_rows}")
    print(f"step 6 draft invoice + read-back: OK (id {invoice_id}, total 300)")

    # 7. invoice post through the flow (3C-3): the step-6 invoice.
    invoice_rows = client.execute_kw(
        "account.move",
        "search_read",
        [[["id", "=", invoice_id]]],
        {"fields": ["state", "write_date"]},
    )
    if len(invoice_rows) != 1 or invoice_rows[0]["state"] != "draft":
        return _fail(f"step 7: invoice not a draft before posting: {invoice_rows}")
    post_id = propose_write(
        session,
        business_id=business_id,
        capability=CAPABILITY_INVOICE_POST,
        payload={
            "odoo_id": invoice_id,
            "expected_write_date": invoice_rows[0]["write_date"],
        },
        requester_subject=STAFF,
    )
    approve_proposal(
        session,
        business_id=business_id,
        proposal_id=post_id,
        approver_subject=OWNER,
    )
    posted_id = execute_proposal(
        session, business_id=business_id, proposal_id=post_id, client=client
    )
    session.commit()
    if posted_id != invoice_id:
        return _fail(f"step 7: post returned a different id {posted_id}")
    rows = client.execute_kw(
        "account.move",
        "search_read",
        [[["id", "=", invoice_id]]],
        {"fields": ["state", "move_type", "amount_total"]},
    )
    if rows[0]["state"] != "posted" or rows[0]["move_type"] != "out_invoice":
        return _fail(f"step 7: posted read-back: {rows[0]}")
    if Decimal(str(rows[0]["amount_total"])) != Decimal(300):
        return _fail(f"step 7: posted amount_total {rows[0]['amount_total']}")
    print(f"step 7 invoice post + read-back: OK (id {invoice_id}, posted)")

    # 8. purchase order through the flow (3C-3): a draft order for
    # a live supplier, one line, total 100.
    suppliers = client.execute_kw(
        "res.partner",
        "search_read",
        [[["supplier_rank", ">", 0]]],
        {"fields": ["name"], "limit": 1},
    )
    products = client.execute_kw(
        "product.product",
        "search_read",
        [[["is_storable", "=", True]]],
        {"fields": ["name"], "limit": 1},
    )
    if not suppliers or not products:
        return _fail("step 8: no live supplier or storable product to order")
    supplier_id = suppliers[0]["id"]
    product_id = products[0]["id"]
    order_proposal_id = propose_write(
        session,
        business_id=business_id,
        capability=CAPABILITY_PURCHASE_CREATE,
        payload={
            "partner_id": supplier_id,
            "lines": [
                {
                    "product_id": product_id,
                    "name": "Spike widgets",
                    "quantity": "2",
                    "price_unit": "50",
                },
            ],
            "ref": "3C3-SPIKE-PO",
        },
        requester_subject=STAFF,
    )
    approve_proposal(
        session,
        business_id=business_id,
        proposal_id=order_proposal_id,
        approver_subject=OWNER,
    )
    order_id = execute_proposal(
        session,
        business_id=business_id,
        proposal_id=order_proposal_id,
        client=client,
    )
    session.commit()
    rows = client.execute_kw(
        "purchase.order",
        "search_read",
        [[["id", "=", order_id]]],
        {"fields": ["state", "partner_id", "amount_total", "order_line"]},
    )
    if len(rows) != 1:
        return _fail(f"step 8: order read-back found {len(rows)} rows")
    back = rows[0]
    partner_back = back["partner_id"]
    partner_back_id = partner_back[0] if isinstance(partner_back, list) else partner_back
    if back["state"] != "draft" or partner_back_id != supplier_id:
        return _fail(f"step 8: order state/partner: {back}")
    if Decimal(str(back["amount_total"])) != Decimal(100):
        return _fail(f"step 8: amount_total {back['amount_total']}")
    line_rows = client.execute_kw(
        "purchase.order.line",
        "search_read",
        [[["id", "in", back["order_line"]]]],
        {"fields": ["product_id", "product_qty", "price_unit"]},
    )
    if len(line_rows) != 1 or line_rows[0]["product_qty"] != 2:
        return _fail(f"step 8: line read-back: {line_rows}")
    print(
        f"step 8 purchase order + read-back: OK (id {order_id}, "
        f"draft, total 100, supplier {suppliers[0]['name']})"
    )

    # 9. stock move through the flow (3C-3): a move for the same
    # live product between live locations. Odoo confirms + assigns
    # on create (live probe), so the read-back asserts assigned.
    locations = client.execute_kw(
        "stock.location",
        "search_read",
        [[["usage", "in", ["internal", "customer"]]]],
        {"fields": ["name", "usage"]},
    )
    internal = next((loc for loc in locations if loc["usage"] == "internal"), None)
    customer = next((loc for loc in locations if loc["usage"] == "customer"), None)
    if internal is None or customer is None:
        return _fail("step 9: no live internal/customer locations")
    move_proposal_id = propose_write(
        session,
        business_id=business_id,
        capability=CAPABILITY_STOCK_MOVE_CREATE,
        payload={
            "product_id": product_id,
            "quantity": "3",
            "location_id": internal["id"],
            "location_dest_id": customer["id"],
            "ref": "3C3-SPIKE-MOVE",
        },
        requester_subject=STAFF,
    )
    approve_proposal(
        session,
        business_id=business_id,
        proposal_id=move_proposal_id,
        approver_subject=OWNER,
    )
    move_id = execute_proposal(
        session,
        business_id=business_id,
        proposal_id=move_proposal_id,
        client=client,
    )
    session.commit()
    rows = client.execute_kw(
        "stock.move",
        "search_read",
        [[["id", "=", move_id]]],
        {"fields": ["state", "product_id", "quantity", "origin"]},
    )
    if len(rows) != 1:
        return _fail(f"step 9: move read-back found {len(rows)} rows")
    back = rows[0]
    if back["state"] != "assigned":
        return _fail(f"step 9: move state (expected assigned): {back}")
    if Decimal(str(back["quantity"])) != Decimal(3):
        return _fail(f"step 9: move quantity {back['quantity']}")
    if back["origin"] != "3C3-SPIKE-MOVE":
        return _fail(f"step 9: move origin: {back}")
    print(
        f"step 9 stock move + read-back: OK (id {move_id}, assigned, "
        f"qty 3, {internal['name']} -> {customer['name']})"
    )

    # 10. no other data touched; audit events exactly the executions.
    partners_after = client.execute_kw("res.partner", "search_count", [[]])
    moves_after = client.execute_kw("account.move", "search_count", [[]])
    orders_after = client.execute_kw("purchase.order", "search_count", [[]])
    stock_moves_after = client.execute_kw("stock.move", "search_count", [[]])
    events = session.scalars(
        select(AuditEvent).where(AuditEvent.business_id == business_id)
    ).all()
    actions = [event.action for event in events]
    actors = {event.actor_subject for event in events}
    summary = {
        "odoo_database": access["database"],
        "partners_before": partners_before,
        "partners_after": partners_after,
        "moves_before": moves_before,
        "moves_after": moves_after,
        "orders_before": orders_before,
        "orders_after": orders_after,
        "stock_moves_before": stock_moves_before,
        "stock_moves_after": stock_moves_after,
        "audit_actions": actions,
        "audit_actors": sorted(actors),
    }
    print(f"step 10 summary: {summary}")
    if partners_after - partners_before != 1:
        return _fail("step 10: partner delta != 1")
    if moves_after - moves_before != 1:
        return _fail("step 10: move delta != 1")
    if orders_after - orders_before != 1:
        return _fail("step 10: purchase-order delta != 1")
    if stock_moves_after - stock_moves_before != 1:
        return _fail("step 10: stock-move delta != 1")
    if actions != [
        "odoo.partner.create",
        "odoo.partner.update",
        "odoo.invoice.create_draft",
        "odoo.invoice.post",
        "odoo.purchase.create",
        "odoo.stock.move.create",
    ]:
        return _fail(f"step 10: audit actions mismatch: {actions}")
    if actors != {OWNER}:
        return _fail(f"step 10: audit actors mismatch: {actors}")

    print("SPIKE OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
