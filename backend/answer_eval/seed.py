"""Seed data for the D3 golden set (3A-963).

``seed_reads_shop`` reproduces the "Reads Test Shop" fixture from
``backend/tests/test_assistant_reads.py`` row for row — same customers,
invoices, payments, products, stock, cashbox, expenses, payroll,
returns, schedules, notifications and audit events — so the golden
expectations are hand-computed from this seed (see that test file's
docstring for the derived figures). Keep the two in sync: if the test
fixture changes, this seed changes with it, and the golden set is
re-verified by running the runner.

``seed_empty_shop`` is a business with no records, for the honest
empty-state answers (no payroll, no receivables, empty treasury).

All datetimes are pinned to June 2026; the runner freezes wall-clock
time to ``freeze.NOW`` so aging buckets and windows are deterministic.
"""
from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from app.models import (
    AuditEvent,
    Business,
    BusinessMembership,
    CashboxEntry,
    CreditNote,
    Customer,
    Employee,
    Expense,
    Invoice,
    InvoiceLine,
    MembershipRole,
    Notification,
    Payment,
    PaymentAllocation,
    PayrollRecord,
    Product,
    PurchaseOrder,
    RecurringInvoiceSchedule,
    SalesReturn,
    StockMovement,
    Supplier,
)

#: Owner / staff subjects used by the runner (mirrors the reads tests).
OWNER = "eval-owner"
STAFF = "eval-staff"


def _dt(month: int, day: int, hour: int = 10) -> datetime:
    return datetime(2026, month, day, hour, 0, tzinfo=UTC)


def seed_reads_shop(session: Session, business_id: UUID) -> None:
    """Seed the Reads Test Shop rows (EGP business, Africa/Cairo)."""
    business = session.get(Business, business_id)
    business.timezone = "Africa/Cairo"
    session.add(BusinessMembership(
        business_id=business_id, user_subject=STAFF, role=MembershipRole.STAFF,
    ))

    ahmed = Customer(business_id=business_id, name="Ahmed Sami", phone="0100")
    mona = Customer(business_id=business_id, name="Mona Adel", phone="0101")
    omar_a = Customer(business_id=business_id, name="Omar Adel")
    omar_s = Customer(business_id=business_id, name="Omar Samy")
    session.add_all([ahmed, mona, omar_a, omar_s])
    session.flush()

    def invoice(number, customer, *, status, total, tax="0", currency="EGP",
                issue=None, due=None):
        row = Invoice(
            business_id=business_id,
            customer_id=customer.id if customer is not None else None,
            invoice_number=number, status=status, currency_code=currency,
            subtotal=Decimal(str(total)), tax_total=Decimal(tax),
            discount_total=Decimal(0), total=Decimal(str(total)),
            issue_date=issue, due_date=due,
        )
        session.add(row)
        session.flush()
        return row

    inv1 = invoice("INV-1", ahmed, status="issued", total="1000", tax="140",
                   issue=_dt(6, 10), due=_dt(6, 5))
    session.add(InvoiceLine(
        business_id=business_id, invoice_id=inv1.id,
        description="Consulting hours", quantity=Decimal(2),
        unit_price=Decimal(500), line_total=Decimal(1000),
    ))
    inv2 = invoice("INV-2", ahmed, status="issued", total="500",
                   issue=_dt(5, 1), due=_dt(4, 20))
    inv3 = invoice("INV-3", mona, status="issued", total="2000", tax="280",
                   issue=_dt(6, 14), due=_dt(7, 1))
    invoice("INV-4", mona, status="issued", total="300", currency="USD",
            issue=_dt(6, 1), due=_dt(5, 10))
    invoice("INV-5", ahmed, status="draft", total="999", issue=_dt(6, 12))
    invoice("INV-6", ahmed, status="issued", total="700",
            issue=_dt(5, 20), due=_dt(6, 20))

    p1 = Payment(
        business_id=business_id, customer_id=ahmed.id, amount=Decimal(400),
        currency_code="EGP", received_at=_dt(6, 12), method="cash",
        reference="TRX-1", idempotency_key="eval-p1",
    )
    p2 = Payment(
        business_id=business_id, customer_id=mona.id, amount=Decimal(2000),
        currency_code="EGP", received_at=_dt(6, 15, 7), method="cash",
        reference="TRX-2", idempotency_key="eval-p2",
    )
    session.add_all([p1, p2])
    session.flush()
    session.add_all([
        PaymentAllocation(business_id=business_id, payment_id=p1.id,
                          invoice_id=inv1.id, amount=Decimal(400)),
        PaymentAllocation(business_id=business_id, payment_id=p2.id,
                          invoice_id=inv3.id, amount=Decimal(2000)),
    ])

    nile = Supplier(business_id=business_id, name="Nile Supplies")
    delta = Supplier(business_id=business_id, name="Delta Parts")
    session.add_all([nile, delta])
    session.flush()
    session.add_all([
        PurchaseOrder(business_id=business_id, supplier_id=nile.id,
                      order_number="PO-1", status="approved",
                      currency_code="EGP", total=Decimal(5000)),
        PurchaseOrder(business_id=business_id, supplier_id=nile.id,
                      order_number="PO-2", status="received",
                      currency_code="EGP", total=Decimal(2500)),
        PurchaseOrder(business_id=business_id, supplier_id=nile.id,
                      order_number="PO-3", status="draft",
                      currency_code="EGP", total=Decimal(1000)),
        PurchaseOrder(business_id=business_id, supplier_id=delta.id,
                      order_number="PO-4", status="received",
                      currency_code="EGP", total=Decimal(800)),
    ])

    cable = Product(business_id=business_id, name="Cable HDMI",
                    unit_price=Decimal(150), is_stock_tracked=True)
    mouse = Product(business_id=business_id, name="Mouse",
                    unit_price=Decimal(250), is_stock_tracked=True)
    keyboard = Product(business_id=business_id, name="Keyboard",
                       unit_price=Decimal(700), is_stock_tracked=True)
    service = Product(business_id=business_id, name="Support Service",
                      unit_price=Decimal(1000), is_stock_tracked=False)
    session.add_all([cable, mouse, keyboard, service])
    session.flush()

    def movement(product, kind, delta_value, when):
        session.add(StockMovement(
            business_id=business_id, product_id=product.id,
            movement_type=kind, quantity_delta=Decimal(str(delta_value)),
            created_at=when,
        ))

    movement(cable, "opening", "100", _dt(6, 1))
    movement(cable, "sale", "-30", _dt(6, 10))
    movement(cable, "sale", "-10", _dt(6, 14))
    movement(mouse, "opening", "5", _dt(6, 1))
    movement(keyboard, "opening", "50", _dt(6, 1))

    session.add_all([
        CashboxEntry(business_id=business_id, kind="opening",
                     amount=Decimal(1000), currency_code="EGP",
                     reason="Opening", recorded_by=OWNER, created_at=_dt(6, 1)),
        CashboxEntry(business_id=business_id, kind="deposit",
                     amount=Decimal(500), currency_code="EGP",
                     reason="Daily takings", recorded_by=OWNER, created_at=_dt(6, 15, 8)),
        CashboxEntry(business_id=business_id, kind="withdrawal",
                     amount=Decimal(200), currency_code="EGP",
                     reason="Supplies", recorded_by=OWNER, created_at=_dt(6, 15, 9)),
    ])

    session.add_all([
        Expense(business_id=business_id, category="rent", description="June rent",
                amount=Decimal(3000), currency_code="EGP", incurred_at=_dt(6, 5)),
        Expense(business_id=business_id, category="transport", description="Delivery",
                amount=Decimal(200), currency_code="EGP", incurred_at=_dt(6, 14)),
        Expense(business_id=business_id, category="transport", description="May delivery",
                amount=Decimal(100), currency_code="EGP", incurred_at=_dt(5, 20)),
    ])

    e1 = Employee(business_id=business_id, name="Sara Adel",
                  monthly_salary=Decimal(8000))
    e2 = Employee(business_id=business_id, name="Khaled Samy",
                  monthly_salary=Decimal(7500))
    session.add_all([e1, e2])
    session.flush()
    session.add_all([
        PayrollRecord(business_id=business_id, employee_id=e1.id, period="2026-05",
                      base_salary=Decimal(8000), net_pay=Decimal(8000),
                      status="approved", created_by_subject=OWNER),
        PayrollRecord(business_id=business_id, employee_id=e2.id, period="2026-05",
                      base_salary=Decimal(7500), net_pay=Decimal(7500),
                      status="paid", created_by_subject=OWNER),
    ])

    sr1 = SalesReturn(business_id=business_id, invoice_id=inv3.id,
                      status="approved", total=Decimal(250), created_at=_dt(6, 10))
    sr2 = SalesReturn(business_id=business_id, invoice_id=inv1.id,
                      status="draft", total=Decimal(100), created_at=_dt(6, 11))
    session.add_all([sr1, sr2])
    session.flush()
    session.add_all([
        CreditNote(business_id=business_id, sales_return_id=sr1.id,
                   invoice_id=inv3.id, customer_id=mona.id,
                   credit_note_number="CN-1", currency_code="EGP",
                   total=Decimal(250), created_by_subject=OWNER),
        CreditNote(business_id=business_id, sales_return_id=sr2.id,
                   invoice_id=inv2.id, customer_id=ahmed.id,
                   credit_note_number="CN-2", currency_code="EGP",
                   total=Decimal(150), created_by_subject=OWNER),
    ])

    session.add_all([
        RecurringInvoiceSchedule(
            business_id=business_id, customer_id=mona.id, interval_days=30,
            next_run_at=_dt(6, 16, 8), is_active=True,
        ),
        RecurringInvoiceSchedule(
            business_id=business_id, customer_id=ahmed.id, interval_days=7,
            next_run_at=_dt(6, 10, 8), is_active=False,
        ),
    ])

    session.add_all([
        Notification(business_id=business_id, kind="invoice_reminder",
                     title="Invoice INV-1 reminder", body="Reminder",
                     status="pending", deduplication_key="eval-n1"),
        Notification(business_id=business_id, kind="low_stock",
                     title="Low stock alert", body="Mouse is low",
                     status="pending", deduplication_key="eval-n2"),
        Notification(business_id=business_id, kind="report",
                     title="Weekly report", body="Report",
                     status="sent", deduplication_key="eval-n3"),
    ])

    session.add_all([
        AuditEvent(business_id=business_id, actor_subject="owner@example.com",
                   action="invoice.created", target_type="invoice",
                   target_id="inv-1", change_summary="Invoice created",
                   created_at=_dt(6, 14, 9)),
        AuditEvent(business_id=business_id, actor_subject="owner@example.com",
                   action="expense.recorded", target_type="expense",
                   target_id="exp-1", change_summary="Expense recorded",
                   created_at=_dt(6, 15, 8)),
    ])
    session.commit()


def seed_empty_shop(session: Session, business_id: UUID) -> None:
    """A business with no records, for the honest empty-state answers."""
    business = session.get(Business, business_id)
    business.timezone = "Africa/Cairo"
    session.add(BusinessMembership(
        business_id=business_id, user_subject=STAFF, role=MembershipRole.STAFF,
    ))
    session.commit()
