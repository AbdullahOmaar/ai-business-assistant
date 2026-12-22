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
4. Credit note issued    -> Dr 4100 (net) + Dr 2100 (tax) / Cr 1100
                         (tax computed locally from the invoice)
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

- Event 3's operational mutation point is
  ``services.allocate_payment`` (Wave B batch 1, LEDG-026):
  allocations are otherwise created atomically inside
  ``services.record_payment`` and never mutated afterwards (the
  only other ``PaymentAllocation`` construction site in the
  codebase), so a previously unapplied remainder can only be
  allocated later through that endpoint. The hook below
  implements the designed map and is unit-tested directly; the
  allocation workflow calls it inside its own transaction. The
  receipt hook (event 2) already splits the allocated/unapplied
  portions at record time, so the 1150 balance is correct from
  the start. Allocations are unique per (payment, invoice) pair,
  so a later allocation is either a NEW row (another invoice of
  the same customer) or an amount INCREASE on the existing row;
  the hook posts a row's amount once and refuses a changed
  amount loudly (the increase's delta needs its own event)
  rather than letting the idempotent replay silently swallow the
  difference. The service enforces the same rule before the hook
  runs: a replay with the same amount returns the existing row,
  a different amount is a 422.
- Event 4's tax adjustment is computed LOCALLY from the original
  invoice by ``credit_note_tax_amount`` (Wave B batch 1,
  LEDG-027, manager decision #251 (ب)): the tax share is the
  invoice's own tax pro-rated on the credited net at the
  invoice's rate and rounding, cumulative-rounded across
  returns, so it never depends on Odoo or any external document.
  The operational credit-note flow still refuses tax-bearing
  invoices (``extended_returns_api``) — the gate stays as-is
  per the batch brief — so a note issued through the API carries
  no tax today; the hook computes the component from the stored
  invoice rows, which is why the note itself needs no tax
  column. A zero-tax note posts exactly the old entry
  (Dr 4100 total / Cr 1100 total).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain_rules import money
from app.ledger_posting import LedgerError, PostingLine, post_entry, reverse_entry
from app.ledger_settings import ledger_enabled
from app.models import (
    CreditNote,
    Invoice,
    JournalEntry,
    JournalLine,
    Payment,
    PaymentAllocation,
    SalesReturn,
    SalesReturnLine,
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

    The operational caller is ``services.allocate_payment``
    (Wave B batch 1, LEDG-026). It validates the design's gates
    (same business, same customer, same currency) and is
    idempotent on the allocation id: a replay with the same
    amount returns the existing entry, a changed amount raises
    (the delta needs its own event).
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


def credit_note_tax_amount(session: Session, *, note: CreditNote) -> Decimal:
    """The tax component of a credit note (Wave B batch 1, LEDG-027).

    Computed LOCALLY from the ledger's own invoice data (manager
    decision #251 (ب)) — never from Odoo or any external document.
    The share is the original invoice's tax pro-rated on the
    credited net at the invoice's own rate and rounding (the
    posting policy's "as computed on the invoice today"), with
    cumulative rounding across returns: the tax already credited
    by earlier notes on the same invoice is subtracted from the
    cumulative share, so the shares of successive notes sum
    exactly to the tax on the total credited net (no cent is lost
    or double-credited to rounding). "Earlier" is the order the
    returns were created (their ``created_at``, id breaking
    same-second ties — any stable total order keeps the sum
    exact); only returns that already hold a credit note count,
    so an approved-but-uncredited return never shifts a share.

    Deterministic from stored rows only (invoice totals + approved
    return lines + the notes issued so far), so it cannot drift
    from its source — that is why the note carries no tax column.
    Fails closed with LedgerError on inconsistent data (tax with
    no net base, a credited net beyond the invoice net, or a share
    outside the invoice tax total). Returns ZERO for a zero-tax
    invoice.
    """
    invoice = session.scalars(
        select(Invoice).where(
            Invoice.id == note.invoice_id,
            Invoice.business_id == note.business_id,
        )
    ).one_or_none()
    if invoice is None:
        raise LedgerError("Credit note references a missing invoice.")
    tax_total = Decimal(str(invoice.tax_total or ZERO))
    if tax_total <= ZERO:
        return money(ZERO)
    invoice_net = Decimal(str(invoice.total)) - tax_total
    if invoice_net <= ZERO:
        raise LedgerError(
            "Tax-bearing invoice has no net base; the credit-note "
            "tax share cannot be computed."
        )
    current_return = session.scalars(
        select(SalesReturn).where(
            SalesReturn.id == note.sales_return_id,
            SalesReturn.business_id == note.business_id,
        )
    ).one_or_none()
    if current_return is None:
        raise LedgerError("Credit note references a missing sales return.")
    # Net already credited by earlier notes on this invoice: the
    # returns created before this note's return that already hold
    # a credit note. (The return's created_at is always set by
    # the time a note is issued — it comes from an earlier
    # transaction; the note's own created_at is the fallback.)
    current_created = current_return.created_at or note.created_at
    if current_created is None:
        previous_net = ZERO
    else:
        previous_net = session.scalar(
            select(func.coalesce(func.sum(SalesReturnLine.amount), 0))
            .join(SalesReturn, SalesReturn.id == SalesReturnLine.sales_return_id)
            .join(CreditNote, CreditNote.sales_return_id == SalesReturn.id)
            .where(
                SalesReturnLine.business_id == note.business_id,
                SalesReturn.invoice_id == invoice.id,
                SalesReturn.status == "approved",
                CreditNote.business_id == note.business_id,
                CreditNote.invoice_id == invoice.id,
                (SalesReturn.created_at < current_created)
                | (
                    (SalesReturn.created_at == current_created)
                    & (SalesReturn.id < current_return.id)
                ),
            )
        )
        previous_net = Decimal(str(previous_net or ZERO))
    this_net = Decimal(str(note.total))
    cumulative_net = previous_net + this_net
    if cumulative_net > invoice_net:
        raise LedgerError(
            "Credited net exceeds the invoice net total; the "
            "credit-note tax share cannot be computed."
        )
    tax_cumulative = money(tax_total * cumulative_net / invoice_net)
    tax_previous = money(tax_total * previous_net / invoice_net)
    this_tax = tax_cumulative - tax_previous
    if this_tax < ZERO or this_tax > tax_total:
        raise LedgerError(
            "Computed credit-note tax is outside the invoice tax total."
        )
    return this_tax


def post_credit_note_issued(
    session: Session, *, note: CreditNote, actor_subject: str | None
) -> JournalEntry | None:
    """Event 4: an issued credit note posts Dr sales returns for
    the net-of-tax portion + Dr tax payable for the locally
    computed tax component, Cr receivables for the note total —
    returns are never netted against revenue (4000). A note with
    no tax posts exactly the old entry (Dr 4100 total /
    Cr 1100 total)."""
    if not _enabled(session, business_id=note.business_id):
        return None
    total = Decimal(str(note.total))
    tax = credit_note_tax_amount(session, note=note)
    lines = [PostingLine(account_code=SALES_RETURNS, debit_amount=total - tax)]
    if tax > ZERO:
        lines.append(PostingLine(account_code=TAX_PAYABLE, debit_amount=tax))
    lines.append(PostingLine(account_code=RECEIVABLES, credit_amount=total))
    return post_entry(
        session,
        business_id=note.business_id,
        lines=lines,
        entry_date=note.created_at.date() if note.created_at else date.today(),
        currency_code=note.currency_code,
        source_type="credit_note",
        source_id=note.id,
        source_event=f"credit_note_issued:{note.id}",
        idempotency_key=f"credit_note_issued:{note.id}",
        description=f"Credit note {note.credit_note_number} issued.",
        actor_subject=actor_subject,
    )
