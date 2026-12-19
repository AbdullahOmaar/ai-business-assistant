"""C1 phase 4 (3A-964): cutover-tool tests.

``app.ledger_cutover`` implements the adopted cutover draft:
a read-only source audit, opening balances posted through the
phase-2 posting service, and the reviewed ``run_cutover``
sequence. These tests pin:

- the audit stays silent on a clean business (every operational
  event posted by the phase-3 hooks) and finds planted
  discrepancies BY SOURCE RECORD: a missing entry, a tampered
  amount, a voided invoice whose entry was never reversed, and a
  posted entry pointing at a nonexistent source record;
- opening balances post ONE entry per currency as of the cutover
  date carrying the net position of pre-cutover activity, make
  the trial balance balance from the opening date, never
  double-post on a re-run, and exclude activity the ledger
  already holds;
- the activation gate is absolute: with ``ledger.enabled`` OFF
  both opening balances and the full cutover are refused and
  nothing is written;
- ``run_cutover`` halts on an audit discrepancy and posts
  nothing;
- businesses are isolated throughout.

All data is synthetic; no business is really activated and no
real cutover is executed — the switch flips happen inside these
test fixtures only.
"""
from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.extended_api import issue_credit_note_for_return
from app.ledger_cutover import (
    AMOUNT_MISMATCH,
    MISSING_ENTRY,
    UNEXPECTED_ENTRY,
    VOID_NOT_REVERSED,
    CutoverAuditError,
    audit_sources,
    post_opening_balances,
    run_cutover,
)
from app.ledger_posting import LedgerNotEnabledError, PostingLine, post_entry
from app.ledger_reports import trial_balance
from app.ledger_settings import LEDGER_ENABLED_KEY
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

OWNER = AuthenticatedPrincipal(subject="cutover-owner")
CUTOVER = date(2026, 12, 1)
D = Decimal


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


def _enable(session: Session, business: Business) -> None:
    session.add(BusinessSetting(
        business_id=business.id, setting_key=LEDGER_ENABLED_KEY,
        setting_value="true",
    ))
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


def _issued_invoice(session: Session, business: Business, customer, *,
                    number: str = "INV-1", currency: str = "EGP",
                    issued_on: date = date(2026, 11, 10)) -> Invoice:
    invoice = create_invoice(
        session, principal=OWNER, business_id=business.id,
        invoice_number=number, currency_code=currency,
        customer_id=customer.id,
        lines=[{"description": "Service", "quantity": "2",
                "unit_price": "100.00"}],
        tax_rate=D("10"),
    )
    issue_invoice(session, principal=OWNER, business_id=business.id,
                  invoice_id=invoice.id)
    # Stamp the record with its November date: the cutover tools
    # read the record's own date, exactly like the hooks do.
    invoice.issue_date = datetime(
        issued_on.year, issued_on.month, issued_on.day, tzinfo=UTC
    )
    session.flush()
    return invoice


def _payment(session: Session, business: Business, customer, invoice, *,
             key: str, received_on: date = date(2026, 11, 12)):
    payment = record_payment(
        session, principal=OWNER, business_id=business.id,
        amount=D("150.00"), currency_code="EGP",
        idempotency_key=key, customer_id=customer.id,
        allocations=[(invoice.id, D("100.00"))],
    )
    payment.received_at = datetime(
        received_on.year, received_on.month, received_on.day, tzinfo=UTC
    )
    session.flush()
    return payment


def _november_history(session: Session, business: Business, customer):
    """Invoice 220.00 EGP (tax 20.00) issued 2026-11-10 + a 150.00
    receipt on 2026-11-12 allocated 100.00 to it."""
    invoice = _issued_invoice(session, business, customer)
    payment = _payment(session, business, customer, invoice, key="nov-receipt")
    session.commit()
    return invoice, payment


# --- source audit ---------------------------------------------------------------


def test_audit_is_silent_on_a_clean_business(engine):
    with Session(engine) as session:
        business = _workspace(session, "Audit Clean Shop", enabled=True)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Clean Customer")
        _november_history(session, business, customer)

        audit = audit_sources(session, business_id=business.id)

        assert audit.clean is True
        assert audit.discrepancies == ()
        assert audit.invoices_checked == 1
        assert audit.payments_checked == 1
        assert audit.credit_notes_checked == 0
        assert audit.historical_records == 0


def test_audit_finds_a_missing_entry_by_source_record(engine):
    with Session(engine) as session:
        business = _workspace(session, "Audit Missing Shop", enabled=False)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Missing Customer")
        # History created while the ledger was OFF: no entries exist.
        invoice, payment = _november_history(session, business, customer)

        audit = audit_sources(session, business_id=business.id)

        assert audit.clean is False
        by_event = {d.source_event: d for d in audit.discrepancies}
        assert by_event[f"invoice_issued:{invoice.id}"].kind == MISSING_ENTRY
        assert by_event[f"invoice_issued:{invoice.id}"].source_id == invoice.id
        assert by_event[f"payment_recorded:{payment.id}"].kind == MISSING_ENTRY
        assert len(audit.discrepancies) == 2


def test_audit_finds_a_tampered_amount(engine):
    with Session(engine) as session:
        business = _workspace(session, "Audit Tamper Shop", enabled=True)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Tamper Customer")
        invoice, _payment_row = _november_history(session, business, customer)
        # Plant: rewrite the posted revenue line 200.00 -> 190.00
        # directly in storage (the posting service would never).
        entry = _entries(session, business.id)[0]
        accounts = {
            account.code: account.id
            for account in session.scalars(select(LedgerAccount).where(
                LedgerAccount.business_id == business.id,
            ))
        }
        line = session.scalars(select(JournalLine).where(
            JournalLine.journal_entry_id == entry.id,
            JournalLine.account_id == accounts["4000"],
        )).one()
        line.credit_amount = D("190.00")
        session.commit()

        audit = audit_sources(session, business_id=business.id)

        assert len(audit.discrepancies) == 1
        discrepancy = audit.discrepancies[0]
        assert discrepancy.kind == AMOUNT_MISMATCH
        assert discrepancy.source_id == invoice.id
        assert "4000" in discrepancy.detail


def test_audit_flags_a_void_that_was_never_reversed(engine):
    with Session(engine) as session:
        business = _workspace(session, "Audit Void Shop", enabled=True)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Void Customer")
        invoice = _issued_invoice(session, business, customer)

        # The proper path first: voiding through the service
        # reverses the entry and the audit stays silent.
        void_invoice(session, principal=OWNER, business_id=business.id,
                     invoice_id=invoice.id, reason="Cutover test void")
        session.commit()
        assert audit_sources(session, business_id=business.id).clean is True

        # Plant: a second invoice voided by direct status rewrite,
        # leaving its posted entry unreversed.
        second = _issued_invoice(session, business, customer, number="INV-2")
        session.commit()
        second.status = "void"
        session.commit()

        audit = audit_sources(session, business_id=business.id)
        assert len(audit.discrepancies) == 1
        assert audit.discrepancies[0].kind == VOID_NOT_REVERSED
        assert audit.discrepancies[0].source_id == second.id


def test_audit_flags_an_entry_pointing_at_a_missing_record(engine):
    with Session(engine) as session:
        business = _workspace(session, "Audit Ghost Shop", enabled=True)
        ghost_id = uuid4()
        post_entry(
            session,
            business_id=business.id,
            lines=[
                PostingLine(account_code="1100", debit_amount=D("10.00")),
                PostingLine(account_code="4000", credit_amount=D("10.00")),
            ],
            entry_date=date(2026, 11, 5),
            currency_code="EGP",
            source_type="invoice",
            source_id=ghost_id,
            source_event=f"invoice_issued:{ghost_id}",
            idempotency_key=f"invoice_issued:{ghost_id}",
            actor_subject="cutover-test",
        )
        session.commit()

        audit = audit_sources(session, business_id=business.id)
        assert len(audit.discrepancies) == 1
        assert audit.discrepancies[0].kind == UNEXPECTED_ENTRY
        assert audit.discrepancies[0].source_event == f"invoice_issued:{ghost_id}"


def test_audit_counts_pre_cutover_records_as_historical(engine):
    with Session(engine) as session:
        business = _workspace(session, "Audit History Shop", enabled=False)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="History Customer")
        _november_history(session, business, customer)

        audit = audit_sources(
            session, business_id=business.id, from_date=CUTOVER
        )

        # November records predate the cutover: they are history
        # for the opening balances, not missing entries.
        assert audit.clean is True
        assert audit.historical_records == 2
        assert audit.invoices_checked == 0
        assert audit.payments_checked == 0


# --- opening balances -------------------------------------------------------------


def test_opening_balances_post_one_entry_per_currency_and_balance(engine):
    with Session(engine) as session:
        business = _workspace(session, "Opening Shop", enabled=False)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Opening Customer")
        _november_history(session, business, customer)
        # A second currency of pre-cutover history.
        _issued_invoice(session, business, customer, number="INV-USD",
                        currency="USD")
        _enable(session, business)
        session.commit()

        openings = post_opening_balances(
            session, business_id=business.id, cutover_date=CUTOVER,
            actor_subject="cutover-test",
        )
        session.commit()

        assert [item.currency_code for item in openings] == ["EGP", "USD"]
        egp = openings[0]
        assert egp.entry_id is not None
        # Net position: Dr cash 150, Dr receivables 220-100=120,
        # Cr unapplied 50, Cr revenue 200, Cr tax 20.
        assert egp.total_debits == D("270.00")
        assert egp.total_credits == D("270.00")
        lines = {line.account_code: (line.debit_amount, line.credit_amount)
                 for line in egp.lines}
        assert lines == {
            "1000": (D("150.00"), D("0.00")),
            "1100": (D("120.00"), D("0.00")),
            "1150": (D("0.00"), D("50.00")),
            "2100": (D("0.00"), D("20.00")),
            "4000": (D("0.00"), D("200.00")),
        }
        entry = session.get(JournalEntry, egp.entry_id)
        assert entry.entry_date == CUTOVER
        assert entry.status == "posted"
        assert entry.source_event == "opening_balance:EGP:2026-12-01"
        assert _lines_by_code(session, entry) == lines

        # The trial balance balances from the opening date, and
        # shows nothing before it.
        at_cutover = trial_balance(session, business_id=business.id, as_of=CUTOVER)
        assert at_cutover.balanced is True
        assert [b.currency_code for b in at_cutover.currencies] == ["EGP", "USD"]
        before = trial_balance(session, business_id=business.id,
                               as_of=date(2026, 11, 30))
        assert before.currencies == ()


def test_opening_balances_rerun_never_double_posts(engine):
    with Session(engine) as session:
        business = _workspace(session, "Opening Rerun Shop", enabled=False)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Rerun Customer")
        _november_history(session, business, customer)
        _enable(session, business)
        session.commit()

        first = post_opening_balances(
            session, business_id=business.id, cutover_date=CUTOVER,
            actor_subject="cutover-test",
        )
        session.commit()
        second = post_opening_balances(
            session, business_id=business.id, cutover_date=CUTOVER,
            actor_subject="cutover-test",
        )
        session.commit()

        assert second[0].entry_id == first[0].entry_id
        openings = [
            entry for entry in _entries(session, business.id)
            if entry.source_type == "opening_balance"
        ]
        assert len(openings) == 1


def test_opening_balances_refuse_while_switch_off(engine):
    with Session(engine) as session:
        business = _workspace(session, "Opening Gated Shop", enabled=False)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Gated Customer")
        _november_history(session, business, customer)

        with pytest.raises(LedgerNotEnabledError):
            post_opening_balances(
                session, business_id=business.id, cutover_date=CUTOVER,
                actor_subject="cutover-test",
            )
        with pytest.raises(LedgerNotEnabledError):
            run_cutover(
                session, business_id=business.id, cutover_date=CUTOVER,
                actor_subject="cutover-test",
            )
        session.rollback()
        assert _entries(session, business.id) == []


def test_opening_balances_skip_activity_the_ledger_already_holds(engine):
    with Session(engine) as session:
        business = _workspace(session, "Opening Held Shop", enabled=True)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Held Customer")
        # The hooks posted the November history already.
        _november_history(session, business, customer)
        entries_before = len(_entries(session, business.id))

        openings = post_opening_balances(
            session, business_id=business.id, cutover_date=CUTOVER,
            actor_subject="cutover-test",
        )
        session.commit()

        # Nothing to open: the position is already in the ledger.
        assert openings[0].entry_id is None
        assert openings[0].lines == ()
        assert len(_entries(session, business.id)) == entries_before
        balance = trial_balance(session, business_id=business.id, as_of=CUTOVER)
        assert balance.balanced is True


def test_credit_note_history_enters_opening_balances(engine):
    with Session(engine) as session:
        business = _workspace(session, "Opening Credit Shop", enabled=False)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Credit Customer")
        invoice = create_invoice(
            session, principal=OWNER, business_id=business.id,
            invoice_number="INV-CN-1", currency_code="EGP",
            customer_id=customer.id,
            lines=[{"description": "Item", "quantity": "1",
                    "unit_price": "100.00"}],
            tax_rate=D(0),
        )
        issue_invoice(session, principal=OWNER, business_id=business.id,
                      invoice_id=invoice.id)
        invoice.issue_date = datetime(2026, 11, 10, tzinfo=UTC)
        sales_return = SalesReturn(
            business_id=business.id, invoice_id=invoice.id, status="approved",
            reason="Customer return", total=D("10.00"),
        )
        session.add(sales_return)
        session.flush()
        line = session.scalars(select(InvoiceLine).where(
            InvoiceLine.invoice_id == invoice.id,
        )).one()
        session.add(SalesReturnLine(
            business_id=business.id, sales_return_id=sales_return.id,
            invoice_line_id=line.id, quantity=D("0.100"), amount=D("10.00"),
        ))
        session.flush()
        issue_credit_note_for_return(
            business.id, sales_return.id, session=session, principal=OWNER,
        )
        note = session.scalars(select(CreditNote).where(
            CreditNote.sales_return_id == sales_return.id,
        )).one()
        note.created_at = datetime(2026, 11, 15, tzinfo=UTC)
        _enable(session, business)
        session.commit()

        openings = post_opening_balances(
            session, business_id=business.id, cutover_date=CUTOVER,
            actor_subject="cutover-test",
        )
        session.commit()

        lines = {line.account_code: (line.debit_amount, line.credit_amount)
                 for line in openings[0].lines}
        # Invoice Dr 1100 100 / Cr 4000 100, then the note
        # Dr 4100 10 / Cr 1100 10 -> receivables net Dr 90.
        assert lines == {
            "1100": (D("90.00"), D("0.00")),
            "4000": (D("0.00"), D("100.00")),
            "4100": (D("10.00"), D("0.00")),
        }
        assert openings[0].total_debits == D("100.00")


# --- run_cutover ------------------------------------------------------------------


def test_run_cutover_completes_and_reports(engine):
    with Session(engine) as session:
        business = _workspace(session, "Cutover Shop", enabled=False)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Cutover Customer")
        _november_history(session, business, customer)
        _enable(session, business)
        session.commit()

        report = run_cutover(
            session, business_id=business.id, cutover_date=CUTOVER,
            actor_subject="cutover-test",
        )
        session.commit()

        assert report.audit.clean is True
        assert report.audit.historical_records == 2
        assert len(report.opening_balances) == 1
        assert report.opening_balances[0].entry_id is not None
        assert report.trial_balance.balanced is True
        assert report.trial_balance.as_of == CUTOVER


def test_run_cutover_halts_on_a_discrepancy_and_posts_nothing(engine):
    with Session(engine) as session:
        business = _workspace(session, "Cutover Halt Shop", enabled=True)
        customer = create_customer(session, principal=OWNER,
                                   business_id=business.id, name="Halt Customer")
        _november_history(session, business, customer)
        # Post-cutover activity with a planted tamper: a December
        # invoice whose posted revenue line was rewritten.
        december = _issued_invoice(
            session, business, customer, number="INV-DEC",
            issued_on=date(2026, 12, 5),
        )
        session.commit()
        entry = session.scalars(select(JournalEntry).where(
            JournalEntry.business_id == business.id,
            JournalEntry.source_event == f"invoice_issued:{december.id}",
        )).one()
        accounts = {
            account.code: account.id
            for account in session.scalars(select(LedgerAccount).where(
                LedgerAccount.business_id == business.id,
            ))
        }
        line = session.scalars(select(JournalLine).where(
            JournalLine.journal_entry_id == entry.id,
            JournalLine.account_id == accounts["4000"],
        )).one()
        line.credit_amount = D("190.00")
        session.commit()
        entries_before = len(_entries(session, business.id))

        with pytest.raises(CutoverAuditError) as caught:
            run_cutover(
                session, business_id=business.id, cutover_date=CUTOVER,
                actor_subject="cutover-test",
            )
        session.rollback()

        assert caught.value.audit.clean is False
        assert caught.value.audit.discrepancies[0].kind == AMOUNT_MISMATCH
        # Nothing was posted by the halted run.
        assert len(_entries(session, business.id)) == entries_before
        assert [
            entry for entry in _entries(session, business.id)
            if entry.source_type == "opening_balance"
        ] == []


def test_cutover_tools_are_isolated_per_business(engine):
    with Session(engine) as session:
        first = _workspace(session, "Cutover First Shop", enabled=False)
        second = _workspace(session, "Cutover Second Shop", enabled=False)
        first_customer = create_customer(session, principal=OWNER,
                                         business_id=first.id, name="First Customer")
        second_customer = create_customer(session, principal=OWNER,
                                          business_id=second.id, name="Second Customer")
        _november_history(session, first, first_customer)
        _november_history(session, second, second_customer)
        _enable(session, first)
        session.commit()

        openings = post_opening_balances(
            session, business_id=first.id, cutover_date=CUTOVER,
            actor_subject="cutover-test",
        )
        session.commit()

        assert openings[0].entry_id is not None
        assert _entries(session, second.id) == []
        # The second business is untouched and still gated OFF.
        with pytest.raises(LedgerNotEnabledError):
            post_opening_balances(
                session, business_id=second.id, cutover_date=CUTOVER,
                actor_subject="cutover-test",
            )
        session.rollback()
        # Audits do not cross businesses either.
        assert audit_sources(session, business_id=first.id).invoices_checked == 1
        second_audit = audit_sources(session, business_id=second.id)
        assert {d.kind for d in second_audit.discrepancies} == {MISSING_ENTRY}
