"""Ledger reports (C1 phase 4, 3A-964): the per-currency trial balance.

The trial balance is the ledger's read surface for verification
(design section 7 step 10 / section 8: "Trial-balance equality by
business and currency"). It is a pure read: this module never
writes, never posts and never touches the ``ledger.enabled``
switch — a business whose ledger is OFF simply has no counted
activity and reports empty.

Shape and rules:

- PER CURRENCY (adopted decision 5: the ledger is
  transaction-currency, there are no exchange rates and no
  cross-currency netting). Every currency with counted activity
  gets its own block with its own totals and its own ``balanced``
  flag; the report-level ``balanced`` is the conjunction.
- Counted entries are the POSTED ones. An entry that was later
  reversed keeps the status ``reversed`` while its reversal entry
  is ``posted``; counting both statuses is what makes a reversed
  pair net to zero naturally, exactly as if neither had been
  corrected away. Drafts never count, and voided drafts never
  count.
- ``as_of`` (optional) counts only entries dated on or before it
  (``entry_date <= as_of``).
- Only accounts with at least one counted line in the currency
  appear, ordered by account code.
- ``balance`` is debit-positive: ``total_debits - total_credits``
  (a credit-normal account therefore shows a negative balance when
  it holds its usual credit). The convention is arithmetic, not
  presentational: the balances of a balanced currency sum to zero.
- An imbalance is SURFACED, never hidden: if a currency's total
  debits differ from its total credits (only possible when rows
  were written outside the posting service), ``balanced`` is
  False for that currency and for the report.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import JournalEntry, JournalLine, LedgerAccount

ZERO = Decimal("0.00")

# Posted activity: a reversed original and its posted reversal are
# both counted so the pair nets to zero (see the module docstring).
COUNTED_STATUSES = ("posted", "reversed")


@dataclass(frozen=True)
class TrialBalanceAccount:
    """One account's counted totals inside one currency."""

    account_code: str
    account_name: str
    account_type: str
    normal_balance: str
    total_debits: Decimal
    total_credits: Decimal
    balance: Decimal  # debit-positive: total_debits - total_credits


@dataclass(frozen=True)
class CurrencyTrialBalance:
    """The trial balance of one currency: per-account totals plus
    the currency totals and their explicit equality flag."""

    currency_code: str
    accounts: tuple[TrialBalanceAccount, ...]
    total_debits: Decimal
    total_credits: Decimal
    balanced: bool


@dataclass(frozen=True)
class TrialBalance:
    """The per-currency trial balance of one business."""

    business_id: UUID
    as_of: date | None
    currencies: tuple[CurrencyTrialBalance, ...]

    @property
    def balanced(self) -> bool:
        """True when every reported currency balances (an empty
        report is vacuously balanced)."""
        return all(block.balanced for block in self.currencies)


def _money(value: object) -> Decimal:
    """Coerce an aggregate result to an exact two-place Decimal."""
    return Decimal(str(value)).quantize(ZERO)


def trial_balance(
    session: Session, *, business_id: UUID, as_of: date | None = None
) -> TrialBalance:
    """Compute the per-currency trial balance for one business.

    Read-only. Counts posted activity only (posted + reversed
    entries; see the module docstring), optionally limited to
    entries dated on or before ``as_of``.
    """
    conditions = [
        JournalEntry.business_id == business_id,
        JournalEntry.status.in_(COUNTED_STATUSES),
    ]
    if as_of is not None:
        conditions.append(JournalEntry.entry_date <= as_of)
    rows = session.execute(
        select(
            JournalEntry.currency_code,
            LedgerAccount.code,
            LedgerAccount.name,
            LedgerAccount.account_type,
            LedgerAccount.normal_balance,
            func.sum(JournalLine.debit_amount),
            func.sum(JournalLine.credit_amount),
        )
        .join(JournalLine, JournalLine.journal_entry_id == JournalEntry.id)
        .join(LedgerAccount, LedgerAccount.id == JournalLine.account_id)
        .where(*conditions)
        .group_by(
            JournalEntry.currency_code,
            LedgerAccount.code,
            LedgerAccount.name,
            LedgerAccount.account_type,
            LedgerAccount.normal_balance,
        )
        .order_by(JournalEntry.currency_code, LedgerAccount.code)
    ).all()

    by_currency: dict[str, list[TrialBalanceAccount]] = {}
    for currency, code, name, account_type, normal, debits, credits in rows:
        total_debits = _money(debits)
        total_credits = _money(credits)
        by_currency.setdefault(currency, []).append(
            TrialBalanceAccount(
                account_code=code,
                account_name=name,
                account_type=account_type,
                normal_balance=normal,
                total_debits=total_debits,
                total_credits=total_credits,
                balance=total_debits - total_credits,
            )
        )

    blocks: list[CurrencyTrialBalance] = []
    for currency in sorted(by_currency):
        accounts = tuple(by_currency[currency])
        total_debits = sum((a.total_debits for a in accounts), ZERO)
        total_credits = sum((a.total_credits for a in accounts), ZERO)
        blocks.append(
            CurrencyTrialBalance(
                currency_code=currency,
                accounts=accounts,
                total_debits=total_debits,
                total_credits=total_credits,
                balanced=total_debits == total_credits,
            )
        )
    return TrialBalance(
        business_id=business_id, as_of=as_of, currencies=tuple(blocks)
    )
