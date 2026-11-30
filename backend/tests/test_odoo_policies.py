"""Unit tests for the Odoo policy pure functions (Phase 3 task 3A-3).

Covers the float -> Decimal conversion and rounding rules the
spike verified live, plus the closed invoice state map. The sync
tests in test_odoo_sync.py cover the same rules end to end
through the fake; these pin the arithmetic itself.
"""

from decimal import Decimal

import pytest

from app.odoo_policies import (
    KNOWN_LOCATION_USAGES,
    KNOWN_PAYMENT_STATES,
    KNOWN_RECEIPT_STATUSES,
    OdooPolicyError,
    classify_stock_move,
    convert_unit_price,
    convert_uom_quantity,
    currency_code,
    line_discount_amount,
    map_invoice_state,
    map_pos_order_state,
    map_purchase_order_state,
    money_decimal,
    odoo_datetime_to_datetime,
    pos_order_line_description,
    quantity_decimal,
)

# ---------------------------------------------------------------------------
# money_decimal / quantity_decimal — ROUND_HALF_UP on the decimal
# spelling of the float (Decimal(str(value))).
# ---------------------------------------------------------------------------


def test_money_decimal_rounds_half_up():
    assert money_decimal(2.675) == Decimal("2.68")
    assert money_decimal(2.674) == Decimal("2.67")
    assert money_decimal(0.125) == Decimal("0.13")
    assert money_decimal(100.005) == Decimal("100.01")
    assert money_decimal(0) == Decimal("0.00")
    assert money_decimal(-20375.0) == Decimal("-20375.00")


def test_quantity_decimal_rounds_half_up_to_three_places():
    assert quantity_decimal(1.2345) == Decimal("1.235")
    assert quantity_decimal(1.2344) == Decimal("1.234")
    assert quantity_decimal(5) == Decimal("5.000")


def test_line_discount_amount_is_quantity_times_price_times_pct():
    assert line_discount_amount(3, 33.335, 10) == Decimal("10.00")
    assert line_discount_amount(20, 1500, 10) == Decimal("3000.00")
    assert line_discount_amount(1, 100, 0) == Decimal("0.00")
    assert line_discount_amount(1, 100, None) == Decimal("0.00")


# ---------------------------------------------------------------------------
# currency_code
# ---------------------------------------------------------------------------


def test_currency_code_requires_a_three_letter_name():
    assert currency_code([1, "USD"]) == "USD"
    assert currency_code([2, "EGP"]) == "EGP"
    with pytest.raises(OdooPolicyError):
        currency_code([1, "US"])
    with pytest.raises(OdooPolicyError):
        currency_code(False)
    with pytest.raises(OdooPolicyError):
        currency_code(None)


# ---------------------------------------------------------------------------
# Closed state map (3A-3): draft/posted/cancel only, no undefined value.
# ---------------------------------------------------------------------------


def test_state_map_is_closed_to_three_values():
    assert map_invoice_state("draft") == "draft"
    assert map_invoice_state("posted") == "issued"
    assert map_invoice_state("cancel") == "void"


def test_unknown_state_refuses_instead_of_guessing():
    for bad in ("paid", "open", "", None, 42):
        with pytest.raises(OdooPolicyError):
            map_invoice_state(bad)


def test_known_payment_states_are_documented_not_mapped():
    # payment_state is read by the sync but deliberately NOT an
    # input to map_invoice_state: a paid, partial or reversed
    # posted move is still "issued" — Hasso tracks payment
    # separately (Payment + PaymentAllocation). The set exists so
    # a future selection value is noticed in review, not silently
    # treated as a status.
    assert KNOWN_PAYMENT_STATES == {
        "not_paid",
        "in_payment",
        "paid",
        "partial",
        "reversed",
        "blocked",
    }
    assert map_invoice_state("posted") == "issued"


# ---------------------------------------------------------------------------
# POS order state map (3B-1): draft/paid/done/cancel only. There is NO
# "invoiced" POS state in Odoo 19 — invoicing is invoice_status +
# is_invoiced — so no such value is mapped.
# ---------------------------------------------------------------------------


def test_pos_state_map_is_closed_to_four_values():
    assert map_pos_order_state("draft") == "draft"
    assert map_pos_order_state("paid") == "confirmed"
    assert map_pos_order_state("done") == "fulfilled"
    assert map_pos_order_state("cancel") == "cancelled"


def test_pos_unknown_state_refuses_instead_of_guessing():
    for bad in ("invoiced", "posted", "open", "", None, 42):
        with pytest.raises(OdooPolicyError):
            map_pos_order_state(bad)


# ---------------------------------------------------------------------------
# Purchase order state map (3B-3): draft/sent/to approve -> draft,
# purchase + receipt -> approved/partially_received/received,
# cancel -> cancelled. There is NO "done" purchase state in Odoo
# 19, and invoice_status is deliberately NOT an input.
# ---------------------------------------------------------------------------


def test_purchase_state_map_is_closed():
    assert map_purchase_order_state("draft") == "draft"
    assert map_purchase_order_state("sent") == "draft"
    assert map_purchase_order_state("to approve") == "draft"
    assert map_purchase_order_state("cancel") == "cancelled"
    # A confirmed order maps by its receipt roll-up; False (live
    # on demo orders) counts as pending.
    assert map_purchase_order_state("purchase") == "approved"
    assert map_purchase_order_state("purchase", False) == "approved"
    assert map_purchase_order_state("purchase", "pending") == "approved"
    assert (
        map_purchase_order_state("purchase", "partial")
        == "partially_received"
    )
    assert map_purchase_order_state("purchase", "full") == "received"


def test_purchase_unknown_state_or_receipt_refuses():
    for bad in ("done", "posted", "open", "", None, 42):
        with pytest.raises(OdooPolicyError):
            map_purchase_order_state(bad)
    for bad_receipt in ("weird", "done", "", 42):
        with pytest.raises(OdooPolicyError):
            map_purchase_order_state("purchase", bad_receipt)


def test_known_receipt_statuses_are_documented():
    assert KNOWN_RECEIPT_STATUSES == {"pending", "partial", "full"}


def test_convert_unit_price_uses_the_inverse_factor_ratio():
    # The scan §6 worked example: 10 Dozens @ 250.50 -> 120 Units
    # @ 20.88 (250.50 / 12 = 20.875 -> 20.88, ROUND_HALF_UP).
    assert convert_unit_price(
        "250.50", from_factor=12.0, to_factor=1.0
    ) == Decimal("20.88")
    assert convert_unit_price(
        "240", from_factor=12.0, to_factor=1.0
    ) == Decimal("20.00")
    # Same UoM in/out: the price is already per that UoM.
    assert convert_unit_price(
        "100", from_factor=1.0, to_factor=1.0
    ) == Decimal("100.00")
    # kg -> g divides by 1000 the other way: a price per kg of
    # 5000 becomes 5.00 per gram.
    assert convert_unit_price(
        "5000", from_factor=1000.0, to_factor=1.0
    ) == Decimal("5.00")


def test_convert_unit_price_refuses_a_non_positive_factor():
    for bad in (0, -12.0, None, "x"):
        with pytest.raises(OdooPolicyError):
            convert_unit_price("10", from_factor=bad, to_factor=1.0)
        with pytest.raises(OdooPolicyError):
            convert_unit_price("10", from_factor=1.0, to_factor=bad)


# ---------------------------------------------------------------------------
# odoo_datetime_to_datetime — Odoo datetimes are stored UTC.
# ---------------------------------------------------------------------------


def test_odoo_datetime_parses_as_utc():
    from datetime import UTC, datetime

    assert odoo_datetime_to_datetime("2026-11-30 08:30:56") == datetime(
        2026, 11, 30, 8, 30, 56, tzinfo=UTC
    )
    assert odoo_datetime_to_datetime(False) is None
    assert odoo_datetime_to_datetime(None) is None
    assert odoo_datetime_to_datetime("") is None


def test_odoo_datetime_refuses_a_bad_format():
    with pytest.raises(OdooPolicyError):
        odoo_datetime_to_datetime("2026-11-30")
    with pytest.raises(OdooPolicyError):
        odoo_datetime_to_datetime("not a datetime")


# ---------------------------------------------------------------------------
# pos_order_line_description — full_product_name first, product
# display name as fallback; the line "name" is only the line
# number and is NEVER a description.
# ---------------------------------------------------------------------------


def test_pos_line_description_prefers_full_product_name():
    line = {
        "name": "000001",
        "full_product_name": "[FURN_0009] Wall Shelf Unit",
        "product_id": [55, "[FURN_0009] Wall Shelf Unit"],
    }
    assert (
        pos_order_line_description(line) == "[FURN_0009] Wall Shelf Unit"
    )


def test_pos_line_description_falls_back_to_the_product_name():
    line = {
        "name": "000002",
        "full_product_name": False,
        "product_id": [56, "[FURN_0008] Small Shelf"],
    }
    assert pos_order_line_description(line) == "[FURN_0008] Small Shelf"


def test_pos_line_description_is_empty_when_nothing_is_named():
    assert (
        pos_order_line_description(
            {"name": "000003", "full_product_name": False, "product_id": False}
        )
        == ""
    )


# ---------------------------------------------------------------------------
# Stock move classification (3B-2): usage-first. picking_code,
# is_in/is_out and to_refund are never decision inputs.
# ---------------------------------------------------------------------------


def _move(**overrides):
    row = {
        "id": 1,
        "location_usage": "inventory",
        "location_dest_usage": "internal",
        "is_inventory": True,
        "origin_returned_move_id": False,
        "picking_code": False,
        "is_in": True,
        "is_out": False,
    }
    row.update(overrides)
    return row


def test_stock_move_inventory_adjustment_is_signed_by_usage():
    # inventory -> internal: +1; internal -> inventory: -1.
    assert classify_stock_move(_move()) == ("adjustment", 1)
    assert classify_stock_move(
        _move(
            location_usage="internal",
            location_dest_usage="inventory",
            is_in=False,
            is_out=True,
        )
    ) == ("adjustment", -1)


def test_stock_move_receipt_and_sale_from_usage_not_picking_code():
    # picking_code is deliberately ignored: a supplier receipt
    # and a customer sale are decided by the usages alone.
    assert classify_stock_move(
        _move(
            location_usage="supplier",
            location_dest_usage="internal",
            is_inventory=False,
            picking_code="incoming",
        )
    ) == ("receipt", 1)
    assert classify_stock_move(
        _move(
            location_usage="internal",
            location_dest_usage="customer",
            is_inventory=False,
            picking_code="outgoing",
        )
    ) == ("sale", -1)
    # A production receipt has picking_code "internal" but is
    # still a receipt — the code never decides.
    assert classify_stock_move(
        _move(
            location_usage="production",
            location_dest_usage="internal",
            is_inventory=False,
            picking_code="internal",
        )
    ) == ("receipt", 1)


def test_stock_move_return_beats_receipt_and_sale():
    assert classify_stock_move(
        _move(
            location_usage="customer",
            location_dest_usage="internal",
            is_inventory=False,
            origin_returned_move_id=[5, "Move 5"],
        )
    ) == ("return", 1)
    assert classify_stock_move(
        _move(
            location_usage="internal",
            location_dest_usage="supplier",
            is_inventory=False,
            origin_returned_move_id=[5, "Move 5"],
        )
    ) == ("return", -1)


def test_stock_move_internal_transfer_and_dropship_are_skipped():
    assert (
        classify_stock_move(
            _move(
                location_usage="internal",
                location_dest_usage="internal",
                is_inventory=False,
                picking_code="internal",
            )
        )
        is None
    )
    assert (
        classify_stock_move(
            _move(
                location_usage="supplier",
                location_dest_usage="customer",
                is_inventory=False,
                picking_code="internal",
            )
        )
        is None
    )


def test_stock_move_unknown_usage_refuses_instead_of_guessing():
    assert KNOWN_LOCATION_USAGES == {
        "supplier",
        "view",
        "internal",
        "customer",
        "inventory",
        "production",
        "transit",
    }
    for bad in ("weird", "", None, 42):
        with pytest.raises(OdooPolicyError):
            classify_stock_move(_move(location_usage=bad))
        with pytest.raises(OdooPolicyError):
            classify_stock_move(_move(location_dest_usage=bad))


# ---------------------------------------------------------------------------
# convert_uom_quantity — factor ratio, 3dp ROUND_HALF_UP.
# ---------------------------------------------------------------------------


def test_convert_uom_quantity_uses_the_factor_ratio():
    # 2 Dozens (factor 12) -> Units (factor 1): 24.
    assert convert_uom_quantity(2, from_factor=12.0, to_factor=1.0) == (
        Decimal("24.000")
    )
    # 5000 g (factor 1) -> kg (factor 1000): 5.
    assert convert_uom_quantity(
        5000, from_factor=1.0, to_factor=1000.0
    ) == Decimal("5.000")
    # Same factor both sides is a no-op (modulo the 3dp cap).
    assert convert_uom_quantity(
        2.5, from_factor=1.0, to_factor=1.0
    ) == Decimal("2.500")
    assert convert_uom_quantity(
        1.2345, from_factor=12.0, to_factor=12.0
    ) == Decimal("1.235")


def test_convert_uom_quantity_refuses_a_non_positive_factor():
    for bad in (0, -1.0, None, "x"):
        with pytest.raises(OdooPolicyError):
            convert_uom_quantity(2, from_factor=bad, to_factor=1.0)
        with pytest.raises(OdooPolicyError):
            convert_uom_quantity(2, from_factor=1.0, to_factor=bad)
