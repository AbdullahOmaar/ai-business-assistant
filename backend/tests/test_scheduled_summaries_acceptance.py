"""3A-256 C6 step 4 — acceptance cycle for scheduled summaries (T47).

One connected journey per test, all through the real API where the
clock allows it: schedule -> lazy generation at the due time ->
center + bell -> download. The generation step itself is driven
through the service with the pinned now (the API generate path,
which reads the real clock, is covered in
test_scheduled_summaries.py); everything a member sees — list,
detail, CSV, read-all — goes through the API.

The fixture mirrors test_scheduled_summaries.py (same pinned date
2026-11-29, Africa/Cairo) so the section counts are deterministic.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID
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
    Employee,
    Invoice,
    MembershipRole,
    Notification,
    PayrollRecord,
    Product,
    RecurringInvoiceSchedule,
    StockMovement,
)
from app.security import AuthenticatedPrincipal
from app.summaries import SUMMARY_KIND, generate_summary

OWNER = "summaries-acceptance-owner"
STAFF = "summaries-acceptance-staff"
CAIRO = ZoneInfo("Africa/Cairo")
PINNED_NOW = datetime(2026, 11, 29, 10, 0, tzinfo=CAIRO)  # a Sunday, after 08:00
PINNED_DATE = PINNED_NOW.date()
FORBIDDEN = ("salary", "payroll", "wage", "راتب")


@pytest.fixture
def acceptance_env(monkeypatch):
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
                              json={"name": "Summary acceptance", "currency_code": "EGP"})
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


# --- acceptance cycle -----------------------------------------------------

def test_full_cycle_schedule_generate_center_bell_download(acceptance_env):
    """Schedule -> lazy generation at the due time -> center + bell ->
    download -> mark read (the bell clears). Staff reads the same
    center, list, detail and CSV as the owner."""
    env = acceptance_env
    client = env["client"]
    # (a) Schedule: daily 08:00, enabled (the documented defaults,
    # written explicitly so the cycle does not depend on them).
    _set_setting(env, "summaries.schedule.enabled", "true")
    _set_setting(env, "summaries.schedule.frequency", "daily")
    _set_setting(env, "summaries.schedule.time", "08:00")
    # (b) Lazy generation at the due time (pinned): one sent summary.
    with app.state.session_factory() as session:
        result = generate_summary(session, business_id=env["uuid"],
                                  actor_subject=OWNER, now=PINNED_NOW)
        assert result["generated"] is True
        summary_id = str(result["summary"].id)
        assert result["summary"].deduplication_key == "summary:2026-11-29:daily"
        assert result["summary"].status == "sent"
        assert result["summary"].sent_at is not None
        session.commit()
    # (c) Center + bell: the list shows it unread (read_at NULL is the
    # bell's condition); the detail carries all four sections.
    listed = client.get(f"{_base(env)}/summaries")
    assert listed.status_code == 200, listed.text
    rows = listed.json()
    assert len(rows) == 1
    assert rows[0]["id"] == summary_id
    assert rows[0]["status"] == "sent"
    assert rows[0]["read_at"] is None
    assert "payload" not in rows[0]  # the list stays light
    detail = client.get(f"{_base(env)}/summaries/{summary_id}")
    assert detail.status_code == 200, detail.text
    payload = detail.json()["payload"]
    assert len(payload["overdue_invoices"]) == 1
    assert payload["overdue_invoices"][0]["invoice_number"] == "INV-OVERDUE-1"
    assert len(payload["low_stock"]) == 1
    assert payload["low_stock"][0]["name"] == "ملح"
    assert len(payload["recurring_due_tomorrow"]) == 1
    assert len(payload["sales_growth"]) == 1
    # (d) Download renders the stored snapshot.
    csv_response = client.get(f"{_base(env)}/summaries/{summary_id}.csv")
    assert csv_response.status_code == 200, csv_response.text
    assert csv_response.headers["content-type"].startswith("text/csv")
    assert "INV-OVERDUE-1" in csv_response.text
    assert "ملح" in csv_response.text
    # (e) Opening the center marks it read — the bell clears.
    read = client.post(f"{_base(env)}/summaries/read-all", json={})
    assert read.status_code == 200, read.text
    assert read.json() == {"marked": 1}
    assert client.get(f"{_base(env)}/summaries").json()[0]["read_at"] is not None
    assert client.post(f"{_base(env)}/summaries/read-all", json={}).json() == {"marked": 0}
    assert "summary.generated" in _audit_actions(env)
    assert "summary.read" in _audit_actions(env)
    # (f) A staff member reads the same center, detail and CSV.
    _as(env, STAFF)
    assert client.get(f"{_base(env)}/summaries").status_code == 200
    assert client.get(f"{_base(env)}/summaries/{summary_id}").status_code == 200
    assert client.get(f"{_base(env)}/summaries/{summary_id}.csv").status_code == 200


def test_acceptance_payroll_secrecy_end_to_end(acceptance_env):
    """With a salaried employee AND a payroll record in the business,
    the generated summary — payload, title, body, API detail and CSV —
    contains no salary figure, no payroll word and no employee name."""
    env = acceptance_env
    with app.state.session_factory() as session:
        employee = Employee(
            business_id=env["uuid"], name="أحمد السائق",
            monthly_salary=Decimal(12000), wage_basis="monthly",
        )
        session.add(employee)
        session.flush()
        session.add(PayrollRecord(
            business_id=env["uuid"], employee_id=employee.id, period="2026-11",
            base_salary=Decimal(12000), net_pay=Decimal(12000),
            created_by_subject=OWNER,
        ))
        session.commit()
    with app.state.session_factory() as session:
        result = generate_summary(session, business_id=env["uuid"],
                                  actor_subject=OWNER, now=PINNED_NOW)
        assert result["generated"] is True
        row = result["summary"]
        session.commit()
    haystack = (
        " ".join(_walk_strings(row.payload)).casefold()
        + " " + row.title.casefold() + " " + row.body.casefold()
    )
    for forbidden in (*FORBIDDEN, "أحمد السائق", "12000"):
        assert forbidden not in haystack
    detail = env["client"].get(f"{_base(env)}/summaries/{row.id}")
    assert detail.status_code == 200, detail.text
    assert "12000" not in detail.text
    assert "أحمد" not in detail.text
    csv_text = env["client"].get(f"{_base(env)}/summaries/{row.id}.csv").text
    assert "12000" not in csv_text
    assert "أحمد" not in csv_text


def test_acceptance_same_period_generates_once(acceptance_env, monkeypatch):
    """Three generate attempts for the same period (service twice,
    API once) leave exactly one Notification row and one
    summary.generated audit event."""
    env = acceptance_env
    client = env["client"]
    # The API generate passes no ``now``, so it reads the clock
    # through the ``datetime`` name inside app.summaries. Pin that
    # name to PINNED_NOW — the freeze pattern from
    # test_business_timezone_reporting.py / answer_eval/freeze.py —
    # so the API's due period is the pinned period on ANY calendar
    # date (before this pin the test only passed when the real date
    # was 2026-11-29). With the schedule time at 00:00 the pinned
    # 10:00 is past due, so the most recent due period is the pinned
    # date itself — the same period the service calls generate.
    from app import summaries as summaries_module

    real_datetime = summaries_module.datetime

    class FrozenDateTime(real_datetime):
        @classmethod
        def now(cls, tz=None):
            return PINNED_NOW if tz is None else PINNED_NOW.astimezone(tz)

    monkeypatch.setattr(summaries_module, "datetime", FrozenDateTime)
    _set_setting(env, "summaries.schedule.time", "00:00")
    with app.state.session_factory() as session:
        first = generate_summary(session, business_id=env["uuid"],
                                 actor_subject=OWNER, now=PINNED_NOW)
        assert first["generated"] is True
        session.commit()
        second = generate_summary(session, business_id=env["uuid"],
                                  actor_subject=OWNER, now=PINNED_NOW)
        assert second["generated"] is False
        assert second["reason"] == "already_delivered"
        assert second["summary"].id == first["summary"].id
        session.commit()
    again = client.post(f"{_base(env)}/summaries/generate", json={})
    assert again.status_code == 200, again.text
    assert again.json()["generated"] is False
    assert again.json()["reason"] == "already_delivered"
    assert again.json()["summary"]["id"] == str(first["summary"].id)
    assert len(_summaries(env)) == 1
    assert _audit_actions(env).count("summary.generated") == 1
