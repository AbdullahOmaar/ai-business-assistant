"""Operator tool: run the 3C-2 write-confirmation live acceptance (Phase 3).

Usage:
    python scripts/odoo_write_confirm_spike.py \\
        --access-file /home/hatch/workspace/odoo-demo/API-ACCESS-WRITE-3.md \\
        --database-url "postgresql+psycopg://root@/hasso_write_spike_3c2?host=<redacted>"

The access-file form reads the provisioned write key in-process
(the D4 study's pattern); the API key is never printed. The Hasso
side is a throwaway PostgreSQL database: --database-url, or the
DATABASE_URL environment variable. The needed tables (businesses,
business_settings, business_memberships, audit_events,
odoo_write_proposals) are created if absent (acceptance use only —
this script never runs migrations).

The 3C-1 operator script (``odoo_write_spike.py``) is superseded:
direct writes without a proposal are refused by design in 3C-2,
so it can no longer run as-is. This script is the 3C-2
replacement.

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
  7. no other data touched: partner delta == 1, move delta == 1,
     and the audit events are exactly the executed writes, in
     order, with the approver as actor.

Exit codes: 0 = every step passed; 1 = any step failed.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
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
    CAPABILITY_PARTNER_CREATE,
    CAPABILITY_PARTNER_UPDATE,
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

    business = Business(name="3C-2 Spike Co", currency_code="USD")
    session.add(business)
    session.flush()
    business_id = business.id
    for key, value in {
        "odoo.link": "true",
        "odoo.write.partner.create": "false",
        "odoo.write.partner.update": "false",
        "odoo.write.invoice.create": "false",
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
    print(f"baseline: partners={partners_before} moves={moves_before}")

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

    # 7. no other data touched; audit events exactly the executions.
    partners_after = client.execute_kw("res.partner", "search_count", [[]])
    moves_after = client.execute_kw("account.move", "search_count", [[]])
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
        "audit_actions": actions,
        "audit_actors": sorted(actors),
    }
    print(f"step 7 summary: {summary}")
    if partners_after - partners_before != 1:
        return _fail("step 7: partner delta != 1")
    if moves_after - moves_before != 1:
        return _fail("step 7: move delta != 1")
    if actions != [
        "odoo.partner.create",
        "odoo.partner.update",
        "odoo.invoice.create_draft",
    ]:
        return _fail(f"step 7: audit actions mismatch: {actions}")
    if actors != {OWNER}:
        return _fail(f"step 7: audit actors mismatch: {actors}")

    print("SPIKE OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
