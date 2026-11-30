"""Operator tool: run the 3C-1 write spike live acceptance (Phase 3).

Usage:
    python scripts/odoo_write_spike.py \
        --access-file /home/hatch/workspace/odoo-demo/API-ACCESS-WRITE-2.md \
        --database-url postgresql+psycopg://root@127.0.0.1:5432/hasso_write_spike_3c1

The access-file form reads the provisioned write key in-process
(the D4 study's pattern); the API key is never printed. The Hasso
side is a throwaway PostgreSQL database: --database-url, or the
DATABASE_URL environment variable. The needed tables (businesses,
business_settings, audit_events) are created if absent
(acceptance use only — this script never runs migrations).

Steps, in order, against a FRESH Odoo instance (synthetic data
only):
  1. key-off: with ``odoo.write`` OFF, a partner create is
     refused before any Odoo call, and the Odoo partner count
     is unchanged.
  2. key-on: with ``odoo.write`` ON, one partner is created, read
     back and verified field by field, then updated and read back.
  3. one draft invoice (one plain line, no account_id / product)
     is created and read back: state draft, total 300.
  4. repeat-create: the same partner name created again yields a
     NEW id — writes are NOT idempotent by name; callers must
     dedup on their own external id (documented, 3C-2).
  5. no other data touched: partner delta == 2, move delta == 1,
     and exactly 4 audit events exist for the business.

Exit codes: 0 = every step passed; 1 = any step failed.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from decimal import Decimal
from uuid import UUID

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.models import AuditEvent, Base, Business, BusinessSetting
from app.odoo_client import OdooClient, OdooError
from app.odoo_settings import odoo_connection_config
from app.odoo_write import (
    DraftInvoiceLine,
    OdooWriteDisabledError,
    create_draft_invoice,
    create_partner,
    update_partner,
)

_SPIKE_TABLES = [
    Business.__table__,
    BusinessSetting.__table__,
    AuditEvent.__table__,
]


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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--access-file", required=True)
    parser.add_argument("--database-url", default=None)
    parser.add_argument("--key-env", default="ODOO_WRITE_API_KEY_2")
    args = parser.parse_args()
    access = _read_access_file(args.access_file)
    os.environ[args.key_env] = access["api_key"]
    database_url = args.database_url or os.environ.get("DATABASE_URL")
    if not database_url:
        print("pass --database-url or set DATABASE_URL", file=sys.stderr)
        return 2
    engine = create_engine(database_url)
    Base.metadata.create_all(engine, tables=_SPIKE_TABLES)
    session = sessionmaker(bind=engine)()

    business = Business(name="3C-1 Spike Co", currency_code="USD")
    session.add(business)
    session.flush()
    business_id = business.id
    for key, value in {
        "odoo.link": "true",
        "odoo.write": "false",
        "odoo.url": access["url"],
        "odoo.database": access["database"],
        "odoo.username": access["username"],
        "odoo.api_key_env": args.key_env,
    }.items():
        _ensure_setting(session, business_id=business_id, key=key, value=value)
    session.commit()

    client = _odoo_client(session, business_id)
    partners_before = client.execute_kw("res.partner", "search_count", [[]])
    moves_before = client.execute_kw("account.move", "search_count", [[]])
    print(f"baseline: partners={partners_before} moves={moves_before}")

    # 1. key-off refuses before any Odoo call.
    try:
        create_partner(session, business_id=business_id, name="Must Not Exist")
    except OdooWriteDisabledError as exc:
        print(f"step 1 key-off refusal: OK ({exc})")
    except OdooError as exc:  # any other refusal is still a failure
        print(f"step 1 FAILED: wrong error: {exc}", file=sys.stderr)
        return 1
    else:
        print("step 1 FAILED: write was not refused", file=sys.stderr)
        return 1
    if client.execute_kw("res.partner", "search_count", [[]]) != partners_before:
        print("step 1 FAILED: partner count moved while key off", file=sys.stderr)
        return 1

    # 2. key-on: create + read-back + update + read-back.
    _ensure_setting(session, business_id=business_id, key="odoo.write", value="true")
    session.commit()
    partner_id = create_partner(
        session,
        business_id=business_id,
        name="3C-1 Spike Customer",
        email="spike3c1@example.test",
        phone="01000000001",
    )
    session.commit()
    rows = client.execute_kw(
        "res.partner",
        "search_read",
        [[["id", "=", partner_id]]],
        {"fields": ["name", "email", "phone", "city"]},
    )
    if len(rows) != 1:
        print(f"step 2 FAILED: read-back found {len(rows)} rows", file=sys.stderr)
        return 1
    back = rows[0]
    if (
        back["name"] != "3C-1 Spike Customer"
        or back["email"] != "spike3c1@example.test"
        or back["phone"] != "01000000001"
    ):
        print(f"step 2 FAILED: read-back mismatch: {back}", file=sys.stderr)
        return 1
    print(f"step 2 partner create + read-back: OK (id {partner_id})")
    if not update_partner(
        session, business_id=business_id, odoo_id=partner_id, city="Alexandria"
    ):
        print("step 2 FAILED: update returned False", file=sys.stderr)
        return 1
    session.commit()
    rows = client.execute_kw(
        "res.partner",
        "search_read",
        [[["id", "=", partner_id]]],
        {"fields": ["city"]},
    )
    if rows[0]["city"] != "Alexandria":
        print(f"step 2 FAILED: city read-back: {rows[0]}", file=sys.stderr)
        return 1
    print("step 2 partner update + read-back: OK (city Alexandria)")

    # 3. one draft invoice, plain line (no account_id / product).
    invoice_id = create_draft_invoice(
        session,
        business_id=business_id,
        partner_id=partner_id,
        lines=[
            DraftInvoiceLine(
                name="Spike service", quantity=Decimal(2), price_unit=Decimal(150)
            )
        ],
        ref="3C1-SPIKE",
    )
    session.commit()
    rows = client.execute_kw(
        "account.move",
        "search_read",
        [[["id", "=", invoice_id]]],
        {"fields": ["state", "move_type", "amount_total", "invoice_line_ids"]},
    )
    if len(rows) != 1:
        print(f"step 3 FAILED: invoice read-back found {len(rows)}", file=sys.stderr)
        return 1
    back = rows[0]
    if back["state"] != "draft" or back["move_type"] != "out_invoice":
        print(f"step 3 FAILED: invoice state/type: {back}", file=sys.stderr)
        return 1
    if Decimal(str(back["amount_total"])) != Decimal(300):
        print(f"step 3 FAILED: amount_total {back['amount_total']}", file=sys.stderr)
        return 1
    line_rows = client.execute_kw(
        "account.move.line",
        "search_read",
        [[["id", "in", back["invoice_line_ids"]]]],
        {"fields": ["name", "quantity", "price_unit"]},
    )
    if len(line_rows) != 1 or line_rows[0]["name"] != "Spike service":
        print(f"step 3 FAILED: line read-back: {line_rows}", file=sys.stderr)
        return 1
    if Decimal(str(line_rows[0]["quantity"])) != Decimal(
        2
    ) or Decimal(str(line_rows[0]["price_unit"])) != Decimal(150):
        print(f"step 3 FAILED: line amounts: {line_rows[0]}", file=sys.stderr)
        return 1
    print(f"step 3 draft invoice + read-back: OK (id {invoice_id}, total 300)")

    # 4. repeat-create is NOT idempotent by name (documented).
    repeat_id = create_partner(
        session,
        business_id=business_id,
        name="3C-1 Spike Customer",
        email="spike3c1@example.test",
    )
    session.commit()
    if repeat_id == partner_id:
        print("step 4 FAILED: repeat create returned the same id", file=sys.stderr)
        return 1
    print(f"step 4 repeat-create: new id {repeat_id} (not idempotent by name)")

    # 5. no other data touched.
    partners_after = client.execute_kw("res.partner", "search_count", [[]])
    moves_after = client.execute_kw("account.move", "search_count", [[]])
    events = session.scalars(
        select(AuditEvent).where(AuditEvent.business_id == business_id)
    ).all()
    actions = [event.action for event in events]
    summary = {
        "odoo_database": access["database"],
        "partner_id": partner_id,
        "repeat_partner_id": repeat_id,
        "invoice_id": invoice_id,
        "partner_delta": partners_after - partners_before,
        "move_delta": moves_after - moves_before,
        "audit_events": actions,
    }
    print(json.dumps(summary, indent=2))
    ok = (
        partners_after - partners_before == 2
        and moves_after - moves_before == 1
        and actions
        == [
            "odoo.partner.create",
            "odoo.partner.update",
            "odoo.invoice.create_draft",
            "odoo.partner.create",
        ]
    )
    print(f"SPIKE {'OK' if ok else 'FAILED'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
