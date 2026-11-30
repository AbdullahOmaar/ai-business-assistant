"""Unit tests for the Odoo policy pure functions (Phase 3 task 3A-3).

Covers the float -> Decimal conversion and rounding rules the
spike verified live, plus the closed invoice state map. The sync
tests in test_odoo_sync.py cover the same rules end to end
through the fake; these pin the arithmetic itself.
"""

from decimal import Decimal

import pytest

from app.odoo_policies import (
    KNOWN_PAYMENT_STATES,
    OdooPolicyError,
    currency_code,
    line_discount_amount,
    map_invoice_state,
    map_pos_order_state,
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
