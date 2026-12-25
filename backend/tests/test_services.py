from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models import (
    AuditEvent,
    Base,
    Business,
    BusinessMembership,
    BusinessSetting,
    Invoice,
    InvoiceLine,
    MembershipRole,
    Payment,
    PaymentAllocation,
    StockMovement,
)
from app.security import AuthenticatedPrincipal, AuthorizationError
from app.services import (
    WorkflowError,
    create_customer,
    create_invoice,
    create_product,
    issue_invoice,
    record_payment,
    record_stock_movement,
    replace_draft_invoice,
    void_invoice,
)


@pytest.fixture()
def workspace():
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        business = Business(name="Test Shop", currency_code="EGP")
        session.add(business)
        session.flush()
        session.add(BusinessMembership(
            business_id=business.id, user_subject="user-123",
            role=MembershipRole.OWNER,
        ))
        # These tests exercise invoice business logic, not entitlement
        # defaults; enable the feature explicitly in their workspace.
        session.add(BusinessSetting(
            business_id=business.id,
            setting_key="invoices.enabled",
            setting_value="true",
        ))
        session.add(BusinessSetting(
            business_id=business.id, setting_key="inventory.enabled",
            setting_value="true",
        ))
        session.commit()
        yield engine, business.id, AuthenticatedPrincipal(subject="user-123")
    engine.dispose()


def _make_customer(session, principal, business_id):
    return create_customer(
        session, principal=principal, business_id=business_id,
        name=f"Customer-{uuid4()}",
    )


def test_customer_creation_requires_membership_and_writes_audit(workspace):
    engine, business_id, principal = workspace
    with Session(engine) as session:
        customer = create_customer(
            session, principal=principal, business_id=business_id, name="  Ali  ",
        )
        session.commit()
        assert customer.name == "Ali"
        assert session.scalar(select(AuditEvent).where(
            AuditEvent.target_id == str(customer.id),
            AuditEvent.action == "customer.created",
        )) is not None


def test_cross_business_access_is_denied(workspace):
    engine, _, principal = workspace
    with Session(engine) as session, pytest.raises(AuthorizationError):
        create_customer(
            session, principal=principal, business_id=uuid4(), name="Not mine",
        )


def test_invoice_uses_catalog_price_and_issue_requires_draft(workspace):
    engine, business_id, principal = workspace
    with Session(engine) as session:
        customer = _make_customer(session, principal, business_id)
        product = create_product(
            session, principal=principal, business_id=business_id,
            name="Coffee", unit_price=Decimal("10.00"),
        )
        invoice = create_invoice(
            session, principal=principal, business_id=business_id,
            customer_id=customer.id,
            invoice_number="INV-001", currency_code="egp",
            lines=[{"product_id": str(product.id), "quantity": "2"}],
            tax_rate=Decimal(14), discount_rate=Decimal(10),
        )
        session.flush()
        line = session.scalar(select(InvoiceLine).where(
            InvoiceLine.invoice_id == invoice.id,
        ))
        assert line.unit_price == Decimal("10.00")
        assert invoice.total == Decimal("20.52")
        issued = issue_invoice(
            session, principal=principal, business_id=business_id,
            invoice_id=invoice.id,
        )
        assert issued.status == "issued"
        with pytest.raises(WorkflowError, match="Only draft"):
            issue_invoice(
                session, principal=principal, business_id=business_id,
                invoice_id=invoice.id,
            )


def test_invoice_persisted_lines_reconcile_half_cent_rounding(workspace):
    engine, business_id, principal = workspace
    with Session(engine) as session:
        invoice = create_invoice(
            session, principal=principal, business_id=business_id,
            invoice_number="INV-HALF-CENT", currency_code="EGP",
            lines=[
                {"description": "Half-cent A", "quantity": "1.500", "unit_price": "0.01"},
                {"description": "Half-cent B", "quantity": "1.500", "unit_price": "0.01"},
            ],
            discount_rate=Decimal(25), tax_rate=Decimal(50),
        )
        lines = session.scalars(
            select(InvoiceLine).where(InvoiceLine.invoice_id == invoice.id)
            .order_by(InvoiceLine.id)
        ).all()
        stored_line_total = sum((line.line_total for line in lines), Decimal("0.00"))

        assert [line.line_total for line in lines] == [Decimal("0.02"), Decimal("0.02")]
        assert invoice.subtotal == stored_line_total == Decimal("0.04")
        assert invoice.discount_total == Decimal("0.01")
        assert invoice.tax_total == Decimal("0.02")
        assert invoice.total == stored_line_total - invoice.discount_total + invoice.tax_total
        assert invoice.total == Decimal("0.05")


def test_product_creation_records_opening_stock_atomically(workspace):
    engine, business_id, principal = workspace
    with Session(engine) as session:
        product = create_product(
            session, principal=principal, business_id=business_id,
            name="Opening stock item", unit_price=Decimal("12.00"),
            is_stock_tracked=True, opening_quantity=Decimal("7.500"),
        )
        movements = session.scalars(select(StockMovement).where(
            StockMovement.business_id == business_id,
            StockMovement.product_id == product.id,
        )).all()
        assert product.is_stock_tracked is True
        assert len(movements) == 1
        assert movements[0].movement_type == "opening"
        assert movements[0].quantity_delta == Decimal("7.500")
        assert movements[0].reference_type == "product_opening"

    with Session(engine) as session, pytest.raises(WorkflowError, match="requires stock tracking"):
        create_product(
            session, principal=principal, business_id=business_id,
            name="Invalid stock item", unit_price=Decimal("12.00"),
            is_stock_tracked=False, opening_quantity=Decimal("1.000"),
        )



def test_draft_invoice_edit_keeps_line_totals_and_invoice_totals_reconciled(workspace):
    engine, business_id, principal = workspace
    with Session(engine) as session:
        invoice = create_invoice(
            session, principal=principal, business_id=business_id,
            invoice_number="INV-DRAFT-EDIT", currency_code="EGP",
            lines=[{"description": "Initial", "quantity": "1", "unit_price": "1.00"}],
        )

        edited = replace_draft_invoice(
            session, principal=principal, business_id=business_id,
            invoice_id=invoice.id, invoice_number="INV-DRAFT-EDIT",
            currency_code="EGP",
            lines=[
                {"description": "Half-cent A", "quantity": "1.500", "unit_price": "0.01"},
                {"description": "Half-cent B", "quantity": "1.500", "unit_price": "0.01"},
            ],
            discount_rate=Decimal(25), tax_rate=Decimal(50),
        )
        lines = session.scalars(
            select(InvoiceLine).where(InvoiceLine.invoice_id == edited.id)
            .order_by(InvoiceLine.id)
        ).all()
        stored_line_total = sum((line.line_total for line in lines), Decimal("0.00"))

        assert [line.line_total for line in lines] == [Decimal("0.02"), Decimal("0.02")]
        assert edited.subtotal == stored_line_total == Decimal("0.04")
        assert edited.discount_total == Decimal("0.01")
        assert edited.tax_total == Decimal("0.02")
        assert edited.total == stored_line_total - edited.discount_total + edited.tax_total
        assert edited.total == Decimal("0.05")

def test_stock_movements_prevent_negative_inventory(workspace):
    engine, business_id, principal = workspace
    with Session(engine) as session:
        product = create_product(
            session, principal=principal, business_id=business_id,
            name="Beans", unit_price=Decimal(30), is_stock_tracked=True,
        )
        record_stock_movement(
            session, principal=principal, business_id=business_id,
            product_id=product.id, movement_type="opening",
            quantity_delta=Decimal("3.000"),
        )
        with pytest.raises(WorkflowError, match="negative"):
            record_stock_movement(
                session, principal=principal, business_id=business_id,
                product_id=product.id, movement_type="sale",
                quantity_delta=Decimal("-4.000"),
            )


def test_payment_allocation_is_transactional_and_idempotent(workspace):
    engine, business_id, principal = workspace
    with Session(engine) as session:
        customer = _make_customer(session, principal, business_id)
        invoice = create_invoice(
            session, principal=principal, business_id=business_id,
            customer_id=customer.id,
            invoice_number="INV-002", currency_code="EGP",
            lines=[{"description": "Consulting", "quantity": "1", "unit_price": "100"}],
        )
        issue_invoice(
            session, principal=principal, business_id=business_id,
            invoice_id=invoice.id,
        )
        payment = record_payment(
            session, principal=principal, business_id=business_id,
                customer_id=customer.id,
            amount=Decimal(40), currency_code="EGP", idempotency_key="pay-1",
            allocations=[(invoice.id, Decimal(40))],
        )
        replay = record_payment(
            session, principal=principal, business_id=business_id,
                customer_id=customer.id,
            amount=Decimal(40), currency_code="EGP", idempotency_key="pay-1",
            allocations=[(invoice.id, Decimal(40))],
        )
        session.commit()
        assert replay.id == payment.id
        assert len(session.scalars(select(Payment)).all()) == 1
        assert len(session.scalars(select(PaymentAllocation)).all()) == 1
        with pytest.raises(WorkflowError, match="different payment details"):
            record_payment(
                session, principal=principal, business_id=business_id,
                customer_id=customer.id,
                amount=Decimal(40), currency_code="EGP", idempotency_key="pay-1",
                allocations=[],
            )


def test_issuing_invoice_deducts_stock_through_auditable_movement(workspace):
    engine, business_id, principal = workspace
    with Session(engine) as session:
        customer = _make_customer(session, principal, business_id)
        product = create_product(
            session, principal=principal, business_id=business_id,
            name="Rice", unit_price=Decimal("20.00"), is_stock_tracked=True,
        )
        record_stock_movement(
            session, principal=principal, business_id=business_id,
            product_id=product.id, movement_type="opening",
            quantity_delta=Decimal("5.000"), reason="Opening count",
        )
        invoice = create_invoice(
            session, principal=principal, business_id=business_id,
            customer_id=customer.id,
            invoice_number="INV-STOCK-001", currency_code="EGP",
            lines=[{"product_id": str(product.id), "quantity": "2"}],
        )
        issue_invoice(
            session, principal=principal, business_id=business_id,
            invoice_id=invoice.id,
        )
        session.commit()
        balance = session.scalar(select(__import__("sqlalchemy").func.sum(
            StockMovement.quantity_delta
        )).where(StockMovement.business_id == business_id,
                 StockMovement.product_id == product.id))
        sale = session.scalar(select(StockMovement).where(
            StockMovement.reference_type == "invoice",
            StockMovement.reference_id == invoice.id,
            StockMovement.movement_type == "sale",
        ))
        assert Decimal(str(balance)) == Decimal("3.000")
        assert sale is not None
        assert sale.quantity_delta == Decimal("-2.000")


def test_invoice_issue_rejects_insufficient_stock(workspace):
    engine, business_id, principal = workspace
    with Session(engine) as session:
        customer = _make_customer(session, principal, business_id)
        product = create_product(
            session, principal=principal, business_id=business_id,
            name="Milk", unit_price=Decimal("15.00"), is_stock_tracked=True,
        )
        record_stock_movement(
            session, principal=principal, business_id=business_id,
            product_id=product.id, movement_type="opening",
            quantity_delta=Decimal("1.000"),
        )
        invoice = create_invoice(
            session, principal=principal, business_id=business_id,
            customer_id=customer.id,
            invoice_number="INV-STOCK-002", currency_code="EGP",
            lines=[{"product_id": str(product.id), "quantity": "2"}],
        )
        with pytest.raises(WorkflowError, match="Insufficient stock"):
            issue_invoice(
                session, principal=principal, business_id=business_id,
                invoice_id=invoice.id,
            )
        assert invoice.status == "draft"


def test_invoice_draft_edit_and_void_restore_tracked_stock(workspace):
    engine, business_id, principal = workspace
    with Session(engine) as session:
        customer = _make_customer(session, principal, business_id)
        product = create_product(
            session, principal=principal, business_id=business_id,
            name="Coffee", unit_price=Decimal("10.00"), is_stock_tracked=True,
        )
        record_stock_movement(
            session, principal=principal, business_id=business_id,
            product_id=product.id, movement_type="opening",
            quantity_delta=Decimal("5.000"), reason="Opening stock",
        )
        invoice = create_invoice(
            session, principal=principal, business_id=business_id,
            customer_id=customer.id,
            invoice_number="INV-LIFE-1", currency_code="EGP",
            lines=[{"product_id": str(product.id), "quantity": "2"}],
        )
        replace_draft_invoice(
            session, principal=principal, business_id=business_id,
            customer_id=customer.id,
            invoice_id=invoice.id, invoice_number="INV-LIFE-EDITED",
            currency_code="EGP",
            lines=[{"product_id": str(product.id), "quantity": "3"}],
            notes="Updated before issue",
        )
        session.flush()
        assert invoice.invoice_number == "INV-LIFE-EDITED"
        assert invoice.total == Decimal("30.00")
        line = session.scalars(select(InvoiceLine).where(
            InvoiceLine.invoice_id == invoice.id
        )).one()
        assert line.quantity == Decimal("3.000")

        issue_invoice(
            session, principal=principal, business_id=business_id, invoice_id=invoice.id
        )
        void_invoice(
            session, principal=principal, business_id=business_id,
            invoice_id=invoice.id, reason="Customer cancelled",
        )
        session.flush()
        balance = session.scalar(select(__import__("sqlalchemy").func.sum(
            StockMovement.quantity_delta
        )).where(
            StockMovement.business_id == business_id,
            StockMovement.product_id == product.id,
        ))
        restoration = session.scalars(select(StockMovement).where(
            StockMovement.reference_type == "invoice_void",
            StockMovement.reference_id == invoice.id,
            StockMovement.movement_type == "return",
        )).all()
        assert invoice.status == "void"
        assert Decimal(str(balance)) == Decimal("5.000")
        assert len(restoration) == 1
        assert restoration[0].quantity_delta == Decimal("3.000")


def test_invoice_void_rejects_allocated_payments(workspace):
    engine, business_id, principal = workspace
    with Session(engine) as session:
        customer = _make_customer(session, principal, business_id)
        invoice = create_invoice(
            session, principal=principal, business_id=business_id,
            customer_id=customer.id,
            invoice_number="INV-PAID-1", currency_code="EGP",
            lines=[{"description": "Consulting", "quantity": "1", "unit_price": "50.00"}],
        )
        issue_invoice(
            session, principal=principal, business_id=business_id, invoice_id=invoice.id
        )
        record_payment(
            session, principal=principal, business_id=business_id,
            customer_id=customer.id,
            amount=Decimal("50.00"), currency_code="EGP", idempotency_key="paid-invoice-1",
            allocations=[(invoice.id, Decimal("50.00"))],
        )
        with pytest.raises(WorkflowError, match="allocated payments"):
            void_invoice(
                session, principal=principal, business_id=business_id,
                invoice_id=invoice.id, reason="Should be rejected",
            )
        assert invoice.status == "issued"


def test_payment_service_requires_owner_role(workspace):
    engine, business_id, principal = workspace
    with Session(engine) as session:
        customer = _make_customer(session, principal, business_id)
        membership = session.scalar(select(BusinessMembership).where(
            BusinessMembership.business_id == business_id,
            BusinessMembership.user_subject == principal.subject,
        ))
        membership.role = MembershipRole.STAFF
        session.flush()

        with pytest.raises(AuthorizationError):
            record_payment(
                session, principal=principal, business_id=business_id,
                customer_id=customer.id, amount=Decimal("1.00"),
                currency_code="EGP", idempotency_key="staff-direct-payment",
                allocations=[],
            )


def test_invoice_issue_requires_owner_role(workspace):
    engine, business_id, principal = workspace
    with Session(engine) as session:
        customer = _make_customer(session, principal, business_id)
        invoice = create_invoice(
            session, principal=principal, business_id=business_id,
            customer_id=customer.id, invoice_number="INV-STAFF-ISSUE",
            currency_code="EGP",
            lines=[{"description": "Consulting", "quantity": "1", "unit_price": "10.00"}],
        )
        membership = session.scalar(select(BusinessMembership).where(
            BusinessMembership.business_id == business_id,
            BusinessMembership.user_subject == principal.subject,
        ))
        membership.role = MembershipRole.STAFF
        session.flush()

        with pytest.raises(AuthorizationError):
            issue_invoice(
                session, principal=principal, business_id=business_id,
                invoice_id=invoice.id,
            )
        assert invoice.status == "draft"


def test_invoice_void_requires_owner_role(workspace):
    engine, business_id, principal = workspace
    with Session(engine) as session:
        invoice = create_invoice(
            session, principal=principal, business_id=business_id,
            invoice_number="INV-STAFF-VOID", currency_code="EGP",
            lines=[{"description": "Consulting", "quantity": "1", "unit_price": "10.00"}],
        )
        membership = session.scalar(select(BusinessMembership).where(
            BusinessMembership.business_id == business_id,
            BusinessMembership.user_subject == principal.subject,
        ))
        membership.role = MembershipRole.STAFF
        session.flush()

        with pytest.raises(AuthorizationError):
            void_invoice(
                session, principal=principal, business_id=business_id,
                invoice_id=invoice.id, reason="Staff must not void invoices",
            )
        assert invoice.status == "draft"


def test_payment_cannot_allocate_invoice_from_another_business(workspace):
    engine, business_a_id, principal_a = workspace
    with Session(engine) as session:
        customer_a = _make_customer(session, principal_a, business_a_id)

        business_b = Business(name="Separate Tenant", currency_code="EGP")
        session.add(business_b)
        session.flush()
        principal_b = AuthenticatedPrincipal(subject="tenant-b-owner")
        session.add(BusinessMembership(
            business_id=business_b.id,
            user_subject=principal_b.subject,
            role=MembershipRole.OWNER,
        ))
        session.flush()
        customer_b = create_customer(
            session, principal=principal_b, business_id=business_b.id,
            name="Tenant B Customer",
        )
        invoice_b = create_invoice(
            session, principal=principal_b, business_id=business_b.id,
            customer_id=customer_b.id, invoice_number="TENANT-B-PAY-1",
            currency_code="EGP",
            lines=[{"description": "Tenant B service", "quantity": "1", "unit_price": "10.00"}],
        )
        issue_invoice(
            session, principal=principal_b, business_id=business_b.id,
            invoice_id=invoice_b.id,
        )

        with pytest.raises(WorkflowError, match="issued invoice in this business"):
            record_payment(
                session, principal=principal_a, business_id=business_a_id,
                customer_id=customer_a.id, amount=Decimal("10.00"),
                currency_code="EGP", idempotency_key="cross-tenant-payment",
                allocations=[(invoice_b.id, Decimal("10.00"))],
            )


def test_payment_rejects_currency_mismatch(workspace):
    engine, business_id, principal = workspace
    with Session(engine) as session:
        customer = _make_customer(session, principal, business_id)
        invoice = create_invoice(
            session, principal=principal, business_id=business_id,
            customer_id=customer.id,
            invoice_number="INV-CURRENCY-001", currency_code="EGP",
            lines=[{"description": "Service", "quantity": "1", "unit_price": "100"}],
        )
        issue_invoice(session, principal=principal, business_id=business_id, invoice_id=invoice.id)
        with pytest.raises(WorkflowError, match="currencies must match"):
            record_payment(
                session, principal=principal, business_id=business_id,
                customer_id=customer.id,
                amount=Decimal(20), currency_code="USD", idempotency_key="currency-mismatch",
                allocations=[(invoice.id, Decimal(20))],
            )


def test_payment_rejects_allocation_above_invoice_outstanding(workspace):
    engine, business_id, principal = workspace
    with Session(engine) as session:
        customer = _make_customer(session, principal, business_id)
        invoice = create_invoice(
            session, principal=principal, business_id=business_id,
            customer_id=customer.id,
            invoice_number="INV-OVERPAY-001", currency_code="EGP",
            lines=[{"description": "Service", "quantity": "1", "unit_price": "100"}],
        )
        issue_invoice(session, principal=principal, business_id=business_id, invoice_id=invoice.id)
        with pytest.raises(ValueError, match="allocation exceeds invoice outstanding balance"):
            record_payment(
                session, principal=principal, business_id=business_id,
                customer_id=customer.id,
                amount=Decimal(120), currency_code="EGP", idempotency_key="overpay",
                allocations=[(invoice.id, Decimal(120))],
            )


def test_payment_rejects_invoice_from_another_business(workspace):
    engine, business_id, principal = workspace
    with Session(engine) as session:
        customer = _make_customer(session, principal, business_id)
        foreign_business = Business(name="Other shop", currency_code="EGP")
        session.add(foreign_business)
        session.flush()
        foreign_principal = AuthenticatedPrincipal(subject="other-user")
        from app.models import BusinessMembership, MembershipRole
        session.add(BusinessMembership(
            business_id=foreign_business.id, user_subject=foreign_principal.subject,
            role=MembershipRole.OWNER,
        ))
        session.flush()
        foreign_customer = _make_customer(session, foreign_principal, foreign_business.id)
        invoice = create_invoice(
            session, principal=foreign_principal, business_id=foreign_business.id,
            customer_id=foreign_customer.id,
            invoice_number="INV-FOREIGN-001", currency_code="EGP",
            lines=[{"description": "Service", "quantity": "1", "unit_price": "100"}],
        )
        issue_invoice(
            session, principal=foreign_principal, business_id=foreign_business.id,
            invoice_id=invoice.id,
        )
        with pytest.raises(WorkflowError, match="issued invoice in this business"):
            record_payment(
                session, principal=principal, business_id=business_id,
                customer_id=customer.id,
                amount=Decimal(20), currency_code="EGP", idempotency_key="foreign-invoice",
                allocations=[(invoice.id, Decimal(20))],
            )


def test_payment_idempotency_key_rejects_changed_amount(workspace):
    engine, business_id, principal = workspace
    with Session(engine) as session:
        customer = _make_customer(session, principal, business_id)
        invoice = create_invoice(
            session, principal=principal, business_id=business_id,
            customer_id=customer.id,
            invoice_number="INV-IDEMPOTENCY-001", currency_code="EGP",
            lines=[{"description": "Service", "quantity": "1", "unit_price": "100"}],
        )
        issue_invoice(session, principal=principal, business_id=business_id, invoice_id=invoice.id)
        record_payment(
            session, principal=principal, business_id=business_id,
            customer_id=customer.id,
            amount=Decimal(20), currency_code="EGP", idempotency_key="same-key",
            allocations=[(invoice.id, Decimal(20))],
        )
        with pytest.raises(WorkflowError, match="different payment details"):
            record_payment(
                session, principal=principal, business_id=business_id,
                customer_id=customer.id,
                amount=Decimal(25), currency_code="EGP", idempotency_key="same-key",
                allocations=[(invoice.id, Decimal(25))],
            )


def test_invoice_issue_aggregates_repeated_product_lines_before_stock_check(workspace):
    engine, business_id, principal = workspace
    with Session(engine) as session:
        product = create_product(
            session, principal=principal, business_id=business_id,
            name="Flour", unit_price=Decimal("12.00"), is_stock_tracked=True,
        )
        record_stock_movement(
            session, principal=principal, business_id=business_id,
            product_id=product.id, movement_type="opening",
            quantity_delta=Decimal("3.000"),
        )
        customer = _make_customer(session, principal, business_id)
        invoice = create_invoice(
            session, principal=principal, business_id=business_id,
            customer_id=customer.id,
            invoice_number="INV-DUPLICATE-SKU", currency_code="EGP",
            lines=[
                {"product_id": str(product.id), "quantity": "2"},
                {"product_id": str(product.id), "quantity": "2"},
            ],
        )
        with pytest.raises(WorkflowError, match="required 4"):
            issue_invoice(
                session, principal=principal, business_id=business_id,
                invoice_id=invoice.id,
            )
        movements = session.scalars(select(StockMovement).where(
            StockMovement.business_id == business_id,
            StockMovement.product_id == product.id,
        )).all()
        assert len(movements) == 1
        assert movements[0].quantity_delta == Decimal("3.000")
        assert invoice.status == "draft"


def test_staff_can_create_product_but_cannot_post_stock_movement(workspace):
    engine, business_id, owner = workspace
    staff = AuthenticatedPrincipal(subject="staff-stock-123")
    with Session(engine) as session:
        session.add(BusinessMembership(
            business_id=business_id, user_subject=staff.subject, role=MembershipRole.STAFF,
        ))
        session.flush()

        # The approved role matrix allows ordinary catalog creation for STAFF.
        product = create_product(
            session, principal=staff, business_id=business_id,
            name="Staff catalog item", unit_price=Decimal("12.00"),
            is_stock_tracked=True,
        )
        assert product.name == "Staff catalog item"
        movements_before = session.scalars(select(StockMovement).where(
            StockMovement.business_id == business_id,
        )).all()
        audit_before = session.scalars(select(AuditEvent).where(
            AuditEvent.business_id == business_id,
        )).all()

        with pytest.raises(AuthorizationError):
            record_stock_movement(
                session, principal=staff, business_id=business_id,
                product_id=product.id, movement_type="opening",
                quantity_delta=Decimal("1.000"), reason="STAFF stock-posting attempt",
            )

        movements_after = session.scalars(select(StockMovement).where(
            StockMovement.business_id == business_id,
        )).all()
        audit_after = session.scalars(select(AuditEvent).where(
            AuditEvent.business_id == business_id,
        )).all()
        assert [item.id for item in movements_after] == [item.id for item in movements_before]
        assert [item.id for item in audit_after] == [item.id for item in audit_before]

        owner_movement = record_stock_movement(
            session, principal=owner, business_id=business_id,
            product_id=product.id, movement_type="opening",
            quantity_delta=Decimal("1.000"), reason="Owner opening stock",
        )
        assert owner_movement.quantity_delta == Decimal("1.000")


def test_staff_can_prepare_drafts_but_cannot_post_financials(workspace):
    engine, business_id, owner = workspace
    staff = AuthenticatedPrincipal(subject="staff-123")
    with Session(engine) as session:
        session.add(BusinessMembership(
            business_id=business_id, user_subject=staff.subject, role=MembershipRole.STAFF,
        ))
        session.flush()

        customer = create_customer(
            session, principal=staff, business_id=business_id, name="Staff customer",
        )
        assert customer.name == "Staff customer"

        # STAFF may create and edit an ordinary draft invoice. The stable invoice
        # identity and draft status must survive replacement; posting is still OWNER-only.
        draft = create_invoice(
            session, principal=staff, business_id=business_id,
            customer_id=customer.id, invoice_number="STAFF-DRAFT", currency_code="EGP",
            lines=[{"description": "Consulting", "quantity": "1", "unit_price": "10.00"}],
            notes="Initial staff draft",
        )
        assert draft.status == "draft"
        draft_id = draft.id

        updated = replace_draft_invoice(
            session, principal=staff, business_id=business_id, invoice_id=draft_id,
            customer_id=customer.id, invoice_number="STAFF-DRAFT", currency_code="EGP",
            lines=[{"description": "Updated consulting", "quantity": "2", "unit_price": "10.00"}],
            notes="Edited by staff",
        )
        assert updated.id == draft_id
        assert updated.status == "draft"
        assert updated.total == Decimal("20.00")
        assert updated.notes == "Edited by staff"
        persisted_lines = session.scalars(
            select(InvoiceLine).where(InvoiceLine.invoice_id == draft_id)
        ).all()
        assert len(persisted_lines) == 1
        assert persisted_lines[0].description == "Updated consulting"
        assert persisted_lines[0].quantity == Decimal(2)
        assert session.scalar(select(Invoice.id).where(Invoice.business_id == business_id, Invoice.id == draft_id)) == draft_id
        assert session.query(AuditEvent).filter(
            AuditEvent.target_id == str(draft_id),
            AuditEvent.action.in_(["invoice.created", "invoice.draft_updated"]),
        ).count() == 2

        with pytest.raises(AuthorizationError):
            issue_invoice(session, principal=staff, business_id=business_id, invoice_id=draft_id)
        # Denied STAFF posting has no effect; the same still-draft record remains
        # editable and can be issued by an OWNER after the boundary is checked.
        assert updated.status == "draft"
        issued = issue_invoice(session, principal=owner, business_id=business_id, invoice_id=draft_id)
        assert issued.status == "issued"
        with pytest.raises(AuthorizationError):
            record_payment(
                session, principal=staff, business_id=business_id,
                amount=Decimal("10.00"), currency_code="EGP", idempotency_key="staff-payment-1",
                allocations=[],
            )
