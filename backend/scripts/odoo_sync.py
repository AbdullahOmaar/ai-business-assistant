"""Operator tool: run the Odoo read sync for one business, twice
by default, and print each run's report (Phase 3 task 3A-2).

Usage:
    python scripts/odoo_sync.py --access-file /path/API-ACCESS.md \
        --create-business "Demo Sync Co"
    python scripts/odoo_sync.py --access-file /path/API-ACCESS.md \
        --business-id <uuid> [--runs 2]

The access-file form reads the demo instance's API-ACCESS.md
in-process (the D4 study's pattern); the API key is never printed.
The Hasso side is a database URL: --database-url, or the
DATABASE_URL environment variable, or a local sqlite file under
~/workspace/odoo-demo/sync-acceptance.db by default. The needed
tables are created if absent (acceptance use only — this script
never runs migrations).

Exit codes: 0 = the final run count-matched and (when run twice)
the second run's diff was empty; 1 = count mismatch, a non-empty
second diff, or a sync refusal.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from uuid import UUID

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import (
    Base,
    Business,
    BusinessSetting,
    Customer,
    CustomerOrder,
    CustomerOrderLine,
    Department,
    Employee,
    Expense,
    Invoice,
    InvoiceLine,
    OdooLink,
    PayrollRecord,
    Product,
    PurchaseOrder,
    PurchaseOrderLine,
    StockMovement,
    Supplier,
    Team,
)
from app.odoo_client import OdooError
from app.odoo_money import OdooMoneyError
from app.odoo_policies import OdooPolicyError
from app.odoo_service import OdooLinkDisabledError
from app.odoo_settings import OdooNotConfiguredError
from app.odoo_sync import OdooSyncError, sync_business

_SYNC_TABLES = [
    Business.__table__,
    BusinessSetting.__table__,
    Customer.__table__,
    Department.__table__,
    Team.__table__,
    Employee.__table__,
    Expense.__table__,
    PayrollRecord.__table__,
    Product.__table__,
    StockMovement.__table__,
    Invoice.__table__,
    InvoiceLine.__table__,
    CustomerOrder.__table__,
    CustomerOrderLine.__table__,
    Supplier.__table__,
    PurchaseOrder.__table__,
    PurchaseOrderLine.__table__,
    OdooLink.__table__,
]
# NOTE (3B-3): Supplier/PurchaseOrder/PurchaseOrderLine are sync
# tables (the 3B-3 streams write them) — Supplier before
# PurchaseOrder (the composite FK (supplier_id, business_id) ->
# suppliers), PurchaseOrder before PurchaseOrderLine (the
# composite FK (purchase_order_id, business_id) -> purchase_orders
# and (product_id, business_id) -> products).
# NOTE (3B-1): Department/Team/Employee/Expense/PayrollRecord/Product
# are here only as the FK closure of the sync tables — migration 0030
# (C7) added invoices.driver_employee_id -> employees and
# invoices.transport_entitlement_payroll_id -> payroll_records, and
# invoice_lines.product_id -> products. The sync itself never reads
# or writes these tables. StockMovement (3B-2) is different: it IS
# a sync table (the stock-move stream writes it), listed right
# after Product because its composite FK
# (product_id, business_id) -> products requires Product first.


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
    from sqlalchemy import select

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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--access-file", required=True)
    parser.add_argument("--database-url", default=None)
    parser.add_argument("--business-id", default=None)
    parser.add_argument("--create-business", default=None)
    parser.add_argument("--runs", type=int, default=2)
    args = parser.parse_args()
    if bool(args.business_id) == bool(args.create_business):
        print(
            "pass exactly one of --business-id / --create-business",
            file=sys.stderr,
        )
        return 2
    access = _read_access_file(args.access_file)
    os.environ["ODOO_API_KEY"] = access["api_key"]
    database_url = args.database_url or os.environ.get("DATABASE_URL") or (
        "sqlite:////home/hatch/workspace/odoo-demo/sync-acceptance.db"
    )
    engine = create_engine(database_url)
    Base.metadata.create_all(engine, tables=_SYNC_TABLES)
    session = sessionmaker(bind=engine)()
    if args.create_business:
        business = Business(name=args.create_business, currency_code="USD")
        session.add(business)
        session.flush()
        business_id = business.id
    else:
        business_id = UUID(args.business_id)
        business = session.get(Business, business_id)
        if business is None:
            print(f"no business {business_id}", file=sys.stderr)
            return 2
    _ensure_setting(session, business_id=business_id, key="odoo.link", value="true")
    _ensure_setting(session, business_id=business_id, key="odoo.url", value=access["url"])
    _ensure_setting(
        session, business_id=business_id, key="odoo.database", value=access["database"]
    )
    _ensure_setting(
        session, business_id=business_id, key="odoo.username", value=access["username"]
    )
    session.commit()
    last_report = None
    for run_index in range(1, args.runs + 1):
        try:
            report = sync_business(session, business_id=business_id)
        except (
            OdooError,
            OdooMoneyError,
            OdooSyncError,
            OdooPolicyError,
            OdooLinkDisabledError,
            OdooNotConfiguredError,
        ) as exc:  # designed errors surface as text
            session.rollback()
            print(f"SYNC FAILED (run {run_index}): {exc}", file=sys.stderr)
            return 1
        session.commit()
        last_report = report
        print(f"--- run {run_index} ---")
        print(report.to_json())
    if last_report is None:
        return 1
    ok = last_report.matched and (
        args.runs < 2 or len(last_report.diffs) == 0
    )
    print(f"SYNC {'OK' if ok else 'MISMATCH'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
