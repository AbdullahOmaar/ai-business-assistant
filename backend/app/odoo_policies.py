"""Odoo -> Hasso field policies (Phase 3 task 3A-2).

Pure functions only — no transport, no database. Every rule here
comes from the D4 study (``d4-odoo-study.md``) or the Phase 3 plan:

- Address composition: Odoo's address is split (street/street2/
  city/zip/state/country); Hasso keeps one text field.
- HTML stripping: Odoo ``comment``/``narration`` are HTML; Hasso
  notes are plain text.
- Truncation: Hasso caps are hard (Customer.name 160, address 500,
  notes 1000; Invoice.notes 2000; InvoiceLine.description 300).
  The rule is a hard cut at the cap — no ellipsis, no guessing —
  and the caller records every truncation in the sync diff report.
- State map (CLOSED in 3A-3 with synthetic data on the demo
  instance — spike report `3a3-states-currencies-spike.md`):
  draft -> draft, posted -> issued, cancel -> void. The map
  itself is the study's provisional map, now verified live
  instead of assumed: a posted move syncs as ``issued``
  regardless of ``payment_state`` (paid, partial and not_paid
  all land as issued — Hasso derives payment status from its
  own Payment + PaymentAllocation, so ``payment_state`` is read
  but intentionally NOT mapped); a cancelled move keeps its
  number when it had one and syncs as ``void``; cancelled drafts
  are unnamed in Odoo 19 (the number is assigned on posting),
  so they are skipped as unnamed drafts by the 3A-2 rule, not
  voided. An unknown state fails loudly; the sync never guesses
  a status.
- POS state map (3B-1, scan report `3b1-pos-field-scan.md`):
  draft -> draft, paid -> confirmed, done -> fulfilled,
  cancel -> cancelled — verified live with synthetic orders on
  the demo instance. There is NO ``invoiced`` POS state in
  Odoo 19 (invoicing is ``invoice_status`` + ``is_invoiced``);
  refund orders (``is_refund=True``) are seen, never imported
  (negative header total, negative quantities — they would
  violate Hasso's nonnegative-totals and quantity CHECKs);
  unnamed drafts (name ``'/'``) are skipped like invoice
  drafts; lines with ``qty <= 0`` are skipped (a zero-qty line
  is legal in Odoo and would violate Hasso's quantity CHECK).
  A POS order has no ``amount_untaxed`` header field, so the
  subtotal is derived as the sum of the imported lines'
  ``price_subtotal``; the line description is
  ``full_product_name`` with fallback to the product display
  name (the line ``name`` is only the line number).
- Purchase order map (3B-3, scan report `3b3-purchase-field-scan.md`
  §5): draft / sent / to approve -> draft, purchase + receipt
  pending (or False) -> approved, purchase + partial ->
  partially_received, purchase + full -> received, cancel ->
  cancelled — verified live with synthetic orders. There is NO
  `done` purchase state in Odoo 19. Vendor bills (`in_invoice` /
  `in_refund`) are seen, never imported (Hasso has no vendor-bill
  model; the customer-invoice stream must stay clean); lines with
  `qty <= 0` or a `display_type` are skipped (a zero-qty line is
  legal in Odoo and would violate Hasso's quantity CHECK). A PO
  line's quantities convert to the product's default UoM through
  the 3B-2 UoM resolver; its unit price converts by the inverse
  ratio (`convert_unit_price`) after folding the discount in
  (effective price first) — e.g. 10 Dozens @ 250.50 -> 120 Units @
  20.88. `invoice_status` is read but intentionally NOT mapped.
- Stock map (3B-2, scan report `3b2-stock-field-scan.md`):
  products sync at variant granularity (`product.product` — 146
  variants over 77 templates; templates are never Hasso rows);
  a done `stock.move` becomes a Hasso `StockMovement` with its
  signed quantity in the product's default UoM. Classification
  is usage-first (the stored `location_usage` /
  `location_dest_usage` on the move itself): both internal =
  internal transfer, skipped (net zero — Hasso has no location
  dimension); neither internal = dropship/transit, skipped
  (never touches own stock); inbound = adjustment (inventory) /
  return (origin_returned_move_id set) / receipt; outbound =
  adjustment / return / sale. `picking_code`, `is_in` /
  `is_out` and `to_refund` are never decision inputs. Only
  `quantity` (the done quantity) is synced — `product_uom_qty`
  is demand, not movement. A zero-quantity done move is skipped
  (Hasso's `quantity_delta <> 0` CHECK); a negative quantity
  refuses loudly. Quantities convert through the UoM factor
  ratio (see `convert_uom_quantity`): Hasso always holds the
  product's default UoM. Balances are NOT imported as rows —
  Hasso stock is the signed movement sum, and the sync verifies
  it against live `qty_available` per product (§6 of the scan).
- Money: Odoo floats -> Decimal with ROUND_HALF_UP (2dp money,
  3dp quantity). The invoice ``discount_total`` has no header field
  in Odoo — it is computed from the lines (quantity x unit price x
  discount %) and is informational only: the discount is already
  inside ``price_subtotal``/``amount_untaxed``. The POS
  ``discount_total`` is computed the same way from its lines.
- Dates: Odoo dates ("2026-11-28") become datetimes at midnight
  UTC. (Business-timezone midnight is a later refinement; the
  study records midnight in the business timezone as the target.)
  Odoo datetimes ("2026-11-30 08:30:56", stored UTC) become
  aware UTC datetimes as-is.
- Currency: ``currency_id`` arrives as [id, "USD"] — the name IS
  the ISO code. A missing currency fails loudly; money is never
  synced without its currency.
"""
from __future__ import annotations

import html as html_module
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from html.parser import HTMLParser

#: Hasso field caps the policies must respect (mirrors the models).
CUSTOMER_NAME_CAP = 160
CUSTOMER_ADDRESS_CAP = 500
CUSTOMER_NOTES_CAP = 1000
INVOICE_NOTES_CAP = 2000
LINE_DESCRIPTION_CAP = 300
PRODUCT_NAME_CAP = 160
PRODUCT_DESCRIPTION_CAP = 1000
PRODUCT_SKU_CAP = 80
PRODUCT_UNIT_CAP = 32
#: Employee free-text caps (3B-4): department + job_title share
#: the Hasso 120-char cap (models/people.py).
EMPLOYEE_TEXT_CAP = 120

#: Odoo state -> Hasso Invoice.status map. CLOSED in 3A-3 with
#: synthetic data on the demo instance (spike report
#: ``3a3-states-currencies-spike.md``): draft -> draft (a named
#: draft; unnamed drafts are skipped by the 3A-2 rule — Odoo 19
#: assigns the number only on posting), posted -> issued
#: regardless of payment_state (paid/partial/not_paid/reversed
#: all land as issued; Hasso derives payment status from its own
#: Payment + PaymentAllocation, payment_state is intentionally
#: NOT mapped), cancel -> void (a cancelled move keeps its
#: number when it had one).
INVOICE_STATE_MAP = {"draft": "draft", "posted": "issued", "cancel": "void"}

#: Odoo payment_state values the spike observed live. They are
#: documented here — NOT mapped: Hasso has no payment_state
#: field on Invoice, and a posted move's payment state must
#: never change its Hasso status.
KNOWN_PAYMENT_STATES = frozenset(
    {
        "not_paid",
        "in_payment",
        "paid",
        "partial",
        "reversed",
        "blocked",
    }
)

#: Odoo POS order state -> Hasso CustomerOrder.status map. 3B-1
#: (scan report ``3b1-pos-field-scan.md``): draft -> draft,
#: paid -> confirmed, done -> fulfilled, cancel -> cancelled —
#: verified live on the demo instance with synthetic orders.
#: There is NO ``invoiced`` POS state in Odoo 19: invoicing is
#: tracked by ``invoice_status`` / ``is_invoiced`` instead, so
#: no such value is mapped here. The Hasso CHECK accepts only
#: draft / confirmed / fulfilled / cancelled.
POS_ORDER_STATE_MAP = {
    "draft": "draft",
    "paid": "confirmed",
    "done": "fulfilled",
    "cancel": "cancelled",
}

#: Odoo purchase order state -> Hasso PurchaseOrder.status map.
#: 3B-3 (scan report ``3b3-purchase-field-scan.md`` §5): draft /
#: sent / to approve -> draft (an RFQ in any of its three
#: pre-confirmation states is still not a confirmed order —
#: Hasso has no `sent` / `to approve`); a confirmed order
#: (`purchase`) maps by its `receipt_status` — pending (or
#: False, which live demo orders carry) -> approved, partial ->
#: partially_received, full -> received; cancel -> cancelled.
#: There is NO ``done`` purchase state in Odoo 19, so no such
#: value is mapped here. The Hasso CHECK accepts only draft /
#: approved / partially_received / received / cancelled.
#: ``invoice_status`` is deliberately NOT an input: billing is
#: derived from Hasso's own vendor bills, which are not
#: imported (same rule as `payment_state` on invoices, 3A-3).
PURCHASE_ORDER_STATE_MAP = {
    "draft": "draft",
    "sent": "draft",
    "to approve": "draft",
    "cancel": "cancelled",
}

#: Odoo `purchase.order.receipt_status` values observed live
#: (3B-3 scan §3): pending / partial / full — plus False on
#: confirmed demo orders, which the map treats as pending.
KNOWN_RECEIPT_STATUSES = frozenset({"pending", "partial", "full"})

#: Odoo stock location usages observed live (3B-2 scan §3).
#: The selection is fixed in Odoo 19 — a value outside this set
#: refuses loudly in `classify_stock_move` instead of being
#: guessed at.
KNOWN_LOCATION_USAGES = frozenset(
    {
        "supplier",
        "view",
        "internal",
        "customer",
        "inventory",
        "production",
        "transit",
    }
)


class OdooPolicyError(ValueError):
    """A mapping refusal: unknown state, missing currency, or a
    value that cannot be represented in Hasso. Designed, never a
    silent default."""


class _TextExtractor(HTMLParser):
    """Collects visible text from an HTML fragment."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self._parts.append(data)

    def text(self) -> str:
        return "".join(self._parts)


def strip_html(value: object) -> str:
    """HTML fragment -> plain text: tags removed, entities
    unescaped, whitespace collapsed. ``False``/``None``/empty ->
    empty string."""
    if not value or not isinstance(value, str):
        return ""
    text = _TextExtractor()
    text.feed(value)
    text.close()
    collapsed = " ".join(text.text().split())
    return html_module.unescape(collapsed)


def truncate_text(value: str, cap: int) -> tuple[str, bool]:
    """Hard cut at ``cap`` characters. Returns (value, truncated).
    No ellipsis — the full text still lives in Odoo."""
    if len(value) <= cap:
        return value, False
    return value[:cap], True


def many2one_name(value: object) -> str | None:
    """Odoo many2one [id, "Name"] -> "Name"; ``False`` -> None."""
    if isinstance(value, (list, tuple)) and len(value) == 2:
        return str(value[1]) if value[1] else None
    return None


def many2one_id(value: object) -> int | None:
    """Odoo many2one [id, "Name"] -> id; ``False`` -> None."""
    if isinstance(value, (list, tuple)) and len(value) == 2:
        try:
            return int(value[0])
        except (TypeError, ValueError):
            return None
    return None


def compose_address(row: dict) -> tuple[str | None, bool]:
    """Compose Hasso's single address text from Odoo's split
    fields: street, street2, city, state name, zip, country name —
    in that order, skipping empties. Returns (address, truncated).
    ``None`` when every part is empty."""
    parts: list[str] = []
    for key in ("street", "street2", "city"):
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            parts.append(value.strip())
    state = many2one_name(row.get("state_id"))
    if state:
        parts.append(state)
    zip_code = row.get("zip")
    if isinstance(zip_code, str) and zip_code.strip():
        parts.append(zip_code.strip())
    country = many2one_name(row.get("country_id"))
    if country:
        parts.append(country)
    if not parts:
        return None, False
    return truncate_text(", ".join(parts), CUSTOMER_ADDRESS_CAP)


def map_invoice_state(state: object) -> str:
    """Odoo ``account.move.state`` -> Hasso Invoice.status.

    CLOSED in 3A-3: draft -> draft, posted -> issued, cancel ->
    void — verified live on the demo instance with synthetic
    data; an unknown state raises instead of guessing. The Hasso
    CHECK constraint accepts only ``draft`` / ``issued`` /
    ``void``, so there is no undefined value left. ``payment_state``
    is deliberately NOT an input here (see KNOWN_PAYMENT_STATES):
    a paid, partially paid or reversed posted move is still
    ``issued`` — Hasso tracks payment separately.
    """
    if isinstance(state, str) and state in INVOICE_STATE_MAP:
        return INVOICE_STATE_MAP[state]
    raise OdooPolicyError(
        f"unknown Odoo invoice state '{state}'; refusing to guess a "
        "Hasso status (map closed in 3A-3)"
    )


def map_pos_order_state(state: object) -> str:
    """Odoo ``pos.order.state`` -> Hasso CustomerOrder.status.

    3B-1: draft -> draft, paid -> confirmed, done -> fulfilled,
    cancel -> cancelled — verified live on the demo instance with
    synthetic orders; an unknown state raises instead of guessing.
    The Hasso CHECK accepts only draft / confirmed / fulfilled /
    cancelled. ``is_refund`` is deliberately NOT an input here:
    refund orders are seen, never imported (the sync skips them
    before mapping), so a paid refund never becomes a confirmed
    order.
    """
    if isinstance(state, str) and state in POS_ORDER_STATE_MAP:
        return POS_ORDER_STATE_MAP[state]
    raise OdooPolicyError(
        f"unknown Odoo POS order state '{state}'; refusing to guess "
        "a Hasso status (map verified in 3B-1)"
    )


def map_purchase_order_state(
    state: object, receipt_status: object = None
) -> str:
    """Odoo ``purchase.order.state`` (+ ``receipt_status``) ->
    Hasso PurchaseOrder.status.

    3B-3: draft / sent / to approve -> draft, cancel ->
    cancelled, and a confirmed order (`purchase`) maps by its
    receipt roll-up — pending (or False, which live demo orders
    carry) -> approved, partial -> partially_received, full ->
    received — verified live on the demo instance with synthetic
    orders. An unknown state or receipt status raises instead of
    guessing. The Hasso CHECK accepts only draft / approved /
    partially_received / received / cancelled. ``invoice_status``
    is deliberately NOT an input here (see the map comment above).
    """
    if isinstance(state, str) and state in PURCHASE_ORDER_STATE_MAP:
        return PURCHASE_ORDER_STATE_MAP[state]
    if state == "purchase":
        if receipt_status is None or receipt_status is False:
            # Live demo orders carry False — treated as pending.
            receipt = "pending"
        elif receipt_status in KNOWN_RECEIPT_STATUSES:
            receipt = receipt_status
        else:
            raise OdooPolicyError(
                f"unknown Odoo purchase receipt_status "
                f"{receipt_status!r} on a confirmed order; refusing "
                "to guess a Hasso status (map closed in 3B-3)"
            )
        if receipt == "pending":
            return "approved"
        if receipt == "partial":
            return "partially_received"
        return "received"
    raise OdooPolicyError(
        f"unknown Odoo purchase order state '{state}'; refusing to "
        "guess a Hasso status (map closed in 3B-3)"
    )


def classify_stock_move(row: dict) -> tuple[str, int] | None:
    """Classify one done `stock.move` row into a Hasso movement.

    Returns ``(movement_type, sign)`` with sign +1 (inbound) or
    -1 (outbound), or ``None`` when the move changes nothing
    Hasso can observe and must be skipped + counted. Raises
    `OdooPolicyError` on an unknown location usage — never
    guessed.

    The decision is usage-first (3B-2 scan §4): the stored
    `location_usage` / `location_dest_usage` on the move itself
    decide the direction. `picking_code` is NOT an input (an
    inventory move has `picking_code=False`; a production receipt
    and an internal transfer can share `picking_code='internal'`),
    and `is_in` / `is_out` are NOT inputs either (both are False
    until a move is done). `to_refund` is ignored (True on every
    demo inventory move; it carries no sync meaning).

    - both locations internal -> None (internal transfer, net
      zero — Hasso has no location dimension);
    - neither location internal -> None (dropship / transit —
      never touches own stock);
    - inbound (dest internal) -> adjustment if `is_inventory`,
      return if `origin_returned_move_id` is set, else receipt;
    - outbound (source internal) -> adjustment / return / sale
      by the same rule.
    """
    src_usage = row.get("location_usage")
    dst_usage = row.get("location_dest_usage")
    for usage in (src_usage, dst_usage):
        if usage not in KNOWN_LOCATION_USAGES:
            raise OdooPolicyError(
                f"unknown Odoo stock location usage {usage!r} on "
                f"move {row.get('id')}; refusing to guess a "
                "direction (map closed in 3B-2)"
            )
    src_internal = src_usage == "internal"
    dst_internal = dst_usage == "internal"
    if src_internal == dst_internal:
        # Both internal: an internal transfer (net zero). Neither
        # internal: a move that never touches own stock
        # (supplier -> customer dropship, transit -> transit).
        return None
    if row.get("is_inventory"):
        movement_type = "adjustment"
    elif row.get("origin_returned_move_id"):
        movement_type = "return"
    elif dst_internal:
        movement_type = "receipt"
    else:
        movement_type = "sale"
    return movement_type, 1 if dst_internal else -1


def convert_uom_quantity(
    quantity: object, *, from_factor: object, to_factor: object
) -> Decimal:
    """Convert a quantity between two UoMs of the same family:
    ``qty * factor_from / factor_to`` (3B-2 scan §5 — `factor`
    is the UoM's factor to its family reference: 1 Dozen =
    12 Units, 1 kg = 1000 g). The result is rounded to Hasso's
    3dp quantity cap (ROUND_HALF_UP). A zero or missing factor
    refuses loudly — a conversion with no factor is not a
    conversion. Callers must prove same-family first (the
    `relative_uom_id` chain reaches the same reference UoM);
    this function is pure arithmetic and cannot check that."""
    try:
        factor_from = Decimal(str(from_factor))
        factor_to = Decimal(str(to_factor))
        qty = Decimal(str(quantity))
    except (ArithmeticError, ValueError, TypeError) as exc:
        raise OdooPolicyError(
            "cannot convert quantity "
            f"{quantity!r} with factors {from_factor!r} / "
            f"{to_factor!r}"
        ) from exc
    if factor_from <= 0 or factor_to <= 0:
        raise OdooPolicyError(
            "cannot convert with a non-positive UoM factor "
            f"({from_factor!r} / {to_factor!r})"
        )
    return (qty * factor_from / factor_to).quantize(
        Decimal("0.001"), rounding=ROUND_HALF_UP
    )


def convert_unit_price(
    price: object, *, from_factor: object, to_factor: object
) -> Decimal:
    """Convert a unit price between two UoMs of the same family:
    ``price * factor_to / factor_from`` — the INVERSE ratio of
    `convert_uom_quantity` (3B-3 scan §6: a price per Dozen
    becomes a price per Unit by dividing by 12, because the
    quantity in Units is 12x larger). The result is rounded to
    Hasso's 2dp money cap (ROUND_HALF_UP). A zero or missing
    factor refuses loudly. Callers must prove same-family first
    (the `relative_uom_id` chain); this function is pure
    arithmetic and cannot check that. The caller folds the line
    discount into the price first (effective price =
    ``price_unit * (1 - discount/100)``) — Odoo folds the
    discount into ``price_subtotal``, so the effective price is
    the one consistent with the header total."""
    try:
        factor_from = Decimal(str(from_factor))
        factor_to = Decimal(str(to_factor))
        amount = Decimal(str(price))
    except (ArithmeticError, ValueError, TypeError) as exc:
        raise OdooPolicyError(
            "cannot convert unit price "
            f"{price!r} with factors {from_factor!r} / "
            f"{to_factor!r}"
        ) from exc
    if factor_from <= 0 or factor_to <= 0:
        raise OdooPolicyError(
            "cannot convert a unit price with a non-positive UoM "
            f"factor ({from_factor!r} / {to_factor!r})"
        )
    return (amount * factor_to / factor_from).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


def pos_order_line_description(line: dict) -> str:
    """One POS line's Hasso description: ``full_product_name``
    first (the product display name the POS UI sets), falling back
    to the product many2one display name when it is empty. The
    line ``name`` is only the line number (``'000001'``) and is
    NEVER a description. Returns "" when neither is present;
    truncation at 300 chars happens in the sync mapping."""
    name = line.get("full_product_name")
    if isinstance(name, str) and name.strip():
        return name.strip()
    product_name = many2one_name(line.get("product_id"))
    if product_name:
        return product_name.strip()
    return ""


def currency_code(value: object) -> str:
    """Odoo currency many2one [id, "USD"] -> "USD". The name IS the
    ISO code (study section 3). Missing/invalid -> loud refusal."""
    code = many2one_name(value)
    if code and len(code) == 3:
        return code
    raise OdooPolicyError(
        f"cannot determine a 3-letter currency code from {value!r}; "
        "money is never synced without its currency"
    )


def money_decimal(value: object) -> Decimal:
    """Odoo float -> Decimal(14,2), ROUND_HALF_UP."""
    return Decimal(str(value)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


def quantity_decimal(value: object) -> Decimal:
    """Odoo float quantity -> Decimal(14,3), ROUND_HALF_UP."""
    return Decimal(str(value)).quantize(
        Decimal("0.001"), rounding=ROUND_HALF_UP
    )


def line_discount_amount(
    quantity: object, unit_price: object, discount_pct: object
) -> Decimal:
    """One line's discount amount: quantity x unit price x pct,
    rounded to 2dp. Odoo folds the discount into price_subtotal,
    so this is the informational discount_total component."""
    qty = Decimal(str(quantity))
    price = Decimal(str(unit_price))
    pct = Decimal(str(discount_pct or 0))
    return (qty * price * pct / Decimal(100)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


def odoo_date_to_datetime(value: object) -> datetime | None:
    """Odoo date "2026-11-28" -> midnight UTC datetime.
    ``False``/``None``/empty -> None."""
    if not value or not isinstance(value, str):
        return None
    try:
        parsed = datetime.strptime(value.strip(), "%Y-%m-%d")
    except ValueError as exc:
        raise OdooPolicyError(
            f"cannot parse Odoo date {value!r} as YYYY-MM-DD"
        ) from exc
    return parsed.replace(tzinfo=UTC)


def odoo_datetime_to_datetime(value: object) -> datetime | None:
    """Odoo datetime "2026-11-30 08:30:56" -> aware UTC datetime.
    Odoo stores datetimes in UTC; the string carries no offset,
    so it is taken as UTC as-is. ``False``/``None``/empty ->
    None."""
    if not value or not isinstance(value, str):
        return None
    try:
        parsed = datetime.strptime(value.strip(), "%Y-%m-%d %H:%M:%S")
    except ValueError as exc:
        raise OdooPolicyError(
            f"cannot parse Odoo datetime {value!r} as "
            "YYYY-MM-DD HH:MM:SS"
        ) from exc
    return parsed.replace(tzinfo=UTC)
