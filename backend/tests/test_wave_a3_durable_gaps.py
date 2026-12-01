"""Wave A batch 3 (3A-973): DRN-018 deterministic approve-race tests.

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
"""
from __future__ import annotations

import os
import tempfile
from datetime import UTC, datetime
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.models import Base, DurableRun

_TMP = tempfile.mkdtemp(prefix="aiba-wavea3-test-")
_DB_PATH = os.path.join(_TMP, "wavea3.db")
os.environ.setdefault(
    "WORKFLOW_LOCAL_DATA_DIR", os.path.join(_TMP, "workflow-data")
)

OWNER_A = "wavea3-owner-a"
PERIOD = datetime.now(UTC).strftime("%Y-%m")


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
        def as_user(value: str) -> None:
            subject["value"] = value

        def post(path, payload, expect=(200, 201)):
            response = client.post(path, json=payload)
            assert response.status_code in expect, response.text
            return response.json()

        as_user(OWNER_A)
        a_id = post("/api/v1/businesses", {"name": "Wave A3", "currency_code": "EGP"})["id"]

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
