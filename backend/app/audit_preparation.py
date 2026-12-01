"""Audit preparation aggregation (Wave A batch 3, DRN-017, 3A-973).

A read-only bundle: the second task type the durable engine runs.
It gathers the inputs an auditor needs for one ``YYYY-MM`` month —
the same tenant-scoped, period-scoped read rules the month-end
report uses (``month_end``) — plus a snapshot count of the
business's own records and its audit trail:

- Issued invoices (count + total per currency) and approved sales
  returns, payments, expenses — the month-end window rule
  (``issue_date`` or ``created_at`` for invoices; ``received_at``
  / ``incurred_at`` / ``created_at`` for the rest).
- Customers + products: snapshot counts (not period-scoped — they
  are the business's current registers, not the month's activity).
- Payroll: owner-only (approved / paid records for the period);
  a staff requester gets ``payroll: {"hidden": true}`` — the same
  rule as ``collect_month_end``.
- Audit events: the count of ``AuditEvent`` rows for the business
  inside the month window (the trail the preparation is about).

Money is grouped per currency (never summed across currencies) and
returned JSON-safe (Decimals as strings). The collect step is pure
read — it writes nothing; the draft step is a pure transform.
"""
from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    AuditEvent,
    Business,
    Customer,
    Expense,
    Invoice,
    Payment,
    PayrollRecord,
    Product,
    SalesReturn,
)
from app.models.base import MembershipRole
from app.month_end import _as_aware, _money, month_period_bounds
from app.security import apply_expense_visibility

_ZERO = Decimal(0)


def collect_audit_inputs(
    session: Session, *, business_id: UUID, period: str,
    requester_role: MembershipRole | str,
) -> dict:
    """Gather one business's audit inputs for a month. Pure read —
    writes nothing."""
    start, end = month_period_bounds(period)
    role = requester_role if isinstance(requester_role, MembershipRole) else (
        MembershipRole[str(requester_role).upper()]
    )

    invoices: dict[str, dict[str, Decimal | int]] = {}
    for invoice in session.scalars(select(Invoice).where(
        Invoice.business_id == business_id,
        Invoice.status == "issued",
    )).all():
        moment = invoice.issue_date or invoice.created_at
        if moment is None or not (start <= _as_aware(moment) < end):
            continue
        bucket = invoices.setdefault(invoice.currency_code, {
            "total": _ZERO, "rows": 0,
        })
        bucket["total"] = Decimal(str(bucket["total"])) + Decimal(str(invoice.total))
        bucket["rows"] = int(bucket["rows"]) + 1
    invoices_out = _money([
        (currency, Decimal(str(bucket["total"])), int(bucket["rows"]))
        for currency, bucket in sorted(invoices.items())
    ])

    returns: dict[str, dict[str, Decimal | int]] = {}
    for sales_return in session.scalars(select(SalesReturn).where(
        SalesReturn.business_id == business_id,
        SalesReturn.status == "approved",
    )).all():
        if not (start <= _as_aware(sales_return.created_at) < end):
            continue
        invoice = session.scalar(select(Invoice).where(
            Invoice.id == sales_return.invoice_id,
            Invoice.business_id == business_id,
        ))
        if invoice is None:
            continue
        bucket = returns.setdefault(invoice.currency_code, {"total": _ZERO, "rows": 0})
        bucket["total"] = Decimal(str(bucket["total"])) + Decimal(str(sales_return.total))
        bucket["rows"] = int(bucket["rows"]) + 1
    returns_out = _money([
        (currency, Decimal(str(bucket["total"])), int(bucket["rows"]))
        for currency, bucket in sorted(returns.items())
    ])

    payments: dict[str, dict[str, Decimal | int]] = {}
    for payment in session.scalars(select(Payment).where(
        Payment.business_id == business_id,
    )).all():
        if not (start <= _as_aware(payment.received_at) < end):
            continue
        bucket = payments.setdefault(payment.currency_code, {"total": _ZERO, "rows": 0})
        bucket["total"] = Decimal(str(bucket["total"])) + Decimal(str(payment.amount))
        bucket["rows"] = int(bucket["rows"]) + 1
    payments_out = _money([
        (currency, Decimal(str(bucket["total"])), int(bucket["rows"]))
        for currency, bucket in sorted(payments.items())
    ])

    expense_statement = select(Expense).where(Expense.business_id == business_id)
    expense_statement = apply_expense_visibility(
        expense_statement, business_id=business_id, role=role
    )
    expenses: dict[str, dict[str, Decimal | int]] = {}
    for expense in session.scalars(expense_statement).all():
        if not (start <= _as_aware(expense.incurred_at) < end):
            continue
        bucket = expenses.setdefault(expense.currency_code, {"total": _ZERO, "rows": 0})
        bucket["total"] = Decimal(str(bucket["total"])) + Decimal(str(expense.amount))
        bucket["rows"] = int(bucket["rows"]) + 1
    expenses_out = _money([
        (currency, Decimal(str(bucket["total"])), int(bucket["rows"]))
        for currency, bucket in sorted(expenses.items())
    ])

    business = session.scalar(select(Business).where(Business.id == business_id))
    business_currency = business.currency_code if business is not None else None
    if role == MembershipRole.OWNER:
        payroll_rows = session.execute(select(
            func.count(), func.sum(PayrollRecord.net_pay),
        ).where(
            PayrollRecord.business_id == business_id,
            PayrollRecord.period == period,
            PayrollRecord.status.in_(("approved", "paid")),
        )).one()
        payroll_out: dict = {
            "rows": int(payroll_rows[0] or 0),
            "net_pay_total": str(payroll_rows[1] or _ZERO),
            "currency": business_currency,
        }
    else:
        payroll_out = {"hidden": True}

    customers_count = session.scalar(select(func.count()).select_from(Customer).where(
        Customer.business_id == business_id,
    )) or 0
    products_count = session.scalar(select(func.count()).select_from(Product).where(
        Product.business_id == business_id,
    )) or 0
    audit_events_count = session.scalar(select(func.count()).select_from(AuditEvent).where(
        AuditEvent.business_id == business_id,
        AuditEvent.created_at >= start,
        AuditEvent.created_at < end,
    )) or 0

    return {
        "business_id": str(business_id),
        "period": period,
        "business_currency": business_currency,
        "invoices": invoices_out,
        "returns": returns_out,
        "payments": payments_out,
        "expenses": expenses_out,
        "payroll": payroll_out,
        "customers": {"rows": int(customers_count)},
        "products": {"rows": int(products_count)},
        "audit_events": {"rows": int(audit_events_count)},
    }


def build_audit_preparation_draft(inputs: dict) -> dict:
    """Pure transform: the draft names the sections the run prepared,
    so the approver sees exactly what the bundle covers."""
    sections = sorted(
        key for key in (
            "invoices", "returns", "payments", "expenses", "payroll",
            "customers", "products", "audit_events",
        ) if key in inputs
    )
    return {**inputs, "sections_prepared": sections, "draft": True}
