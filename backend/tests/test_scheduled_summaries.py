"""3A-256 C6 — scheduled management summaries (T47).

A scheduled summary is a Notification row (kind='scheduled_summary')
whose content is the morning-brief engine: the four brief sections
plus the brief summary text as the headline. Delivery is in-app
only — the row is created with status='sent' at generation; the
bell counts sent rows with read_at NULL; the stored payload is the
snapshot the CSV download renders. Generation is lazy and
idempotent: one row per business + period, at most one due summary
per call, no backfill of missed periods.

Seed data is relative to a pinned date (2026-11-29, Africa/Cairo)
so the service-level assertions are day-independent; the API-level
tests assert shape, not section counts.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.models import (
    AuditEvent,
    Base,
    Business,
    BusinessMembership,
    BusinessSetting,
    Customer,
    Invoice,
    MembershipRole,
    Notification,
    Product,
    RecurringInvoiceSchedule,
    StockMovement,
)
from app.security import AuthenticatedPrincipal
from app.summaries import (
    SUMMARY_KIND,
    deduplication_key_for,
    generate_summary,
    mark_summaries_read,
    most_recent_due_date,
    schedule_for,
    summary_csv,
)

OWNER = "summaries-test-owner"
STAFF = "summaries-test-staff"
OUTSIDER = "summaries-test-outsider"
CAIRO = ZoneInfo("Africa/Cairo")
PINNED_NOW = datetime(2026, 11, 29, 10, 0, tzinfo=CAIRO)  # a Sunday, after 08:00
PINNED_DATE = PINNED_NOW.date()
FORBIDDEN_KEYS = ("salary", "payroll", "wage", "راتب")


@pytest.fixture
def summary_env(monkeypatch):
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    current_subject = {"value": OWNER}
    previous_factory = getattr(app.state, "session_factory", None)
    previous_resolver = getattr(app.state, "principal_resolver", None)
    app.state.session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    app.state.principal_resolver = lambda request: AuthenticatedPrincipal(current_subject["value"])
    monkeypatch.delenv("PLATFORM_SUPER_ADMIN_UIDS", raising=False)
    try:
        client = TestClient(app)
        created = client.post("/api/v1/businesses",
                              json={"name": "Summary test", "currency_code": "EGP"})
        assert created.status_code == 201
        business_id = created.json()["id"]
        business_uuid = UUID(business_id)
        now = PINNED_NOW
        with app.state.session_factory() as session:
            business = session.get(Business, business_uuid)
            business.timezone = "Africa/Cairo"
            session.add(BusinessMembership(
                business_id=business_uuid, user_subject=STAFF, role=MembershipRole.STAFF,
            ))
            customer = Customer(business_id=business_uuid, name="سوبر ماركت النور")
            session.add(customer)
            session.flush()
            # Overdue: issued 20 days ago, due 5 days ago — outside
            # both sales windows, so it cannot pollute growth.
            session.add(Invoice(
                business_id=business_uuid, customer_id=customer.id,
                invoice_number="INV-OVERDUE-1", status="issued", currency_code="EGP",
                subtotal=Decimal(3400), tax_total=Decimal(0),
                discount_total=Decimal(0), total=Decimal(3400),
                issue_date=now + timedelta(days=-20),
                due_date=now + timedelta(days=-5),
            ))
            # Growth: one in the current 7-day window, one in the previous.
            session.add(Invoice(
                business_id=business_uuid, customer_id=customer.id,
                invoice_number="INV-CUR-EGP", status="issued", currency_code="EGP",
                subtotal=Decimal(1000), tax_total=Decimal(0),
                discount_total=Decimal(0), total=Decimal(1000),
                issue_date=now + timedelta(days=-3),
            ))
            session.add(Invoice(
                business_id=business_uuid, customer_id=customer.id,
                invoice_number="INV-PREV-EGP", status="issued", currency_code="EGP",
                subtotal=Decimal(500), tax_total=Decimal(0),
                discount_total=Decimal(0), total=Decimal(500),
                issue_date=now + timedelta(days=-10),
            ))
            # Low stock: ملح out of stock (5 opening - 5 sold).
            product = Product(
                business_id=business_uuid, name="ملح", unit_price=Decimal(10),
                is_stock_tracked=True, is_active=True,
            )
            session.add(product)
            session.flush()
            session.add(StockMovement(
                business_id=business_uuid, product_id=product.id,
                movement_type="opening", quantity_delta=Decimal(5),
            ))
            session.add(StockMovement(
                business_id=business_uuid, product_id=product.id,
                movement_type="sale", quantity_delta=Decimal(-5),
            ))
            # Recurring due tomorrow (business-local).
            tomorrow = PINNED_DATE + timedelta(days=1)
            session.add(RecurringInvoiceSchedule(
                business_id=business_uuid, customer_id=customer.id,
                interval_days=30, timezone="Africa/Cairo",
                next_run_at=datetime.combine(tomorrow, datetime.min.time(), tzinfo=CAIRO),
                is_active=True,
            ))
            session.commit()
        yield {"client": client, "business_id": business_id, "uuid": business_uuid,
               "subject": current_subject, "engine": engine}
    finally:
        if previous_factory is None:
            if hasattr(app.state, "session_factory"):
                del app.state.session_factory
        else:
            app.state.session_factory = previous_factory
        if previous_resolver is None:
            if hasattr(app.state, "principal_resolver"):
                del app.state.principal_resolver
        else:
            app.state.principal_resolver = previous_resolver
        engine.dispose()


def _as(env, subject: str):
    env["subject"]["value"] = subject


def _base(env):
    return f"/api/v1/businesses/{env['business_id']}"


def _set_setting(env, key: str, value: str):
    """Upsert one setting (the real settings API upserts; a plain
    insert would leave duplicate rows for the same key)."""
    with app.state.session_factory() as session:
        existing = session.scalar(select(BusinessSetting).where(
            BusinessSetting.business_id == env["uuid"],
            BusinessSetting.setting_key == key))
        if existing is None:
            session.add(BusinessSetting(
                business_id=env["uuid"], setting_key=key, setting_value=value))
        else:
            existing.setting_value = value
        session.commit()


def _summaries(env):
    with app.state.session_factory() as session:
        return session.scalars(select(Notification).where(
            Notification.business_id == env["uuid"],
            Notification.kind == SUMMARY_KIND)).all()


def _audit_actions(env):
    with app.state.session_factory() as session:
        return [row.action for row in session.scalars(select(AuditEvent).where(
            AuditEvent.business_id == env["uuid"])).all()]


def _walk_strings(value, found=None):
    found = [] if found is None else found
    if isinstance(value, str):
        found.append(value)
    elif isinstance(value, dict):
        for key, item in value.items():
            found.append(str(key))
            _walk_strings(item, found)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _walk_strings(item, found)
    return found


# --- schedule -------------------------------------------------------------

def test_schedule_defaults_and_invalid_values(summary_env):
    env = summary_env
    with app.state.session_factory() as session:
        assert schedule_for(session, business_id=env["uuid"]) == {
            "enabled": True, "frequency": "daily", "time": "08:00", "weekday": 0,
        }
    _set_setting(env, "summaries.schedule.frequency", "hourly")
    _set_setting(env, "summaries.schedule.time", "25:00")
    _set_setting(env, "summaries.schedule.weekday", "9")
    with app.state.session_factory() as session:
        assert schedule_for(session, business_id=env["uuid"]) == {
            "enabled": True, "frequency": "daily", "time": "08:00", "weekday": 0,
        }
    _set_setting(env, "summaries.schedule.weekday", "abc")
    _set_setting(env, "summaries.schedule.enabled", "false")
    _set_setting(env, "summaries.schedule.frequency", "weekly")
    _set_setting(env, "summaries.schedule.time", "07:30")
    _set_setting(env, "summaries.schedule.weekday", "4")
    with app.state.session_factory() as session:
        assert schedule_for(session, business_id=env["uuid"]) == {
            "enabled": False, "frequency": "weekly", "time": "07:30", "weekday": 4,
        }


def test_due_date_math_daily_and_weekly():
    daily = {"enabled": True, "frequency": "daily", "time": "08:00", "weekday": 0}
    # Sunday 2026-11-29 10:00 Cairo — after 08:00, so today is due.
    assert most_recent_due_date(daily, now=PINNED_NOW, tz=CAIRO) == PINNED_DATE
    # Same day 07:00 — the time has not come yet, so yesterday is due.
    assert most_recent_due_date(
        daily, now=datetime(2026, 11, 29, 7, 0, tzinfo=CAIRO), tz=CAIRO
    ) == PINNED_DATE - timedelta(days=1)
    weekly = {"enabled": True, "frequency": "weekly", "time": "08:00", "weekday": 0}
    # Sunday, weekly on Monday: the most recent Monday is 6 days back.
    assert most_recent_due_date(weekly, now=PINNED_NOW, tz=CAIRO) == PINNED_DATE - timedelta(days=6)
    # Monday 2026-11-30 08:30 — today is the due day.
    assert most_recent_due_date(
        weekly, now=datetime(2026, 11, 30, 8, 30, tzinfo=CAIRO), tz=CAIRO
    ) == datetime(2026, 11, 30).date()
    # Monday 07:00 — last Monday.
    assert most_recent_due_date(
        weekly, now=datetime(2026, 11, 30, 7, 0, tzinfo=CAIRO), tz=CAIRO
    ) == datetime(2026, 11, 23).date()


# --- generation -----------------------------------------------------------

def test_generate_creates_one_sent_summary(summary_env):
    env = summary_env
    with app.state.session_factory() as session:
        result = generate_summary(session, business_id=env["uuid"],
                                  actor_subject=OWNER, now=PINNED_NOW)
        assert result["generated"] is True
        assert result["reason"] is None
        row = result["summary"]
        assert row.kind == SUMMARY_KIND
        assert row.status == "sent"
        assert row.sent_at is not None
        assert row.read_at is None
        assert row.deduplication_key == deduplication_key_for(PINNED_DATE, "daily")
        assert row.deduplication_key == "summary:2026-11-29:daily"
        assert row.scheduled_at.date() == PINNED_DATE
        assert "2026-11-29" in row.title
        payload = row.payload
        assert payload["enabled"] is True
        assert payload["date"] == "2026-11-29"
        assert len(payload["overdue_invoices"]) == 1
        assert payload["overdue_invoices"][0]["invoice_number"] == "INV-OVERDUE-1"
        assert len(payload["low_stock"]) == 1
        assert payload["low_stock"][0]["name"] == "ملح"
        assert len(payload["recurring_due_tomorrow"]) == 1
        assert len(payload["sales_growth"]) == 1
        assert payload["sales_growth"][0]["currency_code"] == "EGP"
        assert "INV-OVERDUE-1" in row.body
        session.commit()
    assert "summary.generated" in _audit_actions(env)
    assert len(_summaries(env)) == 1


def test_generate_is_idempotent(summary_env):
    env = summary_env
    with app.state.session_factory() as session:
        first = generate_summary(session, business_id=env["uuid"],
                                 actor_subject=OWNER, now=PINNED_NOW)
        session.commit()
        second = generate_summary(session, business_id=env["uuid"],
                                  actor_subject=OWNER, now=PINNED_NOW)
        assert second["generated"] is False
        assert second["reason"] == "already_delivered"
        assert second["summary"].id == first["summary"].id
        session.commit()
    assert len(_summaries(env)) == 1
    assert _audit_actions(env).count("summary.generated") == 1


def test_generate_skips_missed_periods_without_backfill(summary_env):
    env = summary_env
    with app.state.session_factory() as session:
        first = generate_summary(session, business_id=env["uuid"],
                                 actor_subject=OWNER, now=PINNED_NOW)
        assert first["generated"] is True
        session.commit()
        # Three days later: only the most recent due period is created;
        # the two missed days are skipped, not backfilled.
        later = PINNED_NOW + timedelta(days=3)
        second = generate_summary(session, business_id=env["uuid"],
                                  actor_subject=OWNER, now=later)
        assert second["generated"] is True
        assert second["summary"].deduplication_key == "summary:2026-12-02:daily"
        session.commit()
    rows = _summaries(env)
    assert len(rows) == 2
    assert {row.deduplication_key for row in rows} == {
        "summary:2026-11-29:daily", "summary:2026-12-02:daily"}


def test_generate_respects_brief_off_switch(summary_env):
    env = summary_env
    _set_setting(env, "assistant.morning_brief.enabled", "false")
    with app.state.session_factory() as session:
        result = generate_summary(session, business_id=env["uuid"],
                                  actor_subject=OWNER, now=PINNED_NOW)
        assert result == {"generated": False, "reason": "brief_disabled", "summary": None}
        session.commit()
    assert _summaries(env) == []


def test_generate_respects_schedule_off_switch(summary_env):
    env = summary_env
    _set_setting(env, "summaries.schedule.enabled", "false")
    with app.state.session_factory() as session:
        result = generate_summary(session, business_id=env["uuid"],
                                  actor_subject=OWNER, now=PINNED_NOW)
        assert result == {"generated": False, "reason": "schedule_disabled", "summary": None}
        session.commit()
    assert _summaries(env) == []


def test_weekly_schedule_uses_weekday_period(summary_env):
    env = summary_env
    _set_setting(env, "summaries.schedule.frequency", "weekly")
    _set_setting(env, "summaries.schedule.weekday", "0")
    with app.state.session_factory() as session:
        result = generate_summary(session, business_id=env["uuid"],
                                  actor_subject=OWNER, now=PINNED_NOW)
        assert result["generated"] is True
        # Sunday 2026-11-29, weekly on Monday: the period is Mon 2026-11-23.
        assert result["summary"].deduplication_key == "summary:2026-11-23:weekly"
        session.commit()


# --- payroll secrecy ------------------------------------------------------

def test_summary_carries_no_payroll_or_salary_fields(summary_env):
    env = summary_env
    with app.state.session_factory() as session:
        result = generate_summary(session, business_id=env["uuid"],
                                  actor_subject=OWNER, now=PINNED_NOW)
        assert result["generated"] is True
        payload = result["summary"].payload
        session.commit()
    assert set(payload) == {
        "generated_at", "business_timezone", "date", "enabled", "dialect",
        "summary", "overdue_invoices", "low_stock", "recurring_due_tomorrow",
        "sales_growth", "low_stock_threshold", "limitations",
    }
    haystack = " ".join(_walk_strings(payload)).casefold()
    for forbidden in FORBIDDEN_KEYS:
        assert forbidden not in haystack
    assert "salary" not in result["summary"].body.casefold()
    assert "salary" not in result["summary"].title.casefold()


# --- read-all -------------------------------------------------------------

def test_mark_read_only_touches_summaries(summary_env):
    env = summary_env
    with app.state.session_factory() as session:
        generate_summary(session, business_id=env["uuid"],
                         actor_subject=OWNER, now=PINNED_NOW)
        manual = Notification(
            business_id=env["uuid"], kind="reports", title="Manual",
            body="Manual notice", status="pending", deduplication_key="manual-1",
        )
        session.add(manual)
        session.commit()
        assert mark_summaries_read(session, business_id=env["uuid"],
                                   actor_subject=OWNER, now=PINNED_NOW) == 1
        session.commit()
        assert mark_summaries_read(session, business_id=env["uuid"],
                                   actor_subject=OWNER, now=PINNED_NOW) == 0
        session.commit()
    rows = _summaries(env)
    assert len(rows) == 1
    assert rows[0].read_at is not None
    with app.state.session_factory() as session:
        manual_row = session.scalar(select(Notification).where(
            Notification.business_id == env["uuid"],
            Notification.deduplication_key == "manual-1"))
        assert manual_row.read_at is None
        assert manual_row.status == "pending"
    assert "summary.read" in _audit_actions(env)


# --- CSV snapshot ---------------------------------------------------------

def test_summary_csv_renders_the_stored_snapshot(summary_env):
    env = summary_env
    with app.state.session_factory() as session:
        result = generate_summary(session, business_id=env["uuid"],
                                  actor_subject=OWNER, now=PINNED_NOW)
        payload = result["summary"].payload
        session.commit()
    text = summary_csv(payload)
    lines = text.splitlines()
    assert lines[0] == "section,label,detail,amount,currency_code"
    assert "INV-OVERDUE-1" in text
    assert "ملح" in text
    assert "EGP" in text
    # The CSV renders the snapshot, not live data: a new overdue invoice
    # created after generation must not appear in it.
    with app.state.session_factory() as session:
        customer = session.scalars(select(Customer).where(
            Customer.business_id == env["uuid"])).first()
        session.add(Invoice(
            business_id=env["uuid"], customer_id=customer.id,
            invoice_number="INV-OVERDUE-2", status="issued", currency_code="EGP",
            subtotal=Decimal(100), tax_total=Decimal(0),
            discount_total=Decimal(0), total=Decimal(100),
            issue_date=PINNED_NOW + timedelta(days=-20),
            due_date=PINNED_NOW + timedelta(days=-5),
        ))
        session.commit()
    assert "INV-OVERDUE-2" not in summary_csv(payload)


# --- API ------------------------------------------------------------------

def test_api_generate_list_detail_csv(summary_env):
    env = summary_env
    client = env["client"]
    generated = client.post(f"{_base(env)}/summaries/generate", json={})
    assert generated.status_code == 200, generated.text
    body = generated.json()
    assert body["generated"] is True
    assert body["reason"] is None
    summary_id = body["summary"]["id"]
    assert body["summary"]["status"] == "sent"
    listed = client.get(f"{_base(env)}/summaries")
    assert listed.status_code == 200, listed.text
    rows = listed.json()
    assert len(rows) == 1
    assert rows[0]["id"] == summary_id
    assert "payload" not in rows[0]  # the list stays light; detail carries it
    detail = client.get(f"{_base(env)}/summaries/{summary_id}")
    assert detail.status_code == 200, detail.text
    assert set(detail.json()["payload"]) >= {
        "overdue_invoices", "low_stock", "recurring_due_tomorrow", "sales_growth"}
    csv_response = client.get(f"{_base(env)}/summaries/{summary_id}.csv")
    assert csv_response.status_code == 200, csv_response.text
    assert csv_response.headers["content-type"].startswith("text/csv")
    assert "attachment" in csv_response.headers["content-disposition"]
    assert csv_response.headers["content-disposition"].endswith('.csv"')
    assert "section,label,detail,amount,currency_code" in csv_response.text
    # A second generate is idempotent through the API too.
    again = client.post(f"{_base(env)}/summaries/generate", json={})
    assert again.status_code == 200, again.text
    assert again.json()["generated"] is False
    assert again.json()["reason"] == "already_delivered"
    assert again.json()["summary"]["id"] == summary_id


def test_api_staff_may_generate_read_and_download(summary_env):
    env = summary_env
    client = env["client"]
    _as(env, STAFF)
    generated = client.post(f"{_base(env)}/summaries/generate", json={})
    assert generated.status_code == 200, generated.text
    assert generated.json()["generated"] is True
    summary_id = generated.json()["summary"]["id"]
    assert client.get(f"{_base(env)}/summaries").status_code == 200
    assert client.get(f"{_base(env)}/summaries/{summary_id}").status_code == 200
    assert client.get(f"{_base(env)}/summaries/{summary_id}.csv").status_code == 200
    read = client.post(f"{_base(env)}/summaries/read-all", json={})
    assert read.status_code == 200, read.text
    assert read.json() == {"marked": 1}
    assert client.post(f"{_base(env)}/summaries/read-all", json={}).json() == {"marked": 0}


def test_api_nonmember_denied_and_unknown_summary_404(summary_env):
    env = summary_env
    client = env["client"]
    _as(env, OUTSIDER)
    assert client.post(f"{_base(env)}/summaries/generate", json={}).status_code == 403
    assert client.get(f"{_base(env)}/summaries").status_code == 403
    assert client.get(f"{_base(env)}/summaries/{uuid4()}").status_code == 403
    assert client.post(f"{_base(env)}/summaries/read-all", json={}).status_code == 403
    assert client.get(f"{_base(env)}/summaries/{uuid4()}.csv").status_code == 403
    _as(env, OWNER)
    unknown = str(uuid4())
    assert client.get(f"{_base(env)}/summaries/{unknown}").status_code == 404
    assert client.get(f"{_base(env)}/summaries/{unknown}.csv").status_code == 404
