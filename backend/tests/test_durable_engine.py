"""D2 (3A-960): durable engine integration tests.

Real SDK runs against the local world + one shared database: a FILE
sqlite DB locally, or the DATABASE_URL already in the environment
(CI's disposable PostgreSQL — startup wires the app to it, so the
fixture must use that same database). The steps open their own
session from ``DATABASE_URL`` (on Vercel they may run in a different
process from the API), so the fixture's database is shared by the app
session factory and the steps — an in-memory DB would be invisible to
the steps. The client is entered as a context manager on purpose:
only then do the app startup handlers run, and startup is what holds
the local queue consumer open — without it the run's first step
executes during the start request and the body never continues
(proven 2026-11-29; see ``serve_local_queue_forever``).

Covered: master switch OFF -> 409, the full month-end journey
(start -> park at the hook -> approve -> publish) with the exact
seeded totals, the changes-requested path, no step re-execution
(exactly one published + one cost audit event per run), tenant
isolation (A and B see only their own numbers), budget enforcement,
premium-tier cost, and the lifecycle policy read.
"""
from __future__ import annotations

import os
import tempfile
import time
from datetime import UTC, datetime
from uuid import UUID

_TMP = tempfile.mkdtemp(prefix="aiba-durable-test-")
_DB_PATH = os.path.join(_TMP, "durable.db")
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
    Business,
    BusinessMembership,
    Invoice,
    MembershipRole,
    ModelLifecyclePolicy,
)
from app.security import AuthenticatedPrincipal

OWNER_A = "durable-owner-a"
OWNER_A2 = "durable-owner-a2"
STAFF_A = "durable-staff-a"
OWNER_B = "durable-owner-b"
PERIOD = datetime.now(UTC).strftime("%Y-%m")
PREV_MONTH = (
    f"{datetime.now(UTC).year - 1}-12"
    if datetime.now(UTC).month == 1
    else f"{datetime.now(UTC).year}-{datetime.now(UTC).month - 1:02d}"
)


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
    # CI sets DATABASE_URL to the disposable PostgreSQL, and startup
    # wires the app's session factory to it — so the fixture must use
    # THAT database. A sqlite file here would split the world: API
    # writes land in PostgreSQL while the fixture's direct reads find
    # nothing (CI 2026-11-29: all 8 tests errored at setup on a None
    # invoice), and the sqlite URL would then leak into the process
    # env and break every later test's startup (the matrix pair
    # failed the same way). Locally DATABASE_URL is unset, so the
    # fixture keeps its file sqlite DB — the steps open their own
    # session from DATABASE_URL, so it must be a file the steps can
    # see; an in-memory DB would be invisible to them.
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
    # create_all does not run migrations, so seed the v1 lifecycle
    # policy here — mirroring migration 0026 (production seeds it).
    # Insert only when the table is empty: the version column is
    # unique and the suite shares one database per process.
    with factory() as session:
        if session.scalar(select(ModelLifecyclePolicy)) is None:
            session.add(ModelLifecyclePolicy(
                version=1, allowed_tiers=["standard", "premium"],
                deprecated_tiers=[],
                notes="Initial policy (D2, 3A-960): tiers only; the tier ->"
                " provider-model mapping arrives with D5 (BYOK).",
                created_by_subject="system:d2-seed",
            ))
            session.commit()
    previous_factory = getattr(app.state, "session_factory", None)
    previous_resolver = getattr(app.state, "principal_resolver", None)
    previous_database_url = os.environ.get("DATABASE_URL")
    previous_firebase_project = os.environ.get("FIREBASE_PROJECT_ID")
    # This integration fixture uses a deliberately injected synthetic
    # principal; inherited Firebase configuration must not replace it
    # during application startup.
    os.environ.pop("FIREBASE_PROJECT_ID", None)
    app.state.session_factory = factory
    subject = {"value": OWNER_A}
    app.state.principal_resolver = lambda request: AuthenticatedPrincipal(
        subject["value"]
    )
    with TestClient(app, raise_server_exceptions=False) as client:
        # The steps read DATABASE_URL from the live process env. With
        # a file db it must point at this fixture's file — but only
        # AFTER the client is entered (startup runs the app's
        # production handlers, and a sqlite URL would fail their
        # PostgreSQL-only check), and only AFTER the seeding below
        # succeeds, so a failed fixture can never leak a sqlite URL
        # into the rest of the suite. With an env database the URL
        # already points at it, so it is left alone. Saved + restored
        # so the process env stays clean for the rest of the suite.

        def as_user(value: str) -> None:
            subject["value"] = value

        def post(path, payload, expect=(200, 201)):
            response = client.post(path, json=payload)
            assert response.status_code in expect, response.text
            return response.json()

        # --- Business A: the month's books --------------------------------
        as_user(OWNER_A)
        a_id = post("/api/v1/businesses", {"name": "Durable A", "currency_code": "EGP"})["id"]
        # This long-running integration fixture represents an existing/grandfathered tenant.
        with factory() as session:
            business = session.get(Business, UUID(a_id))
            business.legacy_core_access = True
            session.commit()
        invoices_on_a = client.put(
            f"/api/v1/businesses/{a_id}/settings/invoices.enabled",
            json={"setting_value": "true"},
        )
        assert invoices_on_a.status_code == 200, invoices_on_a.text
        inventory_on_a = client.put(
            f"/api/v1/businesses/{a_id}/settings/inventory.enabled",
            json={"setting_value": "true"},
        )
        assert inventory_on_a.status_code == 200, inventory_on_a.text
        accounting_on_a = client.put(
            f"/api/v1/businesses/{a_id}/settings/accounting.enabled",
            json={"setting_value": "true"},
        )
        assert accounting_on_a.status_code == 200, accounting_on_a.text
        customer_id = post(f"/api/v1/businesses/{a_id}/customers", {"name": "Customer A"})["id"]
        # Product lines are always priced from the catalogue (the
        # server ignores a client-supplied line unit_price), so each
        # amount gets its own product.
        def make_product(name, price, tracked=False):
            body = {"name": name, "unit_price": price}
            if tracked:
                body.update({"is_stock_tracked": True, "opening_quantity": "10"})
            return post(f"/api/v1/businesses/{a_id}/products", body)["id"]

        product_1500 = make_product("Product A 1500", "1500.00", tracked=True)
        product_100 = make_product("Product A 100", "100.00")
        product_999 = make_product("Product A 999", "999.00")

        def make_invoice(number, product_id):
            invoice = post(
                f"/api/v1/businesses/{a_id}/invoices",
                {"invoice_number": number, "currency_code": "EGP",
                 "customer_id": customer_id,
                 "lines": [{"product_id": product_id, "quantity": "1"}]},
            )
            issue = client.post(
                f"/api/v1/businesses/{a_id}/invoices/{invoice['id']}/issue", json={}
            )
            assert issue.status_code == 200, issue.text
            detail = client.get(f"/api/v1/businesses/{a_id}/invoices/{invoice['id']}")
            assert detail.status_code == 200, detail.text
            return invoice["id"], detail.json()["lines"][0]["id"]

        _, _ = make_invoice("INV-DUR-1", product_1500)
        inv2_id, inv2_line_id = make_invoice("INV-DUR-2", product_100)
        inv3_id, _ = make_invoice("INV-DUR-DECOY", product_999)
        # The decoy invoice belongs to the previous month: direct fixture
        # edit (the API never backdates an issue date).
        with factory() as session:
            decoy = session.scalar(select(Invoice).where(Invoice.id == UUID(inv3_id)))
            decoy.issue_date = datetime.fromisoformat(f"{PREV_MONTH}-15T00:00:00+00:00")
            session.commit()
        # Approved return of the whole second invoice (never netted).
        sales_return = post(
            f"/api/v1/businesses/{a_id}/sales-returns",
            {"invoice_id": inv2_id, "reason": "durable probe",
             "lines": [{"invoice_line_id": inv2_line_id, "quantity": "1"}]},
        )
        approve_return = client.post(
            f"/api/v1/businesses/{a_id}/sales-returns/{sales_return['id']}/approve",
            json={},
        )
        assert approve_return.status_code == 200, approve_return.text
        post(
            f"/api/v1/businesses/{a_id}/payments",
            {"amount": "1500.00", "currency_code": "EGP",
             "idempotency_key": "durable-a-1", "customer_id": customer_id,
             "allocations": []},
        )
        post(
            f"/api/v1/businesses/{a_id}/expenses",
            {"category": "ops", "description": "durable",
             "amount": "200.00", "currency_code": "EGP",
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

        # --- Business B: different books, same shape ----------------------
        as_user(OWNER_B)
        b_id = post("/api/v1/businesses", {"name": "Durable B", "currency_code": "EGP"})["id"]
        # Business B is also a historical/grandfathered tenant in this
        # integration fixture; module-scoped setup runs before the
        # function-scoped compatibility fixture can seed legacy grants.
        with factory() as session:
            business = session.get(Business, UUID(b_id))
            business.legacy_core_access = True
            session.commit()
        invoices_on_b = client.put(
            f"/api/v1/businesses/{b_id}/settings/invoices.enabled",
            json={"setting_value": "true"},
        )
        assert invoices_on_b.status_code == 200, invoices_on_b.text
        inventory_on_b = client.put(
            f"/api/v1/businesses/{b_id}/settings/inventory.enabled",
            json={"setting_value": "true"},
        )
        assert inventory_on_b.status_code == 200, inventory_on_b.text
        accounting_on_b = client.put(
            f"/api/v1/businesses/{b_id}/settings/accounting.enabled",
            json={"setting_value": "true"},
        )
        assert accounting_on_b.status_code == 200, accounting_on_b.text
        b_customer = post(f"/api/v1/businesses/{b_id}/customers", {"name": "Customer B"})["id"]
        b_product = post(
            f"/api/v1/businesses/{b_id}/products",
            {"name": "Product B", "unit_price": "7000.00"},
        )["id"]
        b_invoice = post(
            f"/api/v1/businesses/{b_id}/invoices",
            {"invoice_number": "INV-DUR-B1", "currency_code": "EGP",
             "customer_id": b_customer,
             "lines": [{"product_id": b_product, "quantity": "1"}]},
        )
        issue = client.post(
            f"/api/v1/businesses/{b_id}/invoices/{b_invoice['id']}/issue", json={}
        )
        assert issue.status_code == 200, issue.text
        post(
            f"/api/v1/businesses/{b_id}/expenses",
            {"category": "ops", "description": "durable b",
             "amount": "3000.00", "currency_code": "EGP",
             "incurred_at": f"{PERIOD}-01T00:00:00Z"},
        )
        switch_b = client.put(
            f"/api/v1/businesses/{b_id}/settings/durable_engine.enabled",
            json={"setting_value": "true"},
        )
        assert switch_b.status_code == 200, switch_b.text

        # Seeding done — only now point the steps at the file db (see
        # the note at the client entry above).
        if not use_env_db:
            os.environ["DATABASE_URL"] = f"sqlite:///{_DB_PATH}"

        yield {
            "client": client, "factory": factory, "subject": subject,
            "a_id": a_id, "b_id": b_id, "as_user": as_user,
        }
    if previous_database_url is None:
        os.environ.pop("DATABASE_URL", None)
    else:
        os.environ["DATABASE_URL"] = previous_database_url
    if previous_firebase_project is None:
        os.environ.pop("FIREBASE_PROJECT_ID", None)
    else:
        os.environ["FIREBASE_PROJECT_ID"] = previous_firebase_project
    # Shutdown (close_runtime) already deletes the session factory when
    # a database engine exists (CI) — a bare `del` here would raise
    # KeyError on the second delete. Guard both deletes.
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


def _start(env, business_id, period=PERIOD):
    client = env["client"]
    response = client.post(
        f"/api/v1/businesses/{business_id}/durable-runs/month-end",
        json={"period": period},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_switch_off_refuses_start_and_bad_period_is_422(env):
    client = env["client"]
    env["as_user"](OWNER_A)
    fresh = client.post(
        "/api/v1/businesses", json={"name": "Durable Off", "currency_code": "EGP"}
    )
    assert fresh.status_code == 201, fresh.text
    off = client.post(
        f"/api/v1/businesses/{fresh.json()['id']}/durable-runs/month-end",
        json={"period": PERIOD},
    )
    assert off.status_code == 409, off.text
    assert "off" in off.json()["detail"]
    bad = client.post(
        f"/api/v1/businesses/{env['a_id']}/durable-runs/month-end",
        json={"period": "2026-13"},
    )
    assert bad.status_code == 422, bad.text
    short = client.post(
        f"/api/v1/businesses/{env['a_id']}/durable-runs/month-end",
        json={"period": "2026-1"},
    )
    assert short.status_code == 422, short.text


def test_full_journey_approve_publishes(env):
    client = env["client"]
    env["as_user"](OWNER_A)
    run = _start(env, env["a_id"])
    assert run["status"] == "running"
    assert run["model_tier"] == "standard"
    parked = _wait_for_run(client, env["a_id"], run["id"], "waiting_for_approval")
    draft = parked["result"]
    assert draft["draft"] is True
    assert draft["sales"]["EGP"] == {
        "total": "1600.00", "subtotal": "1600.00",
        "tax_total": "0.00", "discount_total": "0.00", "rows": 2,
    }
    # The previous-month decoy invoice (999.00) is NOT in the totals.
    assert draft["returns"]["EGP"] == {"total": "100.00", "rows": 1}
    assert draft["payments"]["EGP"] == {"total": "1500.00", "rows": 1}
    assert draft["expenses"]["EGP"] == {"total": "200.00", "rows": 1}
    assert draft["payroll"] == {
        "rows": 1, "net_pay_total": "1000.00", "currency": "EGP",
    }
    assert draft["net_by_currency"] == {"EGP": "1400.00"}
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


def test_changes_path_sends_draft_back(env):
    client = env["client"]
    env["as_user"](OWNER_A)
    run = _start(env, env["a_id"])
    _wait_for_run(client, env["a_id"], run["id"], "waiting_for_approval")
    back = client.post(
        f"/api/v1/businesses/{env['a_id']}/durable-runs/{run['id']}/approve",
        json={"decision": "changes", "notes": "recheck the return"},
    )
    assert back.status_code == 200, back.text
    done = _wait_for_run(client, env["a_id"], run["id"], "changes_requested")
    assert done["result"]["status"] == "changes_requested"
    assert done["result"]["draft"] is True
    # Nothing published on this path, and no cost recorded (the
    # estimate column is non-null; 0 means nothing was recorded).
    assert done["estimated_cost_cents"] == 0
    actions = _audit_actions(client, env["a_id"], run["id"])
    assert actions.get("durable_run.changes_requested") == 1
    assert "durable_run.published" not in actions


def test_staff_cannot_approve_and_other_tenant_cannot_read(env):
    client = env["client"]
    env["as_user"](OWNER_A)
    run = _start(env, env["a_id"])
    env["as_user"](STAFF_A)
    denied = client.post(
        f"/api/v1/businesses/{env['a_id']}/durable-runs/{run['id']}/approve",
        json={"decision": "approved"},
    )
    assert denied.status_code == 403, denied.text
    env["as_user"](OWNER_B)
    cross = client.get(
        f"/api/v1/businesses/{env['a_id']}/durable-runs/{run['id']}"
    )
    assert cross.status_code == 403, cross.text
    env["as_user"]("durable-outsider")
    outsider = client.get(
        f"/api/v1/businesses/{env['a_id']}/durable-runs/{run['id']}"
    )
    assert outsider.status_code == 403, outsider.text
    env["as_user"](OWNER_A)
    cancelled = client.post(
        f"/api/v1/businesses/{env['a_id']}/durable-runs/{run['id']}/cancel"
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"
    late_approve = client.post(
        f"/api/v1/businesses/{env['a_id']}/durable-runs/{run['id']}/approve",
        json={"decision": "approved"},
    )
    assert late_approve.status_code == 409, late_approve.text


def test_tenant_isolation_across_replay(env):
    client = env["client"]
    env["as_user"](OWNER_B)
    run = _start(env, env["b_id"])
    parked = _wait_for_run(client, env["b_id"], run["id"], "waiting_for_approval")
    draft = parked["result"]
    # While B's workflow is parked for approval, A must not read or
    # approve it even when given B's run id and B's explicit route.
    env["as_user"](OWNER_A)
    cross_read = client.get(
        f"/api/v1/businesses/{env['b_id']}/durable-runs/{run['id']}"
    )
    assert cross_read.status_code == 403, cross_read.text
    cross_approve = client.post(
        f"/api/v1/businesses/{env['b_id']}/durable-runs/{run['id']}/approve",
        json={"decision": "approved"},
    )
    assert cross_approve.status_code == 403, cross_approve.text
    # Return to B's owner; the replay remains bound to B and can be
    # approved only in B's authenticated tenant context.
    env["as_user"](OWNER_B)
    # Only B's books: no trace of A's 1600/200/1000.
    assert draft["sales"]["EGP"]["total"] == "7000.00"
    assert draft["expenses"]["EGP"]["total"] == "3000.00"
    assert draft["net_by_currency"] == {"EGP": "4000.00"}
    assert draft["returns"] == {}
    assert draft["payroll"] == {
        "rows": 0, "net_pay_total": "0", "currency": "EGP",
    }
    approved = client.post(
        f"/api/v1/businesses/{env['b_id']}/durable-runs/{run['id']}/approve",
        json={"decision": "approved"},
    )
    assert approved.status_code == 200, approved.text
    done = _wait_for_run(client, env["b_id"], run["id"], "completed")
    assert done["result"]["net_by_currency"] == {"EGP": "4000.00"}
    # Each business lists only its own runs.
    env["as_user"](OWNER_A)
    a_runs = client.get(f"/api/v1/businesses/{env['a_id']}/durable-runs")
    assert a_runs.status_code == 200, a_runs.text
    assert all(row["business_id"] == env["a_id"] for row in a_runs.json())
    assert run["id"] not in {row["id"] for row in a_runs.json()}


def test_budget_enforcement_and_unknown_tier(env):
    client = env["client"]
    env["as_user"](OWNER_A)
    before = client.get(f"/api/v1/businesses/{env['a_id']}/durable-runs/model-routing")
    assert before.status_code == 200, before.text
    spent_before = before.json()["spent_cents"]
    zero = client.put(
        f"/api/v1/businesses/{env['a_id']}/durable-runs/model-routing",
        json={"model_tier": "standard", "monthly_budget_cents": 0},
    )
    assert zero.status_code == 200, zero.text
    refused = client.post(
        f"/api/v1/businesses/{env['a_id']}/durable-runs/month-end",
        json={"period": PERIOD},
    )
    assert refused.status_code == 409, refused.text
    unknown = client.put(
        f"/api/v1/businesses/{env['a_id']}/durable-runs/model-routing",
        json={"model_tier": "ultra", "monthly_budget_cents": 10000},
    )
    assert unknown.status_code == 422, unknown.text
    env["as_user"](STAFF_A)
    staff_write = client.put(
        f"/api/v1/businesses/{env['a_id']}/durable-runs/model-routing",
        json={"model_tier": "standard", "monthly_budget_cents": 10000},
    )
    assert staff_write.status_code == 403, staff_write.text
    env["as_user"](OWNER_A)
    restored = client.put(
        f"/api/v1/businesses/{env['a_id']}/durable-runs/model-routing",
        json={"model_tier": "standard", "monthly_budget_cents": 10000},
    )
    assert restored.status_code == 200, restored.text
    after = client.get(f"/api/v1/businesses/{env['a_id']}/durable-runs/model-routing")
    assert after.json()["spent_cents"] == spent_before


def test_premium_tier_costs_more(env):
    client = env["client"]
    env["as_user"](OWNER_A)
    premium = client.put(
        f"/api/v1/businesses/{env['a_id']}/durable-runs/model-routing",
        json={"model_tier": "premium", "monthly_budget_cents": 10000},
    )
    assert premium.status_code == 200, premium.text
    run = _start(env, env["a_id"])
    assert run["model_tier"] == "premium"
    _wait_for_run(client, env["a_id"], run["id"], "waiting_for_approval")
    approved = client.post(
        f"/api/v1/businesses/{env['a_id']}/durable-runs/{run['id']}/approve",
        json={"decision": "approved"},
    )
    assert approved.status_code == 200, approved.text
    done = _wait_for_run(client, env["a_id"], run["id"], "completed")
    assert done["estimated_cost_cents"] == 30  # 3 steps x 10c (premium)
    standard = client.put(
        f"/api/v1/businesses/{env['a_id']}/durable-runs/model-routing",
        json={"model_tier": "standard", "monthly_budget_cents": 10000},
    )
    assert standard.status_code == 200, standard.text


def test_lifecycle_policy_is_versioned(env):
    client = env["client"]
    env["as_user"](OWNER_A)
    policy = client.get(
        f"/api/v1/businesses/{env['a_id']}/durable-runs/model-lifecycle"
    )
    assert policy.status_code == 200, policy.text
    body = policy.json()
    assert body["version"] == 1
    assert body["allowed_tiers"] == ["standard", "premium"]
    assert body["deprecated_tiers"] == []
    with env["factory"]() as session:
        rows = session.scalars(select(AuditEvent)).all()
        # No audit event is ever deleted by the engine: the trail only
        # grows (started/approved/published/cost + the seeded writes).
        assert len(rows) > 0



def test_postgres_workflow_mode_never_falls_back_to_local_sqlite(monkeypatch):
    """A selected PostgreSQL workflow store must fail closed if unavailable."""
    from app import durable_engine

    monkeypatch.setattr(
        durable_engine.durable_env,
        "durable_database_url",
        lambda: "postgresql+psycopg://workflow-test.invalid/aiba",
    )
    calls = []

    def unavailable_postgres_engine():
        calls.append("postgres")
        raise RuntimeError("PostgreSQL workflow database unavailable")

    monkeypatch.setattr(
        durable_engine, "create_database_engine", unavailable_postgres_engine
    )

    with pytest.raises(RuntimeError, match="PostgreSQL workflow database unavailable"):
        with durable_engine._step_session():
            pass

    assert calls == ["postgres"]



def test_postgres_step_session_uses_shared_engine_and_closes_resources(monkeypatch):
    """PostgreSQL steps use the shared DB factory and release per-step resources."""
    from app import durable_engine

    class FakeSession:
        closed = False

        def close(self):
            self.closed = True

    class FakeEngine:
        disposed = False

        def dispose(self):
            self.disposed = True

    engine = FakeEngine()
    session = FakeSession()
    observed = {}

    monkeypatch.setattr(
        durable_engine.durable_env,
        "durable_database_url",
        lambda: "postgresql+psycopg://workflow-test.invalid/aiba",
    )
    monkeypatch.setattr(
        durable_engine,
        "create_database_engine",
        lambda: engine,
    )

    def forbid_sqlite_engine(*args, **kwargs):
        raise AssertionError("PostgreSQL mode must not construct a SQLite engine")

    monkeypatch.setattr(durable_engine, "create_engine", forbid_sqlite_engine)

    def fake_sessionmaker(*, bind, expire_on_commit):
        observed["bind"] = bind
        observed["expire_on_commit"] = expire_on_commit
        return lambda: session

    monkeypatch.setattr(durable_engine, "sessionmaker", fake_sessionmaker)

    with durable_engine._step_session() as yielded:
        assert yielded is session

    assert observed == {"bind": engine, "expire_on_commit": False}
    assert session.closed is True
    assert engine.disposed is True
