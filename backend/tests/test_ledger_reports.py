"""C1 phase 4 (3A-964): per-currency trial balance tests.

``app.ledger_reports.trial_balance`` is the ledger's read surface
for verification (design section 7 step 10 / section 8). These
tests pin its contract:

- totals are computed PER CURRENCY with no cross-currency mixing
  (adopted decision 5);
- only posted activity counts: drafts never count, and a reversed
  entry plus its reversal (both counted) net to zero naturally;
- ``as_of`` limits the report to entries dated on or before it;
- a currency whose stored lines do not balance (rows written
  outside the posting service) is flagged ``balanced is False`` —
  the imbalance is surfaced, never hidden;
- businesses are isolated: another business's entries never leak
  into a report.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.ledger_posting import (
    PostingLine,
    create_draft_entry,
    post_entry,
    reverse_entry,
)
from app.ledger_reports import trial_balance
from app.ledger_settings import LEDGER_ENABLED_KEY
from app.ledger_template import seed_chart_of_accounts
from app.models import (
    Base,
    Business,
    BusinessSetting,
    JournalEntry,
    JournalLine,
    LedgerAccount,
)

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


def _workspace(session: Session, name: str) -> Business:
    business = Business(name=name, currency_code="EGP")
    session.add(business)
    session.flush()
    session.add(BusinessSetting(
        business_id=business.id, setting_key=LEDGER_ENABLED_KEY,
        setting_value="true",
    ))
    session.flush()
    return business


def _post(session: Session, business: Business, *, currency: str,
          day: date, lines: list[PostingLine], event: str) -> JournalEntry:
    return post_entry(
        session,
        business_id=business.id,
        lines=lines,
        entry_date=day,
        currency_code=currency,
        source_type="test",
        source_event=event,
        idempotency_key=event,
        actor_subject="reports-test",
    )


def _block(balance, currency: str):
    return next(b for b in balance.currencies if b.currency_code == currency)


def _account(block, code: str):
    return next(a for a in block.accounts if a.account_code == code)


def _seed_multi_currency(session: Session, business: Business) -> None:
    # EGP: an invoice-shaped entry and a receipt-shaped entry.
    _post(session, business, currency="EGP", day=date(2026, 11, 5), event="egp-1",
          lines=[
              PostingLine(account_code="1100", debit_amount=D("220.00")),
              PostingLine(account_code="4000", credit_amount=D("200.00")),
              PostingLine(account_code="2100", credit_amount=D("20.00")),
          ])
    _post(session, business, currency="EGP", day=date(2026, 11, 6), event="egp-2",
          lines=[
              PostingLine(account_code="1000", debit_amount=D("150.00")),
              PostingLine(account_code="1100", credit_amount=D("100.00")),
              PostingLine(account_code="1150", credit_amount=D("50.00")),
          ])
    # USD: a separate invoice-shaped entry.
    _post(session, business, currency="USD", day=date(2026, 11, 5), event="usd-1",
          lines=[
              PostingLine(account_code="1100", debit_amount=D("50.00")),
              PostingLine(account_code="4000", credit_amount=D("50.00")),
          ])
    session.commit()


def test_trial_balance_is_per_currency_with_exact_totals(engine):
    with Session(engine) as session:
        business = _workspace(session, "TB Multi Shop")
        _seed_multi_currency(session, business)

        balance = trial_balance(session, business_id=business.id)

        assert [b.currency_code for b in balance.currencies] == ["EGP", "USD"]
        assert balance.balanced is True

        egp = _block(balance, "EGP")
        assert egp.total_debits == D("370.00")
        assert egp.total_credits == D("370.00")
        assert egp.balanced is True
        receivables = _account(egp, "1100")
        assert receivables.total_debits == D("220.00")
        assert receivables.total_credits == D("100.00")
        # Balance is debit-positive (see the module docstring).
        assert receivables.balance == D("120.00")
        assert _account(egp, "1000").balance == D("150.00")
        assert _account(egp, "1150").balance == D("-50.00")
        assert _account(egp, "4000").balance == D("-200.00")
        assert _account(egp, "2100").balance == D("-20.00")
        # The balances of a balanced currency sum to zero.
        assert sum(a.balance for a in egp.accounts) == D("0.00")

        usd = _block(balance, "USD")
        assert usd.total_debits == D("50.00")
        assert usd.total_credits == D("50.00")
        # Per-currency separation: the USD receivables balance is
        # its own, untouched by the EGP activity on the same code.
        assert _account(usd, "1100").balance == D("50.00")
        assert [a.account_code for a in usd.accounts] == ["1100", "4000"]


def test_drafts_never_count(engine):
    with Session(engine) as session:
        business = _workspace(session, "TB Draft Shop")
        _seed_multi_currency(session, business)
        create_draft_entry(
            session,
            business_id=business.id,
            lines=[
                PostingLine(account_code="1100", debit_amount=D("999.00")),
                PostingLine(account_code="4000", credit_amount=D("999.00")),
            ],
            entry_date=date(2026, 11, 7),
            currency_code="EGP",
            source_type="test",
            source_event="egp-draft",
            idempotency_key="egp-draft",
            actor_subject="reports-test",
        )
        session.commit()

        balance = trial_balance(session, business_id=business.id)
        egp = _block(balance, "EGP")
        assert egp.total_debits == D("370.00")
        assert _account(egp, "1100").total_debits == D("220.00")


def test_reversed_pair_nets_to_zero(engine):
    with Session(engine) as session:
        business = _workspace(session, "TB Reversal Shop")
        original = _post(
            session, business, currency="EGP", day=date(2026, 11, 5),
            event="egp-rev",
            lines=[
                PostingLine(account_code="1100", debit_amount=D("220.00")),
                PostingLine(account_code="4000", credit_amount=D("200.00")),
                PostingLine(account_code="2100", credit_amount=D("20.00")),
            ],
        )
        session.commit()
        reverse_entry(
            session, business_id=business.id, entry_id=original.id,
            entry_date=date(2026, 11, 20), actor_subject="reports-test",
        )
        session.commit()

        balance = trial_balance(session, business_id=business.id)
        egp = _block(balance, "EGP")
        # Both the reversed original and its reversal are counted,
        # so every account nets to zero while the totals show the
        # full two-sided activity.
        assert egp.total_debits == D("440.00")
        assert egp.total_credits == D("440.00")
        assert egp.balanced is True
        for account in egp.accounts:
            assert account.balance == D("0.00")


def test_as_of_excludes_later_entries(engine):
    with Session(engine) as session:
        business = _workspace(session, "TB AsOf Shop")
        _seed_multi_currency(session, business)
        _post(session, business, currency="EGP", day=date(2026, 12, 5),
              event="egp-dec",
              lines=[
                  PostingLine(account_code="1100", debit_amount=D("70.00")),
                  PostingLine(account_code="4000", credit_amount=D("70.00")),
              ])
        session.commit()

        november = trial_balance(
            session, business_id=business.id, as_of=date(2026, 11, 30)
        )
        assert _block(november, "EGP").total_debits == D("370.00")

        everything = trial_balance(session, business_id=business.id)
        assert _block(everything, "EGP").total_debits == D("440.00")
        assert everything.as_of is None
        assert november.as_of == date(2026, 11, 30)


def test_unbalanced_stored_data_is_flagged_not_hidden(engine):
    with Session(engine) as session:
        business = _workspace(session, "TB Broken Shop")
        seed_chart_of_accounts(session, business_id=business.id)
        accounts = {
            account.code: account
            for account in session.scalars(select(LedgerAccount).where(
                LedgerAccount.business_id == business.id,
            ))
        }
        # Rows written OUTSIDE the posting service (which would
        # never accept an unbalanced entry): Dr 100 / Cr 80.
        entry = JournalEntry(
            business_id=business.id, entry_number=1, status="posted",
            entry_date=date(2026, 11, 5), currency_code="EGP",
            source_type="test", created_by_subject="reports-test",
        )
        session.add(entry)
        session.flush()
        session.add_all([
            JournalLine(
                journal_entry_id=entry.id, business_id=business.id,
                account_id=accounts["1100"].id, line_number=1,
                debit_amount=D("100.00"), credit_amount=D("0.00"),
                currency_code="EGP",
            ),
            JournalLine(
                journal_entry_id=entry.id, business_id=business.id,
                account_id=accounts["4000"].id, line_number=2,
                debit_amount=D("0.00"), credit_amount=D("80.00"),
                currency_code="EGP",
            ),
        ])
        session.commit()

        balance = trial_balance(session, business_id=business.id)
        egp = _block(balance, "EGP")
        assert egp.total_debits == D("100.00")
        assert egp.total_credits == D("80.00")
        assert egp.balanced is False
        assert balance.balanced is False


def test_empty_business_reports_no_currencies_and_balanced(engine):
    with Session(engine) as session:
        business = _workspace(session, "TB Empty Shop")
        balance = trial_balance(session, business_id=business.id)
        assert balance.currencies == ()
        assert balance.balanced is True


def test_cross_business_isolation(engine):
    with Session(engine) as session:
        first = _workspace(session, "TB First Shop")
        second = _workspace(session, "TB Second Shop")
        _seed_multi_currency(session, first)
        _post(session, second, currency="EGP", day=date(2026, 11, 5),
              event="other-1",
              lines=[
                  PostingLine(account_code="1100", debit_amount=D("7.00")),
                  PostingLine(account_code="4000", credit_amount=D("7.00")),
              ])
        session.commit()

        first_balance = trial_balance(session, business_id=first.id)
        assert _block(first_balance, "EGP").total_debits == D("370.00")
        second_balance = trial_balance(session, business_id=second.id)
        assert [b.currency_code for b in second_balance.currencies] == ["EGP"]
        assert _block(second_balance, "EGP").total_debits == D("7.00")
