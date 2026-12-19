"""D6 — active-company scope + per-plan rate limits (3A-392).

Tests-first per rounds 118/125/126. Case ids AB-T-SCP-001…005.

  AB-T-SCP-001  plan resolution precedence (Platform Admin override > env > assigned plan > legacy exception > defaults)
  AB-T-SCP-002  session activation is audited and member-only
  AB-T-SCP-003  rate-limit refusal writes exactly one audit row; allowed calls none
  AB-T-SCP-004  MCP rate guard resolves per plan (same resolver as REST)
  AB-T-SCP-005  leakage matrix: every surface with a non-active business_id -> 403,
                no side effects; member surfaces stay open for their own business

No plan numbers are asserted beyond the documented provisional table in
``app.plan_limits`` — the commercial numbers are the owner's decision
(point 3); the mechanism only has to resolve them in the right order.
"""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.mcp_server import _rate_limit_per_minute as mcp_rate_limit_per_minute
from app.models import (
    AuditEvent,
    Base,
    Business,
    BusinessMembership,
    BusinessSetting,
    Customer,
    MembershipRole,
)
from app.plan_limits import PLAN_RATE_LIMITS, company_plan, resolve_rate_limit
from app.security import AuthenticatedPrincipal


@pytest.fixture()
def harness():
    """Fresh sqlite app: business A (owner-a + staff-a, one customer)
    and business B (owner-b only). The principal comes from the
    X-Test-User header so each call can act as a different actor."""
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    previous_factory = getattr(app.state, "session_factory", None)
    previous_resolver = getattr(app.state, "principal_resolver", None)
    app.state.session_factory = factory
    app.state.principal_resolver = lambda request: AuthenticatedPrincipal(
        request.headers.get("X-Test-User", "owner-a")
    )
    client = TestClient(app, raise_server_exceptions=False)
    with factory() as session:
        a = Business(name="Business A", currency_code="EGP")
        b = Business(name="Business B", currency_code="EGP")
        session.add_all([a, b])
        session.flush()
        session.add_all(
            [
                BusinessMembership(
                    business_id=a.id, user_subject="owner-a",
                    role=MembershipRole.OWNER,
                ),
                BusinessMembership(
                    business_id=a.id, user_subject="staff-a",
                    role=MembershipRole.STAFF,
                ),
                BusinessMembership(
                    business_id=b.id, user_subject="owner-b",
                    role=MembershipRole.OWNER,
                ),
                Customer(business_id=a.id, name="Customer A"),
            ]
        )
        session.commit()
        ids = {"a": a.id, "b": b.id}
    yield client, factory, ids
    if previous_factory is None:
        del app.state.session_factory
    else:
        app.state.session_factory = previous_factory
    if previous_resolver is None:
        del app.state.principal_resolver
    else:
        app.state.principal_resolver = previous_resolver


def _set(factory, business_id, key, value):
    with factory() as session:
        session.add(BusinessSetting(
            business_id=business_id, setting_key=key, setting_value=value,
        ))
        session.commit()


def _audit_count(factory, business_id, action):
    with factory() as session:
        return len(session.scalars(
            select(AuditEvent).where(
                AuditEvent.business_id == business_id,
                AuditEvent.action == action,
            )
        ).all())


def test_plan_resolution_precedence(harness, monkeypatch):
    """AB-T-SCP-001: Platform Admin override > env brake > assigned
    plan > legacy owner exception > plan table > default. A malformed
    legacy exception falls through safely; an operator env brake must
    not be weakened by a workspace-owner setting."""
    _, factory, ids = harness
    a_id = ids["a"]
    # conftest raises the suite-wide ceilings to 100000 (so the suite's
    # thousands of requests never trip the limiter); this unit test
    # removes the override to observe the plan-table level, then sets
    # its own env value for the env level below.
    monkeypatch.delenv("RATE_LIMIT_ASSISTANT_CHAT_PER_MINUTE", raising=False)
    monkeypatch.delenv("RATE_LIMIT_BUSINESS_CREATE_PER_MINUTE", raising=False)
    with factory() as session:
        # No plan row: the fail-closed default plan is "standard".
        assert company_plan(session, business_id=a_id) == "standard"
        # Plan table (standard) beats the caller's default.
        assert resolve_rate_limit(session, business_id=a_id,
                                  scope="ASSISTANT_CHAT", default_limit=999) == (
            PLAN_RATE_LIMITS["standard"]["ASSISTANT_CHAT"]
        )
        assert resolve_rate_limit(session, business_id=a_id,
                                  scope="ASSISTANT_CHAT", default_limit=999) == 60
        # A scope the table does not know falls through to the default.
        assert resolve_rate_limit(session, business_id=a_id,
                                  scope="BUSINESS_CREATE", default_limit=999) == 999
    _set(factory, a_id, "company.plan", "premium")
    _set(factory, ids["b"], "company.plan", "enterprise")
    with factory() as session:
        assert company_plan(session, business_id=a_id) == "premium"
        # Premium holds the same provisional numbers as standard today.
        assert resolve_rate_limit(session, business_id=a_id,
                                  scope="ASSISTANT_CHAT", default_limit=999) == (
            PLAN_RATE_LIMITS["premium"]["ASSISTANT_CHAT"]
        )
        # Unknown stored plan is not a plan: falls back to standard.
        assert company_plan(session, business_id=ids["b"]) == "standard"
        assert resolve_rate_limit(session, business_id=ids["b"],
                                  scope="ASSISTANT_CHAT", default_limit=999) == 60
    # Operator env override beats the plan table and legacy owner exception.
    monkeypatch.setenv("RATE_LIMIT_ASSISTANT_CHAT_PER_MINUTE", "9")
    with factory() as session:
        assert resolve_rate_limit(session, business_id=a_id,
                                  scope="ASSISTANT_CHAT", default_limit=999) == 9
    _set(factory, a_id, "rate_limit.ASSISTANT_CHAT.per_minute", "7")
    with factory() as session:
        assert resolve_rate_limit(session, business_id=a_id,
                                  scope="ASSISTANT_CHAT", default_limit=999) == 9
    # Without the operator brake, the valid legacy owner exception applies.
    monkeypatch.delenv("RATE_LIMIT_ASSISTANT_CHAT_PER_MINUTE", raising=False)
    with factory() as session:
        assert resolve_rate_limit(session, business_id=a_id,
                                  scope="ASSISTANT_CHAT", default_limit=999) == 7

    def _exception_row(session):
        return session.scalars(select(BusinessSetting).where(
            BusinessSetting.business_id == a_id,
            BusinessSetting.setting_key == "rate_limit.ASSISTANT_CHAT.per_minute",
        )).one()

    # A malformed exception falls through to the plan table, never raises.
    with factory() as session:
        _exception_row(session).setting_value = "not-a-number"
        session.commit()
        assert resolve_rate_limit(session, business_id=a_id,
                                  scope="ASSISTANT_CHAT", default_limit=999) == 60
    # A valid exception of 0 disables the surface when no operator brake exists.
    with factory() as session:
        _exception_row(session).setting_value = "0"
        session.commit()
        assert resolve_rate_limit(session, business_id=a_id,
                                  scope="ASSISTANT_CHAT", default_limit=999) == 0


def test_session_activation_is_audited_and_member_only(harness):
    """AB-T-SCP-002: every switch writes exactly one
    ``business.switched`` row; non-members get 403 with no row."""
    client, factory, ids = harness
    a_id, b_id = ids["a"], ids["b"]

    response = client.post(
        f"/api/v1/businesses/{a_id}/session/active",
        headers={"X-Test-User": "owner-a"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["id"] == str(a_id)
    assert response.json()["role"] == "owner"
    assert _audit_count(factory, a_id, "business.switched") == 1

    # A staff member may activate too; the second switch is a second row.
    response = client.post(
        f"/api/v1/businesses/{a_id}/session/active",
        headers={"X-Test-User": "staff-a"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["role"] == "staff"
    assert _audit_count(factory, a_id, "business.switched") == 2

    # Non-member (owner of A) and outsider: 403, no row for B.
    for actor in ("owner-a", "outsider"):
        response = client.post(
            f"/api/v1/businesses/{b_id}/session/active",
            headers={"X-Test-User": actor},
        )
        assert response.status_code == 403, (actor, response.text)
    assert _audit_count(factory, b_id, "business.switched") == 0
    assert _audit_count(factory, a_id, "business.switched") == 2

    # An unknown business is 403 too (membership first, never 404):
    # the endpoint never leaks whether an id exists.
    response = client.post(
        f"/api/v1/businesses/{uuid4()}/session/active",
        headers={"X-Test-User": "owner-a"},
    )
    assert response.status_code == 403, response.text
    assert _audit_count(factory, a_id, "business.switched") == 2


def test_rate_limit_refusal_is_audited(harness, monkeypatch):
    # conftest raises global limits for the suite; this test must exercise
    # the tenant-scoped exception without an operator override masking it.
    monkeypatch.delenv("RATE_LIMIT_ASSISTANT_CHAT_PER_MINUTE", raising=False)
    """AB-T-SCP-003: the third chat call in a minute is 429 with
    Retry-After and exactly one ``rate_limit.exceeded`` row; the two
    allowed calls wrote none."""
    client, factory, ids = harness
    a_id = ids["a"]
    _set(factory, a_id, "rate_limit.ASSISTANT_CHAT.per_minute", "2")
    headers = {"X-Test-User": "owner-a", "X-Forwarded-For": "203.0.113.99"}
    for _ in range(2):
        response = client.post(
            f"/api/v1/businesses/{a_id}/assistant/chat",
            json={"message": "sales"}, headers=headers,
        )
        assert response.status_code == 200, response.text
    assert _audit_count(factory, a_id, "rate_limit.exceeded") == 0

    response = client.post(
        f"/api/v1/businesses/{a_id}/assistant/chat",
        json={"message": "sales"}, headers=headers,
    )
    assert response.status_code == 429, response.text
    assert response.headers.get("Retry-After"), "429 must carry Retry-After"
    assert _audit_count(factory, a_id, "rate_limit.exceeded") == 1


def test_mcp_rate_guard_resolves_per_plan(harness):
    """AB-T-SCP-004: the MCP guard reads the same resolver as REST —
    flat 120 by default, the plan table above it, the per-business
    exception on top (premium holds 120 today, like standard)."""
    _, factory, ids = harness
    a_id = ids["a"]
    with factory() as session:
        assert mcp_rate_limit_per_minute(session, business_id=a_id) == 120
    _set(factory, a_id, "company.plan", "premium")
    with factory() as session:
        assert mcp_rate_limit_per_minute(session, business_id=a_id) == (
            PLAN_RATE_LIMITS["premium"]["MCP_TOOLS"]
        )
        assert mcp_rate_limit_per_minute(session, business_id=a_id) == 120
    _set(factory, a_id, "rate_limit.MCP_TOOLS.per_minute", "3")
    with factory() as session:
        assert mcp_rate_limit_per_minute(session, business_id=a_id) == 3


def test_leakage_matrix(harness):
    """AB-T-SCP-005: the owner of B against business A gets 403 on
    every surface — read, write, assistant, MCP, session — with no
    side effects; the same actor's own business stays fully open."""
    client, factory, ids = harness
    a_id, b_id = ids["a"], ids["b"]
    with factory() as session:
        before = len(session.scalars(select(AuditEvent)).all())

    denied = [
        ("GET", f"/api/v1/businesses/{a_id}/customers", None),
        ("GET", f"/api/v1/businesses/{a_id}/summaries", None),
        ("GET", f"/api/v1/businesses/{a_id}/hr/attendance", None),
        ("GET", f"/api/v1/businesses/{a_id}/byok-keys", None),
        ("GET", f"/api/v1/businesses/{a_id}/durable-runs", None),
        ("POST", f"/api/v1/businesses/{a_id}/assistant/chat", {"message": "sales"}),
        ("POST", f"/api/v1/businesses/{a_id}/mcp", {}),
        ("POST", f"/api/v1/businesses/{a_id}/session/active", {}),
    ]
    headers = {"X-Test-User": "owner-b", "X-Forwarded-For": "203.0.113.98"}
    for method, path, body in denied:
        response = client.request(method, path, json=body, headers=headers)
        assert response.status_code == 403, (method, path, response.text)
    with factory() as session:
        assert len(session.scalars(select(AuditEvent)).all()) == before

    # The same actor on their OWN business: everything open.
    own = client.get(
        f"/api/v1/businesses/{b_id}/customers",
        headers={"X-Test-User": "owner-b"},
    )
    assert own.status_code == 200, own.text
    assert own.json() == []  # B has no customers; A's must not leak in.
    mine = client.get(
        f"/api/v1/businesses/{a_id}/customers",
        headers={"X-Test-User": "owner-a"},
    )
    assert mine.status_code == 200, mine.text
    assert len(mine.json()) == 1  # positive control: A sees its own row.
    # HR is disabled for B: membership passes, the feature gate
    # refuses with the designed 422 — not a leak, not a raw error.
    hr = client.get(
        f"/api/v1/businesses/{b_id}/hr/attendance",
        headers={"X-Test-User": "owner-b"},
    )
    assert hr.status_code == 422, hr.text
    active = client.post(
        f"/api/v1/businesses/{b_id}/session/active",
        headers={"X-Test-User": "owner-b"},
    )
    assert active.status_code == 200, active.text
    assert _audit_count(factory, b_id, "business.switched") == 1
