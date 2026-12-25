"""Wave A batch 3 (3A-973): DRN-018 deterministic approve-race tests
+ DRN-017 audit-preparation journey tests.

DRN-018 pins the approve-before-hook-arrival race WITHOUT any
wall-clock wait: the hook-arrival state is driven explicitly by
inserting the DurableRun row directly (chosen steps_completed +
a fresh approval_token that no workflow ever registered) and then
calling the approve endpoint. No workflow is started in this file.

Covered:
- approve while steps_completed < 2 -> designed retryable 409
  ("Run has not reached the approval step yet — retry shortly."),
  never a 500 and never a silent success;
- approve at steps_completed == 2 with NO hook registered for the
  token -> designed retryable 409 ("Approval is not available right
  now — retry shortly."), i.e. the hook has not arrived yet.

The approve behaviour itself is unchanged by this batch (the two
409s already existed in durable_runs_api.approve_run); the gap was
the missing deterministic test.

DRN-017 (migration 0034 + the second workflow task type) pins the
audit-preparation journey end to end with REAL SDK runs (the D2
fixture pattern — shared file DB / CI PostgreSQL, TestClient
context so startup holds the local queue consumer open):

- start -> park at the hook -> approve -> publish, with the exact
  seeded audit inputs (issued invoices, payments, expenses,
  payroll, customers/products counts, audit-trail count);
- the changes-requested path (nothing published, no cost);
- the widened constraints accept ``audit_preparation`` AND still
  accept ``month_end_report`` (and still reject an unknown type);
- the engine switch OFF refuses the start; a bad period is a 422;
- a staff requester sees the payroll section hidden.
"""
from __future__ import annotations

import os
import tempfile
import time
from datetime import UTC, datetime
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.models import (
    Base,
    Business,
    BusinessMembership,
    DurableRun,
    MembershipRole,
    ModelRoutingPolicy,
)
from app.month_end import month_period_bounds

_TMP = tempfile.mkdtemp(prefix="aiba-wavea3-test-")
_DB_PATH = os.path.join(_TMP, "wavea3.db")
os.environ.setdefault(
    "WORKFLOW_LOCAL_DATA_DIR", os.path.join(_TMP, "workflow-data")
)

OWNER_A = "wavea3-owner-a"
OWNER_A2 = "wavea3-owner-a2"
STAFF_A = "wavea3-staff-a"
PERIOD = datetime.now(UTC).strftime("%Y-%m")


def _wait_for_run(client, business_id, run_id, want_status, timeout=30):
    """Poll one run until it reaches the wanted (derived) status."""
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        response = client.get(
            f"/api/v1/businesses/{business_id}/durable-runs/{run_id}"
        )
        assert response.status_code == 200, response.text
        last = response.json()
        if last["status"] == want_status:
            return last
        if last["status"] in ("failed",):
            raise AssertionError(f"run {run_id} failed: {last}")
        time.sleep(0.2)
    raise AssertionError(
        f"run {run_id} never reached {want_status}; last={last}"
    )


def _audit_actions(client, business_id, run_id):
    """(action -> count) for the durable-run audit events of one run."""
    response = client.get(f"/api/v1/businesses/{business_id}/audit-events")
    assert response.status_code == 200, response.text
    counts: dict[str, int] = {}
    for item in response.json()["items"]:
        if str(item.get("target_id")) == str(run_id) and str(
            item.get("action", "")
        ).startswith("durable_run."):
            counts[item["action"]] = counts.get(item["action"], 0) + 1
    return counts


@pytest.fixture(scope="module")
def env():
    # Env-aware database (the D2 fixture pattern): CI sets
    # DATABASE_URL to the disposable PostgreSQL — use it; locally
    # DATABASE_URL is unset, so the fixture keeps its file sqlite DB.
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
    app.state.session_factory = factory
    subject = {"value": OWNER_A}
    from app.security import AuthenticatedPrincipal

    app.state.principal_resolver = lambda request: AuthenticatedPrincipal(
        subject["value"]
    )
    with TestClient(app, raise_server_exceptions=False) as client:
        # Application startup installs the real Firebase resolver when CI
        # provides Firebase configuration. Re-apply this module's explicit
        # synthetic identity only after startup, before the first request.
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
        a_id = post("/api/v1/businesses", {"name": "Wave A3", "currency_code": "EGP"})["id"]
        # This historical workflow fixture models a grandfathered tenant.
        with factory() as session:
            business = session.get(Business, UUID(a_id))
            business.legacy_core_access = True
            session.commit()
        invoices_on = client.put(
            f"/api/v1/businesses/{a_id}/settings/invoices.enabled",
            json={"setting_value": "true"},
        )
        assert invoices_on.status_code == 200, invoices_on.text
        inventory_on = client.put(
            f"/api/v1/businesses/{a_id}/settings/inventory.enabled",
            json={"setting_value": "true"},
        )
        assert inventory_on.status_code == 200, inventory_on.text
        accounting_on = client.put(
            f"/api/v1/businesses/{a_id}/settings/accounting.enabled",
            json={"setting_value": "true"},
        )
        assert accounting_on.status_code == 200, accounting_on.text

        # --- Business A: the month's books (DRN-017) -------------------
        customer_id = post(f"/api/v1/businesses/{a_id}/customers", {"name": "Customer A"})["id"]
        product_id = post(
            f"/api/v1/businesses/{a_id}/products",
            {"name": "Product A", "unit_price": "100.00"},
        )["id"]
        invoice = post(
            f"/api/v1/businesses/{a_id}/invoices",
            {"invoice_number": "INV-AUD-1", "currency_code": "EGP",
             "customer_id": customer_id,
             "lines": [{"product_id": product_id, "quantity": "1"}]},
        )
        issue = client.post(
            f"/api/v1/businesses/{a_id}/invoices/{invoice['id']}/issue", json={}
        )
        assert issue.status_code == 200, issue.text
        post(
            f"/api/v1/businesses/{a_id}/payments",
            {"amount": "100.00", "currency_code": "EGP",
             "idempotency_key": "wavea3-a-1", "customer_id": customer_id,
             "allocations": []},
        )
        post(
            f"/api/v1/businesses/{a_id}/expenses",
            {"category": "ops", "description": "wavea3",
             "amount": "50.00", "currency_code": "EGP",
             "incurred_at": f"{PERIOD}-01T00:00:00Z"},
        )
        employee_id = post(
            f"/api/v1/businesses/{a_id}/employees",
            {"name": "Employee A", "monthly_salary": "1000"},
        )["id"]
        payroll = post(
            f"/api/v1/businesses/{a_id}/employees/{employee_id}/payroll",
            {"period": PERIOD},
        )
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
        # Four-eyes: the payroll creator (owner-a) cannot approve it.
        as_user(OWNER_A2)
        approve_payroll = client.post(
            f"/api/v1/businesses/{a_id}/payroll/{payroll['id']}/approve", json={}
        )
        assert approve_payroll.status_code == 200, approve_payroll.text
        as_user(OWNER_A)
        switch = client.put(
            f"/api/v1/businesses/{a_id}/settings/durable_engine.enabled",
            json={"setting_value": "true"},
        )
        assert switch.status_code == 200, switch.text

        # The D2 rule: a failed fixture must never leak a sqlite URL
        # into the rest of the suite — point the durable steps at the
        # file db only once seeding is done.
        if not use_env_db:
            os.environ["DATABASE_URL"] = f"sqlite+pysqlite:///{_DB_PATH}"

        yield {
            "client": client, "factory": factory, "subject": subject,
            "a_id": a_id, "as_user": as_user,
        }

    if previous_database_url is None:
        os.environ.pop("DATABASE_URL", None)
    else:
        os.environ["DATABASE_URL"] = previous_database_url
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


def _insert_run(env, business_id, steps_completed):
    """A run row with the chosen step count and a fresh approval
    token no workflow ever registered — the hook-arrival state is
    driven explicitly, never timed."""
    with env["factory"]() as session:
        row = DurableRun(
            business_id=UUID(business_id),
            workflow="month_end_report",
            period=PERIOD,
            requester_subject=OWNER_A,
            requester_role="OWNER",
            steps_completed=steps_completed,
            status="running",
        )
        session.add(row)
        session.commit()
        return str(row.id)


@pytest.mark.parametrize("steps_completed", [0, 1])
def test_approve_before_approval_step_returns_retryable_409(
    env, steps_completed
):
    """DRN-018: approving before the draft step finished is a designed
    retryable 409 — no 500, no silent success."""
    run_id = _insert_run(env, env["a_id"], steps_completed)
    env["as_user"](OWNER_A)
    response = env["client"].post(
        f"/api/v1/businesses/{env['a_id']}/durable-runs/{run_id}/approve",
        json={"decision": "approved"},
    )
    assert response.status_code == 409, response.text
    assert response.json()["detail"] == (
        "Run has not reached the approval step yet — retry shortly."
    )


def test_approve_with_hook_not_yet_registered_returns_retryable_409(env):
    """DRN-018: at steps_completed == 2 the draft is done but the
    hook has not arrived yet (the token was never registered by any
    workflow) — approve is a designed retryable 409, not a 500."""
    run_id = _insert_run(env, env["a_id"], 2)
    env["as_user"](OWNER_A)
    response = env["client"].post(
        f"/api/v1/businesses/{env['a_id']}/durable-runs/{run_id}/approve",
        json={"decision": "approved"},
    )
    assert response.status_code == 409, response.text
    assert response.json()["detail"] == (
        "Approval is not available right now — retry shortly."
    )


# --- DRN-017: audit preparation ---------------------------------------


def _start_audit(env, business_id, period=PERIOD):
    client = env["client"]
    response = client.post(
        f"/api/v1/businesses/{business_id}/durable-runs/audit-preparation",
        json={"period": period},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _audit_trail_count(env, business_id):
    """AuditEvent rows for the business inside the current month
    window — the same window the collect step counts (read at park
    time, before the publish step adds its own events)."""
    from app.models import AuditEvent

    start, end = month_period_bounds(PERIOD)
    with env["factory"]() as session:
        rows = session.scalars(select(AuditEvent).where(
            AuditEvent.business_id == UUID(business_id),
        )).all()
        count = 0
        for row in rows:
            moment = row.created_at
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=UTC)
            if start <= moment < end:
                count += 1
        return count


def test_audit_preparation_journey_approve_publishes(env):
    """DRN-017: the second task type dispatches, records a run row of
    its own type, parks at the same approval gate, and publishes with
    the same audit events as month-end."""
    client = env["client"]
    env["as_user"](OWNER_A)
    run = _start_audit(env, env["a_id"])
    assert run["status"] == "running"
    assert run["workflow"] == "audit_preparation"
    assert run["model_tier"] == "standard"
    parked = _wait_for_run(client, env["a_id"], run["id"], "waiting_for_approval")
    draft = parked["result"]
    assert draft["draft"] is True
    assert draft["invoices"]["EGP"] == {"total": "100.00", "rows": 1}
    assert draft["returns"] == {}
    assert draft["payments"]["EGP"] == {"total": "100.00", "rows": 1}
    assert draft["expenses"]["EGP"] == {"total": "50.00", "rows": 1}
    assert draft["payroll"] == {
        "rows": 1, "net_pay_total": "1000.00", "currency": "EGP",
    }
    assert draft["customers"] == {"rows": 1}
    assert draft["products"] == {"rows": 1}
    assert draft["audit_events"]["rows"] == _audit_trail_count(env, env["a_id"])
    assert draft["audit_events"]["rows"] >= 1
    assert draft["sections_prepared"] == [
        "audit_events", "customers", "expenses", "invoices",
        "payments", "payroll", "products", "returns",
    ]
    approved = client.post(
        f"/api/v1/businesses/{env['a_id']}/durable-runs/{run['id']}/approve",
        json={"decision": "approved"},
    )
    assert approved.status_code == 200, approved.text
    done = _wait_for_run(client, env["a_id"], run["id"], "completed")
    assert done["result"]["status"] == "published"
    assert done["result"]["draft"] is False
    assert done["steps_completed"] == 3
    assert done["estimated_cost_cents"] == 6  # 3 steps x 2c (standard)
    # No step re-executed: exactly one published + one cost audit event.
    actions = _audit_actions(client, env["a_id"], run["id"])
    assert actions.get("durable_run.started") == 1
    assert actions.get("durable_run.approved") == 1
    assert actions.get("durable_run.published") == 1
    assert actions.get("durable_run.cost") == 1


def test_audit_preparation_changes_path_sends_draft_back(env):
    """DRN-017: the changes-requested path closes the audit run
    without publishing and without recording a cost."""
    client = env["client"]
    env["as_user"](OWNER_A)
    run = _start_audit(env, env["a_id"])
    _wait_for_run(client, env["a_id"], run["id"], "waiting_for_approval")
    back = client.post(
        f"/api/v1/businesses/{env['a_id']}/durable-runs/{run['id']}/approve",
        json={"decision": "changes", "notes": "add the missing receipt"},
    )
    assert back.status_code == 200, back.text
    done = _wait_for_run(client, env["a_id"], run["id"], "changes_requested")
    assert done["result"]["status"] == "changes_requested"
    assert done["result"]["draft"] is True
    assert done["estimated_cost_cents"] == 0
    actions = _audit_actions(client, env["a_id"], run["id"])
    assert actions.get("durable_run.changes_requested") == 1
    assert "durable_run.published" not in actions


def test_audit_preparation_staff_sees_payroll_hidden(env):
    """DRN-017: the audit inputs hide payroll from a staff requester
    — the same rule as the month-end collect."""
    client = env["client"]
    env["as_user"](STAFF_A)
    run = _start_audit(env, env["a_id"])
    parked = _wait_for_run(client, env["a_id"], run["id"], "waiting_for_approval")
    assert parked["result"]["payroll"] == {"hidden": True}
    # The run still belongs to the business: the owner cancels it
    # (a staff requester may only cancel their own runs).
    env["as_user"](OWNER_A)
    cancelled = client.post(
        f"/api/v1/businesses/{env['a_id']}/durable-runs/{run['id']}/cancel"
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"


def test_widened_constraints_accept_both_workflows(env):
    """DRN-017: migration 0034 widened BOTH constraints with the same
    names — an ``audit_preparation`` run row and routing row commit,
    a ``month_end_report`` row still commits, and an unknown type is
    still rejected (the constraints were widened, not dropped)."""
    from app import durable_policies as policies

    with env["factory"]() as session:
        audit_run = DurableRun(
            business_id=UUID(env["a_id"]),
            workflow="audit_preparation",
            period=PERIOD,
            requester_subject=OWNER_A,
            requester_role="OWNER",
        )
        session.add(audit_run)
        month_run = DurableRun(
            business_id=UUID(env["a_id"]),
            workflow="month_end_report",
            period=PERIOD,
            requester_subject=OWNER_A,
            requester_role="OWNER",
        )
        session.add(month_run)
        audit_routing = ModelRoutingPolicy(
            business_id=UUID(env["a_id"]), task_type="audit_preparation",
            model_tier="standard", monthly_budget_cents=10_000,
            updated_by_subject=OWNER_A,
        )
        session.add(audit_routing)
        session.commit()
        assert audit_run.id is not None and month_run.id is not None
        # The routing code knows the new type too (default, no row
        # needed for a second business — the row above is A's).
        routing = policies.routing_for(
            session, business_id=UUID(env["a_id"]),
            task_type="audit_preparation",
        )
        assert routing["model_tier"] == "standard"
        assert routing["monthly_budget_cents"] == 10_000
        # Unknown types are still rejected by the check constraints.
        bad_run = DurableRun(
            business_id=UUID(env["a_id"]),
            workflow="something_else",
            period=PERIOD,
            requester_subject=OWNER_A,
            requester_role="OWNER",
        )
        session.add(bad_run)
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()
        bad_routing = ModelRoutingPolicy(
            business_id=UUID(env["a_id"]), task_type="something_else",
            model_tier="standard", monthly_budget_cents=10_000,
            updated_by_subject=OWNER_A,
        )
        session.add(bad_routing)
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()


def test_audit_preparation_switch_off_refuses_start(env):
    """DRN-017: the engine switch OFF refuses the audit start with
    the same 409, and a bad period is a 422 — the same gates as
    month-end."""
    client = env["client"]
    env["as_user"](OWNER_A)
    fresh = client.post(
        "/api/v1/businesses", json={"name": "Wave A3 Off", "currency_code": "EGP"}
    )
    assert fresh.status_code == 201, fresh.text
    off = client.post(
        f"/api/v1/businesses/{fresh.json()['id']}/durable-runs/audit-preparation",
        json={"period": PERIOD},
    )
    assert off.status_code == 409, off.text
    assert "off" in off.json()["detail"]
    bad = client.post(
        f"/api/v1/businesses/{env['a_id']}/durable-runs/audit-preparation",
        json={"period": "2026-13"},
    )
    assert bad.status_code == 422, bad.text
