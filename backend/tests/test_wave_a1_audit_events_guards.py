"""Wave A batch 1 (3A-970): missing audit events + confirmation guards.

One test per event and per guard. Events ride the existing
AuditEvent rows (D1); guards refuse NULL / empty / whitespace-only /
wrong confirmations in code, after authorization and before any
effect — never a silent coalesce, never a partial execution.
"""
from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import core_features_api
from app.confirmation_guard import is_blank, require_match, require_text
from app.main import app
from app.models import (
    AuditEvent,
    Base,
    Business,
    BusinessMembership,
    CreditNote,
    Customer,
    Invoice,
    InvoiceLine,
    MembershipRole,
    SalesReturn,
    SalesReturnLine,
    WhatsAppLink,
)
from app.security import AuthenticatedPrincipal

OWNER = "wave-a1-owner"
OWNER2 = "wave-a1-owner-2"
STAFF = "wave-a1-staff"
LONER = "wave-a1-loner"


@pytest.fixture()
def wave_env():
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    subject = {"value": OWNER}
    previous_factory = getattr(app.state, "session_factory", None)
    previous_resolver = getattr(app.state, "principal_resolver", None)
    app.state.session_factory = factory
    app.state.principal_resolver = lambda request: AuthenticatedPrincipal(subject["value"])
    deleted_identities: list[str] = []
    previous_delete = core_features_api._delete_identity_user
    core_features_api._delete_identity_user = deleted_identities.append
    try:
        client = TestClient(app, raise_server_exceptions=False)
        created = client.post("/api/v1/businesses", json={"name": "Wave Co", "currency_code": "EGP"})
        assert created.status_code == 201, created.text
        business_id = created.json()["id"]
        enabled = client.put(
            f"/api/v1/businesses/{business_id}/settings/invoices.enabled",
            json={"setting_value": "true"},
        )
        assert enabled.status_code == 200, enabled.text
        inventory_enabled = client.put(
            f"/api/v1/businesses/{business_id}/settings/inventory.enabled",
            json={"setting_value": "true"},
        )
        assert inventory_enabled.status_code == 200, inventory_enabled.text
        with factory() as session:
            session.add(BusinessMembership(
                business_id=UUID(business_id), user_subject=OWNER2, role=MembershipRole.OWNER,
            ))
            session.add(BusinessMembership(
                business_id=UUID(business_id), user_subject=STAFF, role=MembershipRole.STAFF,
            ))
            session.commit()
        yield {
            "client": client, "business_id": business_id, "subject": subject,
            "factory": factory, "deleted": deleted_identities,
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
        core_features_api._delete_identity_user = previous_delete
        engine.dispose()


def _events(env, action: str, *, business_id: str | None = None):
    with env["factory"]() as session:
        return session.scalars(select(AuditEvent).where(
            AuditEvent.business_id == UUID(business_id or env["business_id"]),
            AuditEvent.action == action,
        )).all()


def _base(env) -> str:
    return f"/api/v1/businesses/{env['business_id']}"


def _make_invoice(env, *, number: str) -> str:
    client = env["client"]
    base = _base(env)
    customer = client.post(f"{base}/customers", json={"name": f"Cust {number}"})
    assert customer.status_code == 201, customer.text
    product = client.post(f"{base}/products", json={
        "name": f"Prod {number}", "unit_price": "10.00",
        "is_stock_tracked": True, "opening_quantity": "10",
    })
    assert product.status_code == 201, product.text
    invoice = client.post(f"{base}/invoices", json={
        "invoice_number": number, "currency_code": "EGP",
        "customer_id": customer.json()["id"],
        "lines": [{"product_id": product.json()["id"], "quantity": "1", "unit_price": "10.00"}],
    })
    assert invoice.status_code == 201, invoice.text
    return invoice.json()["id"]


def _make_purchase_order(env, *, number: str) -> str:
    client = env["client"]
    base = _base(env)
    supplier = client.post(f"{base}/suppliers", json={"name": f"Supp {number}"})
    assert supplier.status_code == 201, supplier.text
    product = client.post(f"{base}/products", json={
        "name": f"PO Prod {number}", "unit_price": "10.00",
        "is_stock_tracked": True, "opening_quantity": "10",
    })
    assert product.status_code == 201, product.text
    order = client.post(f"{base}/purchase-orders", json={
        "supplier_id": supplier.json()["id"], "order_number": number, "currency_code": "EGP",
        "lines": [{"product_id": product.json()["id"], "quantity": "1", "unit_cost": "10.00"}],
    })
    assert order.status_code == 201, order.text
    return order.json()["id"]


def _approved_return(env, *, reason):
    """An approved return built directly (the approval path itself
    refuses a NULL/blank reason, so the NULL case is set on the row
    after approval — exactly the shape GUARD-003 guards)."""
    factory = env["factory"]
    business_id = UUID(env["business_id"])
    with factory() as session:
        customer = Customer(business_id=business_id, name=f"Customer {uuid4().hex[:8]}")
        session.add(customer)
        session.flush()
        invoice = Invoice(
            business_id=business_id, customer_id=customer.id,
            invoice_number=f"INV-{uuid4().hex[:10]}", status="issued",
            currency_code="EGP", subtotal=Decimal("10.00"), tax_total=Decimal("0.00"),
            discount_total=Decimal("0.00"), total=Decimal("10.00"),
        )
        session.add(invoice)
        session.flush()
        line = InvoiceLine(
            business_id=business_id, invoice_id=invoice.id, product_id=None,
            description="Returned item", quantity=Decimal("1.000"),
            unit_price=Decimal("10.00"), line_total=Decimal("10.00"),
        )
        session.add(line)
        session.flush()
        sales_return = SalesReturn(
            business_id=business_id, invoice_id=invoice.id,
            status="approved", reason=reason, total=Decimal("10.00"),
        )
        session.add(sales_return)
        session.flush()
        session.add(SalesReturnLine(
            business_id=business_id, sales_return_id=sales_return.id,
            invoice_line_id=line.id, quantity=Decimal("1.000"), amount=Decimal("10.00"),
        ))
        session.commit()
        return sales_return.id


def _approved_payroll(env, *, period: str = "2026-11") -> str:
    client = env["client"]
    base = _base(env)
    employee = client.post(f"{base}/employees", json={
        "name": "Mona Ali", "employee_code": "EMP-01",
        "email": "mona@example.test", "monthly_salary": "5000.00",
    })
    assert employee.status_code == 201, employee.text
    payroll = client.post(
        f"{base}/employees/{employee.json()['id']}/payroll", json={"period": period}
    )
    assert payroll.status_code == 201, payroll.text
    payroll_id = payroll.json()["id"]
    env["subject"]["value"] = OWNER2
    approved = client.post(f"{base}/payroll/{payroll_id}/approve", json={})
    assert approved.status_code == 200, approved.text
    env["subject"]["value"] = OWNER
    return payroll_id


# --- the shared helper ------------------------------------------------------

@pytest.mark.parametrize("value", [None, "", "   ", 3, ["x"]])
def test_confirmation_guard_blank_matrix(value):
    assert is_blank(value) is True
    with pytest.raises(ValueError, match="is required"):
        require_text(value, what="A reason")
    with pytest.raises(ValueError, match="is required"):
        require_match(value, expected="DELETE", what="Confirmation")


def test_confirmation_guard_accepts_and_matches():
    assert is_blank("x") is False
    assert require_text("  a reason  ", what="A reason") == "a reason"
    assert require_match("  DELETE  ", expected="DELETE", what="Confirmation") == "DELETE"
    with pytest.raises(ValueError, match="does not match"):
        require_match("delete", expected="DELETE", what="Confirmation")
    with pytest.raises(ValueError, match="at least 3 characters"):
        require_text("ab", what="A void reason", min_length=3)


# --- (A) missing audit events ----------------------------------------------

def test_act014_patch_business_writes_business_updated(wave_env):
    env = wave_env
    response = env["client"].patch(_base(env), json={"name": "Wave Renamed"})
    assert response.status_code == 200, response.text
    rows = _events(env, "business.updated")
    assert len(rows) == 1
    assert str(rows[0].target_id) == env["business_id"]
    assert rows[0].target_type == "business"
    assert rows[0].actor_subject == OWNER
    assert "name" in (rows[0].change_summary or "")


def test_act014_empty_patch_writes_no_business_updated(wave_env):
    env = wave_env
    response = env["client"].patch(_base(env), json={})
    assert response.status_code == 200, response.text
    assert response.json()["name"] == "Wave Co"
    assert _events(env, "business.updated") == []


def test_act014_patch_after_empty_patch_writes_exactly_one_business_updated(wave_env):
    env = wave_env
    empty = env["client"].patch(_base(env), json={})
    assert empty.status_code == 200, empty.text
    response = env["client"].patch(_base(env), json={"name": "Wave Renamed"})
    assert response.status_code == 200, response.text
    assert response.json()["name"] == "Wave Renamed"
    rows = _events(env, "business.updated")
    assert len(rows) == 1
    assert "name" in (rows[0].change_summary or "")


def test_act015_create_business_writes_business_created(wave_env):
    env = wave_env
    created = env["client"].post(
        "/api/v1/businesses", json={"name": "Second Wave Co", "currency_code": "EGP"}
    )
    assert created.status_code == 201, created.text
    rows = _events(env, "business.created", business_id=created.json()["id"])
    assert len(rows) == 1
    assert str(rows[0].target_id) == created.json()["id"]
    assert rows[0].actor_subject == OWNER


def test_act016_manual_notification_writes_notification_created(wave_env):
    env = wave_env
    response = env["client"].post(f"{_base(env)}/notifications", json={
        "kind": "info", "title": "Wave note", "body": "Hello",
        "deduplication_key": "wave-a1-1",
    })
    assert response.status_code == 201, response.text
    rows = _events(env, "notification.created")
    assert len(rows) == 1
    assert str(rows[0].target_id) == response.json()["id"]
    assert rows[0].target_type == "notification"


def test_act017_whatsapp_link_code_and_revoke_write_events(wave_env):
    env = wave_env
    code = env["client"].post(f"{_base(env)}/assistant/whatsapp/link-codes")
    assert code.status_code == 201, code.text
    created = _events(env, "whatsapp.link_code_created")
    assert len(created) == 1
    assert created[0].target_type == "whatsapp_link_code"
    with env["factory"]() as session:
        link = WhatsAppLink(
            business_id=UUID(env["business_id"]), user_subject=OWNER,
            phone_e164="+201000000001", wa_id="201000000001",
            status="linked", linked_at=datetime.now(UTC),
        )
        session.add(link)
        session.commit()
        link_id = str(link.id)
    revoked = env["client"].delete(f"{_base(env)}/assistant/whatsapp/links/{link_id}")
    assert revoked.status_code == 204, revoked.text
    rows = _events(env, "whatsapp.link_revoked")
    assert len(rows) == 1
    assert str(rows[0].target_id) == link_id
    assert rows[0].target_type == "whatsapp_link"


def test_act018_proposal_create_approve_cancel_write_events(wave_env):
    env = wave_env
    base = _base(env)
    created = env["client"].post(f"{base}/assistant/proposals", json={
        "action": "customer.create", "payload": {"name": "Wave Customer"},
    })
    assert created.status_code == 201, created.text
    proposal_id = created.json()["id"]
    rows = _events(env, "assistant.proposal_created")
    assert len(rows) == 1
    assert str(rows[0].target_id) == proposal_id
    assert rows[0].actor_subject == OWNER
    env["subject"]["value"] = OWNER2
    approved = env["client"].post(
        f"{base}/assistant/proposals/{proposal_id}/approve",
        json={"payload_hash": created.json()["payload_hash"]},
    )
    assert approved.status_code == 200, approved.text
    rows = _events(env, "assistant.proposal_approved")
    assert len(rows) == 1
    assert str(rows[0].target_id) == proposal_id
    assert rows[0].actor_subject == OWNER2
    env["subject"]["value"] = OWNER
    second = env["client"].post(f"{base}/assistant/proposals", json={
        "action": "customer.create", "payload": {"name": "Wave Customer 2"},
    })
    assert second.status_code == 201, second.text
    cancelled = env["client"].post(f"{base}/assistant/proposals/{second.json()['id']}/cancel")
    assert cancelled.status_code == 200, cancelled.text
    rows = _events(env, "assistant.proposal_cancelled")
    assert len(rows) == 1
    assert str(rows[0].target_id) == second.json()["id"]
    assert rows[0].actor_subject == OWNER


def test_act019_conversation_create_and_message_append_write_events(wave_env):
    env = wave_env
    base = _base(env)
    conversation = env["client"].post(
        f"{base}/assistant/conversations", json={"title": "Wave chat"}
    )
    assert conversation.status_code == 201, conversation.text
    conversation_id = conversation.json()["id"]
    rows = _events(env, "assistant.conversation_created")
    assert len(rows) == 1
    assert str(rows[0].target_id) == conversation_id
    appended = env["client"].post(
        f"{base}/assistant/conversations/{conversation_id}/messages",
        json={"role": "user", "content": "Hello, حسو"},
    )
    assert appended.status_code == 201, appended.text
    rows = _events(env, "assistant.message_appended")
    assert len(rows) == 1
    assert str(rows[0].target_id) == conversation_id


# --- (B) confirmation guards ------------------------------------------------

def test_guard001_delete_business_rejects_blank_then_accepts_name(wave_env):
    env = wave_env
    # "" is refused by the model's own min_length=1 before the
    # endpoint runs (pre-existing); whitespace passes Pydantic and
    # reaches the explicit guard, which refuses it as missing.
    empty = env["client"].request(
        "DELETE", _base(env), json={"confirm_name": ""}
    )
    assert empty.status_code == 422, empty.text
    blank = env["client"].request(
        "DELETE", _base(env), json={"confirm_name": "   "}
    )
    assert blank.status_code == 422, blank.text
    assert "required" in blank.json()["detail"]
    wrong = env["client"].request(
        "DELETE", _base(env), json={"confirm_name": "Not Wave Co"}
    )
    assert wrong.status_code == 422, wrong.text
    assert "does not match" in wrong.json()["detail"]
    with env["factory"]() as session:
        assert session.get(Business, UUID(env["business_id"])).is_active is True
    deleted = env["client"].request(
        "DELETE", _base(env), json={"confirm_name": "Wave Co"}
    )
    assert deleted.status_code == 204, deleted.text


def test_guard001_delete_account_requires_typed_delete(wave_env):
    env = wave_env
    client = env["client"]
    for body in [None, {"confirm": None}, {"confirm": ""}, {"confirm": "   "},
                 {"confirm": "delete"}, {"confirm": "DEL"}]:
        if body is None:
            response = client.delete("/api/v1/me")
        else:
            response = client.request("DELETE", "/api/v1/me", json=body)
        assert response.status_code == 422, (body, response.text)
    # The guard passed only now — the sole-owner rule still applies.
    # (The fixture business has a second owner, so the subject's
    # sole-owned business is a second one created just for this.)
    second = client.post(
        "/api/v1/businesses", json={"name": "Sole Owned Co", "currency_code": "EGP"}
    )
    assert second.status_code == 201, second.text
    blocked = client.request("DELETE", "/api/v1/me", json={"confirm": "DELETE"})
    assert blocked.status_code == 409, blocked.text
    assert "Sole Owned Co" in blocked.json()["detail"]
    assert env["deleted"] == []


def test_guard001_delete_account_succeeds_with_typed_delete(wave_env):
    env = wave_env
    env["subject"]["value"] = LONER
    response = env["client"].request("DELETE", "/api/v1/me", json={"confirm": "DELETE"})
    assert response.status_code == 204, response.text
    assert env["deleted"] == [LONER]


def test_guard002_void_invoice_requires_meaningful_reason(wave_env):
    env = wave_env
    invoice_id = _make_invoice(env, number="INV-VOID-1")
    url = f"{_base(env)}/invoices/{invoice_id}/void"
    for bad in [None, "", "   ", "ab"]:
        body = {} if bad is None else {"reason": bad}
        response = env["client"].post(url, json=body)
        assert response.status_code == 422, (bad, response.text)
    with env["factory"]() as session:
        assert session.get(Invoice, UUID(invoice_id)).status == "draft"
        assert _events(env, "invoice.voided") == []
    voided = env["client"].post(url, json={"reason": "Owner-approved correction"})
    assert voided.status_code == 200, voided.text
    assert voided.json()["status"] == "void"
    rows = _events(env, "invoice.voided")
    assert len(rows) == 1
    assert rows[0].change_summary == "Owner-approved correction"


def test_guard002_void_invoice_still_denies_non_owner_first(wave_env):
    env = wave_env
    invoice_id = _make_invoice(env, number="INV-VOID-2")
    env["subject"]["value"] = STAFF
    response = env["client"].post(
        f"{_base(env)}/invoices/{invoice_id}/void", json={"reason": "x"}
    )
    assert response.status_code == 403, response.text


@pytest.mark.parametrize("bad_reason", [None, "", "   "])
def test_guard003_credit_note_rejects_null_or_blank_reason(wave_env, bad_reason):
    env = wave_env
    return_id = _approved_return(env, reason="Defective item")
    with env["factory"]() as session:
        ret = session.get(SalesReturn, return_id)
        ret.reason = bad_reason
        session.commit()
    response = env["client"].post(
        f"{_base(env)}/sales-returns/{return_id}/credit-note", json={}
    )
    assert response.status_code == 422, (bad_reason, response.text)
    assert "reason is required" in response.json()["detail"]
    with env["factory"]() as session:
        assert session.scalar(select(CreditNote).where(
            CreditNote.sales_return_id == return_id
        )) is None


def test_guard004_pay_payroll_requires_the_record_period(wave_env):
    env = wave_env
    payroll_id = _approved_payroll(env, period="2026-11")
    url = f"{_base(env)}/payroll/{payroll_id}/pay"
    for body in [{}, {"confirm_period": None}, {"confirm_period": ""},
                 {"confirm_period": "   "}, {"confirm_period": "2026-10"}]:
        response = env["client"].post(url, json=body)
        assert response.status_code == 422, (body, response.text)
    with env["factory"]() as session:
        from app.models import PayrollRecord

        assert session.get(PayrollRecord, UUID(payroll_id)).status == "approved"
    paid = env["client"].post(url, json={"confirm_period": "2026-11"})
    assert paid.status_code == 200, paid.text
    assert paid.json()["status"] == "paid"


def test_guard004_pay_payroll_still_denies_non_owner_first(wave_env):
    env = wave_env
    payroll_id = _approved_payroll(env, period="2026-11")
    env["subject"]["value"] = STAFF
    response = env["client"].post(
        f"{_base(env)}/payroll/{payroll_id}/pay", json={"confirm_period": "2026-11"}
    )
    assert response.status_code == 403, response.text


def test_guard005_bulk_cancel_requires_the_item_count(wave_env):
    env = wave_env
    order_a = _make_purchase_order(env, number="PO-BULK-1")
    order_b = _make_purchase_order(env, number="PO-BULK-2")
    url = f"{_base(env)}/purchase-orders/bulk-cancel"
    for body in [
        {"ids": [order_a, order_b]},
        {"ids": [order_a, order_b], "confirm": None},
        {"ids": [order_a, order_b], "confirm": ""},
        {"ids": [order_a, order_b], "confirm": "   "},
        {"ids": [order_a, order_b], "confirm": "1"},
        {"ids": [order_a, order_b], "confirm": "3"},
    ]:
        response = env["client"].post(url, json=body)
        assert response.status_code == 422, (body, response.text)
    with env["factory"]() as session:
        from app.models import PurchaseOrder

        assert session.get(PurchaseOrder, UUID(order_a)).status == "draft"
        assert session.get(PurchaseOrder, UUID(order_b)).status == "draft"
    done = env["client"].post(
        url, json={"ids": [order_a, order_b], "confirm": "2"}
    )
    assert done.status_code == 200, done.text
    assert len(done.json()["succeeded"]) == 2
    assert done.json()["failed"] == []


def test_guard005_bulk_void_requires_reason_and_count_before_any_item(wave_env):
    env = wave_env
    invoice_a = _make_invoice(env, number="INV-BULK-1")
    invoice_b = _make_invoice(env, number="INV-BULK-2")
    url = f"{_base(env)}/invoices/bulk-void"
    for body in [
        {"ids": [invoice_a, invoice_b], "confirm": "2"},
        {"ids": [invoice_a, invoice_b], "confirm": "2", "reason": ""},
        {"ids": [invoice_a, invoice_b], "confirm": "1", "reason": "Bulk correction"},
    ]:
        response = env["client"].post(url, json=body)
        assert response.status_code == 422, (body, response.text)
    with env["factory"]() as session:
        assert session.get(Invoice, UUID(invoice_a)).status == "draft"
        assert session.get(Invoice, UUID(invoice_b)).status == "draft"
    done = env["client"].post(url, json={
        "ids": [invoice_a, invoice_b], "confirm": "2", "reason": "Bulk correction",
    })
    assert done.status_code == 200, done.text
    assert len(done.json()["succeeded"]) == 2


def test_guard005_bulk_still_denies_non_owner_first(wave_env):
    env = wave_env
    order_a = _make_purchase_order(env, number="PO-BULK-3")
    env["subject"]["value"] = STAFF
    response = env["client"].post(
        f"{_base(env)}/purchase-orders/bulk-cancel",
        json={"ids": [order_a], "confirm": "1"},
    )
    assert response.status_code == 403, response.text
