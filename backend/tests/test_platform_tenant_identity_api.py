from __future__ import annotations

from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.models import (
    AuditEvent,
    Base,
    Business,
    BusinessMembership,
    MembershipRole,
    PlatformTenantIdentityProfile,
)
from app.security import AuthenticatedPrincipal

ADMIN_SUBJECT = "firebase:test-project:platform-admin-uid"
OWNER_SUBJECT = "firebase:test-project:workspace-owner-uid"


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
        session.add(
            BusinessMembership(
                business_id=alpha.id,
                user_subject=OWNER_SUBJECT,
                role=MembershipRole.OWNER,
            )
        )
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


def _body(**overrides):
    value = {
        "display_name_ar": "متجر ألفا",
        "display_name_en": "Alpha Store",
        "brand_mark": "store",
        "theme_preset": "ocean",
        "show_platform_name": False,
        "reason": "Apply approved tenant identity",
    }
    value.update(overrides)
    return value


def test_tenant_identity_defaults_to_business_name_without_profile(tenant_identity_environment):
    env = tenant_identity_environment
    response = env["client"].get(f"/api/v1/platform-admin/businesses/{env['alpha_id']}/identity")
    assert response.status_code == 200
    assert response.json() == {
        "business_id": env["alpha_id"],
        "business_name": "Alpha Retail",
        "display_name_ar": "Alpha Retail",
        "display_name_en": "Alpha Retail",
        "brand_mark": "initials",
        "theme_preset": "classic",
        "show_platform_name": True,
        "configured": False,
        "updated_at": None,
    }


def test_platform_super_admin_updates_profile_and_writes_audit_atomically(tenant_identity_environment):
    env = tenant_identity_environment
    response = env["client"].put(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/identity",
        json=_body(),
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["display_name_ar"] == "متجر ألفا"
    assert payload["display_name_en"] == "Alpha Store"
    assert payload["brand_mark"] == "store"
    assert payload["theme_preset"] == "ocean"
    assert payload["show_platform_name"] is False
    assert payload["configured"] is True

    with env["factory"]() as session:
        profile = session.scalar(
            select(PlatformTenantIdentityProfile).where(
                PlatformTenantIdentityProfile.business_id == UUID(env["alpha_id"])
            )
        )
        event = session.scalar(
            select(AuditEvent).where(
                AuditEvent.business_id == UUID(env["alpha_id"]),
                AuditEvent.action == "platform.tenant_identity.updated",
            )
        )
        assert profile is not None
        assert profile.updated_by_subject == ADMIN_SUBJECT
        assert event is not None
        assert event.actor_subject == ADMIN_SUBJECT
        assert event.target_id == env["alpha_id"]


def test_workspace_owner_cannot_change_platform_identity(tenant_identity_environment):
    env = tenant_identity_environment
    env["subject"]["value"] = OWNER_SUBJECT
    response = env["client"].put(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/identity",
        json=_body(),
    )
    assert response.status_code == 403
    with env["factory"]() as session:
        assert session.scalar(select(PlatformTenantIdentityProfile)) is None


def test_tenant_identity_read_is_membership_scoped(tenant_identity_environment):
    env = tenant_identity_environment
    env["subject"]["value"] = OWNER_SUBJECT
    own = env["client"].get(f"/api/v1/businesses/{env['alpha_id']}/identity")
    other = env["client"].get(f"/api/v1/businesses/{env['beta_id']}/identity")
    assert own.status_code == 200
    assert own.json()["display_name_en"] == "Alpha Retail"
    assert other.status_code == 403


@pytest.mark.parametrize(
    ("field", "value"),
    [("brand_mark", "remote-image"), ("theme_preset", "arbitrary-css")],
)
def test_profile_rejects_unapproved_brand_assets_and_themes(
    tenant_identity_environment, field, value
):
    env = tenant_identity_environment
    response = env["client"].put(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/identity",
        json=_body(**{field: value}),
    )
    assert response.status_code == 422


def test_blank_display_names_fall_back_to_business_name(tenant_identity_environment):
    env = tenant_identity_environment
    response = env["client"].put(
        f"/api/v1/platform-admin/businesses/{env['alpha_id']}/identity",
        json=_body(display_name_ar="  ", display_name_en=""),
    )
    assert response.status_code == 200
    assert response.json()["display_name_ar"] == "Alpha Retail"
    assert response.json()["display_name_en"] == "Alpha Retail"
