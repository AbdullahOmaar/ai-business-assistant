"""Odoo read-sync tests (Phase 3 task 3A-2).

Unit coverage for the sync engine against a fake in-memory Odoo:
customers + invoices, incremental runs, the link store, the
flatten/fold policy, the study policies (address, HTML, 300-char
cut), refund handling (seen, never imported), and the loud
refusals. The fake serves synthetic rows shaped like the live
demo instance (study counts 40/4/13 are the live acceptance,
recorded in TASKS.md — not asserted here).
"""
from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.models import (
    Base,
    Business,
    BusinessSetting,
    Customer,
    Invoice,
    InvoiceLine,
    OdooLink,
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
        "supplier_rank": 0,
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

    def __init__(self, partners, moves, lines):
        self.partners = {row["id"]: row for row in partners}
        self.moves = {row["id"]: row for row in moves}
        self.lines = {row["id"]: row for row in lines}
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
