"""C1 phase 3 (3A-964): ledger event-hook tests.

The five adopted events of ``c1-drafts/c1-posting-policy.md`` are
wired into the operational mutation points (``services`` for
invoice issue / void / payment record, ``extended_returns_api``
for credit-note issuance) and post through the phase-2 posting
service. These tests drive the real operational services and
assert the exact journal entries:

- invoice issued: Dr 1100 total / Cr 4000 (total - tax) / Cr 2100
  tax exactly as stored on the invoice;
- receipt recorded: Dr 1000 for the FULL amount / Cr 1100 for the
  allocated portion / Cr 1150 for the unallocated remainder, once;
- later allocation: Dr 1150 / Cr 1100 for the newly allocated
  amount only (Wave B batch 1, LEDG-026: the operational
  mutation point is ``services.allocate_payment`` behind
  ``POST /payments/{payment_id}/allocations``);
- credit note issued: Dr 4100 (net) + Dr 2100 (tax, computed
  locally from the invoice) / Cr 1100 — returns are never
  netted against revenue (4000);
- invoice voided: the posted issue entry is reversed, linked.

The owner's simplicity principle is the hard gate: with
``ledger.enabled`` OFF (the default) every hook is a silent
no-op — operations succeed and zero journal rows exist. With it
ON, a posting failure rolls the source operation back (no silent
event loss). Replays never double-post, currencies follow the
source transaction, and entries stay inside their business.
"""
from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.extended_api import issue_credit_note_for_return
from app.ledger_hooks import post_invoice_issued, post_receipt_allocation
from app.ledger_posting import LedgerError
from app.ledger_settings import LEDGER_ENABLED_KEY
from app.ledger_template import seed_chart_of_accounts
from app.models import (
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
    create_customer,
    create_invoice,
    issue_invoice,
    record_payment,
    void_invoice,
)

OWNER = AuthenticatedPrincipal(subject="hooks-owner")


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


# --- event 1: invoice issued -------------------------------------------------


def test_invoice_issued_posts_exact_entry_with_tax(engine):
    with Session(engine) as session:
        business = _workspace(session, "Hooks Tax Shop", enabled=True)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Taxed Customer")
        invoice = _issued_invoice(session, business, customer)
        session.commit()

        assert invoice.total == Decimal("220.00")
        assert invoice.tax_total == Decimal("20.00")
        entries = _entries(session, business.id)
        assert len(entries) == 1
        entry = entries[0]
        assert entry.status == "posted"
        assert entry.currency_code == "EGP"
        assert entry.source_event == f"invoice_issued:{invoice.id}"
        assert _lines_by_code(session, entry) == {
            "1100": (Decimal("220.00"), Decimal("0.00")),
            "4000": (Decimal("0.00"), Decimal("200.00")),
            "2100": (Decimal("0.00"), Decimal("20.00")),
        }


def test_invoice_issued_without_tax_posts_two_lines(engine):
    with Session(engine) as session:
        business = _workspace(session, "Hooks Plain Shop", enabled=True)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Plain Customer")
        _issued_invoice(session, business, customer, tax_rate="0")
        session.commit()

        entries = _entries(session, business.id)
        assert len(entries) == 1
        assert _lines_by_code(session, entries[0]) == {
            "1100": (Decimal("200.00"), Decimal("0.00")),
            "4000": (Decimal("0.00"), Decimal("200.00")),
        }


def test_invoice_issued_hook_replay_posts_once(engine):
    with Session(engine) as session:
        business = _workspace(session, "Hooks Replay Shop", enabled=True)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Replay Customer")
        invoice = _issued_invoice(session, business, customer)
        # A duplicated event delivery replays the hook: the posting
        # service returns the existing entry instead of a second one.
        replayed = post_invoice_issued(session, invoice=invoice,
                                       actor_subject=OWNER.subject)
        session.commit()
        entries = _entries(session, business.id)
        assert len(entries) == 1
        assert replayed.id == entries[0].id


def test_invoice_currency_follows_the_invoice(engine):
    with Session(engine) as session:
        business = _workspace(session, "Hooks USD Shop", enabled=True)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="USD Customer")
        _issued_invoice(session, business, customer, currency="USD")
        session.commit()
        entries = _entries(session, business.id)
        assert len(entries) == 1
        assert entries[0].currency_code == "USD"


# --- event 2: receipt recorded ------------------------------------------------


def test_receipt_partial_allocation_splits_unapplied_remainder(engine):
    with Session(engine) as session:
        business = _workspace(session, "Hooks Receipt Shop", enabled=True)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Paying Customer")
        invoice = _issued_invoice(session, business, customer)
        payment = record_payment(
            session, principal=OWNER, business_id=business.id,
            amount=Decimal("150.00"), currency_code="EGP",
            idempotency_key="receipt-1", customer_id=customer.id,
            allocations=[(invoice.id, Decimal("100.00"))],
        )
        session.commit()

        entries = _entries(session, business.id)
        # One entry for the issue, one for the receipt.
        assert len(entries) == 2
        receipt = entries[1]
        assert receipt.source_event == f"payment_recorded:{payment.id}"
        assert _lines_by_code(session, receipt) == {
            "1000": (Decimal("150.00"), Decimal("0.00")),
            "1100": (Decimal("0.00"), Decimal("100.00")),
            "1150": (Decimal("0.00"), Decimal("50.00")),
        }


def test_receipt_full_allocation_and_operational_replay_posts_once(engine):
    with Session(engine) as session:
        business = _workspace(session, "Hooks Full Receipt", enabled=True)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Full Customer")
        invoice = _issued_invoice(session, business, customer)
        record_payment(
            session, principal=OWNER, business_id=business.id,
            amount=Decimal("220.00"), currency_code="EGP",
            idempotency_key="receipt-full", customer_id=customer.id,
            allocations=[(invoice.id, Decimal("220.00"))],
        )
        session.commit()
        # Operational idempotent replay of the same payment request:
        # returns the existing payment and must not re-fire the hook.
        record_payment(
            session, principal=OWNER, business_id=business.id,
            amount=Decimal("220.00"), currency_code="EGP",
            idempotency_key="receipt-full", customer_id=customer.id,
            allocations=[(invoice.id, Decimal("220.00"))],
        )
        session.commit()

        entries = _entries(session, business.id)
        assert len(entries) == 2
        receipt = entries[1]
        assert _lines_by_code(session, receipt) == {
            "1000": (Decimal("220.00"), Decimal("0.00")),
            "1100": (Decimal("0.00"), Decimal("220.00")),
        }


# --- event 3: later allocation of an unapplied receipt ------------------------


def test_later_allocation_hook_posts_newly_allocated_only_and_replays_once(engine):
    with Session(engine) as session:
        business = _workspace(session, "Hooks Alloc Shop", enabled=True)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Alloc Customer")
        invoice = _issued_invoice(session, business, customer)
        # Allocations are unique per (payment, invoice), so the
        # later allocation targets a second invoice of the same
        # customer, funded by the receipt's unapplied remainder.
        second_invoice = _issued_invoice(
            session, business, customer, number="INV-2",
            price="50.00", quantity="1", tax_rate="10",
        )
        payment = record_payment(
            session, principal=OWNER, business_id=business.id,
            amount=Decimal("150.00"), currency_code="EGP",
            idempotency_key="alloc-source", customer_id=customer.id,
            allocations=[(invoice.id, Decimal("100.00"))],
        )
        session.flush()
        # The future allocation workflow's mutation: a new allocation
        # row against the previously unapplied remainder.
        allocation = PaymentAllocation(
            business_id=business.id, payment_id=payment.id,
            invoice_id=second_invoice.id, amount=Decimal("50.00"),
        )
        session.add(allocation)
        session.flush()

        first = post_receipt_allocation(
            session, payment=payment, allocation=allocation,
            invoice=second_invoice, actor_subject=OWNER.subject,
        )
        second = post_receipt_allocation(
            session, payment=payment, allocation=allocation,
            invoice=second_invoice, actor_subject=OWNER.subject,
        )
        session.commit()

        assert first.id == second.id
        entries = _entries(session, business.id)
        assert len(entries) == 4  # two issues + receipt + allocation
        assert _lines_by_code(session, first) == {
            "1150": (Decimal("50.00"), Decimal("0.00")),
            "1100": (Decimal("0.00"), Decimal("50.00")),
        }


def test_later_allocation_hook_refuses_a_changed_amount_loudly(engine):
    with Session(engine) as session:
        business = _workspace(session, "Hooks Alloc Delta", enabled=True)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Delta Customer")
        invoice = _issued_invoice(session, business, customer)
        payment = record_payment(
            session, principal=OWNER, business_id=business.id,
            amount=Decimal("150.00"), currency_code="EGP",
            idempotency_key="alloc-delta", customer_id=customer.id,
            allocations=[],
        )
        session.flush()
        allocation = PaymentAllocation(
            business_id=business.id, payment_id=payment.id,
            invoice_id=invoice.id, amount=Decimal("50.00"),
        )
        session.add(allocation)
        session.flush()
        post_receipt_allocation(
            session, payment=payment, allocation=allocation,
            invoice=invoice, actor_subject=OWNER.subject,
        )
        session.flush()
        # An amount increase on the same row must NOT be swallowed
        # by the idempotent replay: the delta needs its own event.
        allocation.amount = Decimal("70.00")
        session.flush()
        with pytest.raises(LedgerError, match="changed after"):
            post_receipt_allocation(
                session, payment=payment, allocation=allocation,
                invoice=invoice, actor_subject=OWNER.subject,
            )
        session.rollback()


def test_later_allocation_hook_rejects_customer_mismatch(engine):
    with Session(engine) as session:
        business = _workspace(session, "Hooks Alloc Guard", enabled=True)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Right Customer")
        other = create_customer(session, principal=OWNER,
                                business_id=business.id, name="Wrong Customer")
        invoice = _issued_invoice(session, business, other)
        payment = record_payment(
            session, principal=OWNER, business_id=business.id,
            amount=Decimal("50.00"), currency_code="EGP",
            idempotency_key="alloc-guard", customer_id=customer.id,
            allocations=[],
        )
        session.flush()
        allocation = PaymentAllocation(
            business_id=business.id, payment_id=payment.id,
            invoice_id=invoice.id, amount=Decimal("50.00"),
        )
        session.add(allocation)
        session.flush()
        with pytest.raises(LedgerError, match="customer"):
            post_receipt_allocation(
                session, payment=payment, allocation=allocation,
                invoice=invoice, actor_subject=OWNER.subject,
            )
        session.rollback()


# --- event 4: credit note issued ----------------------------------------------


def _approved_return(session: Session, business: Business, invoice: Invoice):
    sales_return = SalesReturn(
        business_id=business.id, invoice_id=invoice.id, status="approved",
        reason="Customer return", total=Decimal("10.00"),
    )
    session.add(sales_return)
    session.flush()
    line = session.scalars(select(InvoiceLine).where(
        InvoiceLine.invoice_id == invoice.id,
    )).one()
    session.add(SalesReturnLine(
        business_id=business.id, sales_return_id=sales_return.id,
        invoice_line_id=line.id, quantity=Decimal("0.100"),
        amount=Decimal("10.00"),
    ))
    session.flush()
    return sales_return


def test_credit_note_posts_contra_revenue_never_revenue(engine):
    with Session(engine) as session:
        business = _workspace(session, "Hooks Credit Shop", enabled=True)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Credit Customer")
        # Zero-tax invoice (the operational credit-note flow refuses
        # tax-bearing invoices today); the approved return below
        # carries a 10.00 amount against the 100.00 line.
        invoice = create_invoice(
            session, principal=OWNER, business_id=business.id,
            invoice_number="INV-CN-1", currency_code="EGP",
            customer_id=customer.id,
            lines=[{"description": "Item", "quantity": "1",
                    "unit_price": "100.00"}],
            tax_rate=Decimal(0),
        )
        issue_invoice(session, principal=OWNER, business_id=business.id,
                      invoice_id=invoice.id)
        sales_return = _approved_return(session, business, invoice)
        session.commit()

        result = issue_credit_note_for_return(
            business.id, sales_return.id, session=session, principal=OWNER,
        )
        note = session.scalars(select(CreditNote).where(
            CreditNote.sales_return_id == sales_return.id,
        )).one()
        assert result["id"] == str(note.id)
        # Replay: the endpoint returns the existing note and the
        # hook does not fire again.
        issue_credit_note_for_return(
            business.id, sales_return.id, session=session, principal=OWNER,
        )

        entries = _entries(session, business.id)
        assert len(entries) == 2  # issue + credit note
        credit = entries[1]
        assert credit.source_event == f"credit_note_issued:{note.id}"
        lines = _lines_by_code(session, credit)
        assert lines == {
            "4100": (Decimal("10.00"), Decimal("0.00")),
            "1100": (Decimal("0.00"), Decimal("10.00")),
        }
        assert "4000" not in lines


# --- event 5: invoice voided ----------------------------------------------------


def test_void_of_issued_invoice_reverses_the_posted_entry(engine):
    with Session(engine) as session:
        business = _workspace(session, "Hooks Void Shop", enabled=True)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Void Customer")
        invoice = _issued_invoice(session, business, customer)
        session.commit()

        void_invoice(session, principal=OWNER, business_id=business.id,
                     invoice_id=invoice.id, reason="Wrong total")
        session.commit()

        entries = _entries(session, business.id)
        assert len(entries) == 2
        original, reversal = entries
        assert original.status == "reversed"
        assert reversal.status == "posted"
        assert reversal.reversal_of_entry_id == original.id
        assert _lines_by_code(session, reversal) == {
            "1100": (Decimal("0.00"), Decimal("220.00")),
            "4000": (Decimal("200.00"), Decimal("0.00")),
            "2100": (Decimal("20.00"), Decimal("0.00")),
        }


def test_void_of_draft_invoice_posts_nothing(engine):
    with Session(engine) as session:
        business = _workspace(session, "Hooks Draft Void", enabled=True)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Draft Customer")
        invoice = _draft_invoice(session, business, customer)
        session.commit()
        void_invoice(session, principal=OWNER, business_id=business.id,
                     invoice_id=invoice.id, reason="Draft test void")
        session.commit()
        assert _entries(session, business.id) == []


# --- the OFF gate, failure atomicity, isolation ---------------------------------


def test_all_hooks_are_silent_noops_when_ledger_off(engine):
    with Session(engine) as session:
        business = _workspace(session, "Hooks Off Shop", enabled=False)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Off Customer")
        invoice = _issued_invoice(session, business, customer)
        record_payment(
            session, principal=OWNER, business_id=business.id,
            amount=Decimal("220.00"), currency_code="EGP",
            idempotency_key="off-pay", customer_id=customer.id,
            allocations=[(invoice.id, Decimal("220.00"))],
        )
        other = _issued_invoice(session, business, customer, number="INV-2")
        void_invoice(session, principal=OWNER, business_id=business.id,
                     invoice_id=other.id, reason="Off-gate test void")
        session.commit()

        assert _entries(session, business.id) == []
        # Not even the chart was seeded: zero ledger footprint.
        assert session.scalars(select(LedgerAccount).where(
            LedgerAccount.business_id == business.id,
        )).all() == []


def test_posting_failure_rolls_back_the_source_operation(engine):
    with Session(engine) as session:
        business = _workspace(session, "Hooks Atomic Shop", enabled=True)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Atomic Customer")
        invoice = _draft_invoice(session, business, customer)
        session.commit()
        # Break the chart: deactivating the revenue account makes
        # the posting service refuse the issue entry.
        seed_chart_of_accounts(session, business_id=business.id)
        revenue = session.scalars(select(LedgerAccount).where(
            LedgerAccount.business_id == business.id,
            LedgerAccount.code == "4000",
        )).one()
        revenue.is_active = False
        session.commit()

        with pytest.raises(LedgerError):
            issue_invoice(session, principal=OWNER, business_id=business.id,
                          invoice_id=invoice.id)
        session.rollback()
        session.refresh(invoice)
        # The issue itself rolled back with the failed posting:
        # the event was not silently lost, the invoice is a draft.
        assert invoice.status == "draft"
        assert _entries(session, business.id) == []


def test_entries_stay_inside_their_business(engine):
    with Session(engine) as session:
        first = _workspace(session, "Hooks Iso A", enabled=True)
        second = _workspace(session, "Hooks Iso B", enabled=True)
        customer_a = create_customer(session, principal=OWNER,
                                     business_id=first.id, name="A Customer")
        customer_b = create_customer(session, principal=OWNER,
                                     business_id=second.id, name="B Customer")
        _issued_invoice(session, first, customer_a, price="100.00")
        _issued_invoice(session, second, customer_b, price="300.00",
                        quantity="1", tax_rate="0")
        session.commit()

        entries_a = _entries(session, first.id)
        entries_b = _entries(session, second.id)
        assert len(entries_a) == 1
        assert len(entries_b) == 1
        # Numbering is per business: both are entry #1.
        assert entries_a[0].entry_number == 1
        assert entries_b[0].entry_number == 1
        assert _lines_by_code(session, entries_a[0])["1100"][0] == Decimal("220.00")
        assert _lines_by_code(session, entries_b[0])["1100"][0] == Decimal("300.00")
