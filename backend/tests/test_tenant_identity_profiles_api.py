from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app import core_features_api
from app.main import app
from app.models import (
    AuditEvent, Base, Business, BusinessMembership, MembershipRole,
    PlatformTenantFeatureOverride, PlatformTenantLimitOverride, TenantIdentityProfile,
)
from app.platform_plan_resolution import tenant_feature_override, tenant_limit_override
from app.security import AuthenticatedPrincipal

ADMIN_SUBJECT = "firebase:test-project:tenant-identity-admin"
OWNER_A = "firebase:test-project:tenant-identity-owner-a"
OWNER_B = "firebase:test-project:tenant-identity-owner-b"


@pytest.fixture
def tenant_identity_environment(monkeypatch):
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
        session.flush()
        session.add_all([
            BusinessMembership(business_id=alpha.id, user_subject=OWNER_A, role=MembershipRole.OWNER),
            BusinessMembership(business_id=beta.id, user_subject=OWNER_B, role=MembershipRole.OWNER),
        ])
        session.commit()
        alpha_id, beta_id = str(alpha.id), str(beta.id)

    previous_factory = getattr(app.state, "session_factory", None)
    previous_resolver = getattr(app.state, "principal_resolver", None)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    subject = {"value": ADMIN_SUBJECT}
    app.state.session_factory = factory
    app.state.principal_resolver = lambda request: AuthenticatedPrincipal(subject=subject["value"])
    monkeypatch.setenv("PLATFORM_SUPER_ADMIN_UIDS", ADMIN_SUBJECT)
    try:
        yield {
            "client": TestClient(app),
            "engine": engine,
            "factory": factory,
            "subject": subject,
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


def _identity_payload(**overrides):
    payload = {
        "display_name_ar": "متجر ألفا",
        "display_name_en": "Alpha Store",
        "brand_mark": "spark",
        "theme_preset": "ocean",
        "show_platform_name": True,
        "expected_version": 0,
        "reason": "Apply approved tenant workspace identity",
    }
    payload.update(overrides)
    return payload


def test_workspace_identity_uses_safe_defaults_and_membership_scope(tenant_identity_environment):
    env = tenant_identity_environment
    client = env["client"]
    env["subject"]["value"] = OWNER_A

    own = client.get(f"/api/v1/businesses/{env['alpha_id']}/identity")
    assert own.status_code == 200
    assert own.json()["business_id"] == env["alpha_id"]
    assert own.json()["display_name_ar"] is None
    assert own.json()["brand_mark"] == "monogram"
    assert own.json()["theme_preset"] == "modern-hybrid"
    assert own.json()["show_platform_name"] is True
    assert own.json()["version"] == 0

    foreign = client.get(f"/api/v1/businesses/{env['beta_id']}/identity")
    assert foreign.status_code == 403


def test_platform_super_admin_can_update_identity_and_audit_reason(tenant_identity_environment):
    env = tenant_identity_environment
    client = env["client"]
    response = client.patch(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/identity",
        json=_identity_payload(),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["display_name_ar"] == "متجر ألفا"
    assert body["display_name_en"] == "Alpha Store"
    assert body["brand_mark"] == "spark"
    assert body["theme_preset"] == "ocean"
    assert body["show_platform_name"] is True
    assert body["version"] == 1

    with Session(env["engine"]) as session:
        profile = session.get(TenantIdentityProfile, UUID(env["alpha_id"]))
        assert profile is not None
        assert profile.updated_by_subject == ADMIN_SUBJECT
        event = session.scalar(select(AuditEvent).where(
            AuditEvent.business_id == UUID(env["alpha_id"]),
            AuditEvent.action == "platform.tenant_identity.updated",
        ))
        assert event is not None
        assert event.actor_subject == ADMIN_SUBJECT
        assert "Apply approved tenant workspace identity" in event.change_summary


def test_tenant_a_cannot_read_or_mutate_tenant_b_identity(tenant_identity_environment):
    env = tenant_identity_environment
    client = env["client"]
    updated = client.patch(
        f"/api/v1/platform-admin/businesses/{env['beta_id']}/identity",
        json=_identity_payload(display_name_en="Beta Private", expected_version=0),
    )
    assert updated.status_code == 200

    env["subject"]["value"] = OWNER_A
    denied = client.get(f"/api/v1/businesses/{env['beta_id']}/identity")
    assert denied.status_code == 403
    denied_admin = client.patch(
        f"/api/v1/platform-admin/businesses/{env['beta_id']}/identity",
        json=_identity_payload(display_name_en="Hijack", expected_version=1),
    )
    assert denied_admin.status_code == 403

    # A denied cross-tenant write must not leave a target-tenant mutation
    # or a second identity-change audit record.
    with Session(env["engine"]) as session:
        profile = session.get(TenantIdentityProfile, UUID(env["beta_id"]))
        assert profile.display_name_en == "Beta Private"
        assert profile.version == 1
        audit_count = session.scalar(
            select(func.count(AuditEvent.id)).where(
                AuditEvent.business_id == UUID(env["beta_id"]),
                AuditEvent.action == "platform.tenant_identity.updated",
            )
        )
        assert audit_count == 1


def test_only_bootstrap_platform_super_admin_can_write_identity(tenant_identity_environment):
    env = tenant_identity_environment
    env["subject"]["value"] = OWNER_A
    response = env["client"].patch(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/identity",
        json=_identity_payload(),
    )
    assert response.status_code == 403
    with Session(env["engine"]) as session:
        assert session.get(TenantIdentityProfile, UUID(env["alpha_id"])) is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"brand_mark": "https://attacker.example/logo.svg"},
        {"brand_mark": "unapproved-mark"},
        {"theme_preset": "javascript:alert(1)"},
        {"theme_preset": "unapproved-theme"},
        {"display_name_ar": "ع" * 121},
        {"display_name_en": "A" * 121},
        {"logo_url": "https://attacker.example/logo.svg"},
        {"custom_css": "body{display:none}"},
    ],
)
def test_identity_rejects_untrusted_assets_css_and_unknown_presets(tenant_identity_environment, overrides):
    env = tenant_identity_environment
    response = env["client"].patch(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/identity",
        json=_identity_payload(**overrides),
    )
    assert response.status_code == 422


def test_identity_uses_optimistic_version_and_reset_falls_back_to_defaults(tenant_identity_environment):
    env = tenant_identity_environment
    client = env["client"]
    first = client.patch(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/identity",
        json=_identity_payload(),
    )
    assert first.status_code == 200
    stale = client.patch(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/identity",
        json=_identity_payload(display_name_ar=None, display_name_en=None, expected_version=0),
    )
    assert stale.status_code == 409

    reset = client.patch(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/identity",
        json=_identity_payload(
            display_name_ar=None,
            display_name_en=None,
            brand_mark="monogram",
            theme_preset="modern-hybrid",
            show_platform_name=True,
            expected_version=1,
            reason="Reset to the safe AIBA defaults",
        ),
    )
    assert reset.status_code == 200
    assert reset.json()["display_name_ar"] is None
    assert reset.json()["display_name_en"] is None
    assert reset.json()["theme_preset"] == "modern-hybrid"
    assert reset.json()["version"] == 2

def test_identity_and_audit_roll_back_together_when_audit_commit_fails(tenant_identity_environment, monkeypatch):
    """A tenant identity write must never persist without its required audit row."""
    env = tenant_identity_environment
    original_commit = Session.commit

    def fail_identity_audit_commit(session):
        if any(
            isinstance(item, AuditEvent)
            and item.action == "platform.tenant_identity.updated"
            for item in session.new
        ):
            raise RuntimeError("simulated tenant identity audit commit failure")
        return original_commit(session)

    monkeypatch.setattr(Session, "commit", fail_identity_audit_commit)
    client = TestClient(app, raise_server_exceptions=False)
    response = client.patch(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/identity",
        json=_identity_payload(),
    )
    assert response.status_code == 500

    with Session(env["engine"]) as session:
        assert session.get(TenantIdentityProfile, UUID(env["alpha_id"])) is None
        event = session.scalar(
            select(AuditEvent).where(
                AuditEvent.business_id == UUID(env["alpha_id"]),
                AuditEvent.action == "platform.tenant_identity.updated",
            )
        )
        assert event is None



def test_workspace_provisioning_rolls_back_every_tenant_row_when_trial_assignment_fails(tenant_identity_environment, monkeypatch):
    """A failed trial assignment must not leave a partially created workspace."""
    env = tenant_identity_environment
    with Session(env["engine"]) as session:
        before = {
            "businesses": session.query(Business).count(),
            "memberships": session.query(BusinessMembership).count(),
            "identity_profiles": session.query(TenantIdentityProfile).count(),
            "audit_events": session.query(AuditEvent).count(),
        }

    def fail_trial_assignment(*args, **kwargs):
        raise RuntimeError("simulated default trial assignment failure")

    monkeypatch.setattr(core_features_api, "_assign_default_trial_plan", fail_trial_assignment)
    client = TestClient(app, raise_server_exceptions=False)
    response = client.post(
        "/api/v1/businesses",
        json={
            "name": "Atomic Provisioning Failure",
            "currency_code": "EGP",
            "locale": "ar",
            "timezone": "Africa/Cairo",
        },
    )

    assert response.status_code == 500
    with Session(env["engine"]) as session:
        after = {
            "businesses": session.query(Business).count(),
            "memberships": session.query(BusinessMembership).count(),
            "identity_profiles": session.query(TenantIdentityProfile).count(),
            "audit_events": session.query(AuditEvent).count(),
        }
    assert after == before


def test_tenant_a_platform_overrides_do_not_leak_into_tenant_b(tenant_identity_environment):
    """Per-copy feature and limit overrides resolve only inside their tenant boundary."""
    env = tenant_identity_environment
    alpha_id = UUID(env["alpha_id"])
    beta_id = UUID(env["beta_id"])
    with Session(env["engine"]) as session:
        session.add_all([
            PlatformTenantFeatureOverride(
                business_id=alpha_id,
                feature_key="hr",
                enabled=True,
                is_active=True,
                actor_subject=ADMIN_SUBJECT,
                reason="Synthetic tenant-isolation regression",
            ),
            PlatformTenantLimitOverride(
                business_id=alpha_id,
                limit_key="ASSISTANT_CHAT",
                limit_value=300,
                is_active=True,
                actor_subject=ADMIN_SUBJECT,
                reason="Synthetic tenant-isolation regression",
            ),
        ])
        session.commit()

    with Session(env["engine"]) as session:
        assert tenant_feature_override(session, business_id=alpha_id, feature_key="hr") is True
        assert tenant_limit_override(session, business_id=alpha_id, limit_key="ASSISTANT_CHAT") == 300
        assert tenant_feature_override(session, business_id=beta_id, feature_key="hr") is None
        assert tenant_limit_override(session, business_id=beta_id, limit_key="ASSISTANT_CHAT") is None

        # Tenant B may receive its own independently configured values without
        # mutating or inheriting Tenant A's rows.
        session.add_all([
            PlatformTenantFeatureOverride(
                business_id=beta_id,
                feature_key="hr",
                enabled=False,
                is_active=True,
                actor_subject=ADMIN_SUBJECT,
                reason="Independent synthetic tenant configuration",
            ),
            PlatformTenantLimitOverride(
                business_id=beta_id,
                limit_key="ASSISTANT_CHAT",
                limit_value=1000,
                is_active=True,
                actor_subject=ADMIN_SUBJECT,
                reason="Independent synthetic tenant configuration",
            ),
        ])
        session.commit()

    with Session(env["engine"]) as session:
        assert tenant_feature_override(session, business_id=alpha_id, feature_key="hr") is True
        assert tenant_limit_override(session, business_id=alpha_id, limit_key="ASSISTANT_CHAT") == 300
        assert tenant_feature_override(session, business_id=beta_id, feature_key="hr") is False
        assert tenant_limit_override(session, business_id=beta_id, limit_key="ASSISTANT_CHAT") == 1000
