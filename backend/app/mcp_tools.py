"""MCP read tools over the Odoo connector (Phase 2 task D4).

The tool handlers: pure reads against ONE business's Odoo
connection (the client is built + handshaken by
``app.mcp_server``; tenant scoping is the connection itself — one
Odoo company = one Hasso business, and no tool argument can name
another business). Every read goes through the pinned field
contract (``app.odoo_contracts``): explicit field lists,
``order="id"``, and domains built server-side from typed,
allowlisted arguments — never a free-form domain from the caller.

Display shaping reuses the sync's policies (``app.odoo_policies``):
composed addresses, HTML-stripped notes, the closed invoice state
map, float -> Decimal money conversion. These tools create NO
Hasso records of any kind.

Credit notes — BINDING DECISION (manager, 2026-11-30 ~15:14,
alternative (ب) of the Phase 3 plan's decision point): an Odoo
``out_refund`` is surfaced as an EXTERNAL DISPLAY document with
its SIGNED amounts (``amount_*_signed`` — the unsigned fields
carry positive values on refunds, the study's proven trap). It is
never turned into a Hasso ``CreditNote`` row and never presented
as a native Hasso document. A single invoice's own amounts come
from the UNSIGNED fields (the 3A-3 rule: one document, one
currency); combined-stream totals use the signed fields only
(``app.odoo_money``), so net revenue is revenue minus returns.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from app.odoo_client import OdooClient
from app.odoo_contracts import MODEL_CONTRACTS
from app.odoo_money import net_customer_total_signed, partition_customer_moves
from app.odoo_policies import (
    compose_address,
    currency_code,
    many2one_id,
    many2one_name,
    map_invoice_state,
    money_decimal,
    quantity_decimal,
    strip_html,
    truncate_text,
)

#: Page size for full-stream reads (the totals tool) — the study's
#: count-then-read pattern at the sync's page size.
_PAGE_SIZE = 100

#: Caller-facing pagination bounds for the list tools.
_DEFAULT_LIMIT = 25
_MAX_LIMIT = 100

_MOVE_DOMAIN_BASE: list = [("move_type", "in", ["out_invoice", "out_refund"])]
_CUSTOMER_DOMAIN_BASE: list = [("customer_rank", ">", 0), ("parent_id", "=", False)]

_KINDS = ("all", "invoice", "credit_note")
_STATES = ("draft", "posted", "cancel")


class McpToolError(ValueError):
    """A designed tool-level refusal: bad arguments or a record
    that does not exist on this business's connection. Surfaced to
    the MCP caller as an isError result — never a traceback."""


# -- argument validation (strict: unknown keys are refused) -------


def _check_keys(arguments: dict, allowed: set[str], tool: str) -> None:
    unknown = sorted(set(arguments) - allowed)
    if unknown:
        raise McpToolError(
            f"{tool}: unknown argument(s): {', '.join(unknown)}"
        )


def _int_arg(arguments: dict, key: str, *, tool: str, minimum: int,
             maximum: int | None = None, default: int | None = None) -> int:
    value = arguments.get(key, default)
    if value is None or isinstance(value, bool) or not isinstance(value, int):
        raise McpToolError(f"{tool}: argument '{key}' must be an integer")
    if value < minimum or (maximum is not None and value > maximum):
        bounds = f">= {minimum}" if maximum is None else f"between {minimum} and {maximum}"
        raise McpToolError(f"{tool}: argument '{key}' must be {bounds}")
    return value


def _pagination(arguments: dict, tool: str) -> tuple[int, int]:
    limit = _int_arg(arguments, "limit", tool=tool, minimum=1,
                     maximum=_MAX_LIMIT, default=_DEFAULT_LIMIT)
    offset = _int_arg(arguments, "offset", tool=tool, minimum=0, default=0)
    return limit, offset


def _date_arg(arguments: dict, key: str, *, tool: str) -> str | None:
    value = arguments.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise McpToolError(f"{tool}: argument '{key}' must be a YYYY-MM-DD date")
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError as exc:
        raise McpToolError(
            f"{tool}: argument '{key}' must be a YYYY-MM-DD date"
        ) from exc
    return value


def _search_arg(arguments: dict, *, tool: str) -> str | None:
    value = arguments.get("search")
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise McpToolError(f"{tool}: argument 'search' must be a non-empty string")
    return value.strip()


# -- display shaping -----------------------------------------------


def _customer_view(row: dict) -> dict:
    address, _truncated = compose_address(row)
    notes = strip_html(row.get("comment"))
    return {
        "odoo_id": int(row["id"]),
        "name": (row.get("name") or "").strip(),
        "email": (row.get("email") or "").strip() or None,
        "phone": (row.get("phone") or "").strip() or None,
        "address": address,
        "notes": notes or None,
        "is_active": bool(row.get("active", True)),
        "customer_rank": row.get("customer_rank"),
        "source": "odoo",
    }


def _document_view(row: dict) -> dict:
    """One account.move row as an MCP document. Invoices carry
    their UNSIGNED amounts (their own currency — the 3A-3 rule);
    credit notes are external display documents carrying their
    SIGNED amounts (decision (ب)) and are flagged as such."""
    is_refund = row.get("move_type") == "out_refund"
    if is_refund:
        subtotal = money_decimal(row.get("amount_untaxed_signed"))
        tax_total = money_decimal(row.get("amount_tax_signed"))
        total = money_decimal(row.get("amount_total_signed"))
        residual = None  # no signed residual is pinned in the contract
    else:
        subtotal = money_decimal(row.get("amount_untaxed"))
        tax_total = money_decimal(row.get("amount_tax"))
        total = money_decimal(row.get("amount_total"))
        residual = str(money_decimal(row.get("amount_residual")))
    notes = strip_html(row.get("narration"))
    return {
        "odoo_id": int(row["id"]),
        "number": (row.get("name") or "").strip(),
        "kind": "credit_note" if is_refund else "invoice",
        "source": "odoo",
        # A credit note is an Odoo document displayed by Hasso,
        # never a native Hasso CreditNote (decision (ب)).
        "external_display": is_refund,
        "status": map_invoice_state(row.get("state")),
        # Read for display, intentionally NOT mapped (3A-3): Hasso
        # derives payment status from its own payments.
        "payment_state": row.get("payment_state") or None,
        "customer": {
            "odoo_id": many2one_id(row.get("partner_id")),
            "name": many2one_name(row.get("partner_id")),
        },
        "currency": currency_code(row.get("currency_id")),
        "issue_date": row.get("invoice_date") or None,
        "due_date": row.get("invoice_date_due") or None,
        "subtotal": str(subtotal),
        "tax_total": str(tax_total),
        "total": str(total),
        "amount_residual": residual,
        "notes": notes or None,
    }


def _line_view(line: dict) -> dict:
    description, _truncated = truncate_text(
        (line.get("name") or "").strip(), 300
    )
    return {
        "odoo_id": int(line["id"]),
        "description": description,
        "product": {
            "odoo_id": many2one_id(line.get("product_id")),
            "name": many2one_name(line.get("product_id")),
        },
        "quantity": str(quantity_decimal(line.get("quantity"))),
        "unit_price": str(money_decimal(line.get("price_unit"))),
        "line_total": str(money_decimal(line.get("price_total"))),
    }


# -- reads ----------------------------------------------------------


def _read_page(client: OdooClient, *, model: str, domain: list,
               fields: list[str], limit: int, offset: int) -> list[dict]:
    return client.execute_kw(
        model,
        "search_read",
        [domain],
        {"fields": fields, "order": "id", "limit": limit, "offset": offset},
    )


def _read_all(client: OdooClient, *, model: str, domain: list,
              fields: list[str]) -> list[dict]:
    rows: list[dict] = []
    offset = 0
    while True:
        page = _read_page(
            client, model=model, domain=domain, fields=fields,
            limit=_PAGE_SIZE, offset=offset,
        )
        rows.extend(page)
        if len(page) < _PAGE_SIZE:
            return rows
        offset += _PAGE_SIZE


def _count(client: OdooClient, *, model: str, domain: list) -> int:
    return int(client.execute_kw(model, "search_count", [domain], {}))


# -- the tools --------------------------------------------------------


def list_customers(client: OdooClient, arguments: dict) -> dict:
    """Top-level customers of the connected Odoo company
    (``customer_rank > 0``, no parent — child contacts fold under
    their parent, the sync's policy). Optional substring search
    over name/email."""
    tool = "customers.list"
    _check_keys(arguments, {"search", "limit", "offset"}, tool)
    limit, offset = _pagination(arguments, tool)
    domain = list(_CUSTOMER_DOMAIN_BASE)
    search = _search_arg(arguments, tool=tool)
    if search:
        domain += ["|", ("name", "ilike", search), ("email", "ilike", search)]
    total = _count(client, model="res.partner", domain=domain)
    rows = _read_page(
        client, model="res.partner", domain=domain,
        fields=list(MODEL_CONTRACTS["res.partner"].keys()),
        limit=limit, offset=offset,
    )
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "customers": [_customer_view(row) for row in rows],
    }


def get_customer(client: OdooClient, arguments: dict) -> dict:
    """One customer by its Odoo id, on this connection only."""
    tool = "customers.get"
    _check_keys(arguments, {"customer_id"}, tool)
    customer_id = _int_arg(arguments, "customer_id", tool=tool, minimum=1)
    domain = list(_CUSTOMER_DOMAIN_BASE) + [("id", "=", customer_id)]
    rows = _read_page(
        client, model="res.partner", domain=domain,
        fields=list(MODEL_CONTRACTS["res.partner"].keys()),
        limit=1, offset=0,
    )
    if not rows:
        raise McpToolError(
            f"{tool}: no customer with Odoo id {customer_id} on this connection"
        )
    return {"customer": _customer_view(rows[0])}


def _move_domain(arguments: dict, tool: str) -> list:
    domain = list(_MOVE_DOMAIN_BASE)
    kind = arguments.get("kind", "all")
    if kind not in _KINDS:
        raise McpToolError(
            f"{tool}: argument 'kind' must be one of {', '.join(_KINDS)}"
        )
    if kind == "invoice":
        domain = [("move_type", "=", "out_invoice")]
    elif kind == "credit_note":
        domain = [("move_type", "=", "out_refund")]
    state = arguments.get("state")
    if state is not None:
        if state not in _STATES:
            raise McpToolError(
                f"{tool}: argument 'state' must be one of {', '.join(_STATES)}"
            )
        domain.append(("state", "=", state))
    customer_id = arguments.get("customer_id")
    if customer_id is not None:
        customer_id = _int_arg(arguments, "customer_id", tool=tool, minimum=1)
        domain.append(("partner_id", "=", customer_id))
    date_from = _date_arg(arguments, "date_from", tool=tool)
    if date_from:
        domain.append(("invoice_date", ">=", date_from))
    date_to = _date_arg(arguments, "date_to", tool=tool)
    if date_to:
        domain.append(("invoice_date", "<=", date_to))
    return domain


def list_invoices(client: OdooClient, arguments: dict) -> dict:
    """Customer documents (invoices + credit notes) of the
    connected company. Credit notes are external display documents
    with signed amounts (decision (ب)) — see ``_document_view``."""
    tool = "invoices.list"
    _check_keys(
        arguments,
        {"kind", "state", "customer_id", "date_from", "date_to", "limit", "offset"},
        tool,
    )
    limit, offset = _pagination(arguments, tool)
    domain = _move_domain(arguments, tool)
    total = _count(client, model="account.move", domain=domain)
    rows = _read_page(
        client, model="account.move", domain=domain,
        fields=list(MODEL_CONTRACTS["account.move"].keys()),
        limit=limit, offset=offset,
    )
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "documents": [_document_view(row) for row in rows],
    }


def get_invoice(client: OdooClient, arguments: dict) -> dict:
    """One customer document (invoice or credit note) with its
    product lines. Section/note lines are display furniture, not
    products — filtered out exactly like the sync filters them."""
    tool = "invoices.get"
    _check_keys(arguments, {"invoice_id"}, tool)
    invoice_id = _int_arg(arguments, "invoice_id", tool=tool, minimum=1)
    domain = list(_MOVE_DOMAIN_BASE) + [("id", "=", invoice_id)]
    rows = _read_page(
        client, model="account.move", domain=domain,
        fields=list(MODEL_CONTRACTS["account.move"].keys()),
        limit=1, offset=0,
    )
    if not rows:
        raise McpToolError(
            f"{tool}: no customer document with Odoo id {invoice_id} "
            "on this connection"
        )
    row = rows[0]
    line_ids = row.get("invoice_line_ids") or []
    lines: list[dict] = []
    if line_ids:
        raw_lines = client.execute_kw(
            "account.move.line",
            "read",
            [list(line_ids)],
            {"fields": list(MODEL_CONTRACTS["account.move.line"].keys())},
        )
        lines = [
            _line_view(line)
            for line in raw_lines
            if line.get("display_type") == "product"
        ]
    document = _document_view(row)
    document["lines"] = lines
    return {"document": document}


def invoice_totals(client: OdooClient, arguments: dict) -> dict:
    """Money totals over the customer stream, per currency.

    Invoice totals sum the UNSIGNED ``amount_total`` (each
    invoice in its own currency — the 3A-3 rule). Credit-note
    totals and the net use the SIGNED fields only
    (``app.odoo_money``): refunds enter negative, so ``net_total``
    is revenue minus returns — the naive unsigned sum would
    double-count returns as revenue (the study's proven trap)."""
    tool = "invoices.totals"
    _check_keys(arguments, {"date_from", "date_to"}, tool)
    domain = _move_domain({**arguments, "kind": "all"}, tool)
    rows = _read_all(
        client, model="account.move", domain=domain,
        fields=list(MODEL_CONTRACTS["account.move"].keys()),
    )
    by_currency: dict[str, list[dict]] = {}
    for row in rows:
        by_currency.setdefault(currency_code(row.get("currency_id")), []).append(row)
    currencies: list[dict] = []
    for code in sorted(by_currency):
        group = by_currency[code]
        invoices, refunds = partition_customer_moves(group)
        invoices_total = sum(
            (money_decimal(row.get("amount_total")) for row in invoices),
            Decimal(0),
        )
        refunds_signed = sum(
            (Decimal(str(row.get("amount_total_signed"))) for row in refunds),
            Decimal(0),
        )
        currencies.append(
            {
                "currency": code,
                "invoice_count": len(invoices),
                "credit_note_count": len(refunds),
                "invoices_total": str(invoices_total.quantize(Decimal("0.01"))),
                "credit_notes_total": str(
                    refunds_signed.quantize(Decimal("0.01"))
                ),
                "net_total": str(
                    net_customer_total_signed(group).quantize(Decimal("0.01"))
                ),
            }
        )
    return {
        "currencies": currencies,
        # Machine-readable honesty: credit notes are external Odoo
        # documents displayed with signed amounts (decision (ب)),
        # not Hasso CreditNote records.
        "credit_notes_external_display": True,
    }
