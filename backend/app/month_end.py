"""Month-end report aggregation (D2, 3A-960).

A read-only report: the first task type the durable engine runs. Every
section is tenant-scoped by ``business_id`` and period-scoped to one
``YYYY-MM`` month; money is grouped per currency (never summed across
currencies) and returned JSON-safe (Decimals as strings).

Rules inherited from the existing read surfaces — not invented here:
- Issued invoices only; an invoice counts by its ``issue_date`` (or
  ``created_at`` when no issue date was ever set) — the same window
  rule ``assistant_reads._sales_summary`` uses.
- Approved sales returns are shown separately and NEVER netted from
  sales (the profit-loss rule).
- Payroll-linked expenses are hidden from non-OWNER members
  (``security.apply_expense_visibility``); the payroll section itself
  is owner-only too — a staff requester gets ``payroll: {"hidden":
  true}`` instead of salary totals.
- Payroll sums are in the business currency (``Business.currency_code``)
  — payroll records carry no currency of their own; only approved /
  paid records count (drafts are not a cost yet).
"""
from __future__ import annotations

import re
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    Business,
    Expense,
    Invoice,
    Payment,
    PayrollRecord,
    SalesReturn,
)
from app.models.base import MembershipRole
from app.security import apply_expense_visibility

_PERIOD_RE = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")

_ZERO = Decimal(0)


def month_period_bounds(period: str) -> tuple[datetime, datetime]:
    """[first of month, first of next month) in UTC for ``YYYY-MM``.

    Raises ValueError on a malformed period — the API maps it to 422.
    """
    match = _PERIOD_RE.match(period or "")
    if match is None:
        raise ValueError("period must be YYYY-MM (e.g. 2026-11)")
    year, month = int(match.group(1)), int(match.group(2))
    start = datetime(year, month, 1, tzinfo=UTC)
    end = datetime(year + 1, 1, 1, tzinfo=UTC) if month == 12 else datetime(
        year, month + 1, 1, tzinfo=UTC
    )
    return start, end


def _as_aware(value: datetime) -> datetime:
    """Treat a naive stored timestamp as UTC (SQLite returns naive values)."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def _money(rows: list[tuple[str, Decimal, int]]) -> dict[str, dict]:
    """Per-currency totals: {currency: {total, rows}} with string money."""
    out: dict[str, dict] = {}
    for currency, total, count in rows:
        out[currency] = {"total": str(total), "rows": int(count)}
    return out


def collect_month_end(
    session: Session, *, business_id: UUID, period: str,
    requester_role: MembershipRole | str,
) -> dict:
    """Aggregate one business's month. Pure read — writes nothing."""
    start, end = month_period_bounds(period)
    role = requester_role if isinstance(requester_role, MembershipRole) else (
        MembershipRole[str(requester_role).upper()]
    )

    # Issued invoices: the (business, status, issue_date) index serves
    # the business+status scan; the window applies in Python because a
    # NULL issue_date falls back to created_at (the _sales_summary rule).
    invoices = session.scalars(select(Invoice).where(
        Invoice.business_id == business_id,
        Invoice.status == "issued",
    )).all()
    sales: dict[str, dict[str, Decimal | int]] = {}
    for invoice in invoices:
        moment = invoice.issue_date or invoice.created_at
        if moment is None or not (start <= _as_aware(moment) < end):
            continue
        bucket = sales.setdefault(invoice.currency_code, {
            "total": _ZERO, "subtotal": _ZERO, "tax_total": _ZERO,
            "discount_total": _ZERO, "rows": 0,
        })
        bucket["total"] = Decimal(str(bucket["total"])) + Decimal(str(invoice.total))
        bucket["subtotal"] = Decimal(str(bucket["subtotal"])) + Decimal(str(invoice.subtotal))
        bucket["tax_total"] = Decimal(str(bucket["tax_total"])) + Decimal(str(invoice.tax_total))
        bucket["discount_total"] = (
            Decimal(str(bucket["discount_total"])) + Decimal(str(invoice.discount_total))
        )
        bucket["rows"] = int(bucket["rows"]) + 1
    sales_out = {
        currency: {key: (str(value) if isinstance(value, Decimal) else value)
                   for key, value in bucket.items()}
        for currency, bucket in sorted(sales.items())
    }

    # Approved returns: same window, shown separately, never netted.
    # The window applies in Python (like the invoice window above):
    # DB-side datetime comparisons differ between SQLite (naive
    # stored values) and PostgreSQL, and the codebase filters windows
    # in Python for exactly this reason.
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

    return {
        "business_id": str(business_id),
        "period": period,
        "business_currency": business_currency,
        "sales": sales_out,
        "returns": returns_out,
        "payments": payments_out,
        "expenses": expenses_out,
        "payroll": payroll_out,
    }


def build_month_end_draft(totals: dict) -> dict:
    """Pure transform: the draft adds a per-currency net (issued sales
    minus expenses). Returns are deliberately NOT netted — they stay a
    separate section, per the profit-loss rule."""
    net: dict[str, str] = {}
    for currency, sales in totals.get("sales", {}).items():
        expense = totals.get("expenses", {}).get(currency, {"total": "0"})
        net[currency] = str(
            Decimal(str(sales["total"])) - Decimal(str(expense["total"]))
        )
    return {**totals, "net_by_currency": net, "draft": True}
