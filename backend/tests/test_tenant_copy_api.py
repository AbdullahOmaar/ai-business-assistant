from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.models import (
    AuditEvent, Base, Business, BusinessMembership, Customer, MembershipRole,
    PlatformTenantFeatureOverride, PlatformTenantLimitOverride,
    TenantCopyOperation, TenantIdentityProfile,
)
from app.security import AuthenticatedPrincipal

OWNER = "tenant-copy-owner"
OTHER = "tenant-copy-other"


@pytest.fixture
def env(monkeypatch, isolated_test_engine):
    engine = isolated_test_engine
    with Session(engine) as session:
        source = Business(name="Template", currency_code="EGP", locale="ar", timezone="Africa/Cairo", contact_email="source@example.invalid", phone="+201000000000", address="private")
        target = Business(name="Blank", currency_code="USD", locale="en", timezone="UTC")
        session.add_all([source, target])
        session.flush()
        session.add_all([
            BusinessMembership(business_id=source.id, user_subject=OWNER, role=MembershipRole.OWNER),
            BusinessMembership(business_id=target.id, user_subject=OWNER, role=MembershipRole.OWNER),
            TenantIdentityProfile(business_id=source.id, display_name_ar="قالب", display_name_en="Template", brand_mark="spark", theme_preset="ocean", show_platform_name=False, version=1, updated_by_subject=OWNER),
            PlatformTenantFeatureOverride(business_id=source.id, feature_key="hr", enabled=True, is_active=True, actor_subject=OWNER, reason="template config"),
            PlatformTenantLimitOverride(business_id=source.id, limit_key="ASSISTANT_CHAT", limit_value=300, is_active=True, actor_subject=OWNER, reason="template config"),
        ])
        session.commit()
        source_id, target_id = str(source.id), str(target.id)
    old_factory = getattr(app.state, "session_factory", None)
    old_resolver = getattr(app.state, "principal_resolver", None)
    subject = {"value": OWNER}
    app.state.session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    app.state.principal_resolver = lambda request: AuthenticatedPrincipal(subject=subject["value"])
    try:
        yield {"client": TestClient(app), "engine": engine, "subject": subject, "source": source_id, "target": target_id}
    finally:
        if old_factory is None:
            if hasattr(app.state, "session_factory"): del app.state.session_factory
        else: app.state.session_factory = old_factory
        if old_resolver is None:
            if hasattr(app.state, "principal_resolver"): del app.state.principal_resolver
        else: app.state.principal_resolver = old_resolver


def _body(**overrides):
    data = {
        "new_name": "Copied Workspace",
        "idempotency_key": "tenant-copy-test-key-0001",
        "confirm_source_owner_consent": True,
        "confirm_target_owner_authorization": True,
        "reason": "Create an approved clean tenant from template",
    }
    data.update(overrides)
    return data


def test_owner_copy_copies_only_allowlisted_configuration_and_audits_both_sides(env):
    response = env["client"].post(f"/api/v1/businesses/{env['source']}/copy-to/{env['target']}", json=_body())
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["business"]["name"] == "Copied Workspace"
    assert body["business"]["currency_code"] == "EGP"
    assert body["business"]["locale"] == "ar"
    assert body["business"]["timezone"] == "Africa/Cairo"
    assert body["copied"]["feature_overrides"] == 1
    assert body["copied"]["limit_overrides"] == 1
    with Session(env["engine"]) as session:
        target = session.get(Business, UUID(env["target"]))
        assert target.contact_email is None and target.phone is None and target.address is None
        identity = session.get(TenantIdentityProfile, UUID(env["target"]))
        assert identity.theme_preset == "ocean" and identity.brand_mark == "spark"
        assert session.scalar(select(PlatformTenantFeatureOverride).where(PlatformTenantFeatureOverride.business_id == UUID(env["target"]))).enabled is True
        assert session.scalar(select(PlatformTenantLimitOverride).where(PlatformTenantLimitOverride.business_id == UUID(env["target"]))).limit_value == 300
        assert session.scalar(select(func.count(TenantCopyOperation.id))) == 1
        actions = set(session.scalars(select(AuditEvent.action).where(AuditEvent.target_id == body["operation_id"])).all())
        assert actions == {"tenant.copy.source_consented", "tenant.copy.configuration_applied"}


def test_tenant_copy_is_idempotent_and_rejects_key_reuse_with_changed_payload(env):
    url = f"/api/v1/businesses/{env['source']}/copy-to/{env['target']}"
    first = env["client"].post(url, json=_body())
    replay = env["client"].post(url, json=_body())
    assert first.status_code == replay.status_code == 200
    assert replay.json()["idempotent_replay"] is True
    changed = env["client"].post(url, json=_body(new_name="Different Name"))
    assert changed.status_code == 409


def test_tenant_copy_requires_authenticated_owner_of_both_workspaces(env):
    env["subject"]["value"] = OTHER
    response = env["client"].post(f"/api/v1/businesses/{env['source']}/copy-to/{env['target']}", json=_body())
    assert response.status_code == 403


def test_tenant_copy_rejects_target_with_additional_membership(env):
    with Session(env["engine"]) as session:
        session.add(BusinessMembership(business_id=UUID(env["target"]), user_subject=OTHER, role=MembershipRole.STAFF))
        session.commit()
    response = env["client"].post(f"/api/v1/businesses/{env['source']}/copy-to/{env['target']}", json=_body())
    assert response.status_code == 409


def test_provision_from_template_creates_clean_owner_workspace_atomically(env):
    url = f"/api/v1/businesses/{env['source']}/provision-from-template"
    response = env["client"].post(url, json=_body())
    assert response.status_code == 201, response.text
    result = response.json()
    target_id = UUID(result["target_business_id"])
    with Session(env["engine"]) as session:
        target = session.get(Business, target_id)
        assert target is not None
        assert target.name == "Copied Workspace"
        assert target.contact_email is None and target.phone is None and target.address is None
        owner = session.scalar(select(BusinessMembership).where(
            BusinessMembership.business_id == target_id,
            BusinessMembership.user_subject == OWNER,
        ))
        assert owner is not None and owner.role == MembershipRole.OWNER
        assert session.scalar(select(func.count(TenantCopyOperation.id)).where(
            TenantCopyOperation.target_business_id == target_id,
        )) == 1
        actions = set(session.scalars(select(AuditEvent.action).where(
            AuditEvent.business_id == target_id,
            AuditEvent.target_id == str(target_id),
        )).all())
        assert "business.created_from_template" in actions
    replay = env["client"].post(url, json=_body())
    assert replay.status_code == 201
    assert replay.json()["target_business_id"] == result["target_business_id"]
    assert replay.json()["idempotent_replay"] is True


def test_provision_from_template_rejects_changed_request_for_same_key(env):
    url = f"/api/v1/businesses/{env['source']}/provision-from-template"
    first = env["client"].post(url, json=_body())
    assert first.status_code == 201, first.text
    changed = env["client"].post(url, json=_body(new_name="Different Workspace"))
    assert changed.status_code == 409


def test_provision_from_template_requires_source_owner(env):
    env["subject"]["value"] = OTHER
    url = f"/api/v1/businesses/{env['source']}/provision-from-template"
    response = env["client"].post(url, json=_body())
    assert response.status_code == 403



def test_tenant_copy_refuses_target_with_operational_customer_data(env):
    with Session(env["engine"]) as session:
        session.add(Customer(
            business_id=UUID(env["target"]),
            name="Existing target customer",
        ))
        session.commit()

    response = env["client"].post(
        f"/api/v1/businesses/{env['source']}/copy-to/{env['target']}",
        json=_body(idempotency_key="tenant-copy-dirty-target-001"),
    )
    assert response.status_code == 409
    with Session(env["engine"]) as session:
        target = session.get(Business, UUID(env["target"]))
        assert target.name == "Blank"
        assert session.scalar(select(func.count(TenantCopyOperation.id))) == 0
        customer = session.scalar(select(Customer).where(
            Customer.business_id == UUID(env["target"]),
        ))
        assert customer is not None and customer.name == "Existing target customer"



def test_postgres_concurrent_template_provision_retries_create_one_tenant(env):
    engine = env["engine"]
    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL is required to verify concurrent row-lock serialization.")

    url = f"/api/v1/businesses/{env['source']}/provision-from-template"
    worker_count = 2
    barrier = Barrier(worker_count)

    def provision_once(_index):
        barrier.wait(timeout=15)
        response = env["client"].post(url, json=_body())
        return response.status_code, response.json()

    with ThreadPoolExecutor(max_workers=worker_count) as pool:
        results = list(pool.map(provision_once, range(worker_count)))

    assert [status for status, _body_result in results] == [201, 201]
    target_ids = {body["target_business_id"] for _status, body in results}
    assert len(target_ids) == 1
    assert sorted(body["idempotent_replay"] for _status, body in results) == [False, True]

    target_id = UUID(next(iter(target_ids)))
    with Session(engine) as session:
        assert session.scalar(select(func.count(Business.id)).where(
            Business.id == target_id,
        )) == 1
        assert session.scalar(select(func.count(TenantCopyOperation.id)).where(
            TenantCopyOperation.target_business_id == target_id,
        )) == 1
        assert session.scalar(select(func.count(AuditEvent.id)).where(
            AuditEvent.business_id == target_id,
            AuditEvent.action == "business.created_from_template",
        )) == 1


def test_tenant_copy_write_requires_owner_membership_in_both_tenants(env):
    # The caller owns the source but has no membership in the target tenant.
    with Session(env["engine"]) as session:
        target_owner = session.scalar(select(BusinessMembership).where(
            BusinessMembership.business_id == UUID(env["target"]),
            BusinessMembership.user_subject == OWNER,
            BusinessMembership.role == MembershipRole.OWNER,
        ))
        assert target_owner is not None
        session.delete(target_owner)
        session.commit()

    response = env["client"].post(
        f"/api/v1/businesses/{env['source']}/copy-to/{env['target']}",
        json=_body(idempotency_key="cross-tenant-write-denied-0001"),
    )
    assert response.status_code == 403
    with Session(env["engine"]) as session:
        target = session.get(Business, UUID(env["target"]))
        assert target.name == "Blank"
        assert session.scalar(select(func.count(TenantCopyOperation.id))) == 0


def test_postgres_concurrent_copy_to_retries_apply_one_copy_and_audit(env):
    engine = env["engine"]
    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL is required to verify concurrent copy-to serialization.")

    url = f"/api/v1/businesses/{env['source']}/copy-to/{env['target']}"
    worker_count = 2
    barrier = Barrier(worker_count)

    def copy_once(_index):
        barrier.wait(timeout=15)
        response = env["client"].post(url, json=_body())
        return response.status_code, response.json()

    with ThreadPoolExecutor(max_workers=worker_count) as pool:
        results = list(pool.map(copy_once, range(worker_count)))

    assert [status for status, _body_result in results] == [200, 200]
    assert sorted(body["idempotent_replay"] for _status, body in results) == [False, True]
    operation_ids = {body["operation_id"] for _status, body in results}
    assert len(operation_ids) == 1
    operation_id = next(iter(operation_ids))

    with Session(engine) as session:
        assert session.scalar(select(func.count(TenantCopyOperation.id)).where(
            TenantCopyOperation.source_business_id == UUID(env["source"]),
            TenantCopyOperation.target_business_id == UUID(env["target"]),
        )) == 1
        actions = set(session.scalars(select(AuditEvent.action).where(
            AuditEvent.target_id == operation_id,
        )).all())
        assert actions == {"tenant.copy.source_consented", "tenant.copy.configuration_applied"}
        target = session.get(Business, UUID(env["target"]))
        assert target.name == "Copied Workspace"
