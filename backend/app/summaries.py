"""Scheduled management summaries (3A-256 C6, T47).

A scheduled summary is a ``Notification`` row (``kind =
'scheduled_summary'``) whose content is the morning-brief engine
(``assistant_brief.build_brief``) — the four brief sections plus the
brief ``summary`` text as the headline. No new indicators, no new
calculations, no salary/payroll field anywhere in the content.

Delivery is in-app only (manager decision 2026-11-29 ~05:30 EET):
the row is created with ``status = 'sent'`` and ``sent_at`` set at
generation — in-app publication IS the delivery, so no provider,
worker or cron is involved. The schedule lives in business settings
keys (``summaries.schedule.*``); generation is lazy — the frontend
calls ``POST /summaries/generate`` on workspace load, and at most
ONE due summary is produced per call (the most recent due period;
older missed periods are skipped, NOT backfilled).

The bell counts ``status = 'sent'`` rows with ``read_at IS NULL``;
opening the notification center marks delivered summaries read.
The stored ``payload`` is the brief snapshot, so a delivered summary
keeps its detail and its CSV download renders the snapshot instead
of recomputed live data.
"""
from __future__ import annotations

import re
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.assistant_brief import brief_enabled, build_brief
from app.data_exchange import export_csv
from app.models import AuditEvent, Business, BusinessSetting, Notification

SUMMARY_KIND = "scheduled_summary"
SCHEDULE_ENABLED_KEY = "summaries.schedule.enabled"
SCHEDULE_FREQUENCY_KEY = "summaries.schedule.frequency"
SCHEDULE_TIME_KEY = "summaries.schedule.time"
SCHEDULE_WEEKDAY_KEY = "summaries.schedule.weekday"
FREQUENCIES = ("daily", "weekly")
_DEFAULT_FREQUENCY = "daily"
_DEFAULT_TIME = "08:00"
_DEFAULT_WEEKDAY = 0  # Monday
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_BODY_LIMIT = 1000
CSV_COLUMNS = ("section", "label", "detail", "amount", "currency_code")


def _setting(session: Session, *, business_id: UUID, key: str) -> str | None:
    return session.scalar(select(BusinessSetting.setting_value).where(
        BusinessSetting.business_id == business_id,
        BusinessSetting.setting_key == key,
    ))


def _business_timezone(session: Session, business_id: UUID) -> tuple[str, ZoneInfo]:
    """Mirror ``assistant_brief._business_timezone``: the business's
    own timezone, UTC when unset or unknown."""
    name = session.scalar(select(Business.timezone).where(Business.id == business_id))
    if name:
        try:
            return name, ZoneInfo(name)
        except ZoneInfoNotFoundError:
            pass
    return "UTC", ZoneInfo("UTC")


def schedule_for(session: Session, *, business_id: UUID) -> dict:
    """The summary schedule, with safe defaults for absent or invalid
    stored values (an unknown stored value falls back instead of
    breaking generation — the same philosophy as ``dialect_for``).
    Defaults: enabled (absent = ON, like the morning brief), daily,
    08:00 business-local time, Monday for weekly."""
    enabled_row = _setting(session, business_id=business_id, key=SCHEDULE_ENABLED_KEY)
    enabled = True if enabled_row is None else enabled_row.strip().casefold() not in (
        "false", "0", "no", "off")
    frequency_row = _setting(session, business_id=business_id, key=SCHEDULE_FREQUENCY_KEY)
    frequency = (frequency_row.strip().casefold()
                 if frequency_row and frequency_row.strip().casefold() in FREQUENCIES
                 else _DEFAULT_FREQUENCY)
    time_row = _setting(session, business_id=business_id, key=SCHEDULE_TIME_KEY)
    schedule_time = (time_row.strip()
                     if time_row and _TIME_RE.fullmatch(time_row.strip())
                     else _DEFAULT_TIME)
    weekday_row = _setting(session, business_id=business_id, key=SCHEDULE_WEEKDAY_KEY)
    try:
        weekday = int(weekday_row.strip()) if weekday_row else _DEFAULT_WEEKDAY
    except (ValueError, AttributeError):
        weekday = _DEFAULT_WEEKDAY
    if weekday not in range(7):
        weekday = _DEFAULT_WEEKDAY
    return {
        "enabled": enabled,
        "frequency": frequency,
        "time": schedule_time,
        "weekday": weekday,
    }


def most_recent_due_date(schedule: dict, *, now: datetime, tz: ZoneInfo) -> date:
    """The latest due date whose scheduled time has passed: today at
    the schedule time for daily (yesterday when the time has not come
    yet), the most recent matching weekday at the schedule time for
    weekly."""
    local_now = now.astimezone(tz)
    scheduled = time.fromisoformat(schedule["time"])
    if schedule["frequency"] == "weekly":
        days_back = (local_now.weekday() - schedule["weekday"]) % 7
        candidate = datetime.combine(local_now.date() - timedelta(days=days_back),
                                     scheduled, tzinfo=tz)
        if candidate > local_now:
            candidate -= timedelta(days=7)
        return candidate.date()
    candidate = datetime.combine(local_now.date(), scheduled, tzinfo=tz)
    if candidate > local_now:
        candidate -= timedelta(days=1)
    return candidate.date()


def deduplication_key_for(period: date, frequency: str) -> str:
    """One row per business + period + frequency — the database
    unique constraint on (business_id, deduplication_key) enforces
    the once-per-period rule even under a concurrent double call."""
    return f"summary:{period.isoformat()}:{frequency}"


def _fit_body(text: str) -> str:
    """The notification body column holds 1000 characters; the brief
    summary is short by construction, but never let a long one fail
    the insert — trim at a word boundary with an ellipsis."""
    if len(text) <= _BODY_LIMIT:
        return text
    cut = text[:_BODY_LIMIT - 1].rsplit(" ", 1)[0]
    return (cut or text[:_BODY_LIMIT - 1]) + "…"


def generate_summary(session: Session, *, business_id: UUID,
                     actor_subject: str, now: datetime | None = None) -> dict:
    """Generate the due summary for a business, idempotently.

    Returns ``{"generated": bool, "reason": str | None, "summary":
    Notification | None}``. ``reason`` is one of ``brief_disabled``,
    ``schedule_disabled`` or ``already_delivered`` when nothing was
    created. ``now`` is injectable so tests can pin the due period;
    production passes nothing (real current time)."""
    moment = now or datetime.now(UTC)
    if not brief_enabled(session, business_id=business_id):
        return {"generated": False, "reason": "brief_disabled", "summary": None}
    schedule = schedule_for(session, business_id=business_id)
    if not schedule["enabled"]:
        return {"generated": False, "reason": "schedule_disabled", "summary": None}
    _timezone_name, tz = _business_timezone(session, business_id)
    period = most_recent_due_date(schedule, now=moment, tz=tz)
    key = deduplication_key_for(period, schedule["frequency"])
    existing = session.scalar(select(Notification).where(
        Notification.business_id == business_id,
        Notification.kind == SUMMARY_KIND,
        Notification.deduplication_key == key,
    ))
    if existing is not None:
        return {"generated": False, "reason": "already_delivered", "summary": existing}
    brief = build_brief(session, business_id=business_id, now=moment)
    if not brief["enabled"]:
        return {"generated": False, "reason": "brief_disabled", "summary": None}
    due_at = datetime.combine(period, time.fromisoformat(schedule["time"]),
                              tzinfo=tz).astimezone(UTC)
    title = (
        f"الملخص {'اليومي' if schedule['frequency'] == 'daily' else 'الأسبوعي'}"
        f" — {period.isoformat()}"
    )
    row = Notification(
        business_id=business_id,
        kind=SUMMARY_KIND,
        title=title,
        body=_fit_body(brief["summary"] or ""),
        status="sent",
        deduplication_key=key,
        scheduled_at=due_at,
        sent_at=moment,
        payload=brief,
    )
    session.add(row)
    session.add(AuditEvent(
        business_id=business_id, actor_subject=actor_subject,
        action="summary.generated", target_type="notification",
        change_summary=f"Scheduled summary generated for {period.isoformat()} "
                       f"({schedule['frequency']})",
    ))
    session.flush()
    return {"generated": True, "reason": None, "summary": row}


def mark_summaries_read(session: Session, *, business_id: UUID,
                        actor_subject: str, now: datetime | None = None) -> int:
    """Mark every delivered, unread scheduled summary read. Returns
    the count marked. Only summaries move — manual notifications are
    never ``sent``, so they are untouched. Audited only when at least
    one row moves (a no-op call writes nothing)."""
    moment = now or datetime.now(UTC)
    result = session.execute(update(Notification).where(
        Notification.business_id == business_id,
        Notification.kind == SUMMARY_KIND,
        Notification.status == "sent",
        Notification.read_at.is_(None),
    ).values(read_at=moment))
    marked = result.rowcount or 0
    if marked:
        session.add(AuditEvent(
            business_id=business_id, actor_subject=actor_subject,
            action="summary.read", target_type="notification",
            change_summary=f"{marked} scheduled summaries marked read",
        ))
        session.flush()
    return marked


def summary_csv(payload: dict) -> str:
    """Render a delivered summary's stored snapshot as CSV (the
    management-report download). Sections are rows; amounts always
    name their currency; the snapshot is rendered, never recomputed.
    Bounded: at most 5 items per section plus the headline."""
    rows: list[dict] = [{
        "section": "summary",
        "label": payload.get("summary") or "",
        "detail": payload.get("date") or "",
        "amount": "",
        "currency_code": "",
    }]
    for item in payload.get("overdue_invoices") or []:
        rows.append({
            "section": "overdue_invoices",
            "label": item.get("invoice_number") or "",
            "detail": (
                f"{item.get('customer_name') or ''} — "
                f"{item.get('days_overdue')} days overdue, "
                f"due {item.get('due_date') or ''}"
            ),
            "amount": item.get("outstanding") or "",
            "currency_code": item.get("currency_code") or "",
        })
    for item in payload.get("low_stock") or []:
        rows.append({
            "section": "low_stock",
            "label": item.get("name") or "",
            "detail": item.get("state") or "",
            "amount": item.get("stock_quantity") or "",
            "currency_code": "",
        })
    for item in payload.get("recurring_due_tomorrow") or []:
        rows.append({
            "section": "recurring_due_tomorrow",
            "label": item.get("customer_name") or item.get("schedule_id") or "",
            "detail": f"next run {item.get('next_run_at') or ''}",
            "amount": "",
            "currency_code": "",
        })
    for item in payload.get("sales_growth") or []:
        change = item.get("change_pct")
        detail = (
            f"current {item.get('current_total')} vs previous "
            f"{item.get('previous_total')}"
        )
        if change is not None:
            detail += f" ({change:+.1f}%)"
        else:
            detail += " (no previous window)"
        rows.append({
            "section": "sales_growth",
            "label": item.get("currency_code") or "",
            "detail": detail,
            "amount": item.get("current_total") or "",
            "currency_code": item.get("currency_code") or "",
        })
    return export_csv(rows, columns=CSV_COLUMNS)
