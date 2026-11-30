"""HR policy settings (C7, 3A-257): leave numbers + the QR token.

Owner decision 1 (2026-11-30): leave = 21 paid days/year + sick +
unpaid, carryover up to 7 days — **and the numbers are editable from
settings, never hardcoded**. The 21 and the 7 below are therefore
only the DEFAULTS a business starts from; the live values are
per-business BusinessSetting rows, written through the existing
owner-only PUT /settings/{key} endpoint and read at policy time
(the same contract as the payroll daily divisor in
``transport_settings``). Changing a number never rewrites a stored
leave request: balances are computed from the CURRENT settings and
the recorded approved requests.

Sick leave: tracked, with an OPTIONAL cap. The owner named no sick
day count, so no cap is invented here: when the business sets
``hr.leave_sick_days`` the value is the cap; while it is unset (or
unparsable) sick leave is uncapped-but-tracked. Unpaid leave is
never capped.

This module owns only the reads + the key/default contract; it
never writes settings.

The attendance token is deliberately NOT a BusinessSetting: it is
a capability secret for the public QR page, and the settings
boundary rejects secret-like keys at write time (and lists values
to any member at read time). It lives in its own table
(``attendance_links``, migration 0030), is generated/rotated only
by the HR API, and is never logged or copied into an audit summary.
"""
from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AttendanceLink, BusinessSetting

# Configuration keys (BusinessSetting rows, per business).
LEAVE_ANNUAL_DAYS_KEY = "hr.leave_annual_days"
LEAVE_CARRYOVER_DAYS_KEY = "hr.leave_carryover_days"
LEAVE_SICK_DAYS_KEY = "hr.leave_sick_days"

# Owner decision 1 defaults (2026-11-30) — starting values only;
# the stored per-business setting always wins when present.
DEFAULT_LEAVE_ANNUAL_DAYS = 21
DEFAULT_LEAVE_CARRYOVER_DAYS = 7

_MIN_DAYS = 0
_MAX_DAYS = 366


def _setting(session: Session, *, business_id: UUID, key: str) -> str | None:
    return session.scalar(
        select(BusinessSetting.setting_value).where(
            BusinessSetting.business_id == business_id,
            BusinessSetting.setting_key == key,
        )
    )


def _days_setting(
    session: Session, *, business_id: UUID, key: str, default: int | None
) -> int | None:
    """A whole-day count in [0, 366]; an unset, unparsable or
    out-of-range stored value falls back to ``default`` so a bad row
    can never break the leave policy."""
    raw = (_setting(session, business_id=business_id, key=key) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    if not _MIN_DAYS <= value <= _MAX_DAYS:
        return default
    return value


def leave_annual_days(session: Session, *, business_id: UUID) -> int:
    """Paid annual leave days per year. DEFAULT 21 (owner decision
    1); the business's own stored value wins."""
    value = _days_setting(
        session, business_id=business_id,
        key=LEAVE_ANNUAL_DAYS_KEY, default=DEFAULT_LEAVE_ANNUAL_DAYS,
    )
    return DEFAULT_LEAVE_ANNUAL_DAYS if value is None else value


def leave_carryover_days(session: Session, *, business_id: UUID) -> int:
    """How many unused annual days may carry into the next year.
    DEFAULT 7 (owner decision 1); the stored value wins."""
    value = _days_setting(
        session, business_id=business_id,
        key=LEAVE_CARRYOVER_DAYS_KEY, default=DEFAULT_LEAVE_CARRYOVER_DAYS,
    )
    return DEFAULT_LEAVE_CARRYOVER_DAYS if value is None else value


def leave_sick_day_cap(session: Session, *, business_id: UUID) -> int | None:
    """The sick-leave cap in days, or None when the business set no
    cap (the default — the owner named no sick count, so sick leave
    is tracked without a cap until the business sets one)."""
    return _days_setting(
        session, business_id=business_id, key=LEAVE_SICK_DAYS_KEY, default=None
    )


def attendance_token(session: Session, *, business_id: UUID) -> str | None:
    """The business's current public-attendance token, or None when
    the owner never generated one (the QR link does not exist yet)."""
    raw = session.scalar(
        select(AttendanceLink.token).where(AttendanceLink.business_id == business_id)
    )
    return (raw or "").strip() or None


def business_id_for_attendance_token(session: Session, *, token: str) -> UUID | None:
    """Resolve a public-attendance token to its business. The token
    is the capability: an unknown token resolves to None and the
    public surface answers a generic 404, so the endpoint is never
    an oracle for which businesses exist."""
    if not token:
        return None
    return session.scalar(
        select(AttendanceLink.business_id).where(AttendanceLink.token == token)
    )
