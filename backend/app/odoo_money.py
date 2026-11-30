"""Money safety rules for Odoo customer moves (3A-1, day one).

The Phase 3 plan's financial safety rule does not wait for the
owner's credit-note decision: from the very first line of code,
invoices and credit notes are separated by ``move_type``, and any
total over the combined stream is computed from the SIGNED amount
fields only. The D4 study proved why: on the demo instance the
four ``out_refund`` rows carry POSITIVE ``amount_total`` values
(20,375 / 31,750 / 20,000 / 11,750) — the negative sign exists
only in ``amount_total_signed``. A naive sum of the stream would
DOUBLE revenue instead of subtracting returns.

This module is a pure guard over raw Odoo rows. It implements NO
credit-note alternative (decided as alternative (ب) 2026-11-30 —
read-only display of external credit-note documents with signed
amounts): it creates no Hasso records and imports nothing — it
only partitions the stream and totals it safely, for any future
reader.
"""
from __future__ import annotations

from decimal import Decimal

#: Customer money streams, kept structurally separate everywhere.
CUSTOMER_INVOICE_TYPE = "out_invoice"
CUSTOMER_REFUND_TYPE = "out_refund"
CUSTOMER_MOVE_TYPES = frozenset({CUSTOMER_INVOICE_TYPE, CUSTOMER_REFUND_TYPE})

#: The only amount fields a combined-stream total may use.
SIGNED_TOTAL_FIELD = "amount_total_signed"
SIGNED_UNTAXED_FIELD = "amount_untaxed_signed"
SIGNED_TAX_FIELD = "amount_tax_signed"


class OdooMoneyError(ValueError):
    """A money guard refusal: an unknown move type in a customer
    context, or a row missing its signed amount field."""


def partition_customer_moves(
    rows: list[dict],
) -> tuple[list[dict], list[dict]]:
    """Split raw ``account.move`` rows into (invoices, refunds) by
    ``move_type``. Any other move type in a customer-money context
    (``in_invoice``, ``out_receipt``, …) is refused loudly instead
    of being silently folded into a total."""
    invoices: list[dict] = []
    refunds: list[dict] = []
    for row in rows:
        move_type = row.get("move_type")
        if move_type == CUSTOMER_INVOICE_TYPE:
            invoices.append(row)
        elif move_type == CUSTOMER_REFUND_TYPE:
            refunds.append(row)
        else:
            raise OdooMoneyError(
                f"move_type '{move_type}' is not a customer move type; "
                "refusing to include it in a customer total"
            )
    return invoices, refunds


def _signed(row: dict, field: str) -> Decimal:
    value = row.get(field)
    if value is None:
        raise OdooMoneyError(
            f"row {row.get('id')} is missing its signed amount field "
            f"'{field}'; unsigned fields are never totalled"
        )
    return Decimal(str(value))


def net_customer_total_signed(rows: list[dict]) -> Decimal:
    """Net customer total over a mixed invoice/refund stream,
    from ``amount_total_signed`` ONLY: refunds enter with their
    (negative) signed value, so the net is revenue minus returns.
    The unsigned ``amount_total`` is never read here."""
    partition_customer_moves(rows)  # refuses unknown move types first
    total = Decimal(0)
    for row in rows:
        total += _signed(row, SIGNED_TOTAL_FIELD)
    return total
