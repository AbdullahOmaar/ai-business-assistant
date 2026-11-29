"""Ledger event hooks (C1 phase 3, 3A-964).

Wires the five adopted source events of
``~/workspace/aiba-phase2-plan/c1-drafts/c1-posting-policy.md``
(the internally approved posting map derived from
``docs/ACCOUNTING_LEDGER_DESIGN.md`` section 4) to the phase-2
posting service (``app.ledger_posting``):

1. Invoice issued        -> Dr 1100 / Cr 4000 (+ Cr 2100 tax)
2. Receipt recorded      -> Dr 1000 full / Cr 1100 allocated
                            (+ Cr 1150 unallocated remainder)
3. Later allocation of a previously unapplied receipt
                         -> Dr 1150 / Cr 1100 (newly allocated only)
4. Credit note issued    -> Dr 4100 / Cr 1100
5. Invoice voided        -> reversal of the invoice-issued entry

Contract (the owner's binding simplicity principle + design
sections 5-6):

- Hooks fire ONLY when the business's ``ledger.enabled`` switch
  is ON. The switch is checked first in every hook: for an OFF
  business the hook returns ``None`` without attempting any
  posting, so the operational behaviour is byte-for-byte what it
  was before the ledger existed (zero attempted postings, zero
  errors, zero new rows).
- For an ON business a hook runs inside the source operation's
  own transaction (the codebase convention is flush-only; the
  caller commits). A posting failure therefore rolls the source
  operation back with it — an enabled business can never silently
  lose an event. Ledger errors are ``ValueError`` subclasses, so
  the existing API error mapping surfaces them as 422.
- Every hook is idempotent by construction: the ``source_event``
  and ``idempotency_key`` are derived deterministically from the
  source record's id, and the posting service returns the existing
  entry on an identical replay instead of double-posting.
- Amounts come only from trusted server-side source records
  (design section 5): invoice totals exactly as stored (revenue =
  total - tax_total; tax posted to 2100 exactly as computed on the
  invoice today, adopted decision 2), payment amount and its
  persisted allocations, credit-note total. Nothing is recomputed
  from client input and nothing is guessed.

Deliberate exclusions, per the adopted policy: expense events
stay disabled (the Expense model carries no paid/unpaid status or
settlement event, and accounts 2000/5000 are posting-disabled in
the service), and inventory/COGS events are deferred until an
inventory valuation policy exists.

Two event-specific notes:

- Event 3 has NO operational mutation point yet: allocations are
  created atomically inside ``services.record_payment`` and never
  mutated afterwards (the only ``PaymentAllocation`` construction
  site in the codebase), so a previously unapplied remainder can
  never be allocated later through any current workflow. The hook
  below implements the designed map and is unit-tested directly;
  the future allocation workflow calls it inside its own
  transaction. The receipt hook (event 2) already splits the
  allocated/unapplied portions at record time, so the 1150
  balance is correct from the start. Allocations are unique per
  (payment, invoice) pair, so a later allocation is either a NEW
  row (another invoice of the same customer) or an amount
  INCREASE on the existing row; the hook posts a row's amount
  once and refuses a changed amount loudly (the increase's delta
  needs its own event) rather than letting the idempotent replay
  silently swallow the difference.
- Event 4's tax adjustment is nil today by construction: the
  operational credit-note flow refuses tax-bearing invoices
  (``extended_returns_api``) and ``CreditNote`` stores no tax
  component, so the entry is Dr 4100 / Cr 1100 for the note total.
  If that operational gate is ever lifted, the note must carry a
  tax amount before this hook can post the design's Dr 2100 tax
  adjustment line.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ledger_posting import LedgerError, PostingLine, post_entry, reverse_entry
from app.ledger_settings import ledger_enabled
from app.models import (
    CreditNote,
    Invoice,
    JournalEntry,
    JournalLine,
    Payment,
    PaymentAllocation,
)

ZERO = Decimal(0)

# Template account codes (app.ledger_template v1.0).
CASH = "1000"
RECEIVABLES = "1100"
UNAPPLIED_RECEIPTS = "1150"
TAX_PAYABLE = "2100"
SALES_REVENUE = "4000"
SALES_RETURNS = "4100"


def _enabled(session: Session, *, business_id) -> bool:
    return ledger_enabled(session, business_id=business_id)


def post_invoice_issued(
    session: Session, *, invoice: Invoice, actor_subject: str | None
) -> JournalEntry | None:
    """Event 1: an issued invoice posts Dr receivables for the
    full total, Cr sales revenue for the net-of-tax portion and,
    when the invoice carries tax, Cr tax payable for exactly the
    tax stored on the invoice."""
    if not _enabled(session, business_id=invoice.business_id):
        return None
    total = Decimal(str(invoice.total))
    if total <= ZERO:
        # A zero-total invoice moves no money; there is nothing a
        # balanced entry could record (entries must total > 0).
        return None
    tax = Decimal(str(invoice.tax_total or ZERO))
    lines = [
        PostingLine(account_code=RECEIVABLES, debit_amount=total),
        PostingLine(account_code=SALES_REVENUE, credit_amount=total - tax),
    ]
    if tax > ZERO:
        lines.append(PostingLine(account_code=TAX_PAYABLE, credit_amount=tax))
    return post_entry(
        session,
        business_id=invoice.business_id,
        lines=lines,
        entry_date=invoice.issue_date.date() if invoice.issue_date else date.today(),
        currency_code=invoice.currency_code,
        source_type="invoice",
        source_id=invoice.id,
        source_event=f"invoice_issued:{invoice.id}",
        idempotency_key=f"invoice_issued:{invoice.id}",
        description=f"Invoice {invoice.invoice_number} issued.",
        actor_subject=actor_subject,
    )


def post_invoice_voided(
    session: Session, *, invoice: Invoice, actor_subject: str | None
) -> JournalEntry | None:
    """Event 5: voiding an issued invoice reverses its posted
    invoice-issued entry (explicit, auditable reversal — design
    section 6). A draft was never posted, and an invoice issued
    while the ledger was off has no entry: both are no-ops here.
    The reversal itself is idempotent in the posting service."""
    if not _enabled(session, business_id=invoice.business_id):
        return None
    original = session.scalar(
        select(JournalEntry).where(
            JournalEntry.business_id == invoice.business_id,
            JournalEntry.source_event == f"invoice_issued:{invoice.id}",
        )
    )
    if original is None or original.status not in {"posted", "reversed"}:
        return None
    return reverse_entry(
        session,
        business_id=invoice.business_id,
        entry_id=original.id,
        entry_date=date.today(),
        actor_subject=actor_subject,
        description=f"Reversal for voided invoice {invoice.invoice_number}.",
    )


def post_receipt_recorded(
    session: Session,
    *,
    payment: Payment,
    allocations: list[PaymentAllocation],
    actor_subject: str | None,
) -> JournalEntry | None:
    """Event 2: a recorded receipt posts Dr cash/bank for the
    FULL amount received, Cr receivables for the allocated
    portion and Cr unapplied receipts for the unallocated
    remainder — the full receipt posts once, at record time."""
    if not _enabled(session, business_id=payment.business_id):
        return None
    amount = Decimal(str(payment.amount))
    allocated = sum((Decimal(str(item.amount)) for item in allocations), ZERO)
    remainder = amount - allocated
    lines = [PostingLine(account_code=CASH, debit_amount=amount)]
    if allocated > ZERO:
        lines.append(PostingLine(account_code=RECEIVABLES, credit_amount=allocated))
    if remainder > ZERO:
        lines.append(
            PostingLine(account_code=UNAPPLIED_RECEIPTS, credit_amount=remainder)
        )
    return post_entry(
        session,
        business_id=payment.business_id,
        lines=lines,
        entry_date=payment.received_at.date() if payment.received_at else date.today(),
        currency_code=payment.currency_code,
        source_type="payment",
        source_id=payment.id,
        source_event=f"payment_recorded:{payment.id}",
        idempotency_key=f"payment_recorded:{payment.id}",
        description=f"Receipt of {payment.currency_code} {amount} recorded.",
        actor_subject=actor_subject,
    )


def post_receipt_allocation(
    session: Session,
    *,
    payment: Payment,
    allocation: PaymentAllocation,
    invoice: Invoice,
    actor_subject: str | None,
) -> JournalEntry | None:
    """Event 3: a later allocation of a previously unapplied
    receipt posts Dr unapplied receipts / Cr receivables for the
    newly allocated amount only — cash is never debited twice.

    No operational workflow calls this yet (see the module
    docstring): it validates the design's gates (same business,
    same customer, same currency) and is ready for the allocation
    workflow that introduces the mutation point.
    """
    if not _enabled(session, business_id=payment.business_id):
        return None
    if (
        allocation.business_id != payment.business_id
        or invoice.business_id != payment.business_id
        or allocation.payment_id != payment.id
        or allocation.invoice_id != invoice.id
    ):
        raise LedgerError("Allocation, receipt and invoice must share one business.")
    if invoice.customer_id != payment.customer_id:
        raise LedgerError("Allocation invoice customer must match the receipt customer.")
    if invoice.currency_code != payment.currency_code:
        raise LedgerError("Allocation invoice currency must match the receipt currency.")
    amount = Decimal(str(allocation.amount))
    event_key = f"payment_allocation:{allocation.id}"
    existing = session.scalar(
        select(JournalEntry).where(
            JournalEntry.business_id == payment.business_id,
            JournalEntry.source_event == event_key,
        )
    )
    if existing is not None:
        posted_total = session.scalar(
            select(func.sum(JournalLine.debit_amount)).where(
                JournalLine.journal_entry_id == existing.id,
            )
        ) or ZERO
        if Decimal(str(posted_total)) != amount:
            raise LedgerError(
                "Allocation amount changed after its ledger posting; "
                "the delta must be posted as its own allocation event."
            )
    return post_entry(
        session,
        business_id=payment.business_id,
        lines=[
            PostingLine(account_code=UNAPPLIED_RECEIPTS, debit_amount=amount),
            PostingLine(account_code=RECEIVABLES, credit_amount=amount),
        ],
        entry_date=(
            allocation.created_at.date() if allocation.created_at else date.today()
        ),
        currency_code=payment.currency_code,
        source_type="payment_allocation",
        source_id=allocation.id,
        source_event=f"payment_allocation:{allocation.id}",
        idempotency_key=f"payment_allocation:{allocation.id}",
        description=(
            f"Unapplied receipt allocated to invoice {invoice.invoice_number}."
        ),
        actor_subject=actor_subject,
    )


def post_credit_note_issued(
    session: Session, *, note: CreditNote, actor_subject: str | None
) -> JournalEntry | None:
    """Event 4: an issued credit note posts Dr sales returns /
    Cr receivables for the note total — returns are never netted
    against revenue (4000). The design's tax-payable adjustment
    line is nil today (see the module docstring)."""
    if not _enabled(session, business_id=note.business_id):
        return None
    total = Decimal(str(note.total))
    return post_entry(
        session,
        business_id=note.business_id,
        lines=[
            PostingLine(account_code=SALES_RETURNS, debit_amount=total),
            PostingLine(account_code=RECEIVABLES, credit_amount=total),
        ],
        entry_date=note.created_at.date() if note.created_at else date.today(),
        currency_code=note.currency_code,
        source_type="credit_note",
        source_id=note.id,
        source_event=f"credit_note_issued:{note.id}",
        idempotency_key=f"credit_note_issued:{note.id}",
        description=f"Credit note {note.credit_note_number} issued.",
        actor_subject=actor_subject,
    )
