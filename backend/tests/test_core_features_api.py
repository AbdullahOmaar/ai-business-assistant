import pytest
from uuid import UUID, uuid4
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.models import (
    AuditEvent, Base, Business, BusinessMembership, InvoiceLine,
    PlatformPlan, PlatformPlanAssignment, PlatformPlanAuditEvent, PlatformPlanLimit,
    PlatformTenantLimitOverride, TenantIdentityProfile,
)
from app.security import AuthenticatedPrincipal


@pytest.fixture()
def configured_client():
    engine = create_engine("sqlite+pysqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    previous_factory = getattr(app.state, "session_factory", None)
    previous_resolver = getattr(app.state, "principal_resolver", None)
    app.state.session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    app.state.principal_resolver = lambda request: AuthenticatedPrincipal("workspace-owner")
    # Explicit Platform Admin configuration for the onboarding contract tests.
    with app.state.session_factory() as seed:
        plan = PlatformPlan(
            plan_key="test-default-trial", version=1,
            name_ar="خطة تجريبية", name_en="Test Trial Plan",
            status="published", is_default_trial=True,
            created_by_subject="platform-admin", updated_by_subject="platform-admin",
        )
        seed.add(plan)
        seed.flush()
        seed.add(PlatformPlanLimit(
            plan_id=plan.id, limit_key="whatsapp.trial_days", limit_value=14,
        ))
        seed.commit()
    try:
        yield TestClient(app)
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


def _enable_accounting(client, business_id):
    response = client.put(
        f"/api/v1/businesses/{business_id}/settings/accounting.enabled",
        json={"setting_value": "true"},
    )
    assert response.status_code == 200, response.text


def _enable_invoices(client, business_id):
    response = client.put(
        f"/api/v1/businesses/{business_id}/settings/invoices.enabled",
        json={"setting_value": "true"},
    )
    assert response.status_code == 200, response.text


def _enable_inventory(client, business_id):
    response = client.put(
        f"/api/v1/businesses/{business_id}/settings/inventory.enabled",
        json={"setting_value": "true"},
    )
    assert response.status_code == 200, response.text


@pytest.mark.new_tenant
def test_new_tenant_cannot_self_enable_core_entitlements(configured_client):
    created = configured_client.post("/api/v1/businesses", json={
        "name": "New tenant stays closed", "currency_code": "EGP"
    })
    assert created.status_code == 201, created.text
    business_id = created.json()["id"]

    before = configured_client.get(f"/api/v1/businesses/{business_id}/features")
    assert before.status_code == 200, before.text
    for feature in ("invoices", "inventory", "accounting", "catalog"):
        assert before.json()["features"][feature]["enabled"] is False
        changed = configured_client.put(
            f"/api/v1/businesses/{business_id}/settings/{feature}.enabled",
            json={"setting_value": "true"},
        )
        assert changed.status_code == 403, changed.text
        assert changed.json()["detail"] == (
            "Core module entitlements are managed by Platform Admin."
        )
        deleted = configured_client.delete(
            f"/api/v1/businesses/{business_id}/settings/{feature}.enabled"
        )
        assert deleted.status_code == 403, deleted.text

    after = configured_client.get(f"/api/v1/businesses/{business_id}/features")
    assert after.status_code == 200, after.text
    for feature in ("invoices", "inventory", "accounting", "catalog"):
        assert after.json()["features"][feature]["enabled"] is False


@pytest.mark.new_tenant
def test_create_workspace_assigns_creator_as_owner(configured_client):
    response = configured_client.post("/api/v1/businesses", json={
        "name": "  Test Shop  ", "currency_code": "egp"
    })
    assert response.status_code == 201
    payload = response.json()
    assert payload["name"] == "Test Shop"
    assert payload["currency_code"] == "EGP"
    assert payload["id"]
    profile = configured_client.get(f"/api/v1/businesses/{payload['id']}")
    assert profile.status_code == 200
    assert profile.json()["name"] == "Test Shop"
    identity = configured_client.get(f"/api/v1/businesses/{payload['id']}/identity")
    assert identity.status_code == 200, identity.text
    assert identity.json()["business_id"] == payload["id"]
    assert identity.json()["brand_mark"] == "monogram"
    assert identity.json()["theme_preset"] == "modern-hybrid"
    assert identity.json()["show_platform_name"] is True
    with app.state.session_factory() as session:
        assignment = session.scalar(select(PlatformPlanAssignment).where(
            PlatformPlanAssignment.business_id == UUID(payload["id"]),
            PlatformPlanAssignment.is_current.is_(True),
        ))
        assert assignment is not None
        assert assignment.status == "trialing"
        assert assignment.trial_ends_at is not None
        audit = session.scalar(select(PlatformPlanAuditEvent).where(
            PlatformPlanAuditEvent.action == "platform.tenant_plan.assigned",
            PlatformPlanAuditEvent.target_id == payload["id"],
        ))
        assert audit is not None
        assert audit.details["trial_days"] == 14




@pytest.mark.new_tenant
def test_workspace_plan_state_is_read_only_and_reports_dynamic_trial_remaining(configured_client):
    created = configured_client.post("/api/v1/businesses", json={
        "name": "Read-only Trial State", "currency_code": "EGP"
    })
    assert created.status_code == 201, created.text
    business_id = created.json()["id"]

    with app.state.session_factory() as session:
        assignment_before = session.scalar(select(PlatformPlanAssignment).where(
            PlatformPlanAssignment.business_id == UUID(business_id),
            PlatformPlanAssignment.is_current.is_(True),
        ))
        assert assignment_before is not None
        assignment_id = assignment_before.id
        trial_end_before = assignment_before.trial_ends_at
        audit_count_before = session.scalar(select(func.count(PlatformPlanAuditEvent.id)))

    response = configured_client.get(f"/api/v1/businesses/{business_id}/plan-state")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["business_id"] == business_id
    assert payload["assignment"]["id"] == str(assignment_id)
    assert payload["assignment"]["status"] == "trialing"
    assert payload["assignment"]["is_effective"] is True
    assert payload["assignment"]["trial_ends_at"] == trial_end_before.isoformat()
    assert 0 < payload["assignment"]["trial_remaining_seconds"] <= 14 * 24 * 60 * 60
    assert payload["evaluated_at"]

    with app.state.session_factory() as session:
        assignment_after = session.get(PlatformPlanAssignment, assignment_id)
        audit_count_after = session.scalar(select(func.count(PlatformPlanAuditEvent.id)))
        assert assignment_after.status == "trialing"
        assert assignment_after.trial_ends_at == trial_end_before
        assert audit_count_after == audit_count_before


def test_workspace_plan_state_denies_non_member(configured_client):
    created = configured_client.post("/api/v1/businesses", json={
        "name": "Private Trial State", "currency_code": "EGP"
    })
    assert created.status_code == 201, created.text
    business_id = created.json()["id"]
    app.state.principal_resolver = lambda request: AuthenticatedPrincipal("not-a-member")
    response = configured_client.get(f"/api/v1/businesses/{business_id}/plan-state")
    assert response.status_code == 403


@pytest.mark.new_tenant
def test_onboarding_trial_uses_tenant_override_and_audits_effective_duration(configured_client):
    from app.core_features_api import _assign_default_trial_plan

    with app.state.session_factory() as session:
        business = Business(name="Override Trial Tenant", currency_code="EGP")
        session.add(business)
        session.flush()
        session.add(PlatformTenantLimitOverride(
            business_id=business.id,
            limit_key="whatsapp.trial_days",
            limit_value=21,
            is_active=True,
            actor_subject="synthetic-platform-admin",
            reason="Set a tenant-specific onboarding trial window",
        ))
        session.flush()
        assignment = _assign_default_trial_plan(
            session, business_id=business.id, actor_subject="synthetic-owner",
        )
        assert assignment.trial_ends_at is not None
        assert (assignment.trial_ends_at - assignment.starts_at).days == 21
        audit = session.scalar(select(PlatformPlanAuditEvent).where(
            PlatformPlanAuditEvent.action == "platform.tenant_plan.assigned",
            PlatformPlanAuditEvent.target_id == str(business.id),
        ))
        assert audit is not None
        assert audit.details["trial_days"] == 21
        session.commit()


def test_workspace_profile_can_be_updated_by_owner(configured_client):
    created = configured_client.post("/api/v1/businesses", json={
        "name": "Old Name", "currency_code": "EGP"
    })
    business_id = created.json()["id"]
    updated = configured_client.patch(f"/api/v1/businesses/{business_id}", json={
        "name": "New Name", "phone": "+201000000000"
    })
    assert updated.status_code == 200
    assert updated.json()["name"] == "New Name"
    assert updated.json()["phone"] == "+201000000000"


def test_dashboard_empty_state_is_real_and_currency_safe(configured_client):
    created = configured_client.post("/api/v1/businesses", json={
        "name": "Empty Shop", "currency_code": "EGP"
    })
    business_id = created.json()["id"]
    response = configured_client.get(
        f"/api/v1/businesses/{business_id}/dashboard",
        params={"start_date": "2026-10-01", "end_date": "2026-10-21"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["period"]["timezone"] == "UTC"
    assert payload["invoiced_sales"] == []
    assert payload["collected_payments"] == []
    assert payload["expenses"] == []
    assert payload["outstanding_balances"] == []


def test_dashboard_rejects_inverted_date_range(configured_client):
    created = configured_client.post("/api/v1/businesses", json={
        "name": "Date Shop", "currency_code": "EGP"
    })
    business_id = created.json()["id"]
    response = configured_client.get(
        f"/api/v1/businesses/{business_id}/dashboard",
        params={"start_date": "2026-10-22", "end_date": "2026-10-01"},
    )
    assert response.status_code == 422


def test_customer_search_update_and_soft_deactivation(configured_client):
    created = configured_client.post("/api/v1/businesses", json={
        "name": "Customer Shop", "currency_code": "EGP"
    })
    business_id = created.json()["id"]
    customer = configured_client.post(f"/api/v1/businesses/{business_id}/customers", json={
        "name": "Ali Hassan", "email": "ali@example.com"
    })
    assert customer.status_code == 201
    customer_id = customer.json()["id"]
    found = configured_client.get(
        f"/api/v1/businesses/{business_id}/customers", params={"q": "Ali"}
    )
    assert found.status_code == 200
    assert len(found.json()) == 1
    updated = configured_client.patch(
        f"/api/v1/businesses/{business_id}/customers/{customer_id}",
        json={"phone": "+201234567890"},
    )
    assert updated.status_code == 200
    assert updated.json()["phone"] == "+201234567890"
    removed = configured_client.delete(
        f"/api/v1/businesses/{business_id}/customers/{customer_id}"
    )
    assert removed.status_code == 204
    assert configured_client.get(
        f"/api/v1/businesses/{business_id}/customers"
    ).json() == []


def test_product_update_and_soft_deactivation(configured_client):
    created = configured_client.post("/api/v1/businesses", json={
        "name": "Catalog Shop", "currency_code": "EGP"
    })
    business_id = created.json()["id"]
    _enable_inventory(configured_client, business_id)
    product = configured_client.post(f"/api/v1/businesses/{business_id}/products", json={
        "name": "Tea", "unit_price": "25.00", "is_stock_tracked": False
    })
    assert product.status_code == 201
    product_id = product.json()["id"]
    updated = configured_client.patch(
        f"/api/v1/businesses/{business_id}/products/{product_id}",
        json={"unit_price": "27.50"},
    )
    assert updated.status_code == 200
    assert updated.json()["unit_price"] == "27.50"
    removed = configured_client.delete(
        f"/api/v1/businesses/{business_id}/products/{product_id}"
    )
    assert removed.status_code == 204
    assert configured_client.get(
        f"/api/v1/businesses/{business_id}/products"
    ).json() == []


def test_business_list_is_scoped_to_verified_membership(configured_client):
    from app import main as main_module

    created_owner = configured_client.post("/api/v1/businesses", json={
        "name": "Owner Workspace", "currency_code": "EGP"
    })
    assert created_owner.status_code == 201

    main_module.app.state.principal_resolver = lambda request: AuthenticatedPrincipal("different-user")
    created_other = configured_client.post("/api/v1/businesses", json={
        "name": "Other Workspace", "currency_code": "USD"
    })
    assert created_other.status_code == 201
    other_id = created_other.json()["id"]

    main_module.app.state.principal_resolver = lambda request: AuthenticatedPrincipal("workspace-owner")
    response = configured_client.get("/api/v1/businesses")
    assert response.status_code == 200
    ids = {item["id"] for item in response.json()}
    assert created_owner.json()["id"] in ids
    assert other_id not in ids


def test_assistant_uses_free_local_fallback_without_provider_key(configured_client, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    created = configured_client.post("/api/v1/businesses", json={
        "name": "AI Test Workspace", "currency_code": "EGP"
    })
    business_id = created.json()["id"]
    response = configured_client.post(
        f"/api/v1/businesses/{business_id}/assistant/chat",
        json={"message": "Summarize my recent sales"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["model"] == "local-fallback"
    assert payload["mode"] == "local-fallback"
    assert payload["grounding"] == "business-records"
    assert "أحدث الفواتير الصادرة" in payload["answer"]
    assert "لا توجد سجلات" in payload["answer"]
    assert isinstance(payload["sources"], list)


def test_assistant_local_fallback_only_reads_authorized_workspace(configured_client, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    first = configured_client.post("/api/v1/businesses", json={
        "name": "First Workspace", "currency_code": "EGP"
    }).json()

    from app import main as main_module
    main_module.app.state.principal_resolver = lambda request: AuthenticatedPrincipal("different-user")
    second = configured_client.post("/api/v1/businesses", json={
        "name": "Second Workspace", "currency_code": "USD"
    }).json()

    denied = configured_client.post(
        f"/api/v1/businesses/{first['id']}/assistant/chat",
        json={"message": "Summarize my recent sales"},
    )
    assert denied.status_code == 403

    allowed = configured_client.post(
        f"/api/v1/businesses/{second['id']}/assistant/chat",
        json={"message": "How many customers and products?"},
    )
    assert allowed.status_code == 200
    assert "Second Workspace" in allowed.json()["answer"]
    assert "First Workspace" not in allowed.json()["answer"]


def test_invoice_api_supports_draft_edit_issue_and_void(configured_client):
    created = configured_client.post("/api/v1/businesses", json={
        "name": "Invoice Lifecycle", "currency_code": "EGP"
    })
    business_id = created.json()["id"]
    _enable_inventory(configured_client, business_id)
    _enable_invoices(configured_client, business_id)
    customer = configured_client.post(f"/api/v1/businesses/{business_id}/customers", json={"name": "Customer test_invoice_api_supports_draft_edit_issue_and_void"})
    assert customer.status_code == 201
    customer_id = customer.json()["id"]
    product = configured_client.post(f"/api/v1/businesses/{business_id}/products", json={
        "name": "Consulting", "unit_price": "100.00", "is_stock_tracked": False
    })
    assert product.status_code == 201
    product_id = product.json()["id"]

    draft = configured_client.post(f"/api/v1/businesses/{business_id}/invoices", json={
        "invoice_number": "INV-API-LIFE", "currency_code": "EGP",
        "customer_id": customer_id,
        "lines": [{"product_id": product_id, "quantity": "1"}]
    })
    assert draft.status_code == 201
    invoice_id = draft.json()["id"]
    edited = configured_client.patch(
        f"/api/v1/businesses/{business_id}/invoices/{invoice_id}",
        json={
            "invoice_number": "INV-API-LIFE-EDITED", "currency_code": "EGP",
        "customer_id": customer_id,
            "lines": [{"product_id": product_id, "quantity": "2"}],
        },
    )
    assert edited.status_code == 200
    assert edited.json()["invoice_number"] == "INV-API-LIFE-EDITED"
    assert edited.json()["total"] == "200.00"

    issued = configured_client.post(
        f"/api/v1/businesses/{business_id}/invoices/{invoice_id}/issue", json={}
    )
    assert issued.status_code == 200
    assert issued.json()["status"] == "issued"
    voided = configured_client.post(
        f"/api/v1/businesses/{business_id}/invoices/{invoice_id}/void",
        json={"reason": "API lifecycle test"},
    )
    assert voided.status_code == 200
    assert voided.json()["status"] == "void"

    immutable = configured_client.patch(
        f"/api/v1/businesses/{business_id}/invoices/{invoice_id}",
        json={
            "invoice_number": "INV-TOO-LATE", "currency_code": "EGP",
        "customer_id": customer_id,
            "lines": [{"product_id": product_id, "quantity": "1"}],
        },
    )
    assert immutable.status_code == 422


def test_payment_recording_is_idempotent_and_allocates_to_issued_invoice(configured_client):
    created = configured_client.post("/api/v1/businesses", json={
        "name": "Payment Workflow", "currency_code": "EGP"
    })
    business_id = created.json()["id"]
    _enable_inventory(configured_client, business_id)
    _enable_accounting(configured_client, business_id)
    _enable_invoices(configured_client, business_id)
    customer = configured_client.post(f"/api/v1/businesses/{business_id}/customers", json={"name": "Customer test_payment_recording_is_idempotent_and_allocates_to_issued_invoice"})
    assert customer.status_code == 201
    customer_id = customer.json()["id"]
    product = configured_client.post(f"/api/v1/businesses/{business_id}/products", json={
        "name": "Service", "unit_price": "100.00", "is_stock_tracked": False
    })
    assert product.status_code == 201
    draft = configured_client.post(f"/api/v1/businesses/{business_id}/invoices", json={
        "invoice_number": "INV-PAYMENT-1", "currency_code": "EGP",
        "customer_id": customer_id,
        "lines": [{"product_id": product.json()["id"], "quantity": "1"}]
    })
    assert draft.status_code == 201
    invoice_id = draft.json()["id"]
    issued = configured_client.post(
        f"/api/v1/businesses/{business_id}/invoices/{invoice_id}/issue", json={}
    )
    assert issued.status_code == 200

    payload = {
        "amount": "60.00",
        "currency_code": "EGP",
        "idempotency_key": "payment-test-once",
        "customer_id": customer_id,
        "method": "cash",
        "allocations": [{"invoice_id": invoice_id, "amount": "60.00"}],
    }
    first = configured_client.post(f"/api/v1/businesses/{business_id}/payments", json=payload)
    assert first.status_code == 201
    assert first.json()["amount"] == "60.00"

    replay = configured_client.post(f"/api/v1/businesses/{business_id}/payments", json=payload)
    assert replay.status_code == 201
    assert replay.json()["id"] == first.json()["id"]
    listed = configured_client.get(f"/api/v1/businesses/{business_id}/payments")
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    assert listed.json()[0]["allocations"] == [{"invoice_id": invoice_id, "amount": "60.00"}]

    dashboard = configured_client.get(f"/api/v1/businesses/{business_id}/dashboard")
    assert dashboard.status_code == 200
    assert dashboard.json()["collected_payments"][0]["total"] == "60.00"
    assert dashboard.json()["outstanding_balances"][0]["total"] == "40.00"


def test_payment_recording_rejects_allocation_above_invoice_balance(configured_client):
    created = configured_client.post("/api/v1/businesses", json={
        "name": "Payment Validation", "currency_code": "EGP"
    })
    business_id = created.json()["id"]
    _enable_inventory(configured_client, business_id)
    _enable_accounting(configured_client, business_id)
    _enable_invoices(configured_client, business_id)
    customer = configured_client.post(f"/api/v1/businesses/{business_id}/customers", json={"name": "Customer test_payment_recording_rejects_allocation_above_invoice_balance"})
    assert customer.status_code == 201
    customer_id = customer.json()["id"]
    product = configured_client.post(f"/api/v1/businesses/{business_id}/products", json={
        "name": "Service", "unit_price": "25.00", "is_stock_tracked": False
    })
    draft = configured_client.post(f"/api/v1/businesses/{business_id}/invoices", json={
        "invoice_number": "INV-PAYMENT-OVER", "currency_code": "EGP",
        "customer_id": customer_id,
        "lines": [{"product_id": product.json()["id"], "quantity": "1"}]
    })
    invoice_id = draft.json()["id"]
    configured_client.post(f"/api/v1/businesses/{business_id}/invoices/{invoice_id}/issue", json={})
    response = configured_client.post(f"/api/v1/businesses/{business_id}/payments", json={
        "amount": "30.00",
        "currency_code": "EGP",
        "idempotency_key": "payment-too-large",
        "customer_id": customer_id,
        "allocations": [{"invoice_id": invoice_id, "amount": "30.00"}],
    })
    assert response.status_code == 422


def test_invoice_can_be_created_issued_and_linked_to_customer(configured_client):
    business = configured_client.post("/api/v1/businesses", json={
        "name": "Invoice Shop", "currency_code": "EGP"
    }).json()
    business_id = business["id"]
    _enable_inventory(configured_client, business_id)
    _enable_invoices(configured_client, business_id)
    customer = configured_client.post(f"/api/v1/businesses/{business_id}/customers", json={
        "name": "Invoice Customer", "email": "customer@example.test"
    })
    assert customer.status_code == 201
    product = configured_client.post(f"/api/v1/businesses/{business_id}/products", json={
        "name": "Service", "unit_price": "120.00", "is_stock_tracked": False
    })
    assert product.status_code == 201

    response = configured_client.post(f"/api/v1/businesses/{business_id}/invoices/issue", json={
        "invoice_number": "INV-IMMEDIATE-001",
        "currency_code": "EGP",
        "customer_id": customer.json()["id"],
        "lines": [{"product_id": product.json()["id"], "quantity": "1"}],
    })
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "issued"
    assert response.json()["customer_id"] == customer.json()["id"]


def test_profit_loss_supports_all_time_and_requires_custom_dates(configured_client):
    business = configured_client.post("/api/v1/businesses", json={
        "name": "Report Shop", "currency_code": "EGP"
    }).json()
    business_id = business["id"]
    _enable_accounting(configured_client, business_id)
    all_time = configured_client.get(
        f"/api/v1/businesses/{business_id}/profit-loss", params={"period": "all"}
    )
    assert all_time.status_code == 200
    assert all_time.json()["period"]["type"] == "all"
    assert all_time.json()["currencies"] == []
    missing_dates = configured_client.get(
        f"/api/v1/businesses/{business_id}/profit-loss", params={"period": "custom"}
    )
    assert missing_dates.status_code == 422


def test_invoice_issue_rejects_missing_customer(configured_client):
    created = configured_client.post("/api/v1/businesses", json={
        "name": "Missing Customer Invoice", "currency_code": "EGP"
    })
    business_id = created.json()["id"]
    _enable_inventory(configured_client, business_id)
    _enable_invoices(configured_client, business_id)
    product = configured_client.post(f"/api/v1/businesses/{business_id}/products", json={
        "name": "Consulting", "unit_price": "100.00", "is_stock_tracked": False
    })
    draft = configured_client.post(f"/api/v1/businesses/{business_id}/invoices", json={
        "invoice_number": "INV-NO-CUSTOMER", "currency_code": "EGP",
        "lines": [{"product_id": product.json()["id"], "quantity": "1"}]
    })
    response = configured_client.post(
        f"/api/v1/businesses/{business_id}/invoices/{draft.json()['id']}/issue",
        json={}
    )
    assert response.status_code == 422
    assert "customer" in response.json()["detail"].lower()


def test_payment_allocation_rejects_different_customer(configured_client):
    created = configured_client.post("/api/v1/businesses", json={
        "name": "Payment Customer Integrity", "currency_code": "EGP"
    })
    business_id = created.json()["id"]
    _enable_inventory(configured_client, business_id)
    _enable_accounting(configured_client, business_id)
    _enable_invoices(configured_client, business_id)
    first = configured_client.post(f"/api/v1/businesses/{business_id}/customers", json={"name": "Invoice Customer"})
    second = configured_client.post(f"/api/v1/businesses/{business_id}/customers", json={"name": "Other Customer"})
    product = configured_client.post(f"/api/v1/businesses/{business_id}/products", json={
        "name": "Consulting", "unit_price": "100.00", "is_stock_tracked": False
    })
    draft = configured_client.post(f"/api/v1/businesses/{business_id}/invoices", json={
        "invoice_number": "INV-CUSTOMER-MATCH", "currency_code": "EGP",
        "customer_id": first.json()["id"],
        "lines": [{"product_id": product.json()["id"], "quantity": "1"}]
    })
    issued = configured_client.post(
        f"/api/v1/businesses/{business_id}/invoices/{draft.json()['id']}/issue", json={}
    )
    assert issued.status_code == 200
    response = configured_client.post(f"/api/v1/businesses/{business_id}/payments", json={
        "amount": "100.00", "currency_code": "EGP",
        "idempotency_key": "wrong-customer-payment",
        "customer_id": second.json()["id"],
        "allocations": [{"invoice_id": draft.json()["id"], "amount": "100.00"}]
    })
    assert response.status_code == 422
    assert "customer" in response.json()["detail"].lower()


def test_product_csv_preview_is_read_only_and_reports_duplicate_skus(configured_client):
    business = configured_client.post("/api/v1/businesses", json={
        "name": "CSV Preview Shop", "currency_code": "EGP"
    }).json()
    business_id = business["id"]
    _enable_inventory(configured_client, business_id)
    endpoint = f"/api/v1/businesses/{business_id}/imports/products.csv/preview"
    valid_csv = "sku,name,unit_price\nSKU-1,Arabic coffee,45.50\nSKU-2,Tea,30.00\n"

    preview = configured_client.post(
        endpoint, content=valid_csv, headers={"Content-Type": "text/csv", "Idempotency-Key": str(uuid4())}
    )
    assert preview.status_code == 200
    assert preview.json()["valid"] is True
    assert preview.json()["write_performed"] is False
    assert preview.json()["row_count"] == 2

    products = configured_client.get(
        f"/api/v1/businesses/{business_id}/products", params={"limit": 100}
    )
    assert products.status_code == 200
    assert products.json() == []

    duplicate_csv = "sku,name,unit_price\nSKU-1,First,1.00\nsku-1,Second,2.00\n"
    duplicate = configured_client.post(
        endpoint, content=duplicate_csv, headers={"Content-Type": "text/csv"}
    )
    assert duplicate.status_code == 200
    assert duplicate.json()["valid"] is False
    assert any(error["code"] == "duplicate_in_file" for error in duplicate.json()["errors"])


def test_product_csv_import_rejects_duplicate_sku_batch_before_writing(configured_client):
    business = configured_client.post("/api/v1/businesses", json={
        "name": "CSV Import Shop", "currency_code": "EGP"
    }).json()
    business_id = business["id"]
    _enable_inventory(configured_client, business_id)
    endpoint = f"/api/v1/businesses/{business_id}/imports/products.csv"
    duplicate_csv = "sku,name,unit_price\nSKU-1,First,1.00\nSKU-1,Second,2.00\n"

    response = configured_client.post(
        endpoint, content=duplicate_csv, headers={"Content-Type": "text/csv", "Idempotency-Key": str(uuid4())}
    )
    assert response.status_code == 422

    products = configured_client.get(
        f"/api/v1/businesses/{business_id}/products", params={"limit": 100}
    )
    assert products.status_code == 200
    assert products.json() == []


def test_foreign_business_profile_dashboard_and_mutation_are_denied(configured_client):
    from app import main as main_module

    owner_workspace = configured_client.post("/api/v1/businesses", json={
        "name": "Private Owner Workspace", "currency_code": "EGP"
    })
    assert owner_workspace.status_code == 201

    main_module.app.state.principal_resolver = lambda request: AuthenticatedPrincipal("different-user")
    foreign_workspace = configured_client.post("/api/v1/businesses", json={
        "name": "Private Foreign Workspace", "currency_code": "USD"
    })
    assert foreign_workspace.status_code == 201
    foreign_id = foreign_workspace.json()["id"]

    main_module.app.state.principal_resolver = lambda request: AuthenticatedPrincipal("workspace-owner")
    profile = configured_client.get(f"/api/v1/businesses/{foreign_id}")
    dashboard = configured_client.get(f"/api/v1/businesses/{foreign_id}/dashboard")
    mutation = configured_client.patch(
        f"/api/v1/businesses/{foreign_id}",
        json={"name": "Attempted Cross-Tenant Update"},
    )

    assert profile.status_code == 403
    assert dashboard.status_code == 403
    assert mutation.status_code == 403


def test_customer_search_matches_name_email_and_phone(configured_client):
    created = configured_client.post("/api/v1/businesses", json={
        "name": "Search Contact Fields", "currency_code": "EGP"
    })
    business_id = created.json()["id"]
    customer = configured_client.post(f"/api/v1/businesses/{business_id}/customers", json={
        "name": "Example Contact",
        "email": "contact-search@example.com",
        "phone": "+201155512345",
    })
    assert customer.status_code == 201

    for term in ("Example Contact", "contact-search@example.com", "1155512345"):
        response = configured_client.get(
            f"/api/v1/businesses/{business_id}/customers",
            params={"q": term},
        )
        assert response.status_code == 200
        assert [item["id"] for item in response.json()] == [customer.json()["id"]]


def test_invoice_feature_gate_covers_http_lifecycle_and_tenant_isolation(configured_client):
    from uuid import UUID
    from app.main import app
    from app.models import AuditEvent, Invoice, Payment, PaymentAllocation

    client = configured_client
    business_a = client.post("/api/v1/businesses", json={
        "name": "Invoices Enabled Tenant", "currency_code": "EGP",
    }).json()
    business_b = client.post("/api/v1/businesses", json={
        "name": "Invoices Disabled Tenant", "currency_code": "EGP",
    }).json()
    a_id, b_id = business_a["id"], business_b["id"]
    _enable_invoices(client, a_id)
    _enable_accounting(client, a_id)
    _enable_inventory(client, a_id)
    _enable_invoices(client, b_id)
    _enable_accounting(client, b_id)
    _enable_inventory(client, b_id)

    customer_b = client.post(f"/api/v1/businesses/{b_id}/customers", json={
        "name": "Feature Gate Customer",
    }).json()
    product_b = client.post(f"/api/v1/businesses/{b_id}/products", json={
        "name": "Feature Gate Service", "unit_price": "25.00",
        "is_stock_tracked": False,
    }).json()

    def create_b_invoice(number):
        response = client.post(f"/api/v1/businesses/{b_id}/invoices", json={
            "invoice_number": number, "currency_code": "EGP",
            "customer_id": customer_b["id"],
            "lines": [{"product_id": product_b["id"], "quantity": "1"}],
        })
        assert response.status_code == 201, response.text
        return response.json()["id"]

    duplicate_id = create_b_invoice("INV-GATE-DUPLICATE")
    assert client.get(f"/api/v1/businesses/{b_id}/recurring-invoices").status_code == 200
    recurring_open = client.post(f"/api/v1/businesses/{b_id}/recurring-invoices", json={
        "interval_days": 30, "timezone": "UTC",
        "next_run_at": "2027-01-01T00:00:00Z",
    })
    assert recurring_open.status_code == 201, recurring_open.text
    edit_id = create_b_invoice("INV-GATE-EDIT")
    issue_id = create_b_invoice("INV-GATE-ISSUE")
    void_id = create_b_invoice("INV-GATE-VOID")
    allocation_id = create_b_invoice("INV-GATE-ALLOCATION")
    issued = client.post(
        f"/api/v1/businesses/{b_id}/invoices/{allocation_id}/issue", json={},
    )
    assert issued.status_code == 200, issued.text
    payment = client.post(f"/api/v1/businesses/{b_id}/payments", json={
        "amount": "10.00", "currency_code": "EGP",
        "idempotency_key": "invoice-feature-gate-receipt",
        "customer_id": customer_b["id"], "method": "cash", "allocations": [],
    })
    assert payment.status_code == 201, payment.text
    payment_id = payment.json()["id"]

    # Prove the enabled tenant can perform every guarded operation before
    # turning its own switch off below.
    duplicate_open = client.post(
        f"/api/v1/businesses/{b_id}/invoices/{duplicate_id}/duplicate",
    )
    assert duplicate_open.status_code == 201, duplicate_open.text
    edit_open = client.patch(
        f"/api/v1/businesses/{b_id}/invoices/{edit_id}",
        json={
            "invoice_number": "INV-GATE-EDITED", "currency_code": "EGP",
            "customer_id": customer_b["id"],
            "lines": [{"product_id": product_b["id"], "quantity": "2"}],
        },
    )
    assert edit_open.status_code == 200, edit_open.text
    issue_open = client.post(
        f"/api/v1/businesses/{b_id}/invoices/{issue_id}/issue", json={},
    )
    assert issue_open.status_code == 200, issue_open.text
    void_open = client.post(
        f"/api/v1/businesses/{b_id}/invoices/{void_id}/void",
        json={"reason": "Enabled feature test"},
    )
    assert void_open.status_code == 200, void_open.text
    immediate_open = client.post(
        f"/api/v1/businesses/{b_id}/invoices/issue",
        json={
            "invoice_number": "INV-GATE-IMMEDIATE", "currency_code": "EGP",
            "customer_id": customer_b["id"],
            "lines": [{"product_id": product_b["id"], "quantity": "1"}],
        },
    )
    assert immediate_open.status_code == 201, immediate_open.text
    allocation_open = client.post(
        f"/api/v1/businesses/{b_id}/payments/{payment_id}/allocations",
        json={"invoice_id": allocation_id, "amount": "5.00"},
    )
    assert allocation_open.status_code == 201, allocation_open.text

    customer_a = client.post(f"/api/v1/businesses/{a_id}/customers", json={
        "name": "Enabled Tenant Customer",
    }).json()
    product_a = client.post(f"/api/v1/businesses/{a_id}/products", json={
        "name": "Enabled Tenant Service", "unit_price": "12.00",
        "is_stock_tracked": False,
    }).json()
    enabled_invoice = client.post(f"/api/v1/businesses/{a_id}/invoices", json={
        "invoice_number": "INV-GATE-ENABLED", "currency_code": "EGP",
        "customer_id": customer_a["id"],
        "lines": [{"product_id": product_a["id"], "quantity": "1"}],
    })
    assert enabled_invoice.status_code == 201, enabled_invoice.text
    enabled_invoice_id = enabled_invoice.json()["id"]

    closed = client.put(
        f"/api/v1/businesses/{b_id}/settings/invoices.enabled",
        json={"setting_value": "false"},
    )
    assert closed.status_code == 200, closed.text

    # The same feature key remains enabled for tenant A only.
    assert client.get(f"/api/v1/businesses/{a_id}/invoices").status_code == 200
    assert client.get(
        f"/api/v1/businesses/{a_id}/invoices/{enabled_invoice_id}"
    ).status_code == 200

    business_b_uuid = UUID(b_id)
    before = {}
    with app.state.session_factory() as session:
        before = {
            "invoices": session.query(Invoice).filter_by(business_id=business_b_uuid).count(),
            "payments": session.query(Payment).filter_by(business_id=business_b_uuid).count(),
            "allocations": session.query(PaymentAllocation).filter_by(business_id=business_b_uuid).count(),
            "audit": session.query(AuditEvent).filter_by(business_id=business_b_uuid).count(),
            "statuses": {
                row.id: row.status
                for row in session.query(Invoice).filter_by(business_id=business_b_uuid).all()
            },
        }

    disabled_reads = [
        client.get(f"/api/v1/businesses/{b_id}/invoices"),
        client.get(f"/api/v1/businesses/{b_id}/invoices/{duplicate_id}"),
        client.get(f"/api/v1/businesses/{b_id}/recurring-invoices"),
        client.get(f"/api/v1/businesses/{b_id}/payments"),
        client.get(f"/api/v1/businesses/{b_id}/dashboard"),
        client.get(f"/api/v1/businesses/{b_id}/profit-loss"),
        client.get(f"/api/v1/businesses/{b_id}/reports/receivables-aging"),
        client.get(f"/api/v1/businesses/{b_id}/assistant/insights"),
        client.get(f"/api/v1/businesses/{b_id}/reports/tax-summary"),
        client.get(f"/api/v1/businesses/{b_id}/reports/data-integrity"),
        client.get(f"/api/v1/businesses/{b_id}/customers/{customer_b['id']}/statement"),
    ]
    for response in disabled_reads:
        assert response.status_code == 422, response.text
        assert response.json()["detail"] == "Invoices is disabled for this business."

    invoice_payload = {
        "invoice_number": "INV-GATE-CLOSED-CREATE", "currency_code": "EGP",
        "customer_id": customer_b["id"],
        "lines": [{"product_id": product_b["id"], "quantity": "1"}],
    }
    invoice_payment_payload = {
        "amount": "5.00", "currency_code": "EGP",
        "idempotency_key": "invoice-feature-gate-disabled-payment",
        "customer_id": customer_b["id"], "method": "cash", "allocations": [],
    }
    disabled_writes = [
        client.post(f"/api/v1/businesses/{b_id}/payments", json=invoice_payment_payload),
        client.post(f"/api/v1/businesses/{b_id}/payments/{payment_id}/allocations", json={
            "invoice_id": allocation_id, "amount": "5.00",
        }),
        client.post(f"/api/v1/businesses/{b_id}/invoices", json=invoice_payload),
        client.post(f"/api/v1/businesses/{b_id}/recurring-invoices", json={
            "interval_days": 30, "timezone": "UTC",
            "next_run_at": "2027-01-02T00:00:00Z",
        }),
        client.post(f"/api/v1/businesses/{b_id}/pricing-rules", json={
            "name": "Blocked tax rule", "rule_type": "tax", "rate": "5.00",
        }),
        client.post(f"/api/v1/businesses/{b_id}/invoices/issue", json=invoice_payload),
        client.post(f"/api/v1/businesses/{b_id}/invoices/{duplicate_id}/duplicate"),
        client.patch(f"/api/v1/businesses/{b_id}/invoices/{edit_id}", json={
            **invoice_payload, "invoice_number": "INV-GATE-CLOSED-EDIT",
        }),
        client.post(f"/api/v1/businesses/{b_id}/invoices/{issue_id}/issue", json={}),
        client.post(f"/api/v1/businesses/{b_id}/invoices/{void_id}/void", json={
            "reason": "Feature is disabled",
        }),
        client.post(
            f"/api/v1/businesses/{b_id}/payments/{payment_id}/allocations",
            json={"invoice_id": allocation_id, "amount": "5.00"},
        ),
    ]
    for response in disabled_writes:
        assert response.status_code == 422, response.text
        assert response.json()["detail"] == "Invoices is disabled for this business."

    with app.state.session_factory() as session:
        after = {
            "invoices": session.query(Invoice).filter_by(business_id=business_b_uuid).count(),
            "payments": session.query(Payment).filter_by(business_id=business_b_uuid).count(),
            "allocations": session.query(PaymentAllocation).filter_by(business_id=business_b_uuid).count(),
            "audit": session.query(AuditEvent).filter_by(business_id=business_b_uuid).count(),
            "statuses": {
                row.id: row.status
                for row in session.query(Invoice).filter_by(business_id=business_b_uuid).all()
            },
        }
    assert after == before



def test_accounting_routes_are_default_closed_and_tenant_isolated(configured_client):
    from datetime import UTC, datetime

    client = configured_client
    first = client.post("/api/v1/businesses", json={
        "name": "Accounting Enabled Tenant", "currency_code": "EGP",
    })
    second = client.post("/api/v1/businesses", json={
        "name": "Accounting Closed Tenant", "currency_code": "EGP",
    })
    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text
    enabled_id = first.json()["id"]
    disabled_id = second.json()["id"]
    enabled_base = f"/api/v1/businesses/{enabled_id}"
    disabled_base = f"/api/v1/businesses/{disabled_id}"
    # These assertions cover explicit tenant-level OFF, not the legacy
    # fallback for workspaces that have never been assigned a plan.
    for business_id in (enabled_id, disabled_id):
        disabled = client.put(
            f"/api/v1/businesses/{business_id}/settings/accounting.enabled",
            json={"setting_value": "false"},
        )
        assert disabled.status_code == 200, disabled.text

    disabled_reads = [
        client.get(f"{enabled_base}/profit-loss"),
        client.get(f"{enabled_base}/payments"),
        client.get(f"{enabled_base}/credit-notes"),
        client.post(f"{enabled_base}/sales-returns/{uuid4()}/credit-note", json={}),
        client.get(f"{enabled_base}/expenses"),
        client.get(f"{enabled_base}/cashbox/balance"),
        client.get(f"{enabled_base}/cashbox/entries"),
        client.get(f"{enabled_base}/cashbox/closings"),
        client.get(f"{enabled_base}/reports/receivables-aging"),
        client.get(f"{enabled_base}/reports/payables-aging"),
        client.get(f"{enabled_base}/reports/tax-summary"),
        client.get(f"{enabled_base}/reports/summary"),
        client.get(f"{enabled_base}/assistant/insights"),
        client.get(f"{enabled_base}/reports/data-integrity"),
        client.get(f"{enabled_base}/exports/expenses.csv"),
    ]
    for response in disabled_reads:
        assert response.status_code == 422, response.text
        assert response.json()["detail"] == "Accounting is disabled for this business."

    expense_payload = {
        "category": "Office",
        "description": "Feature gate acceptance",
        "amount": "12.50",
        "currency_code": "EGP",
        "incurred_at": datetime.now(UTC).isoformat(),
    }
    cashbox_payload = {
        "kind": "deposit", "amount": "20.00", "currency_code": "EGP",
        "reason": "Feature gate acceptance",
    }
    accounting_customer = client.post(
        f"{enabled_base}/customers", json={"name": "Accounting Gate Customer"}
    )
    assert accounting_customer.status_code == 201, accounting_customer.text
    payment_payload = {
        "amount": "1.00", "currency_code": "EGP",
        "idempotency_key": "accounting-disabled-payment",
        "customer_id": accounting_customer.json()["id"],
    }
    disabled_writes = [
        client.post(f"{enabled_base}/payments", json=payment_payload),
        client.post(f"{enabled_base}/payments/{uuid4()}/allocations", json={
            "invoice_id": str(uuid4()), "amount": "1.00",
        }),
        client.post(f"{enabled_base}/expenses", json=expense_payload),
        client.post(f"{enabled_base}/cashbox/entries", json=cashbox_payload),
        client.post(f"{enabled_base}/cashbox/close", json={
            "currency_code": "EGP", "counted_amount": "0.00",
            "handed_by": "Owner", "received_by": "Owner",
        }),
    ]
    for response in disabled_writes:
        assert response.status_code == 422, response.text
        assert response.json()["detail"] == "Accounting is disabled for this business."

    _enable_accounting(client, enabled_id)
    _enable_invoices(client, enabled_id)
    assert client.get(f"{enabled_base}/profit-loss").status_code == 200
    assert client.get(f"{enabled_base}/payments").status_code == 200
    assert client.get(f"{enabled_base}/credit-notes").status_code == 200
    assert client.get(f"{enabled_base}/expenses").status_code == 200
    assert client.get(f"{enabled_base}/cashbox/balance").status_code == 200
    assert client.get(f"{enabled_base}/cashbox/entries").status_code == 200
    assert client.get(f"{enabled_base}/cashbox/closings").status_code == 200
    assert client.get(f"{enabled_base}/reports/receivables-aging").status_code == 200
    assert client.get(f"{enabled_base}/reports/payables-aging").status_code == 200
    assert client.get(f"{enabled_base}/reports/tax-summary").status_code == 200
    assert client.get(f"{enabled_base}/reports/summary").status_code == 200
    assert client.get(f"{enabled_base}/assistant/insights").status_code == 200
    assert client.get(f"{enabled_base}/reports/data-integrity").status_code == 200
    assert client.get(f"{enabled_base}/exports/expenses.csv").status_code == 200
    assert client.post(f"{enabled_base}/payments", json=payment_payload).status_code == 201
    assert client.post(f"{enabled_base}/expenses", json=expense_payload).status_code == 201
    assert client.post(f"{enabled_base}/cashbox/entries", json=cashbox_payload).status_code == 201

    # Tenant B remains closed while A is enabled.
    for response in [
        client.get(f"{disabled_base}/cashbox/balance"),
        client.get(f"{disabled_base}/profit-loss"),
        client.post(f"{disabled_base}/payments", json=payment_payload),
        client.post(f"{disabled_base}/expenses", json=expense_payload),
        client.post(f"{disabled_base}/cashbox/entries", json=cashbox_payload),
    ]:
        assert response.status_code == 422, response.text
        assert response.json()["detail"] == "Accounting is disabled for this business."

    disabled_again = client.put(
        f"{enabled_base}/settings/accounting.enabled",
        json={"setting_value": "false"},
    )
    assert disabled_again.status_code == 200, disabled_again.text
    assert client.get(f"{enabled_base}/cashbox/balance").status_code == 422
    assert client.post(f"{enabled_base}/expenses", json=expense_payload).status_code == 422

def test_sales_returns_and_credit_notes_are_feature_gated_and_tenant_scoped(configured_client):
    from uuid import UUID

    client = configured_client
    tenant_a = client.post("/api/v1/businesses", json={
        "name": "Returns enabled tenant", "currency_code": "EGP",
    }).json()
    tenant_b = client.post("/api/v1/businesses", json={
        "name": "Returns disabled tenant", "currency_code": "EGP",
    }).json()
    a_id, b_id = tenant_a["id"], tenant_b["id"]
    a_base, b_base = f"/api/v1/businesses/{a_id}", f"/api/v1/businesses/{b_id}"
    for feature_key in ("inventory", "accounting"):
        disabled = client.put(
            f"{b_base}/settings/{feature_key}.enabled",
            json={"setting_value": "false"},
        )
        assert disabled.status_code == 200, disabled.text
    _enable_inventory(client, a_id)
    _enable_invoices(client, a_id)
    _enable_accounting(client, a_id)

    customer = client.post(f"{a_base}/customers", json={"name": "Return gate customer"})
    assert customer.status_code == 201, customer.text
    product = client.post(f"{a_base}/products", json={
        "name": "Return gate item", "unit_price": "20.00", "is_stock_tracked": False,
    })
    assert product.status_code == 201, product.text
    invoice = client.post(f"{a_base}/invoices", json={
        "invoice_number": "INV-RETURN-GATE",
        "currency_code": "EGP",
        "customer_id": customer.json()["id"],
        "lines": [{"product_id": product.json()["id"], "quantity": "2"}],
    })
    assert invoice.status_code == 201, invoice.text
    issued = client.post(f"{a_base}/invoices/{invoice.json()['id']}/issue", json={})
    assert issued.status_code == 200, issued.text
    with app.state.session_factory() as session:
        invoice_line_id = str(session.query(InvoiceLine).filter_by(
            invoice_id=UUID(invoice.json()["id"]),
        ).one().id)

    first_return = client.post(f"{a_base}/sales-returns", json={
        "invoice_id": invoice.json()["id"],
        "reason": "Damaged item",
        "lines": [{"invoice_line_id": invoice_line_id, "quantity": "0.250"}],
    })
    assert first_return.status_code == 201, first_return.text
    approved = client.post(
        f"{a_base}/sales-returns/{first_return.json()['id']}/approve", json={},
    )
    assert approved.status_code == 200, approved.text
    second_return = client.post(f"{a_base}/sales-returns", json={
        "invoice_id": invoice.json()["id"],
        "reason": "Second damaged item",
        "lines": [{"invoice_line_id": invoice_line_id, "quantity": "0.250"}],
    })
    assert second_return.status_code == 201, second_return.text
    credit_note = client.post(
        f"{a_base}/sales-returns/{first_return.json()['id']}/credit-note", json={},
    )
    assert credit_note.status_code == 201, credit_note.text

    # A is enabled; B remains default-closed. The exact same routes resolve
    # independently per tenant, and refusals use the designed feature message.
    assert client.get(f"{a_base}/sales-returns").status_code == 200
    assert client.get(f"{a_base}/credit-notes").status_code == 200
    for response, expected in (
        (client.get(f"{b_base}/sales-returns"), "Inventory is disabled for this business."),
        (client.post(f"{b_base}/sales-returns", json={
            "invoice_id": invoice.json()["id"],
            "lines": [{"invoice_line_id": invoice_line_id, "quantity": "0.250"}],
        }), "Inventory is disabled for this business."),
        (client.get(f"{b_base}/credit-notes"), "Accounting is disabled for this business."),
    ):
        assert response.status_code == 422, response.text
        assert response.json()["detail"] == expected

    inventory_off = client.put(
        f"{a_base}/settings/inventory.enabled", json={"setting_value": "false"},
    )
    assert inventory_off.status_code == 200, inventory_off.text
    inventory_blocked = [
        client.get(f"{a_base}/sales-returns"),
        client.post(f"{a_base}/sales-returns", json={
            "invoice_id": invoice.json()["id"],
            "lines": [{"invoice_line_id": invoice_line_id, "quantity": "0.250"}],
        }),
        client.post(
            f"{a_base}/sales-returns/{second_return.json()['id']}/approve", json={},
        ),
        client.get(f"{a_base}/reports/payables-aging"),
        client.get(f"{a_base}/assistant/insights"),
    ]
    for response in inventory_blocked:
        assert response.status_code == 422, response.text
        assert response.json()["detail"] == "Inventory is disabled for this business."

    accounting_off = client.put(
        f"{a_base}/settings/accounting.enabled", json={"setting_value": "false"},
    )
    assert accounting_off.status_code == 200, accounting_off.text
    accounting_blocked = [
        client.get(f"{a_base}/credit-notes"),
        client.post(
            f"{a_base}/sales-returns/{first_return.json()['id']}/credit-note", json={},
        ),
    ]
    for response in accounting_blocked:
        assert response.status_code == 422, response.text
        assert response.json()["detail"] == "Accounting is disabled for this business."



def test_workspace_owner_is_bound_to_verified_principal_not_request_payload(configured_client):
    """The first owner comes only from the trusted request principal."""
    rejected = configured_client.post("/api/v1/businesses", json={
        "name": "Spoofed Owner Workspace",
        "currency_code": "EGP",
        "owner_subject": "attacker-selected-subject",
    })
    assert rejected.status_code == 422, rejected.text

    created = configured_client.post("/api/v1/businesses", json={
        "name": "Principal Owned Workspace",
        "currency_code": "EGP",
    })
    assert created.status_code == 201, created.text
    business_id = created.json()["id"]

    memberships = configured_client.get(
        f"/api/v1/businesses/{business_id}/memberships"
    )
    assert memberships.status_code == 200, memberships.text
    assert memberships.json() == [{
        "id": memberships.json()[0]["id"],
        "user_subject": "workspace-owner",
        "role": "owner",
        "created_at": memberships.json()[0]["created_at"],
    }]

    listed = configured_client.get("/api/v1/businesses")
    assert listed.status_code == 200, listed.text
    assert any(
        item["id"] == business_id and item["role"] == "owner"
        for item in listed.json()
    )


def test_workspace_creation_rolls_back_business_owner_identity_and_audit_together(
    configured_client, monkeypatch,
):
    original_commit = Session.commit

    def fail_workspace_creation_commit(session):
        if any(
            isinstance(row, PlatformPlanAuditEvent)
            and row.action == "platform.tenant_plan.assigned"
            for row in session.new
        ):
            raise RuntimeError("simulated workspace creation commit failure")
        return original_commit(session)

    monkeypatch.setattr(Session, "commit", fail_workspace_creation_commit)
    with pytest.raises(RuntimeError, match="simulated workspace creation commit failure"):
        configured_client.post("/api/v1/businesses", json={
            "name": "Atomic Workspace Rollback", "currency_code": "EGP"
        })

    factory = app.state.session_factory
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Business)) == 0
        assert session.scalar(select(func.count()).select_from(BusinessMembership)) == 0
        assert session.scalar(select(func.count()).select_from(TenantIdentityProfile)) == 0
        assert session.scalar(select(func.count()).select_from(PlatformPlanAssignment)) == 0
        assert session.scalar(select(func.count()).select_from(AuditEvent)) == 0
        assert session.scalar(select(func.count()).select_from(PlatformPlanAuditEvent)) == 0

@pytest.mark.no_default_trial_plan
def test_workspace_creation_without_selected_default_plan_fails_closed_without_partial_rows(configured_client):
    with app.state.session_factory() as session:
        plan = session.scalar(select(PlatformPlan).where(
            PlatformPlan.is_default_trial.is_(True)
        ))
        assert plan is not None
        plan.is_default_trial = False
        session.commit()

    response = configured_client.post("/api/v1/businesses", json={
        "name": "No Default Plan Workspace", "currency_code": "EGP"
    })
    assert response.status_code == 503, response.text
    assert response.json()["detail"] == (
        "تعذر إنشاء مساحة العمل لأن خطة التجربة الافتراضية المنشورة غير مُعدّة. يُرجى المحاولة لاحقًا أو التواصل مع الدعم."
    )
    with app.state.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Business)) == 0
        assert session.scalar(select(func.count()).select_from(BusinessMembership)) == 0
        assert session.scalar(select(func.count()).select_from(TenantIdentityProfile)) == 0
        assert session.scalar(select(func.count()).select_from(PlatformPlanAssignment)) == 0
        assert session.scalar(select(func.count()).select_from(AuditEvent)) == 0
        assert session.scalar(select(func.count()).select_from(PlatformPlanAuditEvent)) == 0


def test_workspace_creation_assigns_published_default_plan_and_exact_14_day_trial(configured_client):
    from datetime import timedelta

    response = configured_client.post("/api/v1/businesses", json={
        "name": "Trial Provisioned Workspace", "currency_code": "EGP"
    })
    assert response.status_code == 201, response.text
    business_id = UUID(response.json()["id"])
    with app.state.session_factory() as session:
        assignment = session.scalar(select(PlatformPlanAssignment).where(
            PlatformPlanAssignment.business_id == business_id,
            PlatformPlanAssignment.is_current.is_(True),
        ))
        assert assignment is not None
        assert assignment.status == "trialing"
        assert assignment.trial_ends_at is not None
        assert assignment.trial_ends_at - assignment.starts_at == timedelta(days=14)
        assert assignment.assigned_by_subject == "workspace-owner"
        audit = session.scalar(select(PlatformPlanAuditEvent).where(
            PlatformPlanAuditEvent.action == "platform.tenant_plan.assigned",
            PlatformPlanAuditEvent.target_id == str(business_id),
        ))
        assert audit is not None
        assert audit.details["trial_days"] == 14
        assert session.scalar(select(func.count()).select_from(AuditEvent).where(
            AuditEvent.business_id == business_id,
            AuditEvent.action == "business.created",
        )) == 1
        assert session.get(TenantIdentityProfile, business_id) is not None
        assert session.scalar(select(func.count()).select_from(BusinessMembership).where(
            BusinessMembership.business_id == business_id,
            BusinessMembership.user_subject == "workspace-owner",
        )) == 1

