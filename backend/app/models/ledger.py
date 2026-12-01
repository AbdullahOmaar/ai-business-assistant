"""Double-entry general ledger schema (C1 phase 1, 3A-964).

Implements section 2 of ``docs/ACCOUNTING_LEDGER_DESIGN.md`` exactly:
three tables — ``ledger_accounts``, ``journal_entries`` and
``journal_lines`` — and nothing else. Phase 1 is schema only: there
is NO posting service, NO event hook and NO read API in this slice,
so no row can be created through the application yet. The posting
service (phase 2) is the only future writer and must enforce the
balance invariant inside its transaction; the constraints below
enforce everything a row-level rule can express (one-sided lines,
nonnegative amounts, same-business references, idempotency keys).

Build-fixed points where the adopted drafts left a value domain
open (each is also recorded in the phase-1 PR body):

- ``account_type`` includes ``contra_revenue`` as a sixth type: the
  design lists five types in section 2 but its own section 3 names
  Contra-revenue as a category, and the adopted chart template
  (``c1-drafts/c1-chart-of-accounts.md``) types account 4100 as
  contra-revenue.
- ``journal_entries.status`` is fixed to draft / posted / reversed /
  void — the four states the design's invariants reference.
- ``currency_policy`` has a single value, ``transaction``: decision
  5 of the adopted C1 decisions is a transaction-currency ledger
  with a per-currency trial balance (no FX rates, no reporting
  currency). The drafts define the field but not its value domain.
- There is deliberately NO posting-disabled flag on accounts: the
  drafts define none. Accounts 2000/5000 stay in the template with
  posting disabled as a *behaviour*; which mechanism enforces that
  (a flag or a posting-service rule) is a phase-2 decision.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.models.base import Base

#: Account types: the five from design section 2 plus contra_revenue
#: (design section 3 + the adopted chart template's 4100).
ACCOUNT_TYPES = (
    "asset",
    "liability",
    "equity",
    "revenue",
    "expense",
    "contra_revenue",
)

NORMAL_BALANCES = ("debit", "credit")

#: Single build-fixed value from adopted decision 5 (see module docstring).
CURRENCY_POLICIES = ("transaction",)

#: The four entry states the design's invariants reference.
JOURNAL_ENTRY_STATUSES = ("draft", "posted", "reversed", "void")


class LedgerAccount(Base):
    """One chart-of-accounts row, scoped to a single business."""

    __tablename__ = "ledger_accounts"
    __table_args__ = (
        UniqueConstraint(
            "business_id", "code", name="uq_ledger_accounts_business_code"
        ),
        # Composite key target so journal lines can force the account
        # into the same business as the entry they belong to.
        UniqueConstraint("id", "business_id", name="uq_ledger_accounts_id_business"),
        CheckConstraint(
            "account_type IN ('asset', 'liability', 'equity', 'revenue',"
            " 'expense', 'contra_revenue')",
            name="ck_ledger_accounts_type",
        ),
        CheckConstraint(
            "normal_balance IN ('debit', 'credit')",
            name="ck_ledger_accounts_normal_balance",
        ),
        CheckConstraint(
            "currency_policy IN ('transaction')",
            name="ck_ledger_accounts_currency_policy",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    business_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    account_type: Mapped[str] = mapped_column(String(24), nullable=False)
    normal_balance: Mapped[str] = mapped_column(String(16), nullable=False)
    currency_policy: Mapped[str] = mapped_column(
        String(32), nullable=False, default="transaction"
    )
    # Deactivation is preferred to deletion (design section 2); codes
    # and types become immutable after first use — enforced by the
    # future posting service, since phase 1 has no writer at all.
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class JournalEntry(Base):
    """Journal entry header; its lines live in ``journal_lines``."""

    __tablename__ = "journal_entries"
    __table_args__ = (
        UniqueConstraint(
            "business_id", "entry_number", name="uq_journal_entries_business_number"
        ),
        # Composite key target so journal lines and reversals can
        # force the entry into the same business.
        UniqueConstraint("id", "business_id", name="uq_journal_entries_id_business"),
        # A source business event is posted at most once (design
        # invariant 3). NULL source events (manual drafts) never
        # collide on PostgreSQL or SQLite unique indexes.
        UniqueConstraint(
            "business_id", "source_event", name="uq_journal_entries_business_source_event"
        ),
        UniqueConstraint(
            "business_id",
            "idempotency_key",
            name="uq_journal_entries_business_idempotency_key",
        ),
        CheckConstraint(
            "status IN ('draft', 'posted', 'reversed', 'void')",
            name="ck_journal_entries_status",
        ),
        ForeignKeyConstraint(
            ["reversal_of_entry_id", "business_id"],
            ["journal_entries.id", "journal_entries.business_id"],
            name="fk_journal_entries_reversal_business",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    business_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    entry_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    entry_date: Mapped[date] = mapped_column(Date, nullable=False)
    currency_code: Mapped[str] = mapped_column(String(3), nullable=False)
    source_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    source_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    source_event: Mapped[str | None] = mapped_column(String(255), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_by_subject: Mapped[str | None] = mapped_column(String(255), nullable=True)
    posted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    reversal_of_entry_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class JournalLine(Base):
    """One debit OR credit line of a journal entry (never both)."""

    __tablename__ = "journal_lines"
    __table_args__ = (
        ForeignKeyConstraint(
            ["journal_entry_id", "business_id"],
            ["journal_entries.id", "journal_entries.business_id"],
            name="fk_journal_lines_entry_business",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["account_id", "business_id"],
            ["ledger_accounts.id", "ledger_accounts.business_id"],
            name="fk_journal_lines_account_business",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "journal_entry_id", "line_number", name="uq_journal_lines_entry_line_number"
        ),
        CheckConstraint(
            "debit_amount >= 0 AND credit_amount >= 0",
            name="ck_journal_lines_amounts_nonnegative",
        ),
        # Exactly one side greater than zero; the other must be zero
        # (design section 2). The cross-line balance sum cannot be a
        # row CHECK — the phase-2 posting service enforces it in its
        # transaction, as the design prescribes.
        CheckConstraint(
            "(debit_amount > 0 AND credit_amount = 0)"
            " OR (debit_amount = 0 AND credit_amount > 0)",
            name="ck_journal_lines_one_side",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    business_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    journal_entry_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    account_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    # Fixed-precision decimal, never float (design invariant 5);
    # Numeric(14, 2) matches the codebase's money columns.
    debit_amount: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal(0)
    )
    credit_amount: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal(0)
    )
    currency_code: Mapped[str] = mapped_column(String(3), nullable=False)
    # Optional reference to the source record's own line (for example
    # an invoice line). Polymorphic by design, so no FK target.
    source_line_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    memo: Mapped[str | None] = mapped_column(String(500), nullable=True)


class LedgerPeriodLock(Base):
    """One locked accounting period (Wave B batch 2, LEDG-028).

    A lock freezes a calendar month for one business: while the row
    exists, the posting guard (``app.ledger_posting``) refuses any
    posting — and any reversal — dated inside the period, so a
    reviewed trial balance can never be rewritten by a late entry.
    Unlocking DELETES the row (the lock and unlock audit events
    carry the history); re-locking inserts a fresh row. A period is
    identified by its first day (``period_start``) — a plain Date,
    so no ``YYYY-MM`` string is ever parsed at the database layer.
    """

    __tablename__ = "ledger_period_locks"
    __table_args__ = (
        UniqueConstraint(
            "business_id", "period_start",
            name="uq_ledger_period_locks_business_period",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    business_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    # First day of the locked calendar month (e.g. 2026-11-01).
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    locked_by_subject: Mapped[str | None] = mapped_column(String(255), nullable=True)
    locked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
