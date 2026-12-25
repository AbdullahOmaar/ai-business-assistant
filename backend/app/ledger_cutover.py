"""Ledger cutover tools (C1 phase 4, 3A-964).

Implements the adopted cutover draft (``c1-drafts/c1-cutover-plan.md``,
from design section 7) as a service module plus the CLI in
``scripts/run_ledger_cutover.py``. There are deliberately NO API
routes: the drafts specify none, and a cutover is a reviewed,
operator-run procedure, not an in-app surface.

The three tools:

1. ``audit_sources`` — a READ-ONLY reconciliation of the
   operational records (issued invoices, payments, credit notes,
   later allocations) against what the ledger holds, reporting
   every discrepancy by source record. The expected entry for
   each record is recomputed from the record itself with the
   exact posting map of ``app.ledger_hooks`` and compared
   against the entry stored under the record's deterministic
   ``source_event``.
2. ``post_opening_balances`` — posts ONE opening journal entry per
   currency, dated the cutover date, carrying the net per-account
   position implied by all pre-cutover operational activity that
   the ledger does not already hold. It goes through the phase-2
   posting service under the deterministic source event /
   idempotency key ``opening_balance:<currency>:<cutover date>``,
   so re-running it returns the existing entry instead of
   double-posting (and a re-run whose underlying data changed
   fails loudly with ``LedgerConflictError`` instead of silently
   posting a second, different opening).
3. ``run_cutover`` — the reviewed sequence: gate check, source
   audit (records dated before the cutover are history and are
   covered by the opening balances, so only records dated on or
   after the cutover must already reconcile), HALT on any
   discrepancy (cutover plan step 7: an unexplained difference
   stops progress — nothing is posted), opening balances, then
   the trial balance at the cutover date.

Activation gate (absolute): everything here is built and tested on
synthetic data only. No business is activated by this module and
no real cutover is executed by shipping it. ``post_opening_balances``
and ``run_cutover`` refuse with ``LedgerNotEnabledError`` while the
business's ``ledger.enabled`` switch is OFF — checked up front,
before any computation, so the tools never even replay an existing
opening entry for a disabled business. Posting itself additionally
stays gated inside the posting service.

Dates: a record's date is the same date its hook uses for the
entry date — ``issue_date`` for an invoice (falling back to
``created_at``), ``received_at`` for a payment, ``created_at``
for a credit note. "Pre-cutover" means that date is strictly
before the cutover date (the owner's decision: the cutover date
is the first day of a new month, fixed with the reviewer at the
real cutover; it is a tool parameter, never hard-coded).

Opening-balance derivation: every pre-cutover event contributes
exactly the lines its hook would have posted, aggregated per
currency and netted per account — so the aggregate balances by
construction (each event balances) and no equity plug is needed
or invented. Records the ledger already holds (a counted entry
exists under their source event — e.g. a business that ran with
the switch ON before the cutover) are excluded, so the opening
entry can never double-count held activity. Voided invoices
contribute nothing: an issued-then-voided invoice and its
reversal cancel out.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ledger_hooks import (
    CASH,
    RECEIVABLES,
    SALES_RETURNS,
    SALES_REVENUE,
    TAX_PAYABLE,
    UNAPPLIED_RECEIPTS,
    credit_note_tax_amount,
)
from app.ledger_posting import (
    LedgerError,
    LedgerNotEnabledError,
    PostingLine,
    post_entry,
)
from app.ledger_reports import COUNTED_STATUSES, TrialBalance, trial_balance
from app.ledger_settings import ledger_enabled
from app.models import (
    CreditNote,
    Invoice,
    JournalEntry,
    JournalLine,
    LedgerAccount,
    Payment,
    PaymentAllocation,
)

ZERO = Decimal("0.00")

# Discrepancy kinds reported by the source audit.
MISSING_ENTRY = "missing_entry"
ENTRY_NOT_POSTED = "entry_not_posted"
ENTRY_REVERSED = "entry_reversed"
AMOUNT_MISMATCH = "amount_mismatch"
CURRENCY_MISMATCH = "currency_mismatch"
VOID_NOT_REVERSED = "void_not_reversed"
UNEXPECTED_ENTRY = "unexpected_entry"

OPENING_BALANCE_SOURCE_TYPE = "opening_balance"

# Operational source-event prefixes the audit knows how to resolve
# back to a source record.
_EVENT_TABLES = {
    "invoice_issued": "invoice",
    "payment_recorded": "payment",
    "credit_note_issued": "credit_note",
    "payment_allocation": "payment_allocation",
}


# --- source audit ------------------------------------------------------------


@dataclass(frozen=True)
class AuditDiscrepancy:
    """One mismatch between an operational record and the ledger,
    identified by its source record."""

    kind: str
    source_type: str  # invoice | payment | credit_note | journal_entry
    source_id: UUID | None
    source_event: str | None
    currency_code: str | None
    detail: str


@dataclass(frozen=True)
class SourceAudit:
    """The read-only reconciliation result for one business."""

    business_id: UUID
    from_date: date | None
    invoices_checked: int
    payments_checked: int
    credit_notes_checked: int
    historical_records: int  # pre-from_date records covered by opening balances
    discrepancies: tuple[AuditDiscrepancy, ...]
    allocations_checked: int = 0  # later allocations with a held event-3 entry

    @property
    def clean(self) -> bool:
        return not self.discrepancies


def _invoice_date(invoice: Invoice) -> date:
    stamp = invoice.issue_date or invoice.created_at
    return stamp.date()


def _expected_invoice_lines(invoice: Invoice) -> dict[str, tuple[Decimal, Decimal]] | None:
    """The posting map of hook event 1, recomputed from the record.
    None when the hook posts nothing (a zero-total invoice)."""
    total = Decimal(str(invoice.total))
    if total <= ZERO:
        return None
    tax = Decimal(str(invoice.tax_total or ZERO))
    expected = {
        RECEIVABLES: (total, ZERO),
        SALES_REVENUE: (ZERO, total - tax),
    }
    if tax > ZERO:
        expected[TAX_PAYABLE] = (ZERO, tax)
    return expected


def _expected_payment_lines(
    payment: Payment, allocated: Decimal
) -> dict[str, tuple[Decimal, Decimal]]:
    """The posting map of hook event 2, recomputed from the record
    and its allocations."""
    amount = Decimal(str(payment.amount))
    expected = {CASH: (amount, ZERO)}
    if allocated > ZERO:
        expected[RECEIVABLES] = (ZERO, allocated)
    remainder = amount - allocated
    if remainder > ZERO:
        expected[UNAPPLIED_RECEIPTS] = (ZERO, remainder)
    return expected


def _expected_credit_note_lines(
    session: Session, note: CreditNote
) -> dict[str, tuple[Decimal, Decimal]]:
    """The posting map of hook event 4, recomputed from the record
    and its invoice — the tax component is the same local helper
    the hook uses, so the audit and the hook can never disagree."""
    total = Decimal(str(note.total))
    tax = credit_note_tax_amount(session, note=note)
    expected = {SALES_RETURNS: (total - tax, ZERO), RECEIVABLES: (ZERO, total)}
    if tax > ZERO:
        expected[TAX_PAYABLE] = (tax, ZERO)
    return expected


def _later_allocated_amounts(
    session: Session, *, business_id: UUID
) -> tuple[dict[UUID, Decimal], set[UUID]]:
    """Per-payment totals already covered by their own event-3
    entries, plus the set of allocation ids that hold one.

    A later allocation posts its own entry (Dr 1150 / Cr 1100),
    so the event-2 expectation for a payment must count only
    the allocations made AT RECORD time — a later allocation is
    a different event, not part of the receipt's split. The
    at-record amount is the payment's total allocations minus
    the amounts of the allocations that hold an event-3 entry.

    Allocations created while the ledger was OFF hold no entry
    and are treated as at-record here: the audit cannot tell
    them apart from record-time allocations. That is a real
    discrepancy, not a false flag — if the ledger is ON at audit
    time, the payment's stored event-2 entry (at-record split)
    no longer matches the total allocations and the audit reports
    the amount mismatch, which is exactly the missing allocation
    event. The opening balances treat them the same way.
    """
    held: set[UUID] = set()
    for entry in session.scalars(
        select(JournalEntry).where(
            JournalEntry.business_id == business_id,
            JournalEntry.status.in_(COUNTED_STATUSES),
            JournalEntry.source_event.like("payment_allocation:%"),
        )
    ):
        try:
            held.add(UUID((entry.source_event or "").split(":", 1)[1]))
        except (ValueError, IndexError):
            continue
    totals: dict[UUID, Decimal] = {}
    for allocation in session.scalars(
        select(PaymentAllocation).where(PaymentAllocation.business_id == business_id)
    ):
        if allocation.id in held:
            totals[allocation.payment_id] = (
                totals.get(allocation.payment_id, ZERO)
                + Decimal(str(allocation.amount))
            )
    return totals, held


def _entry_lines_by_code(
    session: Session, entry: JournalEntry
) -> dict[str, tuple[Decimal, Decimal]]:
    accounts = {
        account.id: account.code
        for account in session.scalars(
            select(LedgerAccount).where(LedgerAccount.business_id == entry.business_id)
        )
    }
    totals: dict[str, list[Decimal]] = {}
    for line in session.scalars(
        select(JournalLine).where(JournalLine.journal_entry_id == entry.id)
    ):
        bucket = totals.setdefault(accounts[line.account_id], [ZERO, ZERO])
        bucket[0] += Decimal(str(line.debit_amount))
        bucket[1] += Decimal(str(line.credit_amount))
    return {code: (pair[0], pair[1]) for code, pair in totals.items()}


def _find_entry(
    session: Session, *, business_id: UUID, source_event: str
) -> JournalEntry | None:
    return session.scalar(
        select(JournalEntry).where(
            JournalEntry.business_id == business_id,
            JournalEntry.source_event == source_event,
        )
    )


def _check_expected_entry(
    session: Session,
    *,
    business_id: UUID,
    source_type: str,
    source_id: UUID,
    source_event: str,
    currency_code: str,
    expected: dict[str, tuple[Decimal, Decimal]],
    discrepancies: list[AuditDiscrepancy],
) -> None:
    """Compare one record's expected entry against the stored one."""
    entry = _find_entry(session, business_id=business_id, source_event=source_event)
    if entry is None:
        discrepancies.append(
            AuditDiscrepancy(
                kind=MISSING_ENTRY,
                source_type=source_type,
                source_id=source_id,
                source_event=source_event,
                currency_code=currency_code,
                detail="No journal entry is stored for this source record.",
            )
        )
        return
    if entry.status in ("draft", "void"):
        discrepancies.append(
            AuditDiscrepancy(
                kind=ENTRY_NOT_POSTED,
                source_type=source_type,
                source_id=source_id,
                source_event=source_event,
                currency_code=currency_code,
                detail=f"The stored entry is {entry.status}, not posted.",
            )
        )
        return
    if entry.status == "reversed":
        discrepancies.append(
            AuditDiscrepancy(
                kind=ENTRY_REVERSED,
                source_type=source_type,
                source_id=source_id,
                source_event=source_event,
                currency_code=currency_code,
                detail="The stored entry was reversed but the source record is live.",
            )
        )
        return
    if entry.currency_code != currency_code:
        discrepancies.append(
            AuditDiscrepancy(
                kind=CURRENCY_MISMATCH,
                source_type=source_type,
                source_id=source_id,
                source_event=source_event,
                currency_code=currency_code,
                detail=(
                    f"Entry currency is {entry.currency_code}, "
                    f"source record currency is {currency_code}."
                ),
            )
        )
    actual = _entry_lines_by_code(session, entry)
    if actual != expected:
        parts = []
        for code in sorted(set(expected) | set(actual)):
            want = expected.get(code, (ZERO, ZERO))
            held = actual.get(code, (ZERO, ZERO))
            if want != held:
                parts.append(
                    f"account {code}: expected Dr {want[0]} / Cr {want[1]}, "
                    f"ledger holds Dr {held[0]} / Cr {held[1]}"
                )
        discrepancies.append(
            AuditDiscrepancy(
                kind=AMOUNT_MISMATCH,
                source_type=source_type,
                source_id=source_id,
                source_event=source_event,
                currency_code=currency_code,
                detail="; ".join(parts),
            )
        )


def _check_unexpected_entries(
    session: Session, *, business_id: UUID, discrepancies: list[AuditDiscrepancy]
) -> None:
    """Posted entries pointing at operational source events must
    resolve to a live source record of this business."""
    tables = {
        "invoice": Invoice,
        "payment": Payment,
        "credit_note": CreditNote,
        "payment_allocation": PaymentAllocation,
    }
    entries = session.scalars(
        select(JournalEntry).where(
            JournalEntry.business_id == business_id,
            JournalEntry.status.in_(COUNTED_STATUSES),
            JournalEntry.source_event.is_not(None),
        )
    )
    for entry in entries:
        prefix, _, raw = (entry.source_event or "").partition(":")
        source_type = _EVENT_TABLES.get(prefix)
        if source_type is None:
            continue  # not an operational event (e.g. opening balances)
        try:
            source_id = UUID(raw)
        except ValueError:
            source_id = None
        record = None
        if source_id is not None:
            record = session.scalar(
                select(tables[source_type]).where(
                    tables[source_type].id == source_id,
                    tables[source_type].business_id == business_id,
                )
            )
        if record is None:
            discrepancies.append(
                AuditDiscrepancy(
                    kind=UNEXPECTED_ENTRY,
                    source_type="journal_entry",
                    source_id=entry.id,
                    source_event=entry.source_event,
                    currency_code=entry.currency_code,
                    detail="A posted entry references a source record that does not exist.",
                )
            )
        elif source_type == "invoice" and record.status == "draft":
            discrepancies.append(
                AuditDiscrepancy(
                    kind=UNEXPECTED_ENTRY,
                    source_type="journal_entry",
                    source_id=entry.id,
                    source_event=entry.source_event,
                    currency_code=entry.currency_code,
                    detail="A posted entry exists for an invoice that was never issued.",
                )
            )


def audit_sources(
    session: Session, *, business_id: UUID, from_date: date | None = None
) -> SourceAudit:
    """Reconcile the operational records of one business against
    the ledger. READ-ONLY: this function never writes.

    Without ``from_date`` every postable record is expected to have
    its entry (the strict reconciliation). With ``from_date`` (the
    cutover date), records dated before it are historical — they
    are counted in ``historical_records`` and covered by the
    opening balances instead of being expected to hold entries —
    while records dated on or after it are checked strictly. The
    void check and the unexpected-entry scan always apply in full:
    a voided invoice whose entry was never reversed, or a posted
    entry pointing at a missing record, is wrong at any date.
    """
    discrepancies: list[AuditDiscrepancy] = []
    invoices_checked = 0
    payments_checked = 0
    credit_notes_checked = 0
    historical = 0

    allocations_by_payment: dict[UUID, Decimal] = {}
    for allocation in session.scalars(
        select(PaymentAllocation).where(PaymentAllocation.business_id == business_id)
    ):
        allocations_by_payment[allocation.payment_id] = (
            allocations_by_payment.get(allocation.payment_id, ZERO)
            + Decimal(str(allocation.amount))
        )
    # Later allocations hold their own event-3 entries; the
    # payment's event-2 expectation counts at-record allocations
    # only (LEDG-026).
    later_amounts, held_allocations = _later_allocated_amounts(
        session, business_id=business_id
    )

    for invoice in session.scalars(
        select(Invoice).where(Invoice.business_id == business_id)
    ):
        if invoice.status == "issued":
            expected = _expected_invoice_lines(invoice)
            if expected is None:
                continue  # the hook posts nothing for a zero-total invoice
            if from_date is not None and _invoice_date(invoice) < from_date:
                historical += 1
                continue
            invoices_checked += 1
            _check_expected_entry(
                session,
                business_id=business_id,
                source_type="invoice",
                source_id=invoice.id,
                source_event=f"invoice_issued:{invoice.id}",
                currency_code=invoice.currency_code,
                expected=expected,
                discrepancies=discrepancies,
            )
        elif invoice.status == "void" and invoice.issue_date is not None:
            # Was issued, then voided: its entry must be reversed.
            entry = _find_entry(
                session,
                business_id=business_id,
                source_event=f"invoice_issued:{invoice.id}",
            )
            if entry is not None and entry.status == "posted":
                discrepancies.append(
                    AuditDiscrepancy(
                        kind=VOID_NOT_REVERSED,
                        source_type="invoice",
                        source_id=invoice.id,
                        source_event=f"invoice_issued:{invoice.id}",
                        currency_code=invoice.currency_code,
                        detail="The invoice was voided but its entry was never reversed.",
                    )
                )

    for payment in session.scalars(
        select(Payment).where(Payment.business_id == business_id)
    ):
        if from_date is not None and payment.received_at.date() < from_date:
            historical += 1
            continue
        payments_checked += 1
        _check_expected_entry(
            session,
            business_id=business_id,
            source_type="payment",
            source_id=payment.id,
            source_event=f"payment_recorded:{payment.id}",
            currency_code=payment.currency_code,
            expected=_expected_payment_lines(
                payment,
                allocations_by_payment.get(payment.id, ZERO)
                - later_amounts.get(payment.id, ZERO),
            ),
            discrepancies=discrepancies,
        )

    for note in session.scalars(
        select(CreditNote).where(CreditNote.business_id == business_id)
    ):
        if from_date is not None and note.created_at.date() < from_date:
            historical += 1
            continue
        credit_notes_checked += 1
        _check_expected_entry(
            session,
            business_id=business_id,
            source_type="credit_note",
            source_id=note.id,
            source_event=f"credit_note_issued:{note.id}",
            currency_code=note.currency_code,
            expected=_expected_credit_note_lines(session, note),
            discrepancies=discrepancies,
        )

    # Later allocations (LEDG-026): each allocation that holds an
    # event-3 entry is checked against its own posting map
    # (Dr 1150 / Cr 1100 for the allocation amount). Allocations
    # without an entry (ledger was OFF when they were made) are
    # not checked here — the payment's event-2 expectation above
    # already flags the missing amount (see _later_allocated_amounts).
    allocations_checked = 0
    for allocation in session.scalars(
        select(PaymentAllocation).where(PaymentAllocation.business_id == business_id)
    ):
        if allocation.id not in held_allocations:
            continue
        payment = session.scalar(
            select(Payment).where(
                Payment.id == allocation.payment_id,
                Payment.business_id == business_id,
            )
        )
        if payment is None:
            continue  # the unexpected-entry scan reports the orphan entry
        alloc_date = (
            allocation.created_at.date()
            if allocation.created_at is not None
            else payment.received_at.date()
        )
        if from_date is not None and alloc_date < from_date:
            historical += 1
            continue
        allocations_checked += 1
        _check_expected_entry(
            session,
            business_id=business_id,
            source_type="payment_allocation",
            source_id=allocation.id,
            source_event=f"payment_allocation:{allocation.id}",
            currency_code=payment.currency_code,
            expected={
                UNAPPLIED_RECEIPTS: (Decimal(str(allocation.amount)), ZERO),
                RECEIVABLES: (ZERO, Decimal(str(allocation.amount))),
            },
            discrepancies=discrepancies,
        )

    _check_unexpected_entries(
        session, business_id=business_id, discrepancies=discrepancies
    )
    return SourceAudit(
        business_id=business_id,
        from_date=from_date,
        invoices_checked=invoices_checked,
        payments_checked=payments_checked,
        credit_notes_checked=credit_notes_checked,
        allocations_checked=allocations_checked,
        historical_records=historical,
        discrepancies=tuple(discrepancies),
    )


# --- opening balances ----------------------------------------------------------


@dataclass(frozen=True)
class OpeningBalanceLine:
    account_code: str
    debit_amount: Decimal
    credit_amount: Decimal


@dataclass(frozen=True)
class OpeningBalance:
    """One currency's opening entry (or the proof none was needed)."""

    currency_code: str
    entry_id: UUID | None  # None when no entry was needed
    entry_number: int | None
    lines: tuple[OpeningBalanceLine, ...]
    total_debits: Decimal
    total_credits: Decimal


def _has_counted_entry(session: Session, *, business_id: UUID, source_event: str) -> bool:
    entry = _find_entry(session, business_id=business_id, source_event=source_event)
    return entry is not None and entry.status in COUNTED_STATUSES


def _opening_nets(
    session: Session, *, business_id: UUID, cutover_date: date
) -> dict[str, dict[str, Decimal]]:
    """Net per-account positions (debit-positive) per currency,
    from pre-cutover operational activity the ledger does not
    already hold."""
    nets: dict[str, dict[str, Decimal]] = {}

    def add(currency: str, code: str, *, debit: Decimal = ZERO, credit: Decimal = ZERO) -> None:
        per_account = nets.setdefault(currency, {})
        per_account[code] = per_account.get(code, ZERO) + debit - credit

    allocations_by_payment: dict[UUID, Decimal] = {}
    for allocation in session.scalars(
        select(PaymentAllocation).where(PaymentAllocation.business_id == business_id)
    ):
        allocations_by_payment[allocation.payment_id] = (
            allocations_by_payment.get(allocation.payment_id, ZERO)
            + Decimal(str(allocation.amount))
        )
    # Later allocations hold their own event-3 entries; the
    # payment's opening split counts at-record allocations only
    # (LEDG-026) — the held later allocations are already in the
    # trial balance, the unheld pre-cutover ones get their own
    # block below.
    later_amounts, held_allocations = _later_allocated_amounts(
        session, business_id=business_id
    )

    for invoice in session.scalars(
        select(Invoice).where(
            Invoice.business_id == business_id,
            Invoice.status == "issued",
        )
    ):
        if _invoice_date(invoice) >= cutover_date:
            continue
        # Register the currency even when every record in it turns
        # out to be held already: the report then shows the
        # explicit "no entry needed" row for that currency.
        nets.setdefault(invoice.currency_code, {})
        if _has_counted_entry(
            session,
            business_id=business_id,
            source_event=f"invoice_issued:{invoice.id}",
        ):
            continue
        total = Decimal(str(invoice.total))
        if total <= ZERO:
            continue
        tax = Decimal(str(invoice.tax_total or ZERO))
        add(invoice.currency_code, RECEIVABLES, debit=total)
        add(invoice.currency_code, SALES_REVENUE, credit=total - tax)
        if tax > ZERO:
            add(invoice.currency_code, TAX_PAYABLE, credit=tax)

    for payment in session.scalars(
        select(Payment).where(Payment.business_id == business_id)
    ):
        if payment.received_at.date() >= cutover_date:
            continue
        nets.setdefault(payment.currency_code, {})
        if _has_counted_entry(
            session,
            business_id=business_id,
            source_event=f"payment_recorded:{payment.id}",
        ):
            continue
        amount = Decimal(str(payment.amount))
        allocated = allocations_by_payment.get(
            payment.id, ZERO
        ) - later_amounts.get(payment.id, ZERO)
        add(payment.currency_code, CASH, debit=amount)
        if allocated > ZERO:
            add(payment.currency_code, RECEIVABLES, credit=allocated)
        remainder = amount - allocated
        if remainder > ZERO:
            add(payment.currency_code, UNAPPLIED_RECEIPTS, credit=remainder)

    # Pre-cutover later allocations whose event-3 entry is NOT
    # held (the ledger was OFF when they were made) AND whose
    # payment's event-2 entry IS held: their split (Dr 1150 /
    # Cr 1100) belongs in the opening balances, or the opening
    # position would overstate unapplied receipts and understate
    # receivables by the allocation amount. A later allocation is
    # one created in a transaction AFTER the payment's own:
    # at-record allocations share the payment's received_at
    # (record_payment creates them together), so a strictly
    # greater created_at proves it is later; same-timestamp rows
    # are at-record. Held ones are already in the trial balance
    # through their entry; allocations whose payment's event-2 is
    # NOT held are already covered by the payment block above (it
    # counts total allocations), so they are skipped here —
    # adding them again would double-count.
    for payment in session.scalars(
        select(Payment).where(Payment.business_id == business_id)
    ):
        if payment.received_at.date() >= cutover_date:
            continue
        if not _has_counted_entry(
            session,
            business_id=business_id,
            source_event=f"payment_recorded:{payment.id}",
        ):
            continue
        for allocation in session.scalars(
            select(PaymentAllocation).where(
                PaymentAllocation.business_id == business_id,
                PaymentAllocation.payment_id == payment.id,
            )
        ):
            if allocation.id in held_allocations:
                continue
            if (
                allocation.created_at is None
                or payment.received_at is None
                or allocation.created_at <= payment.received_at
            ):
                continue  # at-record (or unprovable): not a later allocation
            if allocation.created_at.date() >= cutover_date:
                continue
            nets.setdefault(payment.currency_code, {})
            add(
                payment.currency_code,
                UNAPPLIED_RECEIPTS,
                debit=Decimal(str(allocation.amount)),
            )
            add(
                payment.currency_code,
                RECEIVABLES,
                credit=Decimal(str(allocation.amount)),
            )

    for note in session.scalars(
        select(CreditNote).where(CreditNote.business_id == business_id)
    ):
        if note.created_at.date() >= cutover_date:
            continue
        nets.setdefault(note.currency_code, {})
        if _has_counted_entry(
            session,
            business_id=business_id,
            source_event=f"credit_note_issued:{note.id}",
        ):
            continue
        total = Decimal(str(note.total))
        tax = credit_note_tax_amount(session, note=note)
        add(note.currency_code, SALES_RETURNS, debit=total - tax)
        if tax > ZERO:
            add(note.currency_code, TAX_PAYABLE, debit=tax)
        add(note.currency_code, RECEIVABLES, credit=total)

    return nets


def post_opening_balances(
    session: Session,
    *,
    business_id: UUID,
    cutover_date: date,
    actor_subject: str | None = None,
) -> tuple[OpeningBalance, ...]:
    """Post ONE opening journal entry per currency as of
    ``cutover_date`` (see the module docstring for the derivation).

    Refuses with ``LedgerNotEnabledError`` while the business's
    ``ledger.enabled`` switch is OFF. Flush-only like the posting
    service: the caller owns the transaction. Re-running with
    unchanged data returns the existing entries; re-running after
    the underlying data changed raises ``LedgerConflictError``
    from the posting service instead of double-posting.
    """
    if not ledger_enabled(session, business_id=business_id):
        raise LedgerNotEnabledError(
            "The ledger is not enabled for this business "
            "(ledger.enabled is OFF); opening balances are refused."
        )
    nets = _opening_nets(session, business_id=business_id, cutover_date=cutover_date)
    results: list[OpeningBalance] = []
    for currency in sorted(nets):
        lines: list[PostingLine] = []
        opening_lines: list[OpeningBalanceLine] = []
        for code in sorted(nets[currency]):
            net = nets[currency][code]
            if net > ZERO:
                lines.append(PostingLine(account_code=code, debit_amount=net))
                opening_lines.append(OpeningBalanceLine(code, net, ZERO))
            elif net < ZERO:
                lines.append(PostingLine(account_code=code, credit_amount=-net))
                opening_lines.append(OpeningBalanceLine(code, ZERO, -net))
        total_debits = sum((line.debit_amount for line in opening_lines), ZERO)
        total_credits = sum((line.credit_amount for line in opening_lines), ZERO)
        if total_debits == ZERO:
            results.append(
                OpeningBalance(
                    currency_code=currency,
                    entry_id=None,
                    entry_number=None,
                    lines=(),
                    total_debits=ZERO,
                    total_credits=ZERO,
                )
            )
            continue
        event = f"opening_balance:{currency}:{cutover_date.isoformat()}"
        entry = post_entry(
            session,
            business_id=business_id,
            lines=lines,
            entry_date=cutover_date,
            currency_code=currency,
            source_type=OPENING_BALANCE_SOURCE_TYPE,
            source_id=None,
            source_event=event,
            idempotency_key=event,
            description=(
                f"Opening balances at cutover {cutover_date.isoformat()} ({currency})."
            ),
            actor_subject=actor_subject,
        )
        results.append(
            OpeningBalance(
                currency_code=currency,
                entry_id=entry.id,
                entry_number=entry.entry_number,
                lines=tuple(opening_lines),
                total_debits=total_debits,
                total_credits=total_credits,
            )
        )
    return tuple(results)


# --- the reviewed cutover sequence ---------------------------------------------


class CutoverAuditError(LedgerError):
    """The source audit found discrepancies, so the cutover halts
    before posting anything (cutover plan step 7). The full audit
    is available on ``.audit``."""

    def __init__(self, audit: SourceAudit) -> None:
        self.audit = audit
        super().__init__(
            f"Source audit found {len(audit.discrepancies)} discrepancy(ies); "
            "cutover halted before posting opening balances."
        )


@dataclass(frozen=True)
class CutoverReport:
    """The outcome of a completed cutover run: the audit that
    passed, the opening balances posted, and the trial balance at
    the cutover date."""

    business_id: UUID
    cutover_date: date
    audit: SourceAudit
    opening_balances: tuple[OpeningBalance, ...]
    trial_balance: TrialBalance


def run_cutover(
    session: Session,
    *,
    business_id: UUID,
    cutover_date: date,
    actor_subject: str | None = None,
) -> CutoverReport:
    """Run the reviewed cutover sequence for one business.

    Refuses while ``ledger.enabled`` is OFF; halts with
    ``CutoverAuditError`` (nothing posted) when the source audit
    finds any discrepancy; otherwise posts the opening balances
    and returns them with the trial balance at the cutover date.
    Flush-only: the caller owns the transaction.
    """
    if not ledger_enabled(session, business_id=business_id):
        raise LedgerNotEnabledError(
            "The ledger is not enabled for this business "
            "(ledger.enabled is OFF); the cutover is refused."
        )
    audit = audit_sources(session, business_id=business_id, from_date=cutover_date)
    if not audit.clean:
        raise CutoverAuditError(audit)
    openings = post_opening_balances(
        session,
        business_id=business_id,
        cutover_date=cutover_date,
        actor_subject=actor_subject,
    )
    balance = trial_balance(session, business_id=business_id, as_of=cutover_date)
    return CutoverReport(
        business_id=business_id,
        cutover_date=cutover_date,
        audit=audit,
        opening_balances=openings,
        trial_balance=balance,
    )
