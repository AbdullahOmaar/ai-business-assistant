"""Period locks for the ledger (Wave B batch 2, LEDG-028).

A lock freezes one calendar month for one business: while the row
exists, the posting guard (``app.ledger_posting``) refuses any
posting — and any reversal — dated inside the period, so a reviewed
trial balance can never be rewritten by a late entry. Unlocking
deletes the row; the lock and unlock audit events carry the history.

A period is identified by its first day (``period_start``) — a plain
``date`` — so no ``YYYY-MM`` string is ever parsed at the database
layer. The API boundary is the only place the ``YYYY-MM`` label is
parsed, and it is parsed strictly (``YYYY-MM`` with a real month).
"""

from __future__ import annotations

import re
from datetime import date
from uuid import UUID

from sqlalchemy.orm import Session

from app.models import AuditEvent, LedgerPeriodLock

__all__ = [
    "LedgerPeriodLockedError",
    "is_period_locked",
    "lock_period",
    "parse_period",
    "period_label",
    "period_of",
    "require_period_open",
    "unlock_period",
]


class LedgerPeriodLockedError(ValueError):
    """A posting was attempted inside a locked period.

    A ``ValueError`` so the API's ``_run`` wrapper maps it to a
    designed 422 — never a raw exception, never a silent success.
    """


def period_of(entry_date: date) -> date:
    """First day of the month ``entry_date`` falls in."""
    return entry_date.replace(day=1)


def period_label(period_start: date) -> str:
    """The ``YYYY-MM`` label for a period (its first day)."""
    return period_start.strftime("%Y-%m")


_PERIOD_RE = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")


def parse_period(value: str) -> date:
    """Parse a strict ``YYYY-MM`` period label into its first day.

    Anything else — a full date, a bare year, a month 13, a
    non-string — is a designed ``ValueError`` (the API maps it to
    422), never a silently accepted near-miss.
    """
    match = _PERIOD_RE.match(value or "")
    if match is None:
        raise ValueError(
            f"Period must be a YYYY-MM month label, got {value!r}."
        )
    return date(int(match.group(1)), int(match.group(2)), 1)


def is_period_locked(session: Session, *, business_id: UUID, entry_date: date) -> bool:
    """True when ``entry_date`` falls in a locked period of the business."""
    from sqlalchemy import select

    lock = session.scalar(
        select(LedgerPeriodLock).where(
            LedgerPeriodLock.business_id == business_id,
            LedgerPeriodLock.period_start == period_of(entry_date),
        )
    )
    return lock is not None


def require_period_open(session: Session, *, business_id: UUID, entry_date: date) -> None:
    """Refuse a posting dated in a locked period, with a designed error.

    This is the guard the posting path calls before writing anything:
    a locked period rejects the posting outright — no entry, no
    audit row, no partial state.
    """
    if is_period_locked(session, business_id=business_id, entry_date=entry_date):
        raise LedgerPeriodLockedError(
            f"Period {period_label(period_of(entry_date))} is locked: "
            "postings dated in a locked period are refused. "
            "Unlock the period first (owner only)."
        )


def lock_period(
    session: Session,
    *,
    business_id: UUID,
    period: date,
    actor_subject: str | None = None,
) -> LedgerPeriodLock:
    """Lock a period. Idempotent: locking an already-locked period
    returns the existing lock instead of creating a second row."""
    from sqlalchemy import select

    start = period_of(period)
    existing = session.scalar(
        select(LedgerPeriodLock).where(
            LedgerPeriodLock.business_id == business_id,
            LedgerPeriodLock.period_start == start,
        )
    )
    if existing is not None:
        return existing
    lock = LedgerPeriodLock(
        business_id=business_id,
        period_start=start,
        locked_by_subject=actor_subject,
    )
    session.add(lock)
    session.flush()
    session.add(
        AuditEvent(
            business_id=business_id,
            actor_subject=actor_subject,
            action="ledger_period.locked",
            target_type="ledger_period_lock",
            target_id=str(lock.id),
            change_summary=f"Period {period_label(start)} locked.",
        )
    )
    session.flush()
    return lock


def unlock_period(
    session: Session,
    *,
    business_id: UUID,
    period: date,
    actor_subject: str | None = None,
) -> date:
    """Unlock a period (deletes the lock row) and return its first day.

    Unlocking a period that is not locked is a designed error — the
    caller asked to change state that does not exist.
    """
    from sqlalchemy import select

    start = period_of(period)
    lock = session.scalar(
        select(LedgerPeriodLock).where(
            LedgerPeriodLock.business_id == business_id,
            LedgerPeriodLock.period_start == start,
        )
    )
    if lock is None:
        raise ValueError(f"Period {period_label(start)} is not locked.")
    session.delete(lock)
    session.add(
        AuditEvent(
            business_id=business_id,
            actor_subject=actor_subject,
            action="ledger_period.unlocked",
            target_type="ledger_period_lock",
            target_id=str(lock.id),
            change_summary=f"Period {period_label(start)} unlocked.",
        )
    )
    session.flush()
    return start
