"""Wave B batch 1 (3A-974 successor, manager decision #251):
ledger gaps LEDG-026 + LEDG-027.

LEDG-026 — later allocation of an unapplied receipt (event 3)
now has its operational mutation point: ``services.allocate_payment``
behind ``POST /payments/{payment_id}/allocations`` (owner-only).
The source audit and the opening balances use the AT-RECORD split
for the receipt's event-2 expectation once later allocations exist
(the event-3 entry carries the later split).

LEDG-027 — credit-note tax adjustment (Dr 2100): the tax component
is computed LOCALLY from the original invoice by
``ledger_hooks.credit_note_tax_amount`` (manager decision #251 (ب))
— never from Odoo or any external document — pro-rated on the
credited net at the invoice's own rate and rounding, cumulative-
rounded across returns. No new column, no migration: the component
is a deterministic function of stored rows, and the hook, the
cutover recompute and the opening balances all use the same helper.

The operational flow's rejection of tax-bearing invoices STAYS
as-is (the change is in the ledger path only): the tax journey
below therefore constructs the CreditNote row directly — the same
direct-row pattern DRN-018's tests use — and drives the hook,
and a dedicated test pins that the API gate still refuses.
"""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app import core_features_api
from app.extended_api import issue_credit_note_for_return
from app.ledger_cutover import (
    AMOUNT_MISMATCH,
    audit_sources,
    post_opening_balances,
)
from app.ledger_hooks import credit_note_tax_amount, post_credit_note_issued
from app.ledger_settings import LEDGER_ENABLED_KEY
from app.main import app
from app.models import (
    AuditEvent,
    Base,
    Business,
    BusinessMembership,
    BusinessSetting,
    CreditNote,
    Invoice,
    InvoiceLine,
    JournalEntry,
    JournalLine,
    LedgerAccount,
    MembershipRole,
    PaymentAllocation,
    SalesReturn,
    SalesReturnLine,
)
from app.security import AuthenticatedPrincipal
from app.services import (
    WorkflowError,
    allocate_payment,
    create_customer,
    create_invoice,
    issue_invoice,
    record_payment,
)

OWNER = AuthenticatedPrincipal(subject="wave-b1-owner")
STAFF = AuthenticatedPrincipal(subject="wave-b1-staff")
LONER = AuthenticatedPrincipal(subject="wave-b1-loner")


@pytest.fixture()
def engine():
    eng = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


def _workspace(session: Session, name: str, *, enabled: bool) -> Business:
    business = Business(name=name, currency_code="EGP")
    session.add(business)
    session.flush()
    session.add(BusinessMembership(
        business_id=business.id, user_subject=OWNER.subject,
        role=MembershipRole.OWNER,
    ))
    session.add(BusinessMembership(
        business_id=business.id, user_subject=STAFF.subject,
        role=MembershipRole.STAFF,
    ))
    session.add(BusinessSetting(
        business_id=business.id, setting_key="invoices.enabled",
        setting_value="true",
    ))
    if enabled:
        session.add(BusinessSetting(
            business_id=business.id, setting_key=LEDGER_ENABLED_KEY,
            setting_value="true",
        ))
    session.flush()
    return business


def _set_ledger(session: Session, business: Business, *, enabled: bool) -> None:
    """Flip the ledger switch on an existing business (the OFF/ON
    toggle the mixed-history tests need)."""
    setting = session.scalars(select(BusinessSetting).where(
        BusinessSetting.business_id == business.id,
        BusinessSetting.setting_key == LEDGER_ENABLED_KEY,
    )).one_or_none()
    if setting is None:
        session.add(BusinessSetting(
            business_id=business.id, setting_key=LEDGER_ENABLED_KEY,
            setting_value="true" if enabled else "false",
        ))
    else:
        setting.setting_value = "true" if enabled else "false"
    session.flush()


def _entries(session: Session, business_id) -> list[JournalEntry]:
    return list(session.scalars(select(JournalEntry).where(
        JournalEntry.business_id == business_id,
    ).order_by(JournalEntry.entry_number)))


def _lines_by_code(session: Session, entry: JournalEntry) -> dict[str, tuple]:
    accounts = {
        account.id: account.code
        for account in session.scalars(select(LedgerAccount).where(
            LedgerAccount.business_id == entry.business_id,
        ))
    }
    return {
        accounts[line.account_id]: (line.debit_amount, line.credit_amount)
        for line in session.scalars(select(JournalLine).where(
            JournalLine.journal_entry_id == entry.id,
        ))
    }


def _draft_invoice(session: Session, business: Business, customer, *,
                   number: str = "INV-1", currency: str = "EGP",
                   price: str = "100.00", quantity: str = "2",
                   tax_rate: str = "10"):
    return create_invoice(
        session, principal=OWNER, business_id=business.id,
        invoice_number=number, currency_code=currency,
        customer_id=customer.id,
        lines=[{"description": "Service", "quantity": quantity,
                "unit_price": price}],
        tax_rate=Decimal(tax_rate),
    )


def _issued_invoice(session: Session, business: Business, customer, **kwargs):
    invoice = _draft_invoice(session, business, customer, **kwargs)
    issue_invoice(session, principal=OWNER, business_id=business.id,
                  invoice_id=invoice.id)
    session.flush()
    return invoice


def _approved_return(session: Session, business: Business, invoice: Invoice,
                     *, amount: str = "10.00", unit_price: str = "100.00"):
    """An approved return whose single line carries ``amount``.
    The quantity is amount / unit_price (the line's own price)."""
    sales_return = SalesReturn(
        business_id=business.id, invoice_id=invoice.id, status="approved",
        reason="Customer return", total=Decimal(amount),
    )
    session.add(sales_return)
    session.flush()
    line = session.scalars(select(InvoiceLine).where(
        InvoiceLine.invoice_id == invoice.id,
    )).one()
    session.add(SalesReturnLine(
        business_id=business.id, sales_return_id=sales_return.id,
        invoice_line_id=line.id,
        quantity=Decimal(amount) / Decimal(unit_price),
        amount=Decimal(amount),
    ))
    session.flush()
    return sales_return


def _direct_credit_note(session: Session, business: Business, invoice: Invoice,
                        customer, sales_return: SalesReturn) -> CreditNote:
    """A CreditNote row built directly (bypassing the API gate,
    which still refuses tax-bearing invoices — see the module
    docstring). The note is the ledger path's input, not an API
    issuance: the hook, not the endpoint, is under test here."""
    note = CreditNote(
        business_id=business.id, sales_return_id=sales_return.id,
        invoice_id=invoice.id, customer_id=customer.id,
        credit_note_number=f"CN-{sales_return.id.hex[:24]}",
        currency_code=invoice.currency_code, total=sales_return.total,
        created_by_subject=OWNER.subject,
    )
    session.add(note)
    session.flush()
    return note


def _payment_with_remainder(session: Session, business: Business, customer):
    """Two issued invoices + a 150.00 receipt: 100.00 allocated
    at record to the first, 50.00 unapplied remainder."""
    first = _issued_invoice(session, business, customer)
    second = _issued_invoice(
        session, business, customer, number="INV-2",
        price="50.00", quantity="1", tax_rate="10",
    )
    payment = record_payment(
        session, principal=OWNER, business_id=business.id,
        amount=Decimal("150.00"), currency_code="EGP",
        idempotency_key="b1-receipt", customer_id=customer.id,
        allocations=[(first.id, Decimal("100.00"))],
    )
    session.flush()
    return first, second, payment


# --- LEDG-026: later allocation ----------------------------------------------


def test_later_allocation_via_service_posts_event3_and_replays_once(engine):
    with Session(engine) as session:
        business = _workspace(session, "B1 Alloc Shop", enabled=True)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Alloc Customer")
        _first, second, payment = _payment_with_remainder(session, business, customer)

        allocation = allocate_payment(
            session, principal=OWNER, business_id=business.id,
            payment_id=payment.id, invoice_id=second.id, amount=Decimal("50.00"),
        )
        replayed = allocate_payment(
            session, principal=OWNER, business_id=business.id,
            payment_id=payment.id, invoice_id=second.id, amount=Decimal("50.00"),
        )
        session.commit()

        assert replayed.id == allocation.id
        assert len(session.scalars(select(PaymentAllocation).where(
            PaymentAllocation.payment_id == payment.id,
        )).all()) == 2  # the record-time row + the later one
        entries = _entries(session, business.id)
        assert len(entries) == 4  # two issues + receipt + allocation
        event3 = entries[3]
        assert event3.source_event == f"payment_allocation:{allocation.id}"
        assert _lines_by_code(session, event3) == {
            "1150": (Decimal("50.00"), Decimal("0.00")),
            "1100": (Decimal("0.00"), Decimal("50.00")),
        }
        assert len(session.scalars(select(AuditEvent).where(
            AuditEvent.business_id == business.id,
            AuditEvent.action == "payment.allocated",
        )).all()) == 1  # the replay wrote no second event


def test_later_allocation_rejects_over_remainder_wrong_customer_currency_and_draft(engine):
    with Session(engine) as session:
        business = _workspace(session, "B1 Alloc Guards", enabled=True)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Right Customer")
        other = create_customer(session, principal=OWNER,
                                business_id=business.id, name="Wrong Customer")
        _first, second, payment = _payment_with_remainder(session, business, customer)
        other_invoice = _issued_invoice(session, business, other, number="INV-OTHER")
        usd_invoice = _issued_invoice(
            session, business, customer, number="INV-USD", currency="USD",
        )
        draft = _draft_invoice(session, business, customer, number="INV-DRAFT")
        # Commit the setup first: each rejected attempt below ends
        # in a rollback, which must not undo the payment/invoices.
        session.commit()

        cases = [
            (second.id, Decimal("60.00"), "exceeds remaining payment amount"),
            (other_invoice.id, Decimal("10.00"), "must match the allocated invoice customer"),
            (usd_invoice.id, Decimal("10.00"), "currencies must match"),
            (draft.id, Decimal("10.00"), "issued invoice"),
        ]
        for invoice_id, amount, message in cases:
            with pytest.raises(WorkflowError, match=message):
                allocate_payment(
                    session, principal=OWNER, business_id=business.id,
                    payment_id=payment.id, invoice_id=invoice_id, amount=amount,
                )
            session.rollback()
        session.commit()

        # Every rejection left nothing behind: one allocation row
        # (the record-time one) and five entries (three issues +
        # receipt + the other/usd issues; the draft posts nothing).
        assert len(session.scalars(select(PaymentAllocation).where(
            PaymentAllocation.payment_id == payment.id,
        )).all()) == 1
        assert len(_entries(session, business.id)) == 5


def test_later_allocation_same_invoice_replay_vs_conflict(engine):
    with Session(engine) as session:
        business = _workspace(session, "B1 Alloc Conflict", enabled=True)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Conflict Customer")
        _first, second, payment = _payment_with_remainder(session, business, customer)

        first = allocate_payment(
            session, principal=OWNER, business_id=business.id,
            payment_id=payment.id, invoice_id=second.id, amount=Decimal("30.00"),
        )
        replayed = allocate_payment(
            session, principal=OWNER, business_id=business.id,
            payment_id=payment.id, invoice_id=second.id, amount=Decimal("30.00"),
        )
        assert replayed.id == first.id
        # Commit the good allocation first: the conflict attempt
        # below ends in a rollback, which must not undo it.
        session.commit()
        with pytest.raises(WorkflowError, match="already allocated to that invoice"):
            allocate_payment(
                session, principal=OWNER, business_id=business.id,
                payment_id=payment.id, invoice_id=second.id, amount=Decimal("20.00"),
            )
        session.rollback()

        rows = session.scalars(select(PaymentAllocation).where(
            PaymentAllocation.payment_id == payment.id,
            PaymentAllocation.invoice_id == second.id,
        )).all()
        assert len(rows) == 1
        assert rows[0].amount == Decimal("30.00")
        entries = _entries(session, business.id)
        assert len(entries) == 4  # two issues + receipt + one allocation
        assert _lines_by_code(session, entries[3]) == {
            "1150": (Decimal("30.00"), Decimal("0.00")),
            "1100": (Decimal("0.00"), Decimal("30.00")),
        }


def test_later_allocation_with_ledger_off_posts_nothing(engine):
    with Session(engine) as session:
        business = _workspace(session, "B1 Alloc Off", enabled=False)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Off Customer")
        _first, second, payment = _payment_with_remainder(session, business, customer)
        allocation = allocate_payment(
            session, principal=OWNER, business_id=business.id,
            payment_id=payment.id, invoice_id=second.id, amount=Decimal("50.00"),
        )
        session.commit()

        assert allocation.id is not None
        assert _entries(session, business.id) == []
        assert len(session.scalars(select(AuditEvent).where(
            AuditEvent.business_id == business.id,
            AuditEvent.action == "payment.allocated",
        )).all()) == 1


def test_later_allocation_keeps_source_audit_clean(engine):
    with Session(engine) as session:
        business = _workspace(session, "B1 Alloc Audit", enabled=True)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Audit Customer")
        _first, second, payment = _payment_with_remainder(session, business, customer)
        allocate_payment(
            session, principal=OWNER, business_id=business.id,
            payment_id=payment.id, invoice_id=second.id, amount=Decimal("50.00"),
        )
        session.commit()

        # The receipt's event-2 entry still reconciles on its
        # AT-RECORD split (100.00 allocated / 50.00 unapplied) —
        # the later 50.00 is a different event, checked on its own.
        audit = audit_sources(session, business_id=business.id)
        assert audit.clean, audit.discrepancies
        assert audit.invoices_checked == 2
        assert audit.payments_checked == 1
        assert audit.allocations_checked == 1


def test_opening_balances_include_unheld_pre_cutover_allocation(engine):
    with Session(engine) as session:
        business = _workspace(session, "B1 Alloc Opening", enabled=True)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Opening Customer")
        _first, second, payment = _payment_with_remainder(session, business, customer)
        # The ledger goes OFF for the allocation itself (no event-3
        # entry), then back ON for the cutover.
        _set_ledger(session, business, enabled=False)
        allocation = allocate_payment(
            session, principal=OWNER, business_id=business.id,
            payment_id=payment.id, invoice_id=second.id, amount=Decimal("50.00"),
        )
        # The allocation is a LATER transaction than the payment
        # (a separate API call in production, with a strictly later
        # timestamp); this test's single transaction would give
        # both rows the same timestamp, so the later time is set
        # explicitly — always strictly before the cutover below.
        allocation.created_at = payment.received_at + timedelta(hours=1)
        session.flush()
        _set_ledger(session, business, enabled=True)
        session.commit()

        # Pinned to the payment's own date, not date.today(): at
        # 23:00-24:00Z the +1h shift above used to cross midnight
        # into the cutover date and ledger_cutover.py:751 excluded
        # the allocation (midnight-boundary flake, run 46741120716).
        # Received date + 2 days always keeps it pre-cutover.
        cutover = payment.received_at.date() + timedelta(days=2)
        results = post_opening_balances(
            session, business_id=business.id, cutover_date=cutover,
            actor_subject=OWNER.subject,
        )
        session.commit()

        # Both issues + the receipt are held already, so the only
        # opening lines are the unheld allocation's split.
        assert len(results) == 1
        assert results[0].currency_code == "EGP"
        assert {
            line.account_code: (line.debit_amount, line.credit_amount)
            for line in results[0].lines
        } == {
            "1150": (Decimal("50.00"), Decimal("0.00")),
            "1100": (Decimal("0.00"), Decimal("50.00")),
        }
        assert results[0].total_debits == results[0].total_credits == Decimal("50.00")
        # The cutover audit treats the pre-cutover records as
        # history, covered by the opening balances above.
        assert audit_sources(
            session, business_id=business.id, from_date=cutover,
        ).clean
        # The STRICT audit still flags the missing event-3 entry —
        # a real discrepancy, not a false flag: the trial balance
        # is off by the allocation amount until the entry exists.
        # (Documented limitation: allocations made while the ledger
        # was OFF leave no entry and are not backfilled.)
        strict = audit_sources(session, business_id=business.id)
        assert len(strict.discrepancies) == 1
        assert strict.discrepancies[0].kind == AMOUNT_MISMATCH
        assert strict.discrepancies[0].source_type == "payment"


def test_opening_balances_all_off_cover_full_split_once(engine):
    with Session(engine) as session:
        business = _workspace(session, "B1 Alloc All Off", enabled=False)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="All Off Customer")
        _first, second, payment = _payment_with_remainder(session, business, customer)
        allocate_payment(
            session, principal=OWNER, business_id=business.id,
            payment_id=payment.id, invoice_id=second.id, amount=Decimal("50.00"),
        )
        _set_ledger(session, business, enabled=True)
        session.commit()

        cutover = date.today() + timedelta(days=1)
        results = post_opening_balances(
            session, business_id=business.id, cutover_date=cutover,
            actor_subject=OWNER.subject,
        )
        session.commit()

        # Nothing was held: the payment block counts TOTAL
        # allocations (100 + 50) and the allocation block must NOT
        # add the later split a second time. Nets: invoices
        # Dr 1100 275 / Cr 4000 250 / Cr 2100 25 (both invoices),
        # receipt Dr 1000 150 / Cr 1100 150 — so 1100 nets to a
        # 125.00 DEBIT, not a 200.00 credit, and no 1150 line exists.
        assert len(results) == 1
        assert {
            line.account_code: (line.debit_amount, line.credit_amount)
            for line in results[0].lines
        } == {
            "1000": (Decimal("150.00"), Decimal("0.00")),
            "1100": (Decimal("125.00"), Decimal("0.00")),
            "4000": (Decimal("0.00"), Decimal("250.00")),
            "2100": (Decimal("0.00"), Decimal("25.00")),
        }
        assert results[0].total_debits == results[0].total_credits == Decimal("275.00")


# --- LEDG-026: the endpoint --------------------------------------------------


@pytest.fixture()
def http_env():
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    subject = {"value": OWNER.subject}
    previous_factory = getattr(app.state, "session_factory", None)
    previous_resolver = getattr(app.state, "principal_resolver", None)
    app.state.session_factory = factory
    app.state.principal_resolver = lambda request: AuthenticatedPrincipal(subject["value"])
    previous_delete = core_features_api._delete_identity_user
    core_features_api._delete_identity_user = lambda _uid: None
    try:
        client = TestClient(app, raise_server_exceptions=False)
        created = client.post("/api/v1/businesses", json={"name": "B1 HTTP Co", "currency_code": "EGP"})
        assert created.status_code == 201, created.text
        business_id = created.json()["id"]
        with factory() as session:
            session.add(BusinessMembership(
                business_id=UUID(business_id), user_subject=STAFF.subject,
                role=MembershipRole.STAFF,
            ))
            session.add(BusinessSetting(
                business_id=UUID(business_id), setting_key=LEDGER_ENABLED_KEY,
                setting_value="true",
            ))
            session.commit()
        yield {"client": client, "business_id": business_id, "subject": subject, "factory": factory}
    finally:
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
        core_features_api._delete_identity_user = previous_delete
        engine.dispose()


def _http_invoice(client, base: str, customer_id: str, *, number: str,
                  price: str = "100.00", quantity: str = "2", tax_rate: str = "10") -> dict:
    response = client.post(f"{base}/invoices", json={
        "invoice_number": number, "currency_code": "EGP", "customer_id": customer_id,
        "lines": [{"description": "Service", "quantity": quantity, "unit_price": price}],
        "tax_rate": tax_rate,
    })
    assert response.status_code == 201, response.text
    invoice = response.json()
    issued = client.post(f"{base}/invoices/{invoice['id']}/issue", json={})
    assert issued.status_code == 200, issued.text
    return invoice


def test_later_allocation_endpoint_owner_201_staff_and_loner_403(http_env):
    client = http_env["client"]
    base = f"/api/v1/businesses/{http_env['business_id']}"
    customer = client.post(f"{base}/customers", json={"name": "HTTP Customer"})
    assert customer.status_code == 201, customer.text
    customer_id = customer.json()["id"]
    first = _http_invoice(client, base, customer_id, number="INV-1")
    second = _http_invoice(client, base, customer_id, number="INV-2",
                           price="50.00", quantity="1")
    payment = client.post(f"{base}/payments", json={
        "amount": "150.00", "currency_code": "EGP", "idempotency_key": "b1-http",
        "customer_id": customer_id, "allocations": [{"invoice_id": first["id"], "amount": "100.00"}],
    })
    assert payment.status_code == 201, payment.text
    payment_id = payment.json()["id"]
    url = f"{base}/payments/{payment_id}/allocations"
    body = {"invoice_id": second["id"], "amount": "50.00"}

    http_env["subject"]["value"] = STAFF.subject
    denied = client.post(url, json=body)
    assert denied.status_code == 403, denied.text
    http_env["subject"]["value"] = LONER.subject
    denied = client.post(url, json=body)
    assert denied.status_code == 403, denied.text

    http_env["subject"]["value"] = OWNER.subject
    created = client.post(url, json=body)
    assert created.status_code == 201, created.text
    assert created.json()["payment_id"] == payment_id
    assert created.json()["invoice_id"] == second["id"]
    assert created.json()["amount"] == "50.00"

    with http_env["factory"]() as session:
        entries = _entries(session, UUID(http_env["business_id"]))
        event3 = [e for e in entries if e.source_event.startswith("payment_allocation:")]
        assert len(event3) == 1
        assert _lines_by_code(session, event3[0]) == {
            "1150": (Decimal("50.00"), Decimal("0.00")),
            "1100": (Decimal("0.00"), Decimal("50.00")),
        }


# --- LEDG-027: credit-note tax adjustment ------------------------------------


def test_credit_note_tax_posts_dr2100_from_local_invoice_data(engine):
    with Session(engine) as session:
        business = _workspace(session, "B1 Tax Shop", enabled=True)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Tax Customer")
        # 200.00 net + 20.00 tax = 220.00 total (10% on 2 x 100).
        invoice = _issued_invoice(session, business, customer)
        sales_return = _approved_return(session, business, invoice)
        note = _direct_credit_note(session, business, invoice, customer, sales_return)

        assert credit_note_tax_amount(session, note=note) == Decimal("1.00")
        entry = post_credit_note_issued(session, note=note, actor_subject=OWNER.subject)
        session.commit()

        assert entry is not None
        assert _lines_by_code(session, entry) == {
            "4100": (Decimal("9.00"), Decimal("0.00")),
            "2100": (Decimal("1.00"), Decimal("0.00")),
            "1100": (Decimal("0.00"), Decimal("10.00")),
        }


def test_credit_note_tax_cumulative_across_returns_sums_exactly(engine):
    with Session(engine) as session:
        business = _workspace(session, "B1 Tax Cumulative", enabled=True)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Cumulative Customer")
        # 100.00 net + 14.00 tax = 114.00 total (14%).
        invoice = _issued_invoice(
            session, business, customer, price="100.00", quantity="1", tax_rate="14",
        )
        first_return = _approved_return(session, business, invoice, amount="33.33")
        first_note = _direct_credit_note(session, business, invoice, customer, first_return)
        # The returns are created hours apart in production (one
        # approval at a time); the explicit times make the "earlier
        # note" order deterministic here instead of relying on
        # same-second timestamps.
        first_return.created_at = datetime.now(UTC).replace(
            hour=10, minute=0, second=0, microsecond=0,
        )
        second_return = _approved_return(session, business, invoice, amount="33.33")
        second_note = _direct_credit_note(session, business, invoice, customer, second_return)
        second_return.created_at = datetime.now(UTC).replace(
            hour=11, minute=0, second=0, microsecond=0,
        )
        session.flush()

        # Cumulative rounding: 14 * 33.33 / 100 = 4.67, then
        # 14 * 66.66 / 100 = 9.33, so the second share is 4.66 —
        # the two shares sum to exactly 9.33, no cent lost.
        assert credit_note_tax_amount(session, note=first_note) == Decimal("4.67")
        assert credit_note_tax_amount(session, note=second_note) == Decimal("4.66")
        first_entry = post_credit_note_issued(session, note=first_note, actor_subject=OWNER.subject)
        second_entry = post_credit_note_issued(session, note=second_note, actor_subject=OWNER.subject)
        session.commit()

        assert _lines_by_code(session, first_entry) == {
            "4100": (Decimal("28.66"), Decimal("0.00")),
            "2100": (Decimal("4.67"), Decimal("0.00")),
            "1100": (Decimal("0.00"), Decimal("33.33")),
        }
        assert _lines_by_code(session, second_entry) == {
            "4100": (Decimal("28.67"), Decimal("0.00")),
            "2100": (Decimal("4.66"), Decimal("0.00")),
            "1100": (Decimal("0.00"), Decimal("33.33")),
        }


def test_credit_note_zero_tax_unchanged_and_api_response_carries_tax_amount(engine):
    with Session(engine) as session:
        business = _workspace(session, "B1 Zero Tax Shop", enabled=True)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Zero Tax Customer")
        invoice = create_invoice(
            session, principal=OWNER, business_id=business.id,
            invoice_number="INV-CN-0", currency_code="EGP",
            customer_id=customer.id,
            lines=[{"description": "Item", "quantity": "1", "unit_price": "100.00"}],
            tax_rate=Decimal(0),
        )
        issue_invoice(session, principal=OWNER, business_id=business.id,
                      invoice_id=invoice.id)
        sales_return = _approved_return(session, business, invoice)
        session.commit()

        result = issue_credit_note_for_return(
            business.id, sales_return.id, session=session, principal=OWNER,
        )
        assert result["tax_amount"] == "0.00"
        entries = _entries(session, business.id)
        assert len(entries) == 2  # issue + credit note
        assert _lines_by_code(session, entries[1]) == {
            "4100": (Decimal("10.00"), Decimal("0.00")),
            "1100": (Decimal("0.00"), Decimal("10.00")),
        }


def test_credit_note_api_gate_still_refuses_tax_invoices(engine):
    with Session(engine) as session:
        business = _workspace(session, "B1 Gate Shop", enabled=True)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Gate Customer")
        invoice = _issued_invoice(session, business, customer)
        sales_return = _approved_return(session, business, invoice)
        session.commit()

        # The operational gate stays as-is in this batch (the change
        # is in the ledger path only): a tax-bearing invoice is
        # still refused here. Lifting the gate is a separate
        # manager decision — its message now reads liftable, since
        # the tax allocation is approved and built. (_commit maps
        # the service's WorkflowError to HTTP 422.)
        with pytest.raises(HTTPException, match="deferred until tax allocation is approved") as exc_info:
            issue_credit_note_for_return(
                business.id, sales_return.id, session=session, principal=OWNER,
            )
        assert exc_info.value.status_code == 422
        session.rollback()
        assert len(_entries(session, business.id)) == 1  # the issue only


def test_credit_note_tax_keeps_source_audit_clean(engine):
    with Session(engine) as session:
        business = _workspace(session, "B1 Tax Audit", enabled=True)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Tax Audit Customer")
        invoice = _issued_invoice(session, business, customer)
        sales_return = _approved_return(session, business, invoice)
        note = _direct_credit_note(session, business, invoice, customer, sales_return)
        post_credit_note_issued(session, note=note, actor_subject=OWNER.subject)
        session.commit()

        # The cutover recompute uses the same local helper as the
        # hook, so a tax note reconciles exactly.
        audit = audit_sources(session, business_id=business.id)
        assert audit.clean, audit.discrepancies
        assert audit.credit_notes_checked == 1


def test_credit_note_tax_included_in_opening_balances(engine):
    with Session(engine) as session:
        business = _workspace(session, "B1 Tax Opening", enabled=False)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Tax Opening Customer")
        invoice = _issued_invoice(session, business, customer)
        sales_return = _approved_return(session, business, invoice)
        _direct_credit_note(session, business, invoice, customer, sales_return)
        _set_ledger(session, business, enabled=True)
        session.commit()

        cutover = date.today() + timedelta(days=1)
        results = post_opening_balances(
            session, business_id=business.id, cutover_date=cutover,
            actor_subject=OWNER.subject,
        )
        session.commit()

        # Nothing was held: the invoice (Dr 1100 220 / Cr 4000 200 /
        # Cr 2100 20) and the note (Dr 4100 9 / Dr 2100 1 /
        # Cr 1100 10) net per account — 2100 nets to a 19.00 credit.
        assert len(results) == 1
        assert {
            line.account_code: (line.debit_amount, line.credit_amount)
            for line in results[0].lines
        } == {
            "1100": (Decimal("210.00"), Decimal("0.00")),
            "4000": (Decimal("0.00"), Decimal("200.00")),
            "2100": (Decimal("0.00"), Decimal("19.00")),
            "4100": (Decimal("9.00"), Decimal("0.00")),
        }
        assert results[0].total_debits == results[0].total_credits == Decimal("219.00")
