"""C7 (3A-257 + T51 3A-260): employee lifecycle tests — QR
attendance, leave policy, sole-owner payroll exception, HR switch.

Built on the owner's seven C7 decisions (2026-11-30):

1. Leave balances come from per-business SETTINGS (21 annual days,
   carryover up to 7 by default) — changing the setting changes the
   balance; nothing is hardcoded in the policy path.
2. Leave/shift decisions are the owner's.
3. One fixed shift per business.
4. Attendance registers through a public, rate-limited, token-gated
   QR page (no login) and lands PENDING for owner approval; the
   token lives in its own table, rotates, and never appears in any
   audit summary. (Approval is owner-only in v1 — the role model
   has no manager designation; the deviation is in the PR body.)
5. Absence is recorded; it NEVER mutates a payroll record — proven
   by comparing payroll amounts before/after absence recording.
6. Sole-owner payroll exception: exactly one owner + an explicit
   ``confirm_self_approval`` in the request + a ``payroll.
   self_approved`` audit event; two-owner businesses keep strict
   four-eyes even WITH the confirmation.
7. ``hr.enabled`` (through the general feature resolver) defaults
   OFF: while off, owner surfaces answer the designed 422 and the
   public link is dead; authorization still precedes the switch, so
   staff get the plain 403 either way.

Env-aware fixture (the D2/BYOK pattern): CI's DATABASE_URL when
present, a file sqlite DB locally.
"""
from __future__ import annotations

import os
import tempfile
from datetime import UTC, datetime
from uuid import UUID

_TMP = tempfile.mkdtemp(prefix="aiba-hr-test-")
_DB_PATH = os.path.join(_TMP, "hr.db")
os.environ.setdefault(
    "WORKFLOW_LOCAL_DATA_DIR", os.path.join(_TMP, "workflow-data")
)

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.models import (
    AuditEvent,
    Base,
    BusinessMembership,
    Employee,
    MembershipRole,
    Notification,
)
from app.security import AuthenticatedPrincipal

OWNER_A = "hr-owner-a"
OWNER_A2 = "hr-owner-a2"
STAFF_A = "hr-staff-a"
OWNER_B = "hr-owner-b"
PERIOD = datetime.now(UTC).strftime("%Y-%m")
YEAR = datetime.now(UTC).year


@pytest.fixture(scope="module")
def env():
    existing_url = os.environ.get("DATABASE_URL", "").strip()
    use_env_db = bool(existing_url)
    if use_env_db:
        engine = create_engine(existing_url)
    else:
        engine = create_engine(
            f"sqlite+pysqlite:///{_DB_PATH}",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    previous_factory = getattr(app.state, "session_factory", None)
    previous_resolver = getattr(app.state, "principal_resolver", None)
    previous_database_url = os.environ.get("DATABASE_URL")
    previous_attendance_limit = os.environ.get("RATE_LIMIT_ATTENDANCE_PER_MINUTE")
    app.state.session_factory = factory
    subject = {"value": OWNER_A}
    app.state.principal_resolver = lambda request: AuthenticatedPrincipal(
        subject["value"]
    )
    # The module fires many public calls from one test address; the
    # dedicated rate-limit test narrows the ceiling itself.
    os.environ["RATE_LIMIT_ATTENDANCE_PER_MINUTE"] = "100000"
    with TestClient(app, raise_server_exceptions=False) as client:
        # Startup installs the configured Firebase resolver; this module's
        # explicit synthetic principal is a test-only override after startup.
        app.state.principal_resolver = lambda request: AuthenticatedPrincipal(
            subject["value"]
        )

        def as_user(value: str) -> None:
            subject["value"] = value

        def post(path, payload, expect=(200, 201)):
            response = client.post(path, json=payload)
            assert response.status_code in expect, response.text
            return response.json()

        as_user(OWNER_A)
        a_id = post("/api/v1/businesses", {"name": "HR A", "currency_code": "EGP"})["id"]
        with factory() as session:
            session.add(BusinessMembership(
                business_id=UUID(a_id), user_subject=OWNER_A2,
                role=MembershipRole.OWNER,
            ))
            session.add(BusinessMembership(
                business_id=UUID(a_id), user_subject=STAFF_A,
                role=MembershipRole.STAFF,
            ))
            session.commit()
        as_user(OWNER_B)
        b_id = post("/api/v1/businesses", {"name": "HR B", "currency_code": "EGP"})["id"]
        as_user(OWNER_A)

        if not use_env_db:
            os.environ["DATABASE_URL"] = f"sqlite+pysqlite:///{_DB_PATH}"

        yield {
            "client": client, "factory": factory, "subject": subject,
            "a_id": a_id, "b_id": b_id, "as_user": as_user,
        }

        if previous_database_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous_database_url
        if previous_attendance_limit is None:
            os.environ.pop("RATE_LIMIT_ATTENDANCE_PER_MINUTE", None)
        else:
            os.environ["RATE_LIMIT_ATTENDANCE_PER_MINUTE"] = previous_attendance_limit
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


# ---------------------------------------------------------------------------
# Helpers.
# ---------------------------------------------------------------------------


def _fresh_business(env, name="HR Fresh"):
    client = env["client"]
    env["as_user"](OWNER_A)
    response = client.post(
        "/api/v1/businesses", json={"name": name, "currency_code": "EGP"}
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _set_setting(env, business_id, key, value, user=OWNER_A):
    client = env["client"]
    env["as_user"](user)
    response = client.put(
        f"/api/v1/businesses/{business_id}/settings/{key}",
        json={"setting_value": value},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _enable_hr(env, business_id):
    return _set_setting(env, business_id, "hr.enabled", "true")


def _add_employee(env, business_id, name, user=OWNER_A, **extra):
    client = env["client"]
    env["as_user"](user)
    payload = {"name": name, "monthly_salary": "6000"}
    payload.update(extra)
    response = client.post(
        f"/api/v1/businesses/{business_id}/employees",
        json=payload,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _token(env, business_id):
    client = env["client"]
    env["as_user"](OWNER_A)
    response = client.post(
        f"/api/v1/businesses/{business_id}/hr/attendance/qr/regenerate"
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["token"]
    return body["token"]


def _audit_actions(env, business_id, prefix):
    with env["factory"]() as session:
        rows = session.scalars(
            select(AuditEvent).where(
                AuditEvent.business_id == UUID(business_id),
                AuditEvent.action.startswith(prefix),
            )
        ).all()
        return [(row.action, row.change_summary) for row in rows]


# ---------------------------------------------------------------------------
# Decision 7 — the switch, and authorization before it.
# ---------------------------------------------------------------------------


def test_hr_surfaces_refuse_with_a_designed_state_while_off(env):
    business_id = _fresh_business(env, "HR Off")
    client = env["client"]
    env["as_user"](OWNER_A)
    for path in ("/hr/shift", "/hr/attendance", "/hr/leave", "/hr/leave/balances"):
        response = client.get(f"/api/v1/businesses/{business_id}{path}")
        assert response.status_code == 422, (path, response.text)
        assert response.json()["detail"] == "HR is disabled for this business."
    # Writes refuse the same designed way — never a raw error.
    response = client.put(
        f"/api/v1/businesses/{business_id}/hr/shift",
        json={"start_time": "09:00", "end_time": "17:00"},
    )
    assert response.status_code == 422, response.text


def test_staff_get_the_plain_403_whether_hr_is_on_or_off(env):
    business_id = _fresh_business(env, "HR Staff Gate")
    client = env["client"]
    env["as_user"](STAFF_A)
    # Not a member of this fresh business at all -> 403.
    assert client.get(
        f"/api/v1/businesses/{business_id}/hr/shift"
    ).status_code == 403
    # Staff of business A (HR off there too): still 403, not 422 —
    # authorization precedes the switch check.
    env["as_user"](STAFF_A)
    assert client.get(
        f"/api/v1/businesses/{env['a_id']}/hr/attendance"
    ).status_code == 403
    _enable_hr(env, env["a_id"])
    env["as_user"](STAFF_A)
    assert client.get(
        f"/api/v1/businesses/{env['a_id']}/hr/attendance"
    ).status_code == 403


# ---------------------------------------------------------------------------
# Decisions 2 + 3 — the one fixed shift.
# ---------------------------------------------------------------------------


def test_shift_roundtrip_and_validation(env):
    business_id = _fresh_business(env, "HR Shift")
    _enable_hr(env, business_id)
    client = env["client"]
    env["as_user"](OWNER_A)
    base = f"/api/v1/businesses/{business_id}/hr/shift"
    assert client.get(base).json() is None
    response = client.put(base, json={"start_time": "09:00", "end_time": "17:30"})
    assert response.status_code == 200, response.text
    assert response.json() == {"start_time": "09:00", "end_time": "17:30"}
    assert client.get(base).json() == {"start_time": "09:00", "end_time": "17:30"}
    # One shift per business: a second PUT edits the same row.
    response = client.put(base, json={"start_time": "08:00", "end_time": "16:00"})
    assert response.json() == {"start_time": "08:00", "end_time": "16:00"}
    # Equal start/end is refused.
    response = client.put(base, json={"start_time": "09:00", "end_time": "09:00"})
    assert response.status_code == 422, response.text
    actions = _audit_actions(env, business_id, "hr.shift")
    assert len(actions) == 2


# ---------------------------------------------------------------------------
# Decision 4 — the QR flow.
# ---------------------------------------------------------------------------


def test_qr_check_in_lands_pending_then_owner_approves(env):
    business_id = _fresh_business(env, "HR QR Flow")
    _enable_hr(env, business_id)
    employee = _add_employee(env, business_id, "Mona Adel")
    token = _token(env, business_id)
    client = env["client"]

    page = client.get(f"/api/v1/attendance/{token}")
    assert page.status_code == 200, page.text
    body = page.json()
    assert body["business_name"] == "HR QR Flow"
    assert [e["name"] for e in body["employees"]] == ["Mona Adel"]
    # The public payload carries names + ids ONLY.
    assert set(body["employees"][0]) == {"id", "name"}

    check_in = client.post(
        f"/api/v1/attendance/{token}/check-in",
        json={"employee_id": employee["id"]},
    )
    assert check_in.status_code == 201, check_in.text
    record = check_in.json()
    assert record["status"] == "pending"
    assert record["source"] == "qr"

    # A second check-in the same day conflicts.
    again = client.post(
        f"/api/v1/attendance/{token}/check-in",
        json={"employee_id": employee["id"]},
    )
    assert again.status_code == 409, again.text

    # The pending request reached the owner's notification center.
    with env["factory"]() as session:
        notes = session.scalars(
            select(Notification).where(
                Notification.business_id == UUID(business_id),
                Notification.kind == "hr",
            )
        ).all()
        assert len(notes) == 1
        assert notes[0].status == "sent"

    env["as_user"](OWNER_A)
    listing = client.get(
        f"/api/v1/businesses/{business_id}/hr/attendance?status=pending"
    )
    assert listing.status_code == 200, listing.text
    assert [row["id"] for row in listing.json()] == [record["id"]]

    approved = client.post(
        f"/api/v1/businesses/{business_id}/hr/attendance/{record['id']}/approve"
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"
    # Deciding twice conflicts.
    assert client.post(
        f"/api/v1/businesses/{business_id}/hr/attendance/{record['id']}/approve"
    ).status_code == 409
    actions = {a for a, _ in _audit_actions(env, business_id, "hr.attendance")}
    assert "hr.attendance_registered" in actions
    assert "hr.attendance_approved" in actions


def test_qr_token_rotation_kills_the_old_link_and_never_leaks(env):
    business_id = _fresh_business(env, "HR QR Rotate")
    _enable_hr(env, business_id)
    _add_employee(env, business_id, "Omar Fathy")
    client = env["client"]
    old_token = _token(env, business_id)
    assert client.get(f"/api/v1/attendance/{old_token}").status_code == 200
    new_token = _token(env, business_id)
    assert new_token != old_token
    assert client.get(f"/api/v1/attendance/{old_token}").status_code == 404
    assert client.get(f"/api/v1/attendance/{new_token}").status_code == 200
    # The token is a capability secret: it appears in NO audit summary.
    for _action, summary in _audit_actions(env, business_id, "hr."):
        assert old_token not in (summary or "")
        assert new_token not in (summary or "")


def test_public_surface_is_tenant_scoped_and_generic(env):
    business_id = _fresh_business(env, "HR Tenant A")
    _enable_hr(env, business_id)
    mine = _add_employee(env, business_id, "Sara Nabil")
    token = _token(env, business_id)
    client = env["client"]
    # Business B's employee (created by B's owner) is invisible here.
    foreign = _add_employee(env, env["b_id"], "Foreign Worker", user=OWNER_B)
    page = client.get(f"/api/v1/attendance/{token}")
    names = [e["name"] for e in page.json()["employees"]]
    assert names == ["Sara Nabil"]
    assert mine["id"] in [e["id"] for e in page.json()["employees"]]
    # Checking in with the foreign id gets the same generic 404 as a
    # bad token — never an oracle about which ids exist where.
    response = client.post(
        f"/api/v1/attendance/{token}/check-in",
        json={"employee_id": foreign["id"]},
    )
    assert response.status_code == 404, response.text
    assert response.json()["detail"] == "Attendance link is not valid."
    assert client.get("/api/v1/attendance/not-a-real-token").status_code == 404
    # Cross-tenant owner access to the HR surface is a plain 403.
    env["as_user"](OWNER_B)
    assert client.get(
        f"/api/v1/businesses/{business_id}/hr/attendance"
    ).status_code == 403


def test_public_link_dies_when_hr_is_switched_off(env):
    business_id = _fresh_business(env, "HR Off Link")
    _enable_hr(env, business_id)
    _add_employee(env, business_id, "Karim Adel")
    token = _token(env, business_id)
    client = env["client"]
    assert client.get(f"/api/v1/attendance/{token}").status_code == 200
    _set_setting(env, business_id, "hr.enabled", "false")
    assert client.get(f"/api/v1/attendance/{token}").status_code == 404


def test_public_surface_is_rate_limited(env, monkeypatch):
    business_id = _fresh_business(env, "HR Rate Limit")
    _enable_hr(env, business_id)
    token = _token(env, business_id)
    client = env["client"]
    monkeypatch.setenv("RATE_LIMIT_ATTENDANCE_PER_MINUTE", "3")
    headers = {"X-Forwarded-For": "203.0.113.77"}
    for _ in range(3):
        assert client.get(
            f"/api/v1/attendance/{token}", headers=headers
        ).status_code == 200
    blocked = client.get(f"/api/v1/attendance/{token}", headers=headers)
    assert blocked.status_code == 429, blocked.text
    assert "Retry-After" in blocked.headers


# ---------------------------------------------------------------------------
# Decision 5 — absence is recorded; payroll is never mutated by it.
# ---------------------------------------------------------------------------


def _make_payroll(env, business_id, employee_id, period=PERIOD):
    client = env["client"]
    env["as_user"](OWNER_A)
    response = client.post(
        f"/api/v1/businesses/{business_id}/employees/{employee_id}/payroll",
        json={"period": period},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _payroll_row(env, business_id, payroll_id):
    client = env["client"]
    env["as_user"](OWNER_A)
    response = client.get(f"/api/v1/businesses/{business_id}/payroll")
    assert response.status_code == 200, response.text
    rows = [r for r in response.json() if r["id"] == payroll_id]
    assert len(rows) == 1
    return rows[0]


def test_absence_recording_never_mutates_payroll(env):
    business_id = _fresh_business(env, "HR Absence Proof")
    _enable_hr(env, business_id)
    employee = _add_employee(
        env, business_id, "Huda Samir", monthly_salary="9000"
    )
    payroll = _make_payroll(env, business_id, employee["id"])
    before = _payroll_row(env, business_id, payroll["id"])
    client = env["client"]
    env["as_user"](OWNER_A)
    for day in ("03", "10", "17"):
        response = client.post(
            f"/api/v1/businesses/{business_id}/hr/attendance/absences",
            json={"employee_id": employee["id"], "date": f"{PERIOD}-{day}"},
        )
        assert response.status_code == 201, response.text
        assert response.json()["status"] == "absent"
    # Recording the same absence twice conflicts.
    assert client.post(
        f"/api/v1/businesses/{business_id}/hr/attendance/absences",
        json={"employee_id": employee["id"], "date": f"{PERIOD}-03"},
    ).status_code == 409
    # The payroll record is byte-for-byte what it was: absence data
    # is reference information only (decision 5).
    after = _payroll_row(env, business_id, payroll["id"])
    assert after == before
    # ...and the reference surface reports the three days.
    summary = client.get(
        f"/api/v1/businesses/{business_id}/hr/absence-summary?period={PERIOD}"
    )
    assert summary.status_code == 200, summary.text
    assert summary.json()["employees"] == [{
        "employee_id": employee["id"],
        "employee_name": "Huda Samir",
        "absent_days": 3,
    }]


# ---------------------------------------------------------------------------
# Decisions 1 + 2 — leave policy from settings, owner decides.
# ---------------------------------------------------------------------------


def _balances(env, business_id, year=None):
    client = env["client"]
    env["as_user"](OWNER_A)
    suffix = f"?year={year}" if year else ""
    response = client.get(
        f"/api/v1/businesses/{business_id}/hr/leave/balances{suffix}"
    )
    assert response.status_code == 200, response.text
    return response.json()


def _record_leave(env, business_id, employee_id, leave_type, start, end, user=OWNER_A):
    client = env["client"]
    env["as_user"](user)
    response = client.post(
        f"/api/v1/businesses/{business_id}/hr/leave",
        json={
            "employee_id": employee_id, "leave_type": leave_type,
            "start_date": start, "end_date": end,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _decide_leave(env, business_id, request_id, decision, expect=200):
    client = env["client"]
    env["as_user"](OWNER_A)
    response = client.post(
        f"/api/v1/businesses/{business_id}/hr/leave/{request_id}/{decision}"
    )
    assert response.status_code == expect, response.text
    return response


def test_leave_balances_defaults_and_approval_flow(env):
    business_id = _fresh_business(env, "HR Leave")
    _enable_hr(env, business_id)
    employee = _add_employee(env, business_id, "Laila Hassan")
    balance = _balances(env, business_id)[0]
    assert balance["annual_limit"] == 21
    assert balance["annual_carryover"] == 0
    assert balance["annual_used"] == 0
    assert balance["annual_remaining"] == 21
    assert balance["sick_limit"] is None  # uncapped, tracked (no invented cap)
    assert balance["sick_used"] == 0
    assert balance["unpaid_used"] == 0

    request = _record_leave(
        env, business_id, employee["id"], "annual",
        f"{YEAR}-03-02", f"{YEAR}-03-06",
    )
    assert request["days"] == 5
    assert request["status"] == "pending"
    _decide_leave(env, business_id, request["id"], "approve")
    balance = _balances(env, business_id)[0]
    assert balance["annual_used"] == 5
    assert balance["annual_remaining"] == 16

    # Over-balance approval is refused and the request stays pending.
    big = _record_leave(
        env, business_id, employee["id"], "annual",
        f"{YEAR}-06-01", f"{YEAR}-06-20",
    )
    _decide_leave(env, business_id, big["id"], "approve", expect=409)
    _decide_leave(env, business_id, big["id"], "reject")
    balance = _balances(env, business_id)[0]
    assert balance["annual_used"] == 5


def test_leave_numbers_come_from_settings_not_code(env):
    business_id = _fresh_business(env, "HR Leave Settings")
    _enable_hr(env, business_id)
    employee = _add_employee(env, business_id, "Nour Eldin")
    _set_setting(env, business_id, "hr.leave_annual_days", "10")
    balance = _balances(env, business_id)[0]
    assert balance["annual_limit"] == 10
    assert balance["annual_remaining"] == 10
    # A sick cap appears only when the owner sets one.
    _set_setting(env, business_id, "hr.leave_sick_days", "3")
    balance = _balances(env, business_id)[0]
    assert balance["sick_limit"] == 3
    sick = _record_leave(
        env, business_id, employee["id"], "sick",
        f"{YEAR}-04-06", f"{YEAR}-04-10",
    )
    _decide_leave(env, business_id, sick["id"], "approve", expect=409)
    short = _record_leave(
        env, business_id, employee["id"], "sick",
        f"{YEAR}-04-06", f"{YEAR}-04-07",
    )
    _decide_leave(env, business_id, short["id"], "approve")
    balance = _balances(env, business_id)[0]
    assert balance["sick_used"] == 2
    assert balance["sick_remaining"] == 1


def test_leave_carryover_is_capped_by_the_settings_number(env):
    business_id = _fresh_business(env, "HR Carryover")
    _enable_hr(env, business_id)
    # An employee who joined LAST year: 15 of 21 annual days used in
    # the prior year -> 6 unused, under the carryover cap of 7.
    with env["factory"]() as session:
        veteran = Employee(
            business_id=UUID(business_id), name="Veteran Worker",
            monthly_salary="6000",
            created_at=datetime(YEAR - 1, 3, 1, tzinfo=UTC),
        )
        session.add(veteran)
        session.commit()
        veteran_id = str(veteran.id)
    prior = _record_leave(
        env, business_id, veteran_id, "annual",
        f"{YEAR - 1}-06-01", f"{YEAR - 1}-06-15",
    )
    _decide_leave(env, business_id, prior["id"], "approve")
    balance = _balances(env, business_id, year=YEAR)[0]
    assert balance["annual_carryover"] == 6
    assert balance["annual_remaining"] == 27
    # Lowering the settings cap lowers the carryover with it.
    _set_setting(env, business_id, "hr.leave_carryover_days", "4")
    balance = _balances(env, business_id, year=YEAR)[0]
    assert balance["annual_carryover"] == 4


def test_qr_leave_request_lands_pending_for_the_owner(env):
    business_id = _fresh_business(env, "HR QR Leave")
    _enable_hr(env, business_id)
    employee = _add_employee(env, business_id, "Dina Kamal")
    token = _token(env, business_id)
    client = env["client"]
    response = client.post(
        f"/api/v1/attendance/{token}/leave-requests",
        json={
            "employee_id": employee["id"], "leave_type": "unpaid",
            "start_date": f"{YEAR}-05-04", "end_date": f"{YEAR}-05-05",
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "pending"
    assert response.json()["source"] == "qr"
    env["as_user"](OWNER_A)
    listing = client.get(
        f"/api/v1/businesses/{business_id}/hr/leave?status=pending"
    )
    assert [row["id"] for row in listing.json()] == [response.json()["id"]]
    _decide_leave(env, business_id, response.json()["id"], "approve")
    balance = _balances(env, business_id)[0]
    assert balance["unpaid_used"] == 2


# ---------------------------------------------------------------------------
# Decision 6 (T51) — the sole-owner payroll exception, both sides.
# ---------------------------------------------------------------------------


def test_two_owner_business_keeps_strict_four_eyes(env):
    business_id = env["a_id"]  # owner-a + owner-a2 + staff-a
    employee = _add_employee(env, business_id, "Four Eyes Worker")
    payroll = _make_payroll(env, business_id, employee["id"])
    client = env["client"]
    env["as_user"](OWNER_A)
    # Even WITH the explicit confirmation, a second owner exists ->
    # the creator still cannot approve his own record.
    response = client.post(
        f"/api/v1/businesses/{business_id}/payroll/{payroll['id']}/approve",
        json={"confirm_self_approval": True},
    )
    assert response.status_code == 409, response.text
    assert "different owner" in response.json()["detail"]
    # The other owner approves normally, with no body at all.
    env["as_user"](OWNER_A2)
    response = client.post(
        f"/api/v1/businesses/{business_id}/payroll/{payroll['id']}/approve"
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "approved"


def test_sole_owner_exception_needs_confirmation_and_audits(env):
    business_id = _fresh_business(env, "HR Sole Owner")  # owner-a only
    employee = _add_employee(env, business_id, "Solo Worker")
    payroll = _make_payroll(env, business_id, employee["id"])
    client = env["client"]
    env["as_user"](OWNER_A)
    url = f"/api/v1/businesses/{business_id}/payroll/{payroll['id']}/approve"
    # No confirmation -> the same four-eyes 409 as today.
    assert client.post(url).status_code == 409
    assert client.post(url, json={}).status_code == 409
    assert client.post(
        url, json={"confirm_self_approval": False}
    ).status_code == 409
    # Explicit second confirmation -> approved, with its own audit.
    response = client.post(url, json={"confirm_self_approval": True})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "approved"
    actions = {a for a, _ in _audit_actions(env, business_id, "payroll.")}
    assert "payroll.self_approved" in actions
    assert "payroll.approved" not in actions
