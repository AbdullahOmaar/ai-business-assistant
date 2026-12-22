"""Ledger posting service (C1 phase 2, 3A-964).

The ONLY writer of the phase-1 ledger tables. Implements the
posting rules of ``docs/ACCOUNTING_LEDGER_DESIGN.md`` sections 5–6
for the service layer; event hooks (phase 3), a trial balance and
cutover tools (phase 4) and any API/UI are deliberately NOT here.

Contract:

- Transaction ownership stays with the caller (the same rule as
  ``seed_chart_of_accounts``): this module flushes, never commits.
  A posting and its audit event therefore land in the caller's
  transaction and roll back together on any failure.
- Posting is gated by the per-business ``ledger.enabled`` switch
  (``ledger_settings``), DEFAULT OFF. Draft creation and voiding a
  draft are not postings and stay available while OFF, so a
  business can prepare before enabling; creating *posted* activity
  (``post_entry``, ``post_draft_entry``, ``reverse_entry``) is
  refused while OFF — except an idempotent replay, which returns
  the already-posted entry and creates nothing.
- Idempotency: a repeat call carrying the same (business,
  idempotency_key) or (business, source_event) returns the existing
  entry when the content is identical, and raises
  ``LedgerConflictError`` on conflicting reuse of the key. The
  phase-1 unique constraints are the backstop; an insert that
  loses a race re-reads and resolves the same way.
- Posted entries are immutable through this service: there is no
  update or delete path for a posted entry or its lines. The only
  correction is ``reverse_entry`` — a new posted entry with the
  lines swapped, linked by ``reversal_of_entry_id`` — which marks
  the original ``reversed``. Reversal is itself idempotent: the
  same original cannot be reversed twice.
- Entry numbers are sequential per business, assigned inside the
  transaction as max + 1 under the (business, entry_number) unique
  constraint; a lost race retries with a fresh number.
- Amounts are exact ``Decimal`` — binary floats are rejected, as
  are amounts with more than two decimal places or beyond the
  ``Numeric(14, 2)`` range. An entry is single-currency (adopted
  decision 5): every line carries the entry's currency, and the
  balance check is per entry — debits equal credits, total > 0.
- Accounts are addressed by template code and resolved strictly
  inside the entry's business, so a line can never reference
  another business's account. Inactive accounts and the
  posting-disabled template codes (``POSTING_DISABLED_CODES``:
  2000 suppliers, 5000 operating expenses) are rejected.
- Period locks (Wave B batch 2, LEDG-028): a locked period refuses
  any posting — and any reversal — dated inside it
  (``ledger_period_locks.require_period_open``), so a reviewed
  trial balance can never be rewritten by a late entry. The guard
  runs after the idempotent-replay return, so replaying an
  already-posted entry still returns it unchanged.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ledger_period_locks import require_period_open
from app.ledger_settings import ledger_enabled
from app.ledger_template import POSTING_DISABLED_CODES, seed_chart_of_accounts
from app.models import AuditEvent, JournalEntry, JournalLine, LedgerAccount

_CENT = Decimal("0.01")
_MAX_AMOUNT = Decimal(1000000000000)  # Numeric(14, 2) upper bound (exclusive)
_MAX_NUMBER_ATTEMPTS = 3


class LedgerError(ValueError):
    """A posting input/invariant problem (unbalanced entry, unknown
    or inactive account, invalid state transition, bad amount) — a
    future API layer maps it to 422."""


class LedgerNotEnabledError(LedgerError):
    """The business has not enabled the ledger (``ledger.enabled``
    is OFF, the default). A designed refusal, never a stack trace."""


class LedgerConflictError(LedgerError):
    """An idempotency key or source event was reused with different
    content, or a numbering race could not be resolved."""


@dataclass(frozen=True)
class PostingLine:
    """One candidate journal line, built from trusted server-side
    source data (design section 5) — never from client-supplied
    debit/credit values at an API boundary."""

    account_code: str
    debit_amount: Decimal | int | str = Decimal(0)
    credit_amount: Decimal | int | str = Decimal(0)
    source_line_id: UUID | None = None
    memo: str | None = None


# --- validation helpers ---------------------------------------------------


def _amount(value: Decimal | int | str, *, field: str) -> Decimal:
    if isinstance(value, (bool, float)):
        raise LedgerError(f"{field} must be an exact decimal amount.")
    try:
        amount = value if isinstance(value, Decimal) else Decimal(str(value))
    except InvalidOperation:
        raise LedgerError(f"{field} must be an exact decimal amount.") from None
    if amount.is_nan() or amount.is_infinite():
        raise LedgerError(f"{field} must be a finite decimal amount.")
    if amount != amount.quantize(_CENT):
        raise LedgerError(f"{field} has more than two decimal places.")
    if amount < 0 or amount >= _MAX_AMOUNT:
        raise LedgerError(f"{field} is outside the supported amount range.")
    return amount


def _currency_code(value: str) -> str:
    code = (value or "").strip().upper()
    if len(code) != 3 or not code.isalpha():
        raise LedgerError("currency_code must be a three-letter code.")
    return code


def _validate_line_shapes(lines: list[PostingLine]) -> list[tuple[Decimal, Decimal]]:
    if len(lines) < 2:
        raise LedgerError("A journal entry needs at least two lines.")
    shapes: list[tuple[Decimal, Decimal]] = []
    for line in lines:
        debit = _amount(line.debit_amount, field="debit_amount")
        credit = _amount(line.credit_amount, field="credit_amount")
        if (debit > 0) == (credit > 0):
            raise LedgerError(
                "Each line must carry exactly one positive side (debit or credit)."
            )
        shapes.append((debit, credit))
    return shapes


def _resolve_accounts(
    session: Session,
    *,
    business_id: UUID,
    lines: list[PostingLine],
    for_reversal: bool = False,
) -> dict[str, LedgerAccount]:
    codes = {line.account_code.strip() for line in lines}
    if any(not code for code in codes):
        raise LedgerError("Every line must name an account code.")
    accounts = {
        account.code: account
        for account in session.scalars(
            select(LedgerAccount).where(
                LedgerAccount.business_id == business_id,
                LedgerAccount.code.in_(codes),
            )
        )
    }
    missing = codes - accounts.keys()
    if missing:
        raise LedgerError(
            f"Unknown ledger account code(s) for this business: {sorted(missing)}."
        )
    if for_reversal:
        # A reversal mirrors an already-posted entry and must never
        # be trapped by a later deactivation or disabling: existence
        # inside the business is the only requirement.
        return accounts
    for code in codes:
        if code in POSTING_DISABLED_CODES:
            raise LedgerError(
                f"Posting into account {code} is disabled until an approved"
                " source event exists for it."
            )
        if not accounts[code].is_active:
            raise LedgerError(f"Ledger account {code} is inactive.")
    return accounts


def _check_balance(shapes: list[tuple[Decimal, Decimal]]) -> Decimal:
    total_debit = sum(debit for debit, _ in shapes)
    total_credit = sum(credit for _, credit in shapes)
    if total_debit != total_credit or total_debit <= 0:
        raise LedgerError(
            "A posted entry must balance: total debits equal total credits"
            " and be greater than zero."
        )
    return total_debit


# --- idempotency ------------------------------------------------------------


def _content_signature(
    session: Session, entry: JournalEntry
) -> tuple[str, tuple[tuple[str, Decimal, Decimal], ...]]:
    accounts = {
        account.id: account.code
        for account in session.scalars(
            select(LedgerAccount).where(LedgerAccount.business_id == entry.business_id)
        )
    }
    lines = session.scalars(
        select(JournalLine)
        .where(JournalLine.journal_entry_id == entry.id)
        .order_by(JournalLine.line_number)
    )
    signature = tuple(
        sorted(
            (accounts[line.account_id], line.debit_amount, line.credit_amount)
            for line in lines
        )
    )
    return entry.currency_code, signature


def _requested_signature(
    currency_code: str,
    lines: list[PostingLine],
    shapes: list[tuple[Decimal, Decimal]],
) -> tuple[str, tuple[tuple[str, Decimal, Decimal], ...]]:
    signature = tuple(
        sorted(
            (line.account_code.strip(), debit, credit)
            for line, (debit, credit) in zip(lines, shapes, strict=True)
        )
    )
    return currency_code, signature


def _find_idempotent_match(
    session: Session,
    *,
    business_id: UUID,
    source_event: str | None,
    idempotency_key: str | None,
) -> JournalEntry | None:
    by_key = by_event = None
    if idempotency_key:
        by_key = session.scalar(
            select(JournalEntry).where(
                JournalEntry.business_id == business_id,
                JournalEntry.idempotency_key == idempotency_key,
            )
        )
    if source_event:
        by_event = session.scalar(
            select(JournalEntry).where(
                JournalEntry.business_id == business_id,
                JournalEntry.source_event == source_event,
            )
        )
    if by_key is not None and by_event is not None and by_key.id != by_event.id:
        raise LedgerConflictError(
            "The idempotency key and source event identify different entries."
        )
    return by_key if by_key is not None else by_event


def _match_or_conflict(
    session: Session,
    existing: JournalEntry,
    *,
    currency_code: str,
    lines: list[PostingLine],
    shapes: list[tuple[Decimal, Decimal]],
) -> JournalEntry:
    if _content_signature(session, existing) != _requested_signature(
        currency_code, lines, shapes
    ):
        raise LedgerConflictError(
            "The idempotency key or source event was already used with"
            " different entry content."
        )
    return existing


# --- audit --------------------------------------------------------------------


def _audit(
    session: Session,
    *,
    business_id: UUID,
    actor_subject: str | None,
    action: str,
    entry: JournalEntry,
    change_summary: str,
) -> None:
    session.add(
        AuditEvent(
            business_id=business_id,
            actor_subject=actor_subject,
            action=action,
            target_type="journal_entry",
            target_id=str(entry.id),
            change_summary=change_summary,
        )
    )


# --- entry construction -------------------------------------------------------


def _next_entry_number(session: Session, *, business_id: UUID) -> int:
    current = session.scalar(
        select(func.max(JournalEntry.entry_number)).where(
            JournalEntry.business_id == business_id
        )
    )
    return (current or 0) + 1


def _insert_entry(
    session: Session,
    *,
    business_id: UUID,
    lines: list[PostingLine],
    shapes: list[tuple[Decimal, Decimal]],
    accounts: dict[str, LedgerAccount],
    entry_date: date,
    currency_code: str,
    source_type: str | None,
    source_id: UUID | None,
    source_event: str | None,
    idempotency_key: str | None,
    description: str | None,
    actor_subject: str | None,
    reversal_of_entry_id: UUID | None = None,
) -> JournalEntry:
    """Insert one entry + its lines, resolving races.

    A lost race on the unique constraints either means a concurrent
    twin posted the same idempotent request (return it, after the
    content check) or a concurrent entry took the next number
    (retry with a fresh one).
    """
    for _attempt in range(_MAX_NUMBER_ATTEMPTS):
        entry = JournalEntry(
            business_id=business_id,
            entry_number=_next_entry_number(session, business_id=business_id),
            status="draft",
            entry_date=entry_date,
            currency_code=currency_code,
            source_type=source_type,
            source_id=source_id,
            source_event=source_event,
            idempotency_key=idempotency_key,
            description=description,
            created_by_subject=actor_subject,
            reversal_of_entry_id=reversal_of_entry_id,
        )
        try:
            with session.begin_nested():
                session.add(entry)
                session.flush()
                for number, (line, (debit, credit)) in enumerate(
                    zip(lines, shapes, strict=True), start=1
                ):
                    session.add(
                        JournalLine(
                            business_id=business_id,
                            journal_entry_id=entry.id,
                            account_id=accounts[line.account_code.strip()].id,
                            line_number=number,
                            debit_amount=debit,
                            credit_amount=credit,
                            currency_code=currency_code,
                            source_line_id=line.source_line_id,
                            memo=line.memo,
                        )
                    )
                session.flush()
            return entry
        except IntegrityError:
            existing = _find_idempotent_match(
                session,
                business_id=business_id,
                source_event=source_event,
                idempotency_key=idempotency_key,
            )
            if existing is not None:
                return _match_or_conflict(
                    session,
                    existing,
                    currency_code=currency_code,
                    lines=lines,
                    shapes=shapes,
                )
            # Not an idempotency twin: the entry number was taken
            # concurrently — loop and take a fresh one.
    raise LedgerConflictError(
        "Could not assign a journal entry number after repeated races."
    )


def _load_entry(session: Session, *, business_id: UUID, entry_id: UUID) -> JournalEntry:
    entry = session.scalar(
        select(JournalEntry).where(
            JournalEntry.id == entry_id,
            JournalEntry.business_id == business_id,
        )
    )
    if entry is None:
        raise LedgerError("Journal entry not found for this business.")
    return entry


def _entry_lines(session: Session, entry: JournalEntry) -> list[JournalLine]:
    return list(
        session.scalars(
            select(JournalLine)
            .where(JournalLine.journal_entry_id == entry.id)
            .order_by(JournalLine.line_number)
        )
    )


def _validate_postable(
    session: Session, *, business_id: UUID, entry: JournalEntry
) -> Decimal:
    """Re-validate a stored entry's lines at posting time: accounts
    still active and postable, one currency, balanced."""
    lines = _entry_lines(session, entry)
    if len(lines) < 2:
        raise LedgerError("A journal entry needs at least two lines.")
    accounts = {
        account.id: account
        for account in session.scalars(
            select(LedgerAccount).where(LedgerAccount.business_id == business_id)
        )
    }
    shapes: list[tuple[Decimal, Decimal]] = []
    for line in lines:
        account = accounts.get(line.account_id)
        if account is None:
            raise LedgerError("A line references an account outside this business.")
        if line.currency_code != entry.currency_code:
            raise LedgerError("Every line must carry the entry's currency.")
        if account.code in POSTING_DISABLED_CODES:
            raise LedgerError(
                f"Posting into account {account.code} is disabled until an"
                " approved source event exists for it."
            )
        if not account.is_active:
            raise LedgerError(f"Ledger account {account.code} is inactive.")
        shapes.append((line.debit_amount, line.credit_amount))
    return _check_balance(shapes)


def _require_enabled(session: Session, *, business_id: UUID) -> None:
    if not ledger_enabled(session, business_id=business_id):
        raise LedgerNotEnabledError(
            "The ledger is not enabled for this business"
            " (ledger.enabled is off, the default)."
        )


# --- public service operations -------------------------------------------------


def create_draft_entry(
    session: Session,
    *,
    business_id: UUID,
    lines: list[PostingLine],
    entry_date: date,
    currency_code: str,
    source_type: str | None = None,
    source_id: UUID | None = None,
    source_event: str | None = None,
    idempotency_key: str | None = None,
    description: str | None = None,
    actor_subject: str | None = None,
) -> JournalEntry:
    """Create a draft entry (or return the idempotent twin).

    Drafts may be unbalanced — balance is enforced at posting time
    — but line shapes, accounts and currencies are validated now so
    a draft can never be structurally unpostable. Draft creation is
    not a posting: it stays available while the ledger switch is
    OFF. Ensures the business's chart of accounts exists first.
    """
    shapes = _validate_line_shapes(lines)
    currency = _currency_code(currency_code)
    existing = _find_idempotent_match(
        session,
        business_id=business_id,
        source_event=source_event,
        idempotency_key=idempotency_key,
    )
    if existing is not None:
        return _match_or_conflict(
            session, existing, currency_code=currency, lines=lines, shapes=shapes
        )
    seed_chart_of_accounts(session, business_id=business_id)
    accounts = _resolve_accounts(session, business_id=business_id, lines=lines)
    return _insert_entry(
        session,
        business_id=business_id,
        lines=lines,
        shapes=shapes,
        accounts=accounts,
        entry_date=entry_date,
        currency_code=currency,
        source_type=source_type,
        source_id=source_id,
        source_event=source_event,
        idempotency_key=idempotency_key,
        description=description,
        actor_subject=actor_subject,
    )


def post_draft_entry(
    session: Session,
    *,
    business_id: UUID,
    entry_id: UUID,
    actor_subject: str | None = None,
) -> JournalEntry:
    """Transition a balanced draft to posted (immutable from here).

    Posting an already-posted entry is an idempotent no-op that
    returns it unchanged; void or reversed entries cannot post.
    """
    entry = _load_entry(session, business_id=business_id, entry_id=entry_id)
    if entry.status == "posted":
        return entry
    if entry.status != "draft":
        raise LedgerError(f"A {entry.status} entry cannot be posted.")
    _require_enabled(session, business_id=business_id)
    # A locked period refuses the posting outright (LEDG-028) — after
    # the idempotent replay above, so a replay still returns the
    # already-posted entry unchanged.
    require_period_open(session, business_id=business_id, entry_date=entry.entry_date)
    total = _validate_postable(session, business_id=business_id, entry=entry)
    entry.status = "posted"
    entry.posted_at = datetime.now(UTC)
    session.flush()
    _audit(
        session,
        business_id=business_id,
        actor_subject=actor_subject,
        action="ledger_entry.posted",
        entry=entry,
        change_summary=(
            f"Journal entry #{entry.entry_number} posted"
            f" ({entry.currency_code} {total})."
        ),
    )
    session.flush()
    return entry


def post_entry(
    session: Session,
    *,
    business_id: UUID,
    lines: list[PostingLine],
    entry_date: date,
    currency_code: str,
    source_type: str | None = None,
    source_id: UUID | None = None,
    source_event: str | None = None,
    idempotency_key: str | None = None,
    description: str | None = None,
    actor_subject: str | None = None,
) -> JournalEntry:
    """Create + post in one call — the event-hook path (phase 3).

    An idempotent replay of an already-posted entry returns it
    without creating anything, even if the switch has since been
    turned off; a genuinely new posting requires the switch ON and
    a balanced entry.
    """
    shapes = _validate_line_shapes(lines)
    currency = _currency_code(currency_code)
    existing = _find_idempotent_match(
        session,
        business_id=business_id,
        source_event=source_event,
        idempotency_key=idempotency_key,
    )
    if existing is not None:
        matched = _match_or_conflict(
            session, existing, currency_code=currency, lines=lines, shapes=shapes
        )
        if matched.status == "posted":
            return matched
        # A draft twin exists (created earlier): fall through and
        # post that draft rather than duplicating it.
        return post_draft_entry(
            session, business_id=business_id, entry_id=matched.id,
            actor_subject=actor_subject,
        )
    _require_enabled(session, business_id=business_id)
    _check_balance(shapes)
    entry = create_draft_entry(
        session,
        business_id=business_id,
        lines=lines,
        entry_date=entry_date,
        currency_code=currency,
        source_type=source_type,
        source_id=source_id,
        source_event=source_event,
        idempotency_key=idempotency_key,
        description=description,
        actor_subject=actor_subject,
    )
    return post_draft_entry(
        session, business_id=business_id, entry_id=entry.id,
        actor_subject=actor_subject,
    )


def void_entry(
    session: Session,
    *,
    business_id: UUID,
    entry_id: UUID,
    actor_subject: str | None = None,
) -> JournalEntry:
    """Void a draft. Posted entries are never voided — they are
    corrected by reversal only. Voiding is cleanup, not a posting,
    so it stays available while the ledger switch is OFF."""
    entry = _load_entry(session, business_id=business_id, entry_id=entry_id)
    if entry.status == "posted":
        raise LedgerError(
            "A posted entry cannot be voided; reverse it instead."
        )
    if entry.status != "draft":
        raise LedgerError(f"A {entry.status} entry cannot be voided.")
    entry.status = "void"
    session.flush()
    _audit(
        session,
        business_id=business_id,
        actor_subject=actor_subject,
        action="ledger_entry.voided",
        entry=entry,
        change_summary=f"Journal entry #{entry.entry_number} voided as a draft.",
    )
    session.flush()
    return entry


def reverse_entry(
    session: Session,
    *,
    business_id: UUID,
    entry_id: UUID,
    entry_date: date | None = None,
    actor_subject: str | None = None,
    description: str | None = None,
) -> JournalEntry:
    """Reverse a posted entry: a new posted entry with the lines
    swapped, linked by ``reversal_of_entry_id``; the original
    becomes ``reversed`` and stays immutable.

    Idempotent: reversing an already-reversed entry returns the
    existing reversal instead of creating a second one. A reversal
    is a posting, so it requires the ledger switch ON.
    """
    original = _load_entry(session, business_id=business_id, entry_id=entry_id)
    if original.status == "reversed":
        existing = session.scalar(
            select(JournalEntry).where(
                JournalEntry.business_id == business_id,
                JournalEntry.reversal_of_entry_id == original.id,
            )
        )
        if existing is not None:
            return existing
        raise LedgerError("Entry is marked reversed but has no reversal entry.")
    if original.status != "posted":
        raise LedgerError(f"A {original.status} entry cannot be reversed.")
    _require_enabled(session, business_id=business_id)
    # A reversal is itself a posting dated on its effective date
    # (LEDG-028): a locked period refuses it outright — after the
    # idempotent replay above, so re-reversing still returns the
    # existing reversal unchanged.
    require_period_open(
        session, business_id=business_id, entry_date=entry_date or date.today()
    )

    accounts = {
        account.id: account
        for account in session.scalars(
            select(LedgerAccount).where(LedgerAccount.business_id == business_id)
        )
    }
    swapped: list[PostingLine] = []
    for line in _entry_lines(session, original):
        account = accounts.get(line.account_id)
        if account is None:
            raise LedgerError("A line references an account outside this business.")
        swapped.append(
            PostingLine(
                account_code=account.code,
                debit_amount=line.credit_amount,
                credit_amount=line.debit_amount,
                source_line_id=line.source_line_id,
                memo=line.memo,
            )
        )
    shapes = _validate_line_shapes(swapped)
    resolved = _resolve_accounts(
        session, business_id=business_id, lines=swapped, for_reversal=True
    )
    total = _check_balance(shapes)
    reversal = _insert_entry(
        session,
        business_id=business_id,
        lines=swapped,
        shapes=shapes,
        accounts=resolved,
        entry_date=entry_date or date.today(),
        currency_code=original.currency_code,
        source_type="reversal",
        source_id=original.source_id,
        source_event=f"reversal:{original.id}",
        idempotency_key=f"reversal:{original.id}",
        description=description or f"Reversal of entry #{original.entry_number}.",
        actor_subject=actor_subject,
        reversal_of_entry_id=original.id,
    )
    reversal.status = "posted"
    reversal.posted_at = datetime.now(UTC)
    original.status = "reversed"
    session.flush()
    _audit(
        session,
        business_id=business_id,
        actor_subject=actor_subject,
        action="ledger_entry.posted",
        entry=reversal,
        change_summary=(
            f"Journal entry #{reversal.entry_number} posted as the reversal"
            f" of #{original.entry_number} ({reversal.currency_code} {total})."
        ),
    )
    _audit(
        session,
        business_id=business_id,
        actor_subject=actor_subject,
        action="ledger_entry.reversed",
        entry=original,
        change_summary=(
            f"Journal entry #{original.entry_number} reversed by"
            f" entry #{reversal.entry_number}."
        ),
    )
    session.flush()
    return reversal
