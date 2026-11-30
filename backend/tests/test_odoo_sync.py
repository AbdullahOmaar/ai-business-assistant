"""Odoo read-sync tests (Phase 3 task 3A-2).

Unit coverage for the sync engine against a fake in-memory Odoo:
customers + invoices, incremental runs, the link store, the
flatten/fold policy, the study policies (address, HTML, 300-char
cut), refund handling (seen, never imported), and the loud
refusals. The fake serves synthetic rows shaped like the live
demo instance (study counts 40/4/13 are the live acceptance,
recorded in TASKS.md — not asserted here). 3B-1 adds POS orders,
3B-2 adds products + stock moves, 3B-3 adds suppliers +
purchase orders (vendor bills seen, never imported).
"""
from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.models import (
    Base,
    Business,
    BusinessSetting,
    Customer,
    CustomerOrder,
    CustomerOrderLine,
    Employee,
    Invoice,
    InvoiceLine,
    OdooLink,
    Product,
    PurchaseOrder,
    PurchaseOrderLine,
    StockMovement,
    Supplier,
)
from app.odoo_client import OdooContractError, ScanReport
from app.odoo_money import OdooMoneyError
from app.odoo_policies import OdooPolicyError
from app.odoo_service import OdooLinkDisabledError
from app.odoo_sync import OdooSyncError, sync_business

FAKE_KEY = "fake-key-not-a-secret"


# ---------------------------------------------------------------------------
# Fake in-memory Odoo
# ---------------------------------------------------------------------------


def _partner(
    odoo_id,
    name,
    *,
    rank=1,
    supplier_rank=0,
    parent=None,
    active=True,
    write_date="2026-11-28 10:00:00",
    comment=False,
    phone="01000000000",
    email=None,
    street="1 Main St",
    city="Cairo",
    zip_code="11511",
    state=None,
    country=None,
):
    return {
        "id": odoo_id,
        "name": name,
        "email": email or f"{name.lower().replace(' ', '')}@example.test",
        "phone": phone,
        "street": street,
        "street2": False,
        "city": city,
        "zip": zip_code,
        "state_id": state if state is not None else [1, "Cairo"],
        "country_id": country if country is not None else [1, "Egypt"],
        "comment": comment,
        "active": active,
        "vat": False,
        "company_id": False,
        "parent_id": parent if parent is not None else False,
        "child_ids": [],
        "type": "contact",
        "ref": False,
        "customer_rank": rank,
        "supplier_rank": supplier_rank,
        "is_company": parent is None,
        "company_type": "company" if parent is None else "person",
        "create_date": "2026-11-28 09:00:00",
        "write_date": write_date,
    }


def _move(
    odoo_id,
    name,
    partner_id,
    *,
    move_type="out_invoice",
    state="posted",
    payment_state="not_paid",
    currency="USD",
    untaxed="0",
    tax="0",
    total="0",
    write_date="2026-11-28 11:00:00",
    line_ids=None,
):
    return {
        "id": odoo_id,
        "name": name,
        "move_type": move_type,
        "state": state,
        "payment_state": payment_state,
        "partner_id": [partner_id, f"Partner {partner_id}"],
        "invoice_date": "2026-11-28",
        "invoice_date_due": "2026-11-30",
        "currency_id": [1, currency],
        "amount_untaxed": float(untaxed),
        "amount_tax": float(tax),
        "amount_total": float(total),
        "amount_untaxed_signed": float(untaxed),
        "amount_tax_signed": float(tax),
        "amount_total_signed": float(total),
        "amount_residual": float(total),
        "narration": False,
        "invoice_origin": False,
        "ref": False,
        "company_id": [1, "YourCompany"],
        "invoice_line_ids": line_ids or [],
        "reversed_entry_id": False,
        "create_date": "2026-11-28 09:30:00",
        "write_date": write_date,
    }


def _line(
    line_id,
    move_id,
    name,
    *,
    qty=1,
    price="0",
    subtotal="0",
    discount=0,
    display_type="product",
):
    return {
        "id": line_id,
        "name": name,
        "product_id": False,
        "quantity": float(qty),
        "price_unit": float(price),
        "price_subtotal": float(subtotal),
        "price_total": float(subtotal),
        "discount": float(discount),
        "tax_ids": [],
        "display_type": display_type,
        "move_id": [move_id, f"Move {move_id}"],
    }


class FakeOdoo:
    """In-memory Odoo serving search_count/search_read/read."""

    def __init__(
        self,
        partners,
        moves,
        lines,
        orders=None,
        pos_lines=None,
        products=None,
        stock_moves=None,
        uoms=None,
        purchase_orders=None,
        purchase_lines=None,
        employees=None,
        versions=None,
    ):
        self.partners = {row["id"]: row for row in partners}
        self.moves = {row["id"]: row for row in moves}
        self.lines = {row["id"]: row for row in lines}
        self.orders = {row["id"]: row for row in (orders or [])}
        self.pos_lines = {row["id"]: row for row in (pos_lines or [])}
        self.products = {row["id"]: row for row in (products or [])}
        self.stock_moves = {row["id"]: row for row in (stock_moves or [])}
        self.uoms = {row["id"]: row for row in (uoms or [])}
        self.purchase_orders = {
            row["id"]: row for row in (purchase_orders or [])
        }
        self.purchase_lines = {
            row["id"]: row for row in (purchase_lines or [])
        }
        self.employees = {row["id"]: row for row in (employees or [])}
        self.versions = {row["id"]: row for row in (versions or [])}
        self.log: list = []
        self.handshake_error: Exception | None = None

    # -- handshake -------------------------------------------------

    def handshake(self):
        self.log.append(("handshake",))
        if self.handshake_error is not None:
            raise self.handshake_error
        return ScanReport(
            instance_url="http://odoo.example:8069",
            database="db1",
            server_version="19.0-20261129",
            contract_version="test",
            scanned_at=datetime.now(UTC).isoformat(),
            models={},
            deviations=(),
        )

    # -- transport -------------------------------------------------

    @property
    def _config(self):
        from types import SimpleNamespace

        return SimpleNamespace(
            base_url="http://odoo.example:8069", database="db1"
        )

    def execute_kw(self, model, method, args, kwargs):
        self.log.append((model, method))
        table = {
            "res.partner": self.partners,
            "account.move": self.moves,
            "account.move.line": self.lines,
            "pos.order": self.orders,
            "pos.order.line": self.pos_lines,
            "product.product": self.products,
            "stock.move": self.stock_moves,
            "uom.uom": self.uoms,
            "purchase.order": self.purchase_orders,
            "purchase.order.line": self.purchase_lines,
            "hr.employee": self.employees,
            "hr.version": self.versions,
        }[model]
        if method == "search_count":
            return len(self._apply_domain(list(table.values()), args[0]))
        if method == "search_read":
            rows = self._apply_domain(list(table.values()), args[0])
            rows.sort(key=lambda row: row["id"])
            offset = kwargs.get("offset", 0)
            limit = kwargs.get("limit", 100)
            fields = kwargs.get("fields") or []
            page = rows[offset : offset + limit]
            return [
                {k: v for k, v in row.items() if k in fields or k == "id"}
                for row in page
            ]
        if method == "read":
            ids = args[0]
            fields = kwargs.get("fields") or []
            return [
                {k: v for k, v in table[row_id].items() if k in fields or k == "id"}
                for row_id in ids
                if row_id in table
            ]
        raise AssertionError(f"unexpected call: {model}.{method}")

    @staticmethod
    def _apply_domain(rows, domain):
        out = []
        for row in rows:
            if all(FakeOdoo._matches(row, cond) for cond in domain):
                out.append(row)
        return out

    @staticmethod
    def _matches(row, cond):
        field_name, operator, expected = cond
        value = row.get(field_name)
        if operator == ">":
            return value is not None and value > expected
        if operator == "in":
            return value in expected
        if operator == "=":
            return value == expected
        if operator == "!=":
            return value != expected
        raise AssertionError(f"unsupported domain operator {operator}")


def _demo_fake() -> FakeOdoo:
    partners = [
        _partner(
            9,
            "Acme Corporation",
            rank=14,
            comment="<p>Key <b>account</b></p>",
            street="12 Industrial Rd",
            city="Pleasant Hill",
            zip_code="94523",
            state=[2, "California"],
            country=[3, "United States"],
        ),
        _partner(12, "OpenWood", rank=8),
        _partner(13, "LightsUp", rank=2, active=False),
        _partner(15, "Azure Interior", rank=6),
        _partner(
            20,
            "Ali Contact",
            rank=5,
            parent=[9, "Acme Corporation"],
            phone="01011111111",
            write_date="2026-11-28 12:00:00",
        ),
        _partner(21, "Orphan Contact", rank=3, parent=[99, "Ghost"]),
        _partner(30, "Nobody Supplier", rank=0),
    ]
    moves = [
        _move(
            2,
            "INV/2026/00002",
            9,
            untaxed="38750",
            tax="4050",
            total="42800",
            line_ids=[101, 102],
        ),
        _move(
            8,
            "INV/2026/00008",
            13,
            untaxed="750",
            tax="0",
            total="750",
            line_ids=[103],
        ),
        _move(
            5,
            "RINV/2026/00001",
            9,
            move_type="out_refund",
            untaxed="20375",
            tax="0",
            total="20375",
            line_ids=[],
        ),
        _move(
            11,
            "INV/2026/00009",
            12,
            state="draft",
            untaxed="200",
            tax="0",
            total="200",
            line_ids=[104, 105],
        ),
    ]
    lines = [
        _line(101, 2, "Desk", qty=5, price="2350", subtotal="11750"),
        _line(
            102, 2, "Sofa", qty=20, price="1500", subtotal="27000", discount=10
        ),
        _line(103, 8, "X" * 350, qty=15, price="50", subtotal="750"),
        _line(104, 11, "Section header", display_type="line_section"),
        _line(105, 11, "Item", qty=2, price="100", subtotal="200"),
    ]
    # Refunds carry positive unsigned totals and negative signed ones.
    moves[2]["amount_total_signed"] = -20375.0
    moves[2]["amount_untaxed_signed"] = -20375.0
    moves[2]["amount_tax_signed"] = 0.0
    return FakeOdoo(partners, moves, lines)


# ---------------------------------------------------------------------------
# Session fixture
# ---------------------------------------------------------------------------


def _make_session(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path}/odoo-sync.db")
    Base.metadata.create_all(
        engine,
        tables=[
            Business.__table__,
            BusinessSetting.__table__,
            Customer.__table__,
            Invoice.__table__,
            InvoiceLine.__table__,
            CustomerOrder.__table__,
            CustomerOrderLine.__table__,
            Product.__table__,
            StockMovement.__table__,
            Supplier.__table__,
            PurchaseOrder.__table__,
            PurchaseOrderLine.__table__,
            Employee.__table__,
            OdooLink.__table__,
        ],
    )
    return sessionmaker(bind=engine)()


def _business(session, **settings: str):
    business = Business(name="B", currency_code="USD")
    session.add(business)
    session.flush()
    base = {"odoo.link": "true"}
    base.update(settings)
    for key, value in base.items():
        session.add(
            BusinessSetting(
                business_id=business.id, setting_key=key, setting_value=value
            )
        )
    session.flush()
    return business


def _customers(session, business_id):
    return {
        customer.name: customer
        for customer in session.scalars(
            select(Customer).where(Customer.business_id == business_id)
        )
    }


# ---------------------------------------------------------------------------
# Full sync
# ---------------------------------------------------------------------------


def test_full_sync_creates_everything_and_matches_counts(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_fake()
    report = sync_business(
        session, business_id=business.id, client=fake
    )
    session.commit()

    assert report.matched
    assert report.customers.odoo_total == 6
    assert report.customers.created == 4
    assert report.customers.folded == 1
    assert report.customers.skipped == 1
    assert report.invoices.odoo_total == 4
    assert report.invoices.created == 3
    assert report.invoices.refunds_seen == 1
    assert report.lines_filtered == 1

    customers = _customers(session, business.id)
    assert sorted(customers) == [
        "Acme Corporation",
        "Azure Interior",
        "LightsUp",
        "OpenWood",
    ]
    acme = customers["Acme Corporation"]
    assert acme.address == (
        "12 Industrial Rd, Pleasant Hill, California, 94523, United States"
    )
    assert "Key account" in (acme.notes or "")
    assert "[Odoo #20] Ali Contact — 01011111111" in (acme.notes or "")
    assert customers["LightsUp"].is_active is False
    from sqlalchemy import func as _func

    assert (
        session.scalar(
            select(_func.count())
            .select_from(OdooLink)
            .where(OdooLink.business_id == business.id)
        )
        == 8
    )

    invoices = {
        invoice.invoice_number: invoice
        for invoice in session.scalars(
            select(Invoice).where(Invoice.business_id == business.id)
        )
    }
    assert sorted(invoices) == [
        "INV/2026/00002",
        "INV/2026/00008",
        "INV/2026/00009",
    ]
    inv2 = invoices["INV/2026/00002"]
    assert inv2.status == "issued"
    assert inv2.subtotal == Decimal("38750.00")
    assert inv2.tax_total == Decimal("4050.00")
    assert inv2.discount_total == Decimal("3000.00")
    assert inv2.total == Decimal("42800.00")
    assert len(inv2.lines) == 2
    inv8 = invoices["INV/2026/00008"]
    assert len(inv8.lines[0].description) == 300
    inv11 = invoices["INV/2026/00009"]
    assert inv11.status == "draft"
    assert len(inv11.lines) == 1  # the section line was filtered out
    assert inv11.lines[0].description == "Item"

    actions = {(d.entity, d.action) for d in report.diffs}
    assert ("invoice", "refund_seen") in actions


def test_second_run_has_empty_diff_and_no_duplicates(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_fake()
    first = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert first.matched and first.diffs
    second = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert second.matched
    assert second.diffs == []
    assert second.customers.created == 0
    assert second.invoices.created == 0
    assert len(_customers(session, business.id)) == 4
    assert session.scalar(
        select(OdooLink).where(
            OdooLink.business_id == business.id,
            OdooLink.entity_type == "customer",
        )
    ) is not None


def test_incremental_run_updates_only_the_changed_row(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_fake()
    sync_business(session, business_id=business.id, client=fake)
    session.commit()
    fake.partners[12]["name"] = "OpenWood Renamed"
    fake.partners[12]["write_date"] = "2026-11-29 09:00:00"
    report = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert report.matched
    assert report.customers.updated == 1
    assert report.customers.created == 0
    assert len(report.diffs) == 1
    assert report.diffs[0].action == "updated"
    assert _customers(session, business.id)["OpenWood Renamed"] is not None


def test_folded_contact_line_is_replaced_not_duplicated(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_fake()
    sync_business(session, business_id=business.id, client=fake)
    session.commit()
    fake.partners[20]["phone"] = "01022222222"
    fake.partners[20]["write_date"] = "2026-11-29 09:00:00"
    report = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    acme = _customers(session, business.id)["Acme Corporation"]
    assert (acme.notes or "").count("[Odoo #20]") == 1
    assert "01022222222" in (acme.notes or "")
    assert "01011111111" not in (acme.notes or "")
    assert report.customers.folded == 0  # re-folded, not newly folded
    assert len(report.diffs) == 1
    assert report.diffs[0].action == "child_contact_updated"


# ---------------------------------------------------------------------------
# Refusals
# ---------------------------------------------------------------------------


def test_link_off_refuses(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session, **{"odoo.link": "false"})
    with pytest.raises(OdooLinkDisabledError):
        sync_business(
            session, business_id=business.id, client=_demo_fake()
        )


def test_deviating_handshake_refuses_before_any_data_read(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_fake()
    from app.odoo_contracts import ContractDeviation

    bad = ScanReport(
        instance_url="http://odoo.example:8069",
        database="db1",
        server_version="19.0-20261129",
        contract_version="test",
        scanned_at=datetime.now(UTC).isoformat(),
        models={},
        deviations=(
            ContractDeviation(
                model="res.partner",
                field="mobile",
                kind="missing",
                expected="char",
                actual="absent",
            ),
        ),
    )
    fake.handshake_error = OdooContractError(bad)
    with pytest.raises(OdooContractError):
        sync_business(session, business_id=business.id, client=fake)
    assert all(entry == ("handshake",) for entry in fake.log)


def test_unknown_move_type_excluded_by_domain_and_guard_refuses(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_fake()
    fake.moves[99] = _move(99, "BILL/1", 9, move_type="in_invoice")
    # The sync domain excludes supplier invoices entirely: the
    # domain total is unchanged and nothing is created for it.
    report = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert report.matched
    assert report.invoices.odoo_total == 4
    assert (
        session.scalar(
            select(Invoice).where(
                Invoice.business_id == business.id,
                Invoice.invoice_number == "BILL/1",
            )
        )
        is None
    )
    # And the money guard itself refuses an unknown type if one
    # ever reaches it (defense in depth behind the domain).
    from app.odoo_money import partition_customer_moves

    with pytest.raises(OdooMoneyError):
        partition_customer_moves([{"id": 99, "move_type": "in_invoice"}])


def test_unknown_invoice_state_refuses_loudly(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_fake()
    fake.moves[2]["state"] = "weird"
    with pytest.raises(OdooPolicyError):
        sync_business(session, business_id=business.id, client=fake)


def test_skipped_draft_then_posted_still_matches(tmp_path):
    # The transition that broke the old cumulative counting: an
    # unnamed draft is skipped in run 1, then posted (named) and
    # linked in run 2. Current-state reconciliation must still
    # match — the cumulative total would double-count it.
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_fake()
    fake.moves[99] = _move(99, False, 9, state="draft", line_ids=[])
    first = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert first.matched
    assert first.invoices.skipped == 1
    assert first.invoices.skipped_total == 1
    fake.moves[99]["name"] = "INV/2026/00099"
    fake.moves[99]["state"] = "posted"
    fake.moves[99]["write_date"] = "2026-11-29 09:00:00"
    second = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert second.matched
    assert second.invoices.created == 1
    assert second.invoices.skipped == 0
    assert second.invoices.skipped_total == 0
    assert second.invoices.linked_total == 4


def test_unnamed_draft_is_skipped_and_counted(tmp_path):
    # Drafts have no Odoo number until posted; two unnamed drafts
    # would collide on Hasso's unique (business, invoice_number),
    # so the sync skips them — counted — and picks them up when
    # posted (the post moves write_date).
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_fake()
    fake.moves[99] = _move(99, False, 9, state="draft", line_ids=[])
    report = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert report.matched
    assert report.invoices.skipped == 1
    assert report.invoices.odoo_total == 5
    assert (
        session.scalar(
            select(Invoice).where(
                Invoice.business_id == business.id,
                Invoice.invoice_number == "",
            )
        )
        is None
    )
    assert any(
        d.action == "skipped" and "unnamed draft" in d.detail
        for d in report.diffs
    )
    # A second run still matches: the skip is remembered.
    second = sync_business(session, business_id=business.id, client=fake)
    assert second.matched
    assert second.diffs == []


def test_invoice_with_unlinked_partner_is_skipped_and_counted(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_fake()
    fake.moves[77] = _move(77, "INV/2026/00077", 30, line_ids=[])
    report = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert report.matched
    assert report.invoices.skipped == 1
    assert report.invoices.odoo_total == 5
    assert (
        session.scalar(
            select(Invoice).where(
                Invoice.business_id == business.id,
                Invoice.invoice_number == "INV/2026/00077",
            )
        )
        is None
    )
    # A second run still matches: the skip is remembered.
    second = sync_business(session, business_id=business.id, client=fake)
    assert second.matched


# ---------------------------------------------------------------------------
# Count reconciliation (QA CR on #522)
# ---------------------------------------------------------------------------


def test_deleted_synced_customer_fails_the_count_check(tmp_path):
    # skipped_total is a derived remainder, so the equality in
    # matched was an arithmetic identity: a synced row deleted in
    # Odoo left matched True. A negative remainder means Hasso
    # holds links for rows Odoo no longer returns, and the check
    # must fail. The demo fake carries one skipped orphan child
    # (slack 1), so remove it before run 1: run 1 then has zero
    # slack, and deleting one synced customer between runs drives
    # the remainder to -1.
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_fake()
    del fake.partners[21]  # orphan child — the only skipped row
    first = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert first.matched
    assert first.customers.odoo_total == 5
    assert first.customers.skipped_total == 0
    del fake.partners[15]  # Azure Interior — synced in run 1
    second = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert second.customers.odoo_total == 4
    assert second.customers.linked_total == 4
    assert second.customers.skipped_total == -1
    assert second.customers.matched is False
    assert second.matched is False


def test_deleted_synced_invoice_fails_the_count_check(tmp_path):
    # Same identity bug, invoice side: the invoice slack is 0 in
    # the demo fake, so deleting one synced invoice between runs
    # drives the remainder to -1.
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_fake()
    first = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert first.matched
    assert first.invoices.odoo_total == 4
    assert first.invoices.skipped_total == 0
    del fake.moves[2]  # INV/2026/00002 — synced in run 1
    second = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert second.invoices.odoo_total == 3
    assert second.invoices.linked_total == 3
    assert second.invoices.skipped_total == -1
    assert second.invoices.matched is False
    assert second.matched is False


# ---------------------------------------------------------------------------
# State persistence
# ---------------------------------------------------------------------------


def test_watermark_and_summary_persist(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_fake()
    sync_business(session, business_id=business.id, client=fake)
    session.commit()
    values = {
        row.setting_key: row.setting_value
        for row in session.scalars(
            select(BusinessSetting).where(
                BusinessSetting.business_id == business.id
            )
        )
    }
    assert values["odoo.watermark.res.partner"] == "2026-11-28 12:00:00"
    assert values["odoo.watermark.account.move"] == "2026-11-28 11:00:00"
    import json

    summary = json.loads(values["odoo.last_sync_report"])
    assert summary["matched"] is True
    assert summary["customers"]["linked_total"] == 4
    assert summary["invoices"]["linked_total"] == 3


def test_corrupt_link_refuses_instead_of_recreating(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_fake()
    sync_business(session, business_id=business.id, client=fake)
    session.commit()
    # Delete the synced Customer but keep its link row.
    acme = _customers(session, business.id)["Acme Corporation"]
    session.delete(acme)
    session.commit()
    fake.partners[9]["write_date"] = "2026-11-29 09:00:00"
    with pytest.raises(OdooSyncError):
        sync_business(session, business_id=business.id, client=fake)


# ---------------------------------------------------------------------------
# 3A-3 — closed state map, second currency, per-row existence check
# (catalog AB-T-ODO-015: the per-row check closes the gap)
# ---------------------------------------------------------------------------


def test_posted_invoices_sync_issued_for_every_payment_state(tmp_path):
    # The state map is CLOSED in 3A-3: posted -> issued regardless
    # of payment_state. Hasso derives payment status from its own
    # Payment + PaymentAllocation; payment_state is read but
    # intentionally NOT mapped, so paid, partial, in_payment,
    # blocked, reversed and not_paid all land as issued.
    session = _make_session(tmp_path)
    business = _business(session)
    moves = [
        _move(
            40 + index,
            f"INV/2026/000{40 + index}",
            9,
            payment_state=payment_state,
            untaxed="100",
            total="100",
            line_ids=[200 + index],
        )
        for index, payment_state in enumerate(
            ["paid", "partial", "not_paid", "in_payment", "blocked", "reversed"]
        )
    ]
    lines = [
        _line(200 + index, 40 + index, "Item", qty=1, price="100", subtotal="100")
        for index in range(6)
    ]
    fake = FakeOdoo([_partner(9, "Acme Corporation", rank=14)], moves, lines)
    report = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert report.matched
    assert report.invoices.created == 6
    invoices = {
        invoice.invoice_number: invoice
        for invoice in session.scalars(
            select(Invoice).where(Invoice.business_id == business.id)
        )
    }
    for index in range(6):
        assert invoices[f"INV/2026/000{40 + index}"].status == "issued"


def test_cancelled_invoice_syncs_void_and_draft_syncs_draft(tmp_path):
    # cancel -> void (a cancelled move keeps its number when it
    # had one); draft -> draft (a named draft — Odoo 19 assigns
    # the number only on posting, so unnamed drafts are skipped
    # by the 3A-2 rule instead).
    session = _make_session(tmp_path)
    business = _business(session)
    moves = [
        _move(50, "INV/2026/00050", 9, state="cancel", total="50", line_ids=[210]),
        _move(51, "INV/2026/00051", 9, state="draft", total="60", line_ids=[211]),
    ]
    lines = [
        _line(210, 50, "Item", qty=1, price="50", subtotal="50"),
        _line(211, 51, "Item", qty=1, price="60", subtotal="60"),
    ]
    fake = FakeOdoo([_partner(9, "Acme Corporation", rank=14)], moves, lines)
    report = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert report.matched
    invoices = {
        invoice.invoice_number: invoice
        for invoice in session.scalars(
            select(Invoice).where(Invoice.business_id == business.id)
        )
    }
    assert invoices["INV/2026/00050"].status == "void"
    assert invoices["INV/2026/00051"].status == "draft"


def test_egp_invoice_syncs_with_egp_currency_and_no_conversion(tmp_path):
    # Second currency (3A-3 spike): the currency code travels with
    # the invoice and the amounts are stored as-is — no FX
    # conversion is in scope; Hasso holds the Odoo currency. The
    # header uses the UNSIGNED fields: live, an EGP invoice
    # carries amount_total 5000 but amount_total_signed 104.17
    # (the USD conversion) — storing the signed value under the
    # EGP code would mislabel USD as EGP.
    session = _make_session(tmp_path)
    business = _business(session)
    move = _move(
        60,
        "INV/2026/00060",
        9,
        currency="EGP",
        untaxed="5000",
        tax="700",
        total="5700",
        line_ids=[220],
    )
    # Live-faithful: the signed fields are the company-currency
    # (USD) conversion of the same invoice, not the EGP amounts.
    move["amount_total_signed"] = 118.75
    move["amount_untaxed_signed"] = 104.17
    move["amount_tax_signed"] = 14.58
    lines = [_line(220, 60, "Item", qty=1, price="5000", subtotal="5000")]
    fake = FakeOdoo([_partner(9, "Acme Corporation", rank=14)], [move], lines)
    report = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert report.matched
    invoice = session.scalars(
        select(Invoice).where(Invoice.business_id == business.id)
    ).one()
    assert invoice.currency_code == "EGP"
    assert invoice.status == "issued"
    assert invoice.total == Decimal("5700.00")
    assert invoice.tax_total == Decimal("700.00")
    assert invoice.subtotal == Decimal("5000.00")


def test_customer_deletion_absorbed_by_skip_slack_is_detected(tmp_path):
    # Regression for catalog AB-T-ODO-015 (3A-3): the demo fake
    # carries one skipped orphan child, so skipped_total is 1
    # after run 1 — deleting one synced customer between runs
    # drops the remainder to 0, which stays >= 0, so remainder
    # accounting alone reports matched True. The per-row
    # existence check must fail the run and name the missing id.
    # FAILS on the pre-3A-3 code (matched True, no missing list).
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_fake()
    first = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert first.matched
    assert first.customers.skipped_total == 1
    assert first.customers.missing_links == ()
    del fake.partners[15]  # Azure Interior — synced in run 1
    second = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert second.customers.odoo_total == 5
    assert second.customers.linked_total == 4
    assert second.customers.skipped_total == 0
    assert second.customers.missing_links == (15,)
    assert second.customers.matched is False
    assert second.matched is False
    assert any(
        diff.action == "link_missing" and diff.odoo_id == 15
        for diff in second.diffs
    )


def test_invoice_deletion_absorbed_by_skip_slack_is_detected(tmp_path):
    # Same hole, invoice side: the demo fake has zero invoice
    # slack, so add one skipped invoice (partner 30 is not a
    # synced customer) before run 1. Deleting one synced invoice
    # between runs then leaves the remainder at 0 — matched True
    # without the per-row check. FAILS on the pre-3A-3 code.
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_fake()
    fake.moves[20] = _move(
        20, "INV/2026/00020", 30, untaxed="10", total="10", line_ids=[]
    )
    first = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert first.matched
    assert first.invoices.skipped_total == 1
    assert first.invoices.missing_links == ()
    del fake.moves[2]  # INV/2026/00002 — synced in run 1
    second = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert second.invoices.odoo_total == 4
    assert second.invoices.linked_total == 3
    assert second.invoices.skipped_total == 0
    assert second.invoices.missing_links == (2,)
    assert second.invoices.matched is False
    assert second.matched is False
    assert any(
        diff.action == "link_missing" and diff.odoo_id == 2
        for diff in second.diffs
    )


# ---------------------------------------------------------------------------
# 3B-1 — POS orders (scan report 3b1-pos-field-scan.md)
# ---------------------------------------------------------------------------


def _pos_order(
    odoo_id,
    name,
    partner_id,
    *,
    state="paid",
    is_refund=False,
    currency="USD",
    tax="0",
    total="0",
    write_date="2026-11-30 08:30:44",
    line_ids=None,
):
    return {
        "id": odoo_id,
        "name": name,
        "state": state,
        "date_order": "2026-11-30 08:30:56",
        "partner_id": [partner_id, f"Partner {partner_id}"]
        if partner_id
        else False,
        "company_id": [1, "My Company (San Francisco)"],
        "currency_id": [1, currency],
        "session_id": [1, "Furniture Shop/Demo/01"],
        "config_id": [1, "Furniture Shop"],
        "amount_tax": float(tax),
        "amount_total": float(total),
        "amount_paid": float(total) if state in ("paid", "done") else 0.0,
        "amount_return": 0.0,
        "is_refund": is_refund,
        "invoice_status": "invoiced" if state == "done" else "to_invoice",
        "is_invoiced": state == "done",
        "account_move": False,
        "to_invoice": False,
        "pos_reference": f"REF-{odoo_id}",
        "write_date": write_date,
        "lines": line_ids or [],
    }


def _pos_line(
    line_id,
    order_id,
    name,
    *,
    full_name=False,
    product_id=False,
    qty=1,
    price="0",
    subtotal="0",
    discount=0,
):
    return {
        "id": line_id,
        "order_id": [order_id, f"Order {order_id}"],
        "name": name,
        "full_product_name": full_name,
        "product_id": product_id,
        "qty": float(qty),
        "price_unit": float(price),
        "discount": float(discount),
        "price_subtotal": float(subtotal),
        "price_subtotal_incl": float(subtotal),
        "company_id": [1, "My Company (San Francisco)"],
        "write_date": "2026-11-30 08:30:44",
    }


def _demo_pos_fake() -> FakeOdoo:
    """POS fake shaped like the live 3B-1 spike data: one order per
    state, a refund, an unnamed draft, a zero-qty line, a
    long-description line, and an order whose partner is not a
    synced customer."""
    partners = [
        _partner(9, "Acme Corporation", rank=14),
        _partner(30, "Nobody Supplier", rank=0),
    ]
    orders = [
        _pos_order(
            1,
            "Furniture Shop - 000001",
            False,
            state="done",
            total="4.81",
            line_ids=[301, 302],
        ),
        _pos_order(
            7, "/", False, state="draft", total="5.00", line_ids=[303]
        ),
        _pos_order(
            9,
            "Furniture Shop - 000007",
            9,
            state="paid",
            total="21.00",
            line_ids=[304, 305],
        ),
        _pos_order(
            10,
            "Furniture Shop - 000008",
            9,
            state="done",
            total="7.50",
            line_ids=[306],
        ),
        _pos_order(
            11, "/", False, state="cancel", total="2.00", line_ids=[307]
        ),
        _pos_order(
            12,
            "Furniture Shop - 000007 REFUND",
            9,
            state="paid",
            is_refund=True,
            total="-21.00",
            line_ids=[308, 309],
        ),
        _pos_order(
            13,
            "Furniture Shop - 000011",
            False,
            state="paid",
            total="0.00",
            line_ids=[310],
        ),
        _pos_order(
            14,
            "Furniture Shop - 000014",
            30,
            state="done",
            total="9.99",
            line_ids=[311],
        ),
    ]
    pos_lines = [
        _pos_line(
            301, 1, "000001", product_id=[55, "[FURN_7777] Office Chair"],
            qty=1, price="1.98", subtotal="1.98",
        ),
        _pos_line(
            302, 1, "000002", product_id=[56, "[FURN_8888] Office Lamp"],
            qty=1, price="2.83", subtotal="2.83",
        ),
        _pos_line(
            303, 7, "000001", product_id=[55, "[FURN_7777] Office Chair"],
            qty=1, price="5.00", subtotal="5.00",
        ),
        _pos_line(
            304, 9, "000001", product_id=[55, "[FURN_7777] Office Chair"],
            qty=2, price="10.00", subtotal="18.00", discount=10,
        ),
        _pos_line(
            305, 9, "000002", product_id=[56, "[FURN_8888] Office Lamp"],
            qty=1, price="3.00", subtotal="3.00",
        ),
        _pos_line(
            306, 10, "000001", full_name="X" * 350,
            product_id=[161, "3B1-LONG " + "x" * 340],
            qty=1, price="7.50", subtotal="7.50",
        ),
        _pos_line(
            307, 11, "000001", product_id=[56, "[FURN_8888] Office Lamp"],
            qty=1, price="2.00", subtotal="2.00",
        ),
        _pos_line(
            308, 12, "000001", product_id=[55, "[FURN_7777] Office Chair"],
            qty=-2, price="10.00", subtotal="18.00", discount=10,
        ),
        _pos_line(
            309, 12, "000002", product_id=[56, "[FURN_8888] Office Lamp"],
            qty=-1, price="3.00", subtotal="3.00",
        ),
        _pos_line(
            310, 13, "000001", product_id=[55, "[FURN_7777] Office Chair"],
            qty=0, price="4.00", subtotal="0.00",
        ),
        _pos_line(
            311, 14, "000001", product_id=[55, "[FURN_7777] Office Chair"],
            qty=1, price="9.99", subtotal="9.99",
        ),
    ]
    return FakeOdoo(partners, [], [], orders, pos_lines)


def _pos_orders(session, business_id):
    return {
        order.order_number: order
        for order in session.scalars(
            select(CustomerOrder).where(
                CustomerOrder.business_id == business_id
            )
        )
    }


def test_pos_full_sync_creates_orders_and_matches_counts(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_pos_fake()
    report = sync_business(session, business_id=business.id, client=fake)
    session.commit()

    assert report.matched
    assert report.pos_orders.odoo_total == 8
    assert report.pos_orders.created == 4
    assert report.pos_orders.skipped == 3
    assert report.pos_orders.refunds_seen == 1
    assert report.lines_filtered == 1  # the zero-qty line
    assert report.pos_orders.linked_total == 4
    assert report.pos_orders.skipped_total == 3

    orders = _pos_orders(session, business.id)
    assert sorted(orders) == [
        "Furniture Shop - 000001",
        "Furniture Shop - 000007",
        "Furniture Shop - 000008",
        "Furniture Shop - 000011",
    ]
    # The cancelled '/' draft is skipped like every unnamed
    # draft (same rule as invoices, 3A-2): Hasso's order_number
    # is unique per business, so an unnamed order has no number
    # to sync under — its final state does not change that.

    walk_in = orders["Furniture Shop - 000001"]
    assert walk_in.status == "fulfilled"
    assert walk_in.customer_id is None  # walk-in, no partner
    assert walk_in.subtotal == Decimal("4.81")
    assert walk_in.total == Decimal("4.81")
    # sqlite strips tzinfo on read-back (PostgreSQL keeps it) —
    # compare the wall-clock value.
    assert walk_in.created_at.replace(tzinfo=None) == datetime(
        2026, 11, 30, 8, 30, 56
    )
    assert len(walk_in.lines) == 2
    # The line "name" is only the line number: the description
    # comes from the product display name (fallback path).
    assert walk_in.lines[0].description == "[FURN_7777] Office Chair"

    paid = orders["Furniture Shop - 000007"]
    assert paid.status == "confirmed"
    assert paid.customer_id is not None
    assert paid.subtotal == Decimal("21.00")
    assert paid.discount_total == Decimal("2.00")
    assert paid.total == Decimal("21.00")
    assert len(paid.lines) == 2

    invoiced = orders["Furniture Shop - 000008"]
    assert invoiced.status == "fulfilled"
    assert len(invoiced.lines[0].description) == 300  # cut, not guessed

    zero = orders["Furniture Shop - 000011"]
    assert zero.status == "confirmed"
    assert zero.total == Decimal("0.00")
    assert len(zero.lines) == 0  # the zero-qty line was filtered out

    # The refund is seen, never imported — no order carries its
    # negative total, and no negative quantity ever reaches Hasso.
    assert "Furniture Shop - 000007 REFUND" not in orders
    assert (
        session.scalar(
            select(CustomerOrder).where(
                CustomerOrder.business_id == business.id,
                CustomerOrder.total < 0,
            )
        )
        is None
    )
    actions = {(d.entity, d.action) for d in report.diffs}
    assert ("pos_order", "refund_seen") in actions
    assert (
        session.scalar(
            select(OdooLink).where(
                OdooLink.business_id == business.id,
                OdooLink.entity_type == "pos_order",
            )
        )
        is not None
    )
    assert (
        session.scalar(
            select(func.count())
            .select_from(OdooLink)
            .where(
                OdooLink.business_id == business.id,
                OdooLink.entity_type == "pos_order",
            )
        )
        == 4
    )


def test_pos_second_run_has_empty_diff_and_no_duplicates(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_pos_fake()
    first = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert first.matched and first.diffs
    second = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert second.matched
    assert second.diffs == []
    assert second.pos_orders.created == 0
    assert len(_pos_orders(session, business.id)) == 4


def test_pos_incremental_draft_then_paid_syncs(tmp_path):
    # The unnamed draft is skipped in run 1; paying it assigns
    # the number and moves write_date, so run 2 links it.
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_pos_fake()
    first = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert first.matched
    assert first.pos_orders.skipped == 3
    fake.orders[7]["name"] = "Furniture Shop - 000015"
    fake.orders[7]["state"] = "paid"
    fake.orders[7]["amount_paid"] = 5.0
    fake.orders[7]["write_date"] = "2026-11-30 09:00:00"
    second = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert second.matched
    assert second.pos_orders.created == 1
    # `skipped` counts what THIS run did: only order 7 was fetched
    # (watermark), so the two still-skipped rows are not re-counted
    # here — they live in skipped_total.
    assert second.pos_orders.skipped == 0
    assert second.pos_orders.skipped_total == 2
    assert second.pos_orders.linked_total == 5
    orders = _pos_orders(session, business.id)
    assert orders["Furniture Shop - 000015"].status == "confirmed"
    assert orders["Furniture Shop - 000015"].total == Decimal("5.00")


def test_pos_unknown_state_refuses_loudly(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_pos_fake()
    fake.orders[9]["state"] = "weird"
    with pytest.raises(OdooPolicyError):
        sync_business(session, business_id=business.id, client=fake)


def test_pos_deletion_absorbed_by_skip_slack_is_detected(tmp_path):
    # Same hole as invoices (AB-T-ODO-015): run 1 has two skipped
    # rows (slack 2), so deleting one synced order between runs
    # leaves the remainder >= 0 — the per-row existence check
    # must fail the run and name the missing id.
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_pos_fake()
    first = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert first.matched
    assert first.pos_orders.skipped_total == 3
    assert first.pos_orders.missing_links == ()
    del fake.orders[9]  # Furniture Shop - 000007 — synced in run 1
    second = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert second.pos_orders.odoo_total == 7
    assert second.pos_orders.linked_total == 4
    assert second.pos_orders.skipped_total == 2
    assert second.pos_orders.missing_links == (9,)
    assert second.pos_orders.matched is False
    assert second.matched is False
    assert any(
        diff.action == "link_missing" and diff.odoo_id == 9
        for diff in second.diffs
    )


def test_pos_watermark_and_summary_persist(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_pos_fake()
    sync_business(session, business_id=business.id, client=fake)
    session.commit()
    values = {
        row.setting_key: row.setting_value
        for row in session.scalars(
            select(BusinessSetting).where(
                BusinessSetting.business_id == business.id
            )
        )
    }
    assert values["odoo.watermark.pos.order"] == "2026-11-30 08:30:44"
    import json

    summary = json.loads(values["odoo.last_sync_report"])
    assert summary["matched"] is True
    assert summary["pos_orders"]["linked_total"] == 4
    assert summary["pos_orders"]["refunds_seen_total"] == 1


# ---------------------------------------------------------------------------
# 3B-2 — Products + stock moves (scan report 3b2-stock-field-scan.md)
# ---------------------------------------------------------------------------


def _product(
    odoo_id,
    name,
    *,
    code=False,
    storable=True,
    uom=1,
    uom_name="Units",
    price="0",
    description=False,
    active=True,
    qty_available=0,
    write_date="2026-11-30 08:30:44",
):
    # Only the pinned contract fields (the sync never reads
    # `type`, `standard_price` or `reordering_min_qty`).
    return {
        "id": odoo_id,
        "name": name,
        "default_code": code,
        "is_storable": storable,
        "uom_id": [uom, uom_name],
        "list_price": float(price),
        "description_sale": description,
        "active": active,
        "company_id": [1, "My Company (San Francisco)"],
        "qty_available": float(qty_available),
        "write_date": write_date,
    }


def _stock_move(
    odoo_id,
    product_id,
    *,
    src="inventory",
    dst="internal",
    qty=1,
    uom=1,
    uom_name="Units",
    state="done",
    is_inventory=False,
    returned=False,
    picking=False,
    date="2026-11-30 08:00:00",
    write_date="2026-11-30 08:30:44",
):
    return {
        "id": odoo_id,
        "product_id": [product_id, f"Product {product_id}"],
        "product_uom": [uom, uom_name],
        "quantity": float(qty),
        "state": state,
        "date": date,
        "location_usage": src,
        "location_dest_usage": dst,
        "picking_code": picking,
        "is_inventory": is_inventory,
        "origin_returned_move_id": (
            [returned, f"Move {returned}"] if returned else False
        ),
        "company_id": [1, "My Company (San Francisco)"],
        "write_date": write_date,
    }


def _uom(uom_id, name, factor, *, relative=False, relative_factor=None):
    return {
        "id": uom_id,
        "name": name,
        "factor": float(factor),
        "relative_factor": float(
            relative_factor if relative_factor is not None else factor
        ),
        "relative_uom_id": [relative, ""] if relative else False,
    }


def _demo_stock_fake() -> FakeOdoo:
    """Stock fake shaped like the live 3B-2 spike data: one
    product per mapping case (storable / service / long name /
    duplicate SKU / second-UoM products) and one move per
    classification case (adjustment / receipt / sale / return /
    transfer / dropship / zero-qty / unresolved product / non-done
    states). `qty_available` on each product equals the signed
    sum of its done moves — the live 16/16 proof of scan §6."""
    products = [
        _product(
            101,
            "Widget A",
            code="W-A",
            price="10.00",
            description="A widget",
            qty_available=16.0,
        ),
        _product(102, "Widget B", price="5.00", qty_available=90.0),
        _product(
            103,
            "Service Hours",
            storable=False,
            uom=4,
            uom_name="Hours",
            price="50.00",
            qty_available=0.0,
        ),
        _product(
            104,
            "Long Name " + "x" * 340,
            code="LONG-1",
            price="1.00",
            qty_available=0.0,
        ),
        _product(
            105, "Dozen Pack", code="DOZ-1", price="2.00", qty_available=24.0
        ),
        # Duplicate SKU of product 101 — skipped, never invented.
        _product(
            106, "Duplicate SKU", code="W-A", price="3.00", qty_available=0.0
        ),
        _product(
            107,
            "Kg Product",
            code="KG-1",
            uom=16,
            uom_name="kg",
            price="3.00",
            qty_available=5.0,
        ),
    ]
    stock_moves = [
        # 101: +19 adjustment -4 sale +1 return = 16.
        _stock_move(201, 101, qty=19, is_inventory=True),
        _stock_move(
            202, 101, src="internal", dst="customer", qty=4, picking="outgoing"
        ),
        # 102: +90 adjustment; the zero-qty move is skipped.
        _stock_move(203, 102, qty=90, is_inventory=True),
        _stock_move(204, 101, src="internal", dst="internal", qty=5,
                    picking="internal"),
        _stock_move(
            205, 102, src="supplier", dst="internal", qty=0,
            picking="incoming",
        ),
        # UoM conversions: 2 Dozens -> 24 Units; 5000 g -> 5 kg.
        _stock_move(
            206, 105, qty=2, uom=3, uom_name="Dozens", is_inventory=True
        ),
        _stock_move(
            207, 107, src="supplier", dst="internal", qty=5000,
            uom=15, uom_name="g", picking="incoming",
        ),
        _stock_move(
            208, 101, src="customer", dst="internal", qty=1,
            returned=202, picking="incoming",
        ),
        # Non-done states are out of the domain entirely.
        _stock_move(
            209, 101, src="internal", dst="customer", qty=2,
            state="draft", picking="outgoing",
        ),
        _stock_move(
            210, 102, src="supplier", dst="internal", qty=7,
            state="cancel", picking="incoming",
        ),
        # Unresolved product + dropship: skipped, counted.
        _stock_move(
            211, 999, src="supplier", dst="internal", qty=3,
            picking="incoming",
        ),
        _stock_move(
            212, 101, src="supplier", dst="customer", qty=3,
            picking="internal",
        ),
    ]
    uoms = [
        _uom(1, "Units", 1.0),
        _uom(3, "Dozens", 12.0, relative=1),
        _uom(4, "Hours", 1.0),
        _uom(15, "g", 1.0),
        _uom(16, "kg", 1000.0, relative=15),
    ]
    return FakeOdoo([], [], [], products=products, stock_moves=stock_moves,
                    uoms=uoms)


def _products(session, business_id):
    return {
        product.name: product
        for product in session.scalars(
            select(Product).where(Product.business_id == business_id)
        )
    }


def _stock_quantities(session, business_id):
    """Hasso derived stock per product sku (signed movement sum)."""
    totals: dict[str, Decimal] = {}
    for movement in session.scalars(
        select(StockMovement).where(
            StockMovement.business_id == business_id
        )
    ):
        product = session.get(Product, movement.product_id)
        totals[product.sku or product.name] = totals.get(
            product.sku or product.name, 0
        ) + movement.quantity_delta
    return totals


def test_stock_full_sync_creates_products_moves_and_matches_balances(
    tmp_path,
):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_stock_fake()
    report = sync_business(session, business_id=business.id, client=fake)
    session.commit()

    assert report.matched
    assert report.balances_checked == 6
    assert report.balance_mismatches == []

    assert report.products.odoo_total == 7
    assert report.products.created == 6
    assert report.products.skipped == 1  # the duplicate SKU
    assert report.products.linked_total == 6
    assert report.products.skipped_total == 1

    assert report.stock_moves.odoo_total == 10  # done only
    assert report.stock_moves.created == 6
    assert report.stock_moves.skipped == 4  # transfer, zero, unresolved, dropship
    assert report.stock_moves.linked_total == 6
    assert report.stock_moves.skipped_total == 4

    products = _products(session, business.id)
    assert len(products) == 6
    assert "Duplicate SKU" not in products
    widget_a = products["Widget A"]
    assert widget_a.sku == "W-A"
    assert widget_a.name == "Widget A"
    assert widget_a.description == "A widget"
    assert widget_a.unit == "Units"
    assert widget_a.unit_price == Decimal("10.00")
    assert widget_a.is_stock_tracked is True
    assert widget_a.is_active is True

    service = products["Service Hours"]
    assert service.is_stock_tracked is False
    assert service.unit == "Hours"

    long_name = products["Long Name " + "x" * 150]
    assert len(long_name.name) == 160  # cut, not guessed

    quantities = _stock_quantities(session, business.id)
    assert quantities["W-A"] == Decimal("16.000")
    assert quantities["DOZ-1"] == Decimal("24.000")
    assert quantities["KG-1"] == Decimal("5.000")
    # Widget B: the zero-qty move contributed nothing.
    assert quantities["Widget B"] == Decimal("90.000")

    # The Dozens move converted (2 x 12) and the grams move
    # converted (5000 g -> 5 kg) — both in the product's default
    # UoM, both with a reason citing the Odoo move.
    movements = list(
        session.scalars(
            select(StockMovement).where(
                StockMovement.business_id == business.id
            )
        )
    )
    assert len(movements) == 6
    assert {m.movement_type for m in movements} == {
        "adjustment",
        "sale",
        "receipt",
        "return",
    }
    assert all(m.reference_type == "odoo_stock_move" for m in movements)
    assert all("Odoo stock.move #" in (m.reason or "") for m in movements)
    actions = {(d.entity, d.action) for d in report.diffs}
    assert ("product", "skipped") in actions
    assert ("stock_move", "skipped") in actions
    assert (
        session.scalar(
            select(func.count())
            .select_from(OdooLink)
            .where(
                OdooLink.business_id == business.id,
                OdooLink.entity_type == "stock_move",
            )
        )
        == 6
    )


def test_stock_second_run_has_empty_diff_and_no_duplicates(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_stock_fake()
    first = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert first.matched and first.diffs
    second = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert second.matched
    assert second.diffs == []
    assert second.products.created == 0
    assert second.stock_moves.created == 0
    assert len(_products(session, business.id)) == 6


def test_stock_incremental_draft_then_done_syncs(tmp_path):
    # The draft move is out of the domain in run 1; posting it
    # (state done + newer write_date) links it in run 2 — and the
    # balance check follows it (Odoo's qty_available moves too).
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_stock_fake()
    first = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert first.matched
    assert first.stock_moves.odoo_total == 10
    fake.stock_moves[209]["state"] = "done"
    fake.stock_moves[209]["write_date"] = "2026-11-30 09:00:00"
    fake.products[101]["qty_available"] = 14.0
    second = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert second.matched
    assert second.stock_moves.created == 1
    assert second.stock_moves.odoo_total == 11
    assert second.stock_moves.linked_total == 7
    assert _stock_quantities(session, business.id)["W-A"] == (
        Decimal("14.000")
    )


def test_stock_unknown_location_usage_refuses_loudly(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_stock_fake()
    fake.stock_moves[201]["location_usage"] = "weird"
    with pytest.raises(OdooPolicyError):
        sync_business(session, business_id=business.id, client=fake)


def test_stock_inconvertible_uom_refuses_loudly(tmp_path):
    # A move in Hours for a Units product: different UoM families
    # (Hours reference vs Units reference) — never guessed.
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_stock_fake()
    fake.stock_moves[206]["product_uom"] = [4, "Hours"]
    with pytest.raises(OdooPolicyError):
        sync_business(session, business_id=business.id, client=fake)


def test_stock_deletion_absorbed_by_skip_slack_is_detected(tmp_path):
    # Same hole as invoices/POS (AB-T-ODO-015): run 1 has four
    # skipped rows (slack 4), so deleting one synced move between
    # runs leaves the remainder >= 0 — the per-row existence check
    # must fail the run and name the missing id.
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_stock_fake()
    first = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert first.matched
    assert first.stock_moves.skipped_total == 4
    assert first.stock_moves.missing_links == ()
    del fake.stock_moves[201]  # the +19 adjustment on Widget A
    second = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert second.stock_moves.odoo_total == 9
    assert second.stock_moves.linked_total == 6
    assert second.stock_moves.skipped_total == 3
    assert second.stock_moves.missing_links == (201,)
    assert second.stock_moves.matched is False
    assert second.matched is False
    assert any(
        diff.action == "link_missing" and diff.odoo_id == 201
        for diff in second.diffs
    )


def test_stock_balance_mismatch_is_reported_not_autofixed(tmp_path):
    # A quant without a move behind it: Odoo's qty_available
    # moves, Hasso's derived stock does not — the check reports
    # the mismatch, fails the run, and keeps the Hasso rows.
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_stock_fake()
    first = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert first.matched
    fake.products[101]["qty_available"] = 17.0
    second = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert second.balances_checked == 6
    assert len(second.balance_mismatches) == 1
    assert second.balance_mismatches[0].product_odoo_id == 101
    assert second.balance_mismatches[0].hasso_qty == "16.000"
    assert second.balance_mismatches[0].odoo_qty == "17.000"
    assert second.balances_matched is False
    assert second.matched is False
    assert any(
        diff.action == "balance_mismatch" and diff.odoo_id == 101
        for diff in second.diffs
    )
    # Nothing was auto-fixed: the Hasso stock still reads 16.
    assert _stock_quantities(session, business.id)["W-A"] == (
        Decimal("16.000")
    )


def test_stock_watermark_and_summary_persist(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_stock_fake()
    sync_business(session, business_id=business.id, client=fake)
    session.commit()
    values = {
        row.setting_key: row.setting_value
        for row in session.scalars(
            select(BusinessSetting).where(
                BusinessSetting.business_id == business.id
            )
        )
    }
    assert values["odoo.watermark.product.product"] == "2026-11-30 08:30:44"
    assert values["odoo.watermark.stock.move"] == "2026-11-30 08:30:44"
    import json

    summary = json.loads(values["odoo.last_sync_report"])
    assert summary["matched"] is True
    assert summary["products"]["linked_total"] == 6
    assert summary["stock_moves"]["linked_total"] == 6
    assert summary["balances"]["checked"] == 6
    assert summary["balances"]["matched"] is True

# ---------------------------------------------------------------------------
# 3B-3 — Suppliers + purchase orders (scan report
# 3b3-purchase-field-scan.md)
# ---------------------------------------------------------------------------


def _purchase_order(
    odoo_id,
    name,
    partner_id,
    *,
    state="draft",
    receipt_status=False,
    currency="USD",
    total="0",
    line_ids=None,
    write_date="2026-11-30 08:30:44",
):
    # Only the pinned contract fields.
    return {
        "id": odoo_id,
        "name": name,
        "state": state,
        "receipt_status": receipt_status,
        "invoice_status": "no",
        "date_order": "2026-11-30 08:30:56",
        "partner_id": [partner_id, f"Partner {partner_id}"],
        "currency_id": [1, currency],
        "amount_total": float(total),
        "order_line": line_ids or [],
        "company_id": [1, "My Company (San Francisco)"],
        "write_date": write_date,
    }


def _purchase_line(
    line_id,
    order_id,
    *,
    product_id=False,
    display_type=False,
    qty=1,
    received=0,
    price="0",
    discount=0,
    uom=1,
    uom_name="Units",
):
    # Only the pinned contract fields.
    return {
        "id": line_id,
        "order_id": [order_id, f"Order {order_id}"],
        "product_id": product_id,
        "display_type": display_type,
        "product_qty": float(qty),
        "qty_received": float(received),
        "price_unit": float(price),
        "discount": float(discount),
        "product_uom_id": [uom, uom_name],
    }


def _demo_purchase_fake() -> FakeOdoo:
    """Purchase fake shaped like the live 3B-3 shaped data: one
    order per state (draft / sent / to approve / purchase-pending
    / purchase-partial / purchase-full / cancel), an EGP order, a
    Dozens line, a zero-qty line, a section line, a discount line,
    an order for an unlinked partner, a line for an unlinked
    product, a supplier child contact, and three vendor bills
    (seen, never imported)."""
    partners = [
        _partner(10, "Gemini Furniture", rank=0, supplier_rank=2),
        _partner(11, "Ready Mat", rank=0, supplier_rank=4),
        _partner(8, "Wood Corner", rank=0),
        _partner(9, "Acme Corporation", rank=14),
        _partner(
            22,
            "Gemini Contact",
            rank=0,
            supplier_rank=1,
            parent=[10, "Gemini Furniture"],
            phone="01022222222",
        ),
    ]
    products = [
        _product(6, "Office Lamp", code="FURN_8888", price="40.00",
                 qty_available=0.0),
        _product(31, "Office Chair Black", code="FURN_0269",
                 price="150.00", qty_available=0.0),
    ]
    uoms = [
        _uom(1, "Units", 1.0),
        _uom(3, "Dozens", 12.0, relative=1),
    ]
    moves = [
        {
            "id": 8,
            "name": "BILL/2026/11/0001",
            "move_type": "in_invoice",
            "amount_total_signed": -30.0,
            "write_date": "2026-11-30 08:30:44",
        },
        {
            "id": 9,
            "name": "BILL/2026/11/0002",
            "move_type": "in_invoice",
            "amount_total_signed": -622.27,
            "write_date": "2026-11-30 08:30:44",
        },
        {
            "id": 14,
            "name": "RBILL/2026/11/0001",
            "move_type": "in_refund",
            "amount_total_signed": 30.0,
            "write_date": "2026-11-30 08:30:44",
        },
    ]
    purchase_orders = [
        _purchase_order(
            16, "P00016", 10, total="200", line_ids=[401, 402]
        ),
        _purchase_order(
            17, "P00017", 10, state="purchase", receipt_status="pending",
            total="300", line_ids=[403],
        ),
        _purchase_order(
            18, "P00018", 11, state="purchase", receipt_status="full",
            total="360", line_ids=[404, 405],
        ),
        _purchase_order(
            12, "P00012", 11, state="purchase", receipt_status="partial",
            total="800", line_ids=[406, 407],
        ),
        _purchase_order(13, "P00013", 10, state="sent", total="10",
                        line_ids=[408]),
        _purchase_order(14, "P00014", 10, state="to approve", total="10",
                        line_ids=[409]),
        _purchase_order(15, "P00015", 10, state="cancel", total="10",
                        line_ids=[410]),
        _purchase_order(
            19, "P00019", 10, currency="EGP", total="1000",
            line_ids=[411],
        ),
        _purchase_order(20, "P00020", 11, total="480", line_ids=[412]),
        _purchase_order(
            21, "P00021", 10, total="150", line_ids=[413, 414]
        ),
        _purchase_order(
            23, "P00023", 11, total="40", line_ids=[415, 416]
        ),
        _purchase_order(
            24, "P00024", 10, total="360", line_ids=[417]
        ),
        _purchase_order(1, "P00001", 8, total="40", line_ids=[418]),
    ]
    purchase_lines = [
        _purchase_line(401, 16, product_id=[6, "Office Lamp"],
                       qty=5, price="40"),
        # A line for a product that is not synced: skipped,
        # counted, never guessed.
        _purchase_line(402, 16, product_id=[999, "Ghost Product"],
                       qty=1, price="10"),
        _purchase_line(403, 17, product_id=[31, "Office Chair Black"],
                       qty=2, price="150"),
        _purchase_line(404, 18, product_id=[6, "Office Lamp"],
                       qty=3, received=3, price="40"),
        _purchase_line(405, 18, product_id=[31, "Office Chair Black"],
                       qty=2, received=2, price="120"),
        _purchase_line(406, 12, product_id=[6, "Office Lamp"],
                       qty=10, received=5, price="40"),
        _purchase_line(407, 12, product_id=[31, "Office Chair Black"],
                       qty=4, received=4, price="100"),
        _purchase_line(408, 13, product_id=[6, "Office Lamp"],
                       qty=1, price="10"),
        _purchase_line(409, 14, product_id=[6, "Office Lamp"],
                       qty=1, price="10"),
        _purchase_line(410, 15, product_id=[6, "Office Lamp"],
                       qty=1, price="10"),
        _purchase_line(411, 19, product_id=[6, "Office Lamp"],
                       qty=2, price="500"),
        # 2 Dozens @ 240 -> 24.000 Units @ 20.00.
        _purchase_line(412, 20, product_id=[31, "Office Chair Black"],
                       qty=2, price="240", uom=3, uom_name="Dozens"),
        _purchase_line(413, 21, product_id=[6, "Office Lamp"],
                       qty=0, price="40"),
        _purchase_line(414, 21, product_id=[31, "Office Chair Black"],
                       qty=1, price="150"),
        _purchase_line(415, 23, display_type="line_section", qty=0),
        _purchase_line(416, 23, product_id=[6, "Office Lamp"],
                       qty=1, price="40"),
        # 4 @ 100 with discount 10 -> effective unit cost 90.00.
        _purchase_line(417, 24, product_id=[31, "Office Chair Black"],
                       qty=4, price="100", discount=10),
        _purchase_line(418, 1, product_id=[6, "Office Lamp"],
                       qty=1, price="40"),
    ]
    return FakeOdoo(
        partners,
        moves,
        [],
        products=products,
        uoms=uoms,
        purchase_orders=purchase_orders,
        purchase_lines=purchase_lines,
    )


def _suppliers(session, business_id):
    return {
        supplier.name: supplier
        for supplier in session.scalars(
            select(Supplier).where(Supplier.business_id == business_id)
        )
    }


def _purchase_orders(session, business_id):
    return {
        order.order_number: order
        for order in session.scalars(
            select(PurchaseOrder).where(
                PurchaseOrder.business_id == business_id
            )
        )
    }


def test_purchase_full_sync_creates_suppliers_orders_and_matches_counts(
    tmp_path,
):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_purchase_fake()
    report = sync_business(session, business_id=business.id, client=fake)
    session.commit()

    assert report.matched
    # Suppliers: 2 real suppliers + 1 child contact (skipped).
    assert report.suppliers.odoo_total == 3
    assert report.suppliers.created == 2
    assert report.suppliers.skipped == 1
    assert report.suppliers.linked_total == 2
    assert report.suppliers.skipped_total == 1
    # Purchase orders: 13 total, 12 linked, 1 skipped (Wood
    # Corner is not a supplier); 3 vendor bills seen.
    assert report.purchase_orders.odoo_total == 13
    assert report.purchase_orders.created == 12
    assert report.purchase_orders.skipped == 1
    assert report.purchase_orders.bills_seen == 3
    assert report.purchase_orders.linked_total == 12
    assert report.purchase_orders.skipped_total == 1
    # Filtered lines: zero-qty + section + unlinked product.
    assert report.lines_filtered == 3
    assert report.balances_checked == 2
    assert report.balances_matched

    suppliers = _suppliers(session, business.id)
    assert sorted(suppliers) == ["Gemini Furniture", "Ready Mat"]
    assert suppliers["Gemini Furniture"].is_active is True
    # Acme is a customer, not a supplier — the two streams are
    # separate tables, so no Supplier row exists for it.
    assert "Acme Corporation" not in suppliers
    assert (
        session.scalar(
            select(Customer).where(
                Customer.business_id == business.id,
                Customer.name == "Acme Corporation",
            )
        )
        is not None
    )

    orders = _purchase_orders(session, business.id)
    assert sorted(orders) == [
        "P00012",
        "P00013",
        "P00014",
        "P00015",
        "P00016",
        "P00017",
        "P00018",
        "P00019",
        "P00020",
        "P00021",
        "P00023",
        "P00024",
    ]
    assert "P00001" not in orders  # Wood Corner: not a supplier

    draft = orders["P00016"]
    assert draft.status == "draft"
    assert draft.total == Decimal("200.00")
    assert draft.currency_code == "USD"
    assert draft.supplier_id == suppliers["Gemini Furniture"].id
    assert draft.created_at.replace(tzinfo=None) == datetime(
        2026, 11, 30, 8, 30, 56
    )
    # The unlinked-product line was filtered; the lamp line kept.
    assert len(draft.lines) == 1
    assert draft.lines[0].quantity == Decimal("5.000")
    assert draft.lines[0].unit_cost == Decimal("40.00")
    assert draft.lines[0].received_quantity == Decimal("0.000")

    # The closed state map, every branch.
    assert orders["P00013"].status == "draft"  # sent
    assert orders["P00014"].status == "draft"  # to approve
    assert orders["P00017"].status == "approved"  # purchase/pending
    assert orders["P00012"].status == "partially_received"
    assert orders["P00018"].status == "received"
    assert orders["P00015"].status == "cancelled"
    # A cancelled order keeps its lines (same as void invoices).
    assert len(orders["P00015"].lines) == 1

    # Partial receipt: Odoo's own roll-up, not a line sum. Lines
    # are compared by quantity (relationship order is unordered).
    partial = orders["P00012"]
    partial_lines = sorted(
        partial.lines, key=lambda line: line.quantity, reverse=True
    )
    assert partial_lines[0].quantity == Decimal("10.000")
    assert partial_lines[0].received_quantity == Decimal("5.000")
    assert partial_lines[1].received_quantity == Decimal("4.000")
    full = orders["P00018"]
    assert full.lines[0].received_quantity == Decimal("3.000")

    # EGP: the order's own currency, no conversion.
    egp = orders["P00019"]
    assert egp.currency_code == "EGP"
    assert egp.total == Decimal("1000.00")

    # Dozens: 2 @ 240 -> 24.000 Units @ 20.00.
    dozens = orders["P00020"]
    assert len(dozens.lines) == 1
    assert dozens.lines[0].quantity == Decimal("24.000")
    assert dozens.lines[0].unit_cost == Decimal("20.00")

    # Zero-qty line filtered; the other line kept.
    zero = orders["P00021"]
    assert len(zero.lines) == 1
    assert zero.lines[0].quantity == Decimal("1.000")

    # Section line filtered; the product line kept.
    section = orders["P00023"]
    assert len(section.lines) == 1
    assert section.lines[0].quantity == Decimal("1.000")

    # Discount folds into the effective unit cost: 4 @ 100 -10%.
    discount = orders["P00024"]
    assert len(discount.lines) == 1
    assert discount.lines[0].unit_cost == Decimal("90.00")

    # Vendor bills are seen, never imported — no Hasso row
    # carries them, and no negative total ever reaches Hasso.
    assert (
        session.scalar(
            select(Invoice).where(
                Invoice.business_id == business.id,
            )
        )
        is None
    )
    assert (
        session.scalar(
            select(PurchaseOrder).where(
                PurchaseOrder.business_id == business.id,
                PurchaseOrder.total < 0,
            )
        )
        is None
    )
    actions = {(d.entity, d.action) for d in report.diffs}
    assert ("purchase_order", "vendor_bill_seen") in actions
    assert ("purchase_order", "line_skipped") in actions
    assert (
        session.scalar(
            select(func.count())
            .select_from(OdooLink)
            .where(
                OdooLink.business_id == business.id,
                OdooLink.entity_type == "purchase_order",
            )
        )
        == 12
    )
    assert (
        session.scalar(
            select(func.count())
            .select_from(OdooLink)
            .where(
                OdooLink.business_id == business.id,
                OdooLink.entity_type == "supplier",
            )
        )
        == 2
    )


def test_purchase_second_run_has_empty_diff_and_no_duplicates(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_purchase_fake()
    first = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert first.matched and first.diffs
    second = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert second.matched
    assert second.diffs == []
    assert second.purchase_orders.created == 0
    assert second.suppliers.created == 0
    assert second.purchase_orders.bills_seen == 3
    assert len(_purchase_orders(session, business.id)) == 12
    assert len(_suppliers(session, business.id)) == 2


def test_purchase_incremental_status_change_syncs(tmp_path):
    # A draft confirmed in Odoo moves write_date, so run 2 links
    # the change; a supplier phone edit updates in place.
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_purchase_fake()
    first = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert first.matched
    fake.purchase_orders[16]["state"] = "purchase"
    fake.purchase_orders[16]["receipt_status"] = "pending"
    fake.purchase_orders[16]["write_date"] = "2026-11-30 09:00:00"
    fake.partners[10]["phone"] = "01099999999"
    fake.partners[10]["write_date"] = "2026-11-30 09:00:00"
    second = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert second.matched
    assert second.purchase_orders.updated == 1
    assert second.suppliers.updated == 1
    orders = _purchase_orders(session, business.id)
    assert orders["P00016"].status == "approved"
    suppliers = _suppliers(session, business.id)
    assert suppliers["Gemini Furniture"].phone == "01099999999"


def test_purchase_unknown_state_refuses_loudly(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_purchase_fake()
    fake.purchase_orders[16]["state"] = "done"
    with pytest.raises(OdooPolicyError):
        sync_business(session, business_id=business.id, client=fake)


def test_purchase_unknown_receipt_status_refuses_loudly(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_purchase_fake()
    fake.purchase_orders[17]["receipt_status"] = "weird"
    with pytest.raises(OdooPolicyError):
        sync_business(session, business_id=business.id, client=fake)


def test_purchase_deletion_absorbed_by_skip_slack_is_detected(tmp_path):
    # Same hole as invoices (AB-T-ODO-015): run 1 has one skipped
    # row (slack 1), so deleting one synced order between runs
    # leaves the remainder >= 0 — the per-row existence check
    # must fail the run and name the missing id.
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_purchase_fake()
    first = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert first.matched
    assert first.purchase_orders.skipped_total == 1
    assert first.purchase_orders.missing_links == ()
    del fake.purchase_orders[17]  # P00017 — synced in run 1
    second = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert second.purchase_orders.odoo_total == 12
    assert second.purchase_orders.linked_total == 12
    assert second.purchase_orders.skipped_total == 0
    assert second.purchase_orders.missing_links == (17,)
    assert second.purchase_orders.matched is False
    assert second.matched is False
    assert any(
        diff.action == "link_missing" and diff.odoo_id == 17
        for diff in second.diffs
    )


def test_purchase_watermark_and_summary_persist(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_purchase_fake()
    sync_business(session, business_id=business.id, client=fake)
    session.commit()
    values = {
        row.setting_key: row.setting_value
        for row in session.scalars(
            select(BusinessSetting).where(
                BusinessSetting.business_id == business.id
            )
        )
    }
    assert values["odoo.watermark.purchase.order"] == "2026-11-30 08:30:44"
    # The fake suppliers carry the default partner write_date.
    assert (
        values["odoo.watermark.res.partner.supplier"]
        == "2026-11-28 10:00:00"
    )
    assert (
        values["odoo.watermark.account.move.purchase_bills"]
        == "2026-11-30 08:30:44"
    )
    import json

    summary = json.loads(values["odoo.last_sync_report"])
    assert summary["matched"] is True
    assert summary["suppliers"]["linked_total"] == 2
    assert summary["purchase_orders"]["linked_total"] == 12
    assert summary["purchase_orders"]["bills_seen_total"] == 3


# 3B-4 — Employees (scan report 3b4-hr-field-scan.md)
# ---------------------------------------------------------------------------


def _employee(
    odoo_id,
    name,
    version_id,
    *,
    email=None,
    phone="+1 555-555-5555",
    mobile=False,
    department=None,
    job=None,
    job_title=None,
    active=True,
    write_date="2026-11-30 12:07:04",
):
    # Only the pinned contract fields. email=False means no
    # work_email (NULL); email=None generates a default.
    return {
        "id": odoo_id,
        "name": name,
        "work_email": (
            False if email is False else (email or f"emp{odoo_id}@example.test")
        ),
        "work_phone": phone,
        "mobile_phone": mobile,
        "department_id": department,
        "job_id": job,
        "job_title": (
            job_title if job_title is not None else (job[1] if job else False)
        ),
        "active": active,
        "current_version_id": (
            [version_id, f"Version {version_id}"] if version_id else False
        ),
        "write_date": write_date,
    }


def _version(version_id, employee_id, *, wage="0",
             write_date="2026-11-30 12:07:04"):
    # Only the pinned contract fields.
    return {
        "id": version_id,
        "employee_id": (
            [employee_id, f"Employee {employee_id}"] if employee_id else False
        ),
        "wage": float(wage),
        "currency_id": [1, "USD"],
        "write_date": write_date,
    }


def _demo_hr_fake() -> FakeOdoo:
    """HR fake shaped like the live 3B-4 shaped data: a normal
    employee, an inactive one, one with no work_email, one with
    a duplicate work_email, one with wage 0, one with a >160-char
    name, and one with no current version."""
    employees = [
        _employee(
            1,
            "Mitchell Admin",
            1,
            email="admin@example.com",
            department=[2, "Management"],
            job=[1, "Chief Technical Officer"],
        ),
        _employee(
            2,
            "Hasso Inactive Tester",
            24,
            email="inactive.tester@example.test",
            department=[4, "Management / Sales"],
            job=[5, "Sales Representative"],
            active=False,
        ),
        _employee(
            3,
            "Hasso Noemail Tester",
            25,
            email=False,
            job=[5, "Sales Representative"],
            job_title=False,
        ),
        _employee(
            4,
            "Hasso Dupemail Tester",
            26,
            email="admin@example.com",
        ),
        _employee(5, "Eli Lambert", 9),
        _employee(
            6,
            "Hasso Longname Tester " + "X" * 150,
            27,
            email="longname.tester@example.test",
        ),
        _employee(
            7,
            "No Version Tester",
            False,
            email="noversion@example.test",
        ),
    ]
    versions = [
        _version(1, 1, wage="7540"),
        _version(9, 5, wage="0"),
        _version(24, 2, wage="4200"),
        _version(25, 3, wage="3100"),
        _version(26, 4, wage="2900"),
        _version(27, 6, wage="3500"),
    ]
    return FakeOdoo([], [], [], employees=employees, versions=versions)


def _employees(session, business_id):
    return {
        employee.name: employee
        for employee in session.scalars(
            select(Employee).where(Employee.business_id == business_id)
        )
    }


def test_employees_full_sync_creates_and_matches_counts(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_hr_fake()
    report = sync_business(session, business_id=business.id, client=fake)
    session.commit()

    assert report.matched
    # Employees: 7 total, 4 linked, 3 skipped (duplicate email,
    # wage 0, no current version).
    assert report.employees.odoo_total == 7
    assert report.employees.created == 4
    assert report.employees.skipped == 3
    assert report.employees.updated == 0
    assert report.employees.linked_total == 4
    assert report.employees.skipped_total == 3
    assert report.employees.missing_links == ()

    employees = _employees(session, business.id)
    # The long name is stored truncated at 160 chars: 22 + 138.
    longname_key = "Hasso Longname Tester " + "X" * 138
    assert sorted(employees) == [
        "Hasso Inactive Tester",
        longname_key,
        "Hasso Noemail Tester",
        "Mitchell Admin",
    ]
    assert "Hasso Dupemail Tester" not in employees
    assert "Eli Lambert" not in employees
    assert "No Version Tester" not in employees

    mitchell = employees["Mitchell Admin"]
    assert mitchell.email == "admin@example.com"
    assert mitchell.phone == "+1 555-555-5555"
    assert mitchell.department == "Management"
    assert mitchell.job_title == "Chief Technical Officer"
    assert mitchell.monthly_salary == Decimal("7540.00")
    assert mitchell.is_active is True
    # No Odoo source for the code: never written, stays NULL.
    assert mitchell.employee_code is None

    inactive = employees["Hasso Inactive Tester"]
    assert inactive.is_active is False
    assert inactive.monthly_salary == Decimal("4200.00")
    # Department display name is Odoo's complete path.
    assert inactive.department == "Management / Sales"

    noemail = employees["Hasso Noemail Tester"]
    assert noemail.email is None
    assert noemail.monthly_salary == Decimal("3100.00")
    # job_title char empty -> job display name fallback.
    assert noemail.job_title == "Sales Representative"

    longname = employees[longname_key]
    assert len(longname.name) == 160
    assert longname.monthly_salary == Decimal("3500.00")

    # Second run: nothing new, empty diff.
    report2 = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert report2.matched
    assert report2.employees.created == 0
    assert report2.employees.updated == 0
    assert report2.employees.skipped == 0
    assert report2.diffs == []


def test_employees_wage_change_via_version_watermark(tmp_path):
    """A wage edit moves only the version's write_date — the
    employee row's write_date does NOT move — and run 2 still
    picks the new salary up through the version watermark
    (scan §6)."""
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_hr_fake()
    sync_business(session, business_id=business.id, client=fake)
    session.commit()

    # Wage edit on the version only (the employee row untouched).
    fake.versions[1]["wage"] = 8000.0
    fake.versions[1]["write_date"] = "2026-11-30 14:00:00"
    assert fake.employees[1]["write_date"] == "2026-11-30 12:07:04"

    report = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert report.matched
    assert report.employees.created == 0
    assert report.employees.updated == 1
    assert report.employees.skipped == 0
    assert len(report.diffs) == 1
    assert report.diffs[0].action == "updated"
    assert "monthly_salary" in report.diffs[0].detail

    employees = _employees(session, business.id)
    assert employees["Mitchell Admin"].monthly_salary == Decimal("8000.00")
    # The version watermark advanced past the edit.
    values = {
        row.setting_key: row.setting_value
        for row in session.scalars(
            select(BusinessSetting).where(
                BusinessSetting.business_id == business.id
            )
        )
    }
    assert values["odoo.watermark.hr.version"] == "2026-11-30 14:00:00"
    assert values["odoo.watermark.hr.employee"] == "2026-11-30 12:07:04"


def test_employees_duplicate_email_on_update_is_refused(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_hr_fake()
    sync_business(session, business_id=business.id, client=fake)
    session.commit()

    # Employee 2 takes employee 1's email in Odoo (row moves).
    fake.employees[2]["work_email"] = "admin@example.com"
    fake.employees[2]["write_date"] = "2026-11-30 13:00:00"

    report = sync_business(session, business_id=business.id, client=fake)
    session.commit()
    assert report.matched
    assert report.employees.updated == 0
    assert report.employees.skipped == 1
    assert report.employees.linked_total == 4

    employees = _employees(session, business.id)
    assert (
        employees["Hasso Inactive Tester"].email
        == "inactive.tester@example.test"
    )


def test_employees_watermarks_and_summary_saved(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = _demo_hr_fake()
    sync_business(session, business_id=business.id, client=fake)
    session.commit()
    values = {
        row.setting_key: row.setting_value
        for row in session.scalars(
            select(BusinessSetting).where(
                BusinessSetting.business_id == business.id
            )
        )
    }
    assert values["odoo.watermark.hr.employee"] == "2026-11-30 12:07:04"
    assert values["odoo.watermark.hr.version"] == "2026-11-30 12:07:04"

    import json

    summary = json.loads(values["odoo.last_sync_report"])
    assert summary["matched"] is True
    assert summary["employees"]["linked_total"] == 4
    assert summary["employees"]["skipped_total"] == 3
