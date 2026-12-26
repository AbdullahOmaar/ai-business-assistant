from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.feature_switches import is_feature_enabled
from app.main import app
from app.models import (
    Base,
    Business,
    BusinessMembership,
    BusinessSetting,
    MembershipRole,
    PlatformPlan,
    PlatformPlanAssignment,
    PlatformPlanAuditEvent,
    PlatformPlanLimit,
    PlatformTenantLimitOverride,
)
from app.plan_limits import resolve_rate_limit
from app.platform_plan_resolution import resolve_plan_feature, resolve_trial_days
from app.security import AuthenticatedPrincipal

pytestmark = pytest.mark.new_tenant

@pytest.fixture
def plan_admin_environment(monkeypatch):
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        alpha = Business(name="Alpha Retail", currency_code="EGP")
        beta = Business(name="Beta Studio", currency_code="EGP")
        session.add_all([alpha, beta])
        session.commit()
        alpha_id, beta_id = str(alpha.id), str(beta.id)

    previous_factory = getattr(app.state, "session_factory", None)
    previous_resolver = getattr(app.state, "principal_resolver", None)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    admin_subject = f"synthetic-platform-admin-{uuid4().hex}"
    owner_subject = f"synthetic-workspace-owner-{uuid4().hex}"
    subject = {"value": admin_subject}
    app.state.session_factory = factory
    app.state.principal_resolver = lambda request: AuthenticatedPrincipal(subject=subject["value"])
    monkeypatch.setenv("PLATFORM_SUPER_ADMIN_UIDS", admin_subject)
    try:
        yield {
            "client": TestClient(app),
            "engine": engine,
            "factory": factory,
            "subject": subject,
            "owner_subject": owner_subject,
            "alpha_id": alpha_id,
            "beta_id": beta_id,
        }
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


def _create_published_plan(client: TestClient, *, key: str = "growth", hr: bool = True) -> dict:
    created = client.post("/api/v1/platform-admin/plans", json={
        "plan_key": key,
        "name_ar": "النمو",
        "name_en": "Growth",
        "features": {"hr": hr, "ledger": False},
        "limits": {"ASSISTANT_CHAT": 77, "CSV_IMPORT": 12},
        "reason": "Create a controlled test plan",
    })
    assert created.status_code == 200, created.text
    plan = created.json()
    assert plan["status"] == "draft"
    assert plan["price_amount"] is None
    assert plan["currency_code"] is None
    published = client.post(
        f"/api/v1/platform-admin/plans/{plan['id']}/publish",
        json={"reason": "Publish internal test plan"},
    )
    assert published.status_code == 200, published.text
    return published.json()


def test_default_trial_plan_selection_requires_published_plan_and_is_audited(plan_admin_environment):
    env = plan_admin_environment
    client = env["client"]
    first = _create_published_plan(client, key="default-trial-first")
    second = _create_published_plan(client, key="default-trial-second")

    selected = client.post(
        f"/api/v1/platform-admin/plans/{first['id']}/default-trial",
        json={"reason": "Select first published trial plan"},
    )
    assert selected.status_code == 200, selected.text
    assert selected.json()["is_default_trial"] is True

    replaced = client.post(
        f"/api/v1/platform-admin/plans/{second['id']}/default-trial",
        json={"reason": "Replace default trial plan"},
    )
    assert replaced.status_code == 200, replaced.text
    assert replaced.json()["is_default_trial"] is True

    with env["factory"]() as session:
        defaults = session.scalars(select(PlatformPlan).where(
            PlatformPlan.is_default_trial.is_(True)
        )).all()
        assert [row.id for row in defaults] == [UUID(second["id"])]
        audit = session.scalars(select(PlatformPlanAuditEvent).where(
            PlatformPlanAuditEvent.action == "platform.default_trial_plan.selected",
        )).all()
        assert len(audit) == 2
        assert all(row.actor_subject == env["subject"]["value"] for row in audit)


def test_platform_plan_catalog_is_draft_first_versioned_and_unpriced(plan_admin_environment):
    client = plan_admin_environment["client"]
    first = _create_published_plan(client)
    second = client.post("/api/v1/platform-admin/plans", json={
        "plan_key": "growth", "name_ar": "النمو الجديد", "name_en": "Growth Next",
        "features": {"hr": False}, "limits": {}, "reason": "Prepare the next plan version",
    })
    assert second.status_code == 200
    assert second.json()["version"] == 2
    assert second.json()["status"] == "draft"
    assert second.json()["price_amount"] is None
    assert first["version"] == 1

    immutable = client.patch(
        f"/api/v1/platform-admin/plans/{first['id']}",
        json={"name_en": "Mutated", "reason": "Attempt to change published plan"},
    )
    assert immutable.status_code == 409
    listed = client.get("/api/v1/platform-admin/plans")
    assert listed.status_code == 200
    assert len(listed.json()["items"]) == 2


def test_only_bootstrap_super_admin_can_mutate_plan_catalog(plan_admin_environment):
    env = plan_admin_environment
    env["subject"]["value"] = env["owner_subject"]
    response = env["client"].post("/api/v1/platform-admin/plans", json={
        "plan_key": "blocked", "name_ar": "ممنوع", "name_en": "Blocked",
        "features": {}, "limits": {}, "reason": "Must be denied",
    })
    assert response.status_code == 403


def test_assigned_plan_entitlements_are_server_enforced_and_tenant_scoped(plan_admin_environment, monkeypatch):
    # The suite-wide synthetic traffic ceiling must not mask a tenant's plan limit.
    monkeypatch.delenv("RATE_LIMIT_ASSISTANT_CHAT_PER_MINUTE", raising=False)
    env = plan_admin_environment
    client = env["client"]
    plan = _create_published_plan(client)
    assigned = client.post(f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan", json={
        "plan_id": plan["id"], "status": "active", "reason": "Assign Alpha to Growth",
    })
    assert assigned.status_code == 200, assigned.text

    with env["factory"]() as session:
        alpha_id = UUID(env["alpha_id"])
        beta_id = UUID(env["beta_id"])
        assert is_feature_enabled(session, business_id=alpha_id, feature_key="hr") is True
        assert is_feature_enabled(session, business_id=beta_id, feature_key="hr") is False
        assert resolve_rate_limit(session, business_id=alpha_id, scope="ASSISTANT_CHAT", default_limit=60) == 77
        assert resolve_rate_limit(session, business_id=beta_id, scope="ASSISTANT_CHAT", default_limit=60) == 60

    detail = client.get(f"/api/v1/platform-admin/businesses/{env['alpha_id']}/entitlements")
    assert detail.status_code == 200
    assert detail.json()["assignment"]["plan_key"] == "growth"
    assert detail.json()["features"]["hr"]["enabled"] is True
    assert detail.json()["limits"]["ASSISTANT_CHAT"] == 77


def test_plan_lifecycle_transition_is_audited_and_idempotent(plan_admin_environment):
    env = plan_admin_environment
    client = env["client"]
    plan = _create_published_plan(client, key="lifecycle-idempotent")
    assigned = client.post(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan",
        json={"plan_id": plan["id"], "status": "active", "reason": "Initial active assignment"},
    )
    assert assigned.status_code == 200, assigned.text
    assignment_id = assigned.json()["assignment_id"]
    transition = {
        "plan_id": plan["id"],
        "status": "paused",
        "expected_current_assignment_id": assignment_id,
        "idempotency_key": "pause-alpha-20261225-001",
        "reason": "Pause tenant access by admin",
    }
    first = client.post(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan", json=transition,
    )
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "paused"
    with env["factory"]() as session:
        audit_count = session.scalar(select(func.count(PlatformPlanAuditEvent.id)).where(
            PlatformPlanAuditEvent.action == "platform.tenant_plan.transitioned",
            PlatformPlanAuditEvent.target_id == env["alpha_id"],
        ))
        audit = session.scalar(select(PlatformPlanAuditEvent).where(
            PlatformPlanAuditEvent.action == "platform.tenant_plan.transitioned",
            PlatformPlanAuditEvent.target_id == env["alpha_id"],
        ))
        assert audit.details["before_status"] == "active"
        assert audit.details["after_status"] == "paused"
        assert audit.reason == "Pause tenant access by admin"
    replay = client.post(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan", json=transition,
    )
    assert replay.status_code == 200, replay.text
    assert replay.json() == first.json()
    with env["factory"]() as session:
        assert session.scalar(select(func.count(PlatformPlanAuditEvent.id)).where(
            PlatformPlanAuditEvent.action == "platform.tenant_plan.transitioned",
            PlatformPlanAuditEvent.target_id == env["alpha_id"],
        )) == audit_count


def test_plan_lifecycle_idempotency_key_is_bound_to_expected_assignment(plan_admin_environment):
    env = plan_admin_environment
    client = env["client"]
    plan = _create_published_plan(client, key="lifecycle-idempotency-binding")
    assigned = client.post(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan",
        json={"plan_id": plan["id"], "status": "active", "reason": "Initial assignment"},
    )
    assert assigned.status_code == 200, assigned.text
    assignment_id = assigned.json()["assignment_id"]
    transition = {
        "plan_id": plan["id"],
        "status": "paused",
        "expected_current_assignment_id": assignment_id,
        "idempotency_key": "bound-idempotency-key-001",
        "reason": "Pause using a guarded lifecycle request",
    }
    first = client.post(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan", json=transition,
    )
    assert first.status_code == 200, first.text

    mismatched_replay = {**transition, "expected_current_assignment_id": str(uuid4())}
    replay = client.post(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan", json=mismatched_replay,
    )
    assert replay.status_code == 409
    assert "idempotency key was already used" in replay.json()["detail"]


def test_plan_lifecycle_rejects_illegal_and_stale_transitions(plan_admin_environment):
    env = plan_admin_environment
    client = env["client"]
    plan = _create_published_plan(client, key="lifecycle-reject")
    assigned = client.post(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan",
        json={"plan_id": plan["id"], "status": "active", "reason": "Initial active assignment"},
    )
    assignment_id = assigned.json()["assignment_id"]
    illegal = client.post(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan",
        json={
            "plan_id": plan["id"], "status": "trialing",
            "expected_current_assignment_id": assignment_id,
            "idempotency_key": "illegal-trialing-transition",
            "reason": "Attempt forbidden transition",
        },
    )
    assert illegal.status_code == 409
    assert "not allowed" in illegal.json()["detail"]

    paused = client.post(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan",
        json={
            "plan_id": plan["id"], "status": "paused",
            "expected_current_assignment_id": assignment_id,
            "idempotency_key": "pause-before-stale-check",
            "reason": "Pause before stale check",
        },
    )
    assert paused.status_code == 200
    stale_assignment_id = str(uuid4())
    stale = client.post(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan",
        json={
            "plan_id": plan["id"], "status": "active",
            "expected_current_assignment_id": stale_assignment_id,
            "idempotency_key": "stale-reactivation",
            "reason": "Attempt stale reactivation",
        },
    )
    assert stale.status_code == 409
    assert "changed" in stale.json()["detail"]


def test_plan_lifecycle_rejects_reactivation_after_trial_expiry(plan_admin_environment):
    env = plan_admin_environment
    client = env["client"]
    plan = _create_published_plan(client, key="lifecycle-expired-trial")
    assigned = client.post(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan",
        json={
            "plan_id": plan["id"], "status": "trialing",
            "starts_at": "2026-01-01T00:00:00Z",
            "reason": "Create historical trial assignment",
        },
    )
    assert assigned.status_code == 200, assigned.text
    assignment_id = assigned.json()["assignment_id"]
    with env["factory"]() as session:
        assignment = session.get(PlatformPlanAssignment, UUID(assignment_id))
        assignment.status = "paused"
        session.commit()
    response = client.post(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan",
        json={
            "plan_id": plan["id"], "status": "active",
            "expected_current_assignment_id": assignment_id,
            "idempotency_key": "expired-trial-reactivation",
            "reason": "Reject expired trial reactivation",
        },
    )
    assert response.status_code == 409
    assert "expired trial" in response.json()["detail"]


def test_same_plan_lifecycle_change_requires_expected_assignment(plan_admin_environment):
    env = plan_admin_environment
    client = env["client"]
    plan = _create_published_plan(client, key="lifecycle-requires-expected")
    first = client.post(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan",
        json={"plan_id": plan["id"], "status": "active", "reason": "Initial assignment"},
    )
    assert first.status_code == 200
    second = client.post(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan",
        json={"plan_id": plan["id"], "status": "paused", "reason": "Missing optimistic guard"},
    )
    assert second.status_code == 409
    assert "expected_current_assignment_id" in second.json()["detail"]


def test_manual_trial_assignment_uses_same_tenant_override_resolver(plan_admin_environment):
    env = plan_admin_environment
    client = env["client"]
    plan = _create_published_plan(client, key="tenant-trial-override")
    override = client.put(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/limit-overrides/whatsapp.trial_days",
        json={"value": 21, "reason": "Set tenant-specific trial duration"},
    )
    assert override.status_code == 200, override.text
    assigned = client.post(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan",
        json={"plan_id": plan["id"], "status": "trialing", "reason": "Assign tenant trial"},
    )
    assert assigned.status_code == 200, assigned.text
    starts_at = datetime.fromisoformat(assigned.json()["starts_at"])
    ends_at = datetime.fromisoformat(assigned.json()["trial_ends_at"])
    assert abs((ends_at - starts_at).total_seconds() - 21 * 86400) <= 2
    with env["factory"]() as session:
        audit = session.scalar(select(PlatformPlanAuditEvent).where(
            PlatformPlanAuditEvent.action == "platform.tenant_plan.assigned",
            PlatformPlanAuditEvent.target_id == env["alpha_id"],
        ))
        assert audit is not None
        assert audit.details["trial_days"] == 21


def test_trial_resolver_uses_plan_then_tenant_override_then_14_day_fallback(plan_admin_environment):
    env = plan_admin_environment
    business_id = UUID(env["alpha_id"])
    with env["factory"]() as session:
        plan = PlatformPlan(plan_key="trial-resolver", version=1, name_ar="تجربة",
            name_en="Trial", status="published", created_by_subject="synthetic-admin",
            updated_by_subject="synthetic-admin")
        session.add(plan)
        session.flush()
        assert resolve_trial_days(session, business_id=business_id, plan_id=plan.id) == 14
        session.add(PlatformPlanLimit(plan_id=plan.id, limit_key="whatsapp.trial_days", limit_value=19))
        session.flush()
        assert resolve_trial_days(session, business_id=business_id, plan_id=plan.id) == 19
        session.add(PlatformTenantLimitOverride(business_id=business_id,
            limit_key="whatsapp.trial_days", limit_value=23, is_active=True,
            actor_subject="synthetic-admin", reason="Test precedence"))
        session.flush()
        assert resolve_trial_days(session, business_id=business_id, plan_id=plan.id) == 23


def test_legacy_owner_setting_cannot_enable_a_plan_excluded_feature(plan_admin_environment):
    env = plan_admin_environment
    client = env["client"]
    plan = _create_published_plan(client)
    assigned = client.post(f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan", json={
        "plan_id": plan["id"], "status": "active", "reason": "Assign Alpha to restricted Growth",
    })
    assert assigned.status_code == 200, assigned.text

    with env["factory"]() as session:
        alpha_id = UUID(env["alpha_id"])
        beta_id = UUID(env["beta_id"])
        # Model Beta as a pre-rollout unassigned workspace, as migration 0040 does.
        session.get(Business, beta_id).legacy_core_access = True
        # The published plan does not grant invoices. A legacy owner setting
        # must not turn this paid module on for an assigned tenant.
        session.add(BusinessSetting(
            business_id=alpha_id, setting_key="invoices.enabled", setting_value="true",
        ))
        # Unassigned legacy tenants retain the historical owner override.
        session.add(BusinessSetting(
            business_id=beta_id, setting_key="invoices.enabled", setting_value="true",
        ))
        session.commit()
        assert is_feature_enabled(session, business_id=alpha_id, feature_key="invoices") is False
        assert is_feature_enabled(session, business_id=beta_id, feature_key="invoices") is True


def test_assigned_legacy_tenant_cannot_write_core_module_settings(plan_admin_environment):
    env = plan_admin_environment
    client = env["client"]
    plan = _create_published_plan(client)
    assigned = client.post(f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan", json={
        "plan_id": plan["id"], "status": "active", "reason": "Assign legacy tenant to a plan",
    })
    assert assigned.status_code == 200, assigned.text

    alpha_id = UUID(env["alpha_id"])
    with env["factory"]() as session:
        business = session.get(Business, alpha_id)
        business.legacy_core_access = True  # simulate a grandfathered tenant now governed by a plan
        session.add(BusinessMembership(
            business_id=alpha_id,
            user_subject=env["owner_subject"],
            role=MembershipRole.OWNER,
        ))
        session.commit()
        assert is_feature_enabled(
            session, business_id=alpha_id, feature_key="invoices"
        ) is False

    env["subject"]["value"] = env["owner_subject"]
    updated = client.put(
        f"/api/v1/businesses/{alpha_id}/settings/invoices.enabled",
        json={"setting_value": "true"},
    )
    assert updated.status_code == 403, updated.text
    assert updated.json()["detail"] == (
        "Core module entitlements are managed by Platform Admin."
    )
    deleted = client.delete(
        f"/api/v1/businesses/{alpha_id}/settings/invoices.enabled"
    )
    assert deleted.status_code == 403, deleted.text


def test_explicit_tenant_override_precedes_plan_and_legacy_setting(plan_admin_environment, monkeypatch):
    env = plan_admin_environment
    client = env["client"]
    plan = _create_published_plan(client)
    assigned = client.post(f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan", json={
        "plan_id": plan["id"], "status": "active", "reason": "Assign Alpha to Growth",
    })
    assert assigned.status_code == 200

    set_override = client.put(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/feature-overrides/hr",
        json={"enabled": False, "reason": "Disable HR for this tenant"},
    )
    assert set_override.status_code == 200
    with env["factory"]() as session:
        alpha_id = UUID(env["alpha_id"])
        session.add(BusinessSetting(
            business_id=alpha_id, setting_key="hr.enabled", setting_value="true",
        ))
        session.commit()
        assert is_feature_enabled(session, business_id=alpha_id, feature_key="hr") is False
        assert resolve_plan_feature(session, business_id=alpha_id, feature_key="hr") is False

        # The operator kill switch remains dominant over both tenant overrides.
        monkeypatch.setenv("FEATURE_HR_KILL", "1")
        assert is_feature_enabled(session, business_id=alpha_id, feature_key="hr") is False
        monkeypatch.delenv("FEATURE_HR_KILL", raising=False)

    clear_override = client.put(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/feature-overrides/hr",
        json={"enabled": None, "reason": "Restore legacy workspace override"},
    )
    assert clear_override.status_code == 200
    with env["factory"]() as session:
        alpha_id = UUID(env["alpha_id"])
        assert is_feature_enabled(session, business_id=alpha_id, feature_key="hr") is True
        assert resolve_plan_feature(session, business_id=alpha_id, feature_key="hr") is True


def test_tenant_limit_override_and_plan_limit_precedence(plan_admin_environment, monkeypatch):
    # Keep the operator override out of this plan-precedence unit test.
    monkeypatch.delenv("RATE_LIMIT_ASSISTANT_CHAT_PER_MINUTE", raising=False)
    env = plan_admin_environment
    client = env["client"]
    plan = _create_published_plan(client)
    client.post(f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan", json={
        "plan_id": plan["id"], "status": "active", "reason": "Assign Alpha to Growth",
    })
    with env["factory"]() as session:
        alpha_id = UUID(env["alpha_id"])
        assert resolve_rate_limit(session, business_id=alpha_id, scope="ASSISTANT_CHAT", default_limit=60) == 77

    override = client.put(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/limit-overrides/ASSISTANT_CHAT",
        json={"value": 22, "reason": "Temporary tenant capacity override"},
    )
    assert override.status_code == 200
    with env["factory"]() as session:
        assert resolve_rate_limit(session, business_id=UUID(env["alpha_id"]), scope="ASSISTANT_CHAT", default_limit=60) == 22

    clear = client.put(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/limit-overrides/ASSISTANT_CHAT",
        json={"value": None, "reason": "Remove temporary tenant capacity override"},
    )
    assert clear.status_code == 200
    with env["factory"]() as session:
        assert resolve_rate_limit(session, business_id=UUID(env["alpha_id"]), scope="ASSISTANT_CHAT", default_limit=60) == 77


def test_legacy_owner_rate_limit_cannot_bypass_assigned_plan_or_pause(plan_admin_environment, monkeypatch):
    monkeypatch.delenv("RATE_LIMIT_ASSISTANT_CHAT_PER_MINUTE", raising=False)
    env = plan_admin_environment
    client = env["client"]
    plan = _create_published_plan(client)
    assigned = client.post(f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan", json={
        "plan_id": plan["id"], "status": "active", "reason": "Assign Alpha to governed limits",
    })
    assert assigned.status_code == 200, assigned.text

    with env["factory"]() as session:
        alpha_id = UUID(env["alpha_id"])
        session.add(BusinessSetting(
            business_id=alpha_id,
            setting_key="rate_limit.ASSISTANT_CHAT.per_minute",
            setting_value="0",
        ))
        session.commit()
        # The assigned plan's limit (77) beats the legacy owner override (0).
        assert resolve_rate_limit(session, business_id=alpha_id, scope="ASSISTANT_CHAT", default_limit=60) == 77
        # The operator's environment override remains an explicit runtime brake.
        monkeypatch.setenv("RATE_LIMIT_ASSISTANT_CHAT_PER_MINUTE", "9")
        assert resolve_rate_limit(session, business_id=alpha_id, scope="ASSISTANT_CHAT", default_limit=60) == 9
        monkeypatch.delenv("RATE_LIMIT_ASSISTANT_CHAT_PER_MINUTE", raising=False)

    paused = client.post(f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan", json={
        "plan_id": plan["id"], "status": "paused",
        "expected_current_assignment_id": assigned.json()["assignment_id"],
        "idempotency_key": "pause-alpha-rate-limit-test",
        "reason": "Pause Alpha plan for lifecycle test",
    })
    assert paused.status_code == 200, paused.text
    with env["factory"]() as session:
        # A current but paused assignment uses the safe caller default;
        # it cannot fall through to the legacy owner override or old tier.
        assert resolve_rate_limit(session, business_id=UUID(env["alpha_id"]), scope="ASSISTANT_CHAT", default_limit=60) == 60


def test_paused_assignment_fails_closed_without_legacy_fallback(plan_admin_environment):
    env = plan_admin_environment
    client = env["client"]
    plan = _create_published_plan(client)
    assigned = client.post(f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan", json={
        "plan_id": plan["id"], "status": "paused", "reason": "Pause tenant plan",
    })
    assert assigned.status_code == 200
    with env["factory"]() as session:
        assert is_feature_enabled(session, business_id=UUID(env["alpha_id"]), feature_key="hr") is False


def test_reassignment_keeps_one_current_assignment_and_audits_every_change(plan_admin_environment):
    env = plan_admin_environment
    client = env["client"]
    first = _create_published_plan(client, key="starter", hr=False)
    second = _create_published_plan(client, key="growth", hr=True)
    for plan in (first, second):
        response = client.post(f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan", json={
            "plan_id": plan["id"], "status": "active", "reason": "Controlled plan reassignment",
        })
        assert response.status_code == 200
    with env["factory"]() as session:
        assignments = session.scalars(select(PlatformPlanAssignment).where(
            PlatformPlanAssignment.business_id == UUID(env["alpha_id"])
        )).all()
        assert len(assignments) == 2
        assert sum(1 for row in assignments if row.is_current) == 1
        assert session.scalar(select(PlatformPlanAuditEvent).where(
            PlatformPlanAuditEvent.action == "platform.tenant_plan.assigned"
        )) is not None


def test_trial_assignment_is_one_time_per_tenant(plan_admin_environment):
    env = plan_admin_environment
    client = env["client"]
    plan = _create_published_plan(client, key="one-time-trial")
    first = client.post(f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan", json={
        "plan_id": plan["id"], "status": "trialing",
        "reason": "Start the tenant's only trial",
    })
    assert first.status_code == 200, first.text

    paid_assignment = client.post(f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan", json={
        "plan_id": plan["id"], "status": "active",
        "expected_current_assignment_id": first.json()["assignment_id"],
        "idempotency_key": "activate-after-trial-test",
        "reason": "Move tenant to an explicitly active plan",
    })
    assert paid_assignment.status_code == 200, paid_assignment.text

    second = client.post(f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan", json={
        "plan_id": plan["id"], "status": "trialing",
        "reason": "Attempt a second tenant trial after the first ended",
    })
    assert second.status_code == 409
    with env["factory"]() as session:
        assignments = session.scalars(select(PlatformPlanAssignment).where(
            PlatformPlanAssignment.business_id == UUID(env["alpha_id"])
        )).all()
        assert len(assignments) == 1
        assert assignments[0].status == "active"
        assert assignments[0].trial_ends_at is not None
        assert assignments[0].is_current is True
        assigned_events = session.scalars(select(PlatformPlanAuditEvent).where(
            PlatformPlanAuditEvent.target_id == env["alpha_id"],
            PlatformPlanAuditEvent.action == "platform.tenant_plan.assigned",
        )).all()
        transitioned_events = session.scalars(select(PlatformPlanAuditEvent).where(
            PlatformPlanAuditEvent.target_id == env["alpha_id"],
            PlatformPlanAuditEvent.action == "platform.tenant_plan.transitioned",
        )).all()
        assert len(assigned_events) == 1
        assert len(transitioned_events) == 1


def test_trial_assignment_requires_a_future_end_and_expires_from_entitlements(plan_admin_environment):
    env = plan_admin_environment
    client = env["client"]
    plan = _create_published_plan(client)
    bad = client.post(f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan", json={
        "plan_id": plan["id"], "status": "trialing", "trial_ends_at": datetime.now(UTC).isoformat(),
        "reason": "Trial with invalid end",
    })
    assert bad.status_code == 422
    good = client.post(f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan", json={
        "plan_id": plan["id"], "status": "trialing",
        "reason": "Start a controlled trial",
    })
    assert good.status_code == 200
    assert good.json()["status"] == "trialing"
    starts_at = datetime.fromisoformat(good.json()["starts_at"])
    trial_ends_at = datetime.fromisoformat(good.json()["trial_ends_at"])
    assert (trial_ends_at - starts_at).days == 14

    # The manager can configure a different trial duration on a published plan version.
    custom = client.post("/api/v1/platform-admin/plans", json={
        "plan_key": "custom-trial", "name_ar": "تجربة مخصصة", "name_en": "Custom Trial",
        "features": {}, "limits": {"whatsapp.trial_days": 21},
        "reason": "Configure a tenant-specific commercial trial window",
    })
    assert custom.status_code == 200, custom.text
    published = client.post(f"/api/v1/platform-admin/plans/{custom.json()['id']}/publish", json={
        "reason": "Publish configurable trial window",
    })
    assert published.status_code == 200, published.text
    custom_assignment = client.post(f"/api/v1/platform-admin/businesses/{env['beta_id']}/plan", json={
        "plan_id": published.json()["id"], "status": "trialing",
        "reason": "Assign custom trial window",
    })
    assert custom_assignment.status_code == 200, custom_assignment.text
    custom_start = datetime.fromisoformat(custom_assignment.json()["starts_at"])
    custom_end = datetime.fromisoformat(custom_assignment.json()["trial_ends_at"])
    assert (custom_end - custom_start).days == 21


def test_audit_reason_is_required_for_mutations(plan_admin_environment):
    response = plan_admin_environment["client"].post("/api/v1/platform-admin/plans", json={
        "plan_key": "blank-reason", "name_ar": "بدون سبب", "name_en": "No reason",
        "features": {}, "limits": {}, "reason": "   ",
    })
    assert response.status_code == 422


def test_draft_price_is_editable_but_published_version_is_immutable(plan_admin_environment):
    client = plan_admin_environment["client"]
    created = client.post("/api/v1/platform-admin/plans", json={
        "plan_key": "priced-growth",
        "name_ar": "نمو مدفوع",
        "name_en": "Priced Growth",
        "features": {"invoices": True, "inventory": True, "accounting": False},
        "limits": {},
        "reason": "Create a draft for price lifecycle coverage",
    })
    assert created.status_code == 200, created.text
    plan = created.json()
    assert plan["price_amount"] is None
    assert plan["currency_code"] is None

    priced = client.patch(f"/api/v1/platform-admin/plans/{plan['id']}", json={
        "price_amount": "49.99",
        "currency_code": "EGP",
        "reason": "Set an owner-controlled draft catalogue price",
    })
    assert priced.status_code == 200, priced.text
    assert priced.json()["price_amount"] == "49.99"
    assert priced.json()["currency_code"] == "EGP"

    published = client.post(f"/api/v1/platform-admin/plans/{plan['id']}/publish", json={
        "reason": "Publish the versioned price catalogue entry",
    })
    assert published.status_code == 200, published.text
    changed = client.patch(f"/api/v1/platform-admin/plans/{plan['id']}", json={
        "price_amount": "59.99",
        "currency_code": "EGP",
        "reason": "Attempt to mutate a published price",
    })
    assert changed.status_code == 409


def test_invoice_inventory_and_accounting_plan_entitlements_are_tenant_scoped(plan_admin_environment):
    env = plan_admin_environment
    client = env["client"]
    created = client.post("/api/v1/platform-admin/plans", json={
        "plan_key": "operations-plus",
        "name_ar": "تشغيل متقدم",
        "name_en": "Operations Plus",
        "features": {"invoices": True, "catalog": True, "inventory": True, "accounting": True},
        "limits": {},
        "reason": "Cover newly manageable module entitlements",
    })
    assert created.status_code == 200, created.text
    plan = created.json()
    published = client.post(
        f"/api/v1/platform-admin/plans/{plan['id']}/publish",
        json={"reason": "Publish module entitlement test plan"},
    )
    assert published.status_code == 200, published.text
    assigned = client.post(f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan", json={
        "plan_id": plan["id"], "status": "active", "reason": "Assign operations plus to Alpha",
    })
    assert assigned.status_code == 200, assigned.text

    with env["factory"]() as session:
        alpha_id = UUID(env["alpha_id"])
        beta_id = UUID(env["beta_id"])
        for feature in ("invoices", "inventory", "accounting"):
            assert is_feature_enabled(session, business_id=alpha_id, feature_key=feature) is True
            assert is_feature_enabled(session, business_id=beta_id, feature_key=feature) is False

    entitlements = client.get(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/entitlements"
    )
    assert entitlements.status_code == 200, entitlements.text
    for feature in ("invoices", "inventory", "accounting"):
        assert entitlements.json()["features"][feature]["enabled"] is True


def test_whatsapp_admin_limits_are_dynamic_and_isolated_per_copy(plan_admin_environment):
    from app.whatsapp_billing import (
        OFFER_CAPS, SERVICE_CAPS, TOP_UP_MESSAGES, TOP_UP_PRICES_MINOR,
        TRIAL_DAYS, resolve_whatsapp_limit,
    )

    env = plan_admin_environment
    client = env["client"]
    alpha_id = env["alpha_id"]
    beta_id = env["beta_id"]
    changes = {
        "whatsapp.trial_days": 19,
        "whatsapp.service.basic.monthly": 350,
        "whatsapp.service.growth.monthly": 1_050,
        "whatsapp.service.pro.monthly": 2_100,
        "whatsapp.offer.basic.monthly": 12,
        "whatsapp.offer.growth.monthly": 32,
        "whatsapp.offer.pro.monthly": 65,
        "whatsapp.topup.messages": 100,
        "whatsapp.topup.egp_minor": 49_000,
        "whatsapp.topup.sar_minor": 3_000,
    }
    for key, value in changes.items():
        response = client.put(
            f"/api/v1/platform-admin/businesses/{alpha_id}/limit-overrides/{key}",
            json={"value": value, "reason": f"Synthetic per-copy setting {uuid4().hex}"},
        )
        assert response.status_code == 200, response.text
        assert response.json()["active"] is True
        assert response.json()["value"] == value

    defaults = {
        "whatsapp.trial_days": TRIAL_DAYS,
        **{f"whatsapp.service.{tier}.monthly": cap for tier, cap in SERVICE_CAPS.items()},
        **{f"whatsapp.offer.{tier}.monthly": cap for tier, cap in OFFER_CAPS.items()},
        "whatsapp.topup.messages": TOP_UP_MESSAGES,
        "whatsapp.topup.egp_minor": TOP_UP_PRICES_MINOR["EGP"],
        "whatsapp.topup.sar_minor": TOP_UP_PRICES_MINOR["SAR"],
    }
    with env["factory"]() as session:
        for key, default in defaults.items():
            assert resolve_whatsapp_limit(
                session, business_id=UUID(alpha_id), key=key, default=default,
            ) == changes[key]
            assert resolve_whatsapp_limit(
                session, business_id=UUID(beta_id), key=key, default=default,
            ) == default

        audit = session.scalars(select(PlatformPlanAuditEvent).where(
            PlatformPlanAuditEvent.action == "platform.tenant_limit_override.set",
            PlatformPlanAuditEvent.target_id == alpha_id,
        )).all()
        assert len(audit) == len(changes)
        assert all(event.actor_subject == env["subject"]["value"] for event in audit)

    env["subject"]["value"] = env["owner_subject"]
    denied = client.put(
        f"/api/v1/platform-admin/businesses/{beta_id}/limit-overrides/whatsapp.trial_days",
        json={"value": 22, "reason": "Synthetic non-admin mutation attempt"},
    )
    assert denied.status_code == 403


def test_ten_day_trial_is_rejected_in_plan_configuration():
    from fastapi import HTTPException
    from app.platform_plans_api import _validate_maps
    with pytest.raises(HTTPException) as exc:
        _validate_maps({}, {"whatsapp.trial_days": 10})
    assert exc.value.status_code == 422


def test_ten_day_trial_is_rejected_for_tenant_override(plan_admin_environment):
    env = plan_admin_environment
    response = env["client"].put(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/limit-overrides/whatsapp.trial_days",
        json={"value": 10, "reason": "Attempt prohibited ten-day trial"},
    )
    assert response.status_code == 422
    assert "10-day trial is prohibited" in response.json()["detail"]


def test_trial_resolver_rejects_ten_day_existing_configuration(plan_admin_environment):
    env = plan_admin_environment
    with env["factory"]() as session:
        plan = PlatformPlan(
            plan_key="legacy-ten-day-trial", version=1, name_ar="تجربة",
            name_en="Trial", status="published",
            created_by_subject="synthetic-admin", updated_by_subject="synthetic-admin",
        )
        session.add(plan)
        session.flush()
        session.add(PlatformPlanLimit(
            plan_id=plan.id, limit_key="whatsapp.trial_days", limit_value=10,
        ))
        session.flush()
        with pytest.raises(ValueError, match="10-day trial is prohibited"):
            resolve_trial_days(session, business_id=UUID(env["alpha_id"]), plan_id=plan.id)




def test_approved_lifecycle_transition_matrix_and_expired_terminal_state(plan_admin_environment):
    env = plan_admin_environment
    client = env["client"]
    plan = _create_published_plan(client, key="lifecycle-matrix")
    assigned = client.post(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan",
        json={"plan_id": plan["id"], "status": "trialing", "reason": "Start the approved trial"},
    )
    assert assigned.status_code == 200, assigned.text
    assignment_id = assigned.json()["assignment_id"]

    def transition(status, key):
        return client.post(
            f"/api/v1/platform-admin/businesses/{env['alpha_id']}/plan",
            json={
                "plan_id": plan["id"], "status": status,
                "expected_current_assignment_id": assignment_id,
                "idempotency_key": key,
                "reason": f"Approved lifecycle transition to {status}",
            },
        )

    activated = transition("active", "matrix-trial-active-001")
    assert activated.status_code == 200, activated.text
    paused = transition("paused", "matrix-active-paused-002")
    assert paused.status_code == 200, paused.text
    resumed = transition("active", "matrix-paused-active-003")
    assert resumed.status_code == 200, resumed.text
    expired = transition("expired", "matrix-active-expired-004")
    assert expired.status_code == 200, expired.text
    terminal = transition("active", "matrix-expired-active-005")
    assert terminal.status_code == 409
    with env["factory"]() as session:
        row = session.get(PlatformPlanAssignment, UUID(assignment_id))
        assert row.status == "expired"
        assert row.is_current is True
        events = session.scalars(select(PlatformPlanAuditEvent).where(
            PlatformPlanAuditEvent.action == "platform.tenant_plan.transitioned",
            PlatformPlanAuditEvent.target_id == env["alpha_id"],
        )).all()
        assert len(events) == 4
        assert [(e.details["before_status"], e.details["after_status"]) for e in events] == [
            ("trialing", "active"), ("active", "paused"),
            ("paused", "active"), ("active", "expired"),
        ]
