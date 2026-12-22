"""Pinned Odoo field contract (Phase 3 task 3A-1).

The contract is the set of fields the Odoo connector relies on,
with the Odoo type each field must have. The source of every entry
is the D4 link study (``d4-odoo-study.md``), whose facts come from
live ``fields_get`` reads on the demo instance — and the types
pinned here were re-verified against that same live instance at
build time. Field names/types are NEVER taken from documentation
of another Odoo version: the study's documented lesson is that
``res.partner.mobile`` was removed outright in Odoo 19, so a client
built on older docs takes a server error on its first read.

The handshake (``app.odoo_client``) compares a live instance's
``fields_get`` against this contract before any data read. Only
pinned fields are checked: a live instance legitimately carries
far more fields than the connector uses (158 on ``res.partner``
alone), so extra live fields are not deviations. A pinned field
that is missing or whose type changed IS a deviation and fails
the connection loudly.

The POS entries (``pos.order`` / ``pos.order.line``) come from the
3B-1 field scan (``3b1-pos-field-scan.md``), whose facts are live
``fields_get`` reads on the demo instance after installing
``point_of_sale`` — same rule as the D4 entries, same date.

The stock entries (``product.product`` / ``stock.move`` /
``uom.uom``) come from the 3B-2 field scan
(``3b2-stock-field-scan.md``) — live ``fields_get`` reads on the
same demo instance after installing ``stock``. Two findings from
that scan shape the contract: ``uom.uom`` has no ``category_id``
and no ``uom_type`` field in Odoo 19 (the UoM family is the
``relative_uom_id`` chain), and ``product.product`` is pinned
without ``reordering_min_qty`` (the API user cannot read it —
it needs the orderpoint model).

The purchase entries (``purchase.order`` /
``purchase.order.line``) come from the 3B-3 field scan
(``3b3-purchase-field-scan.md``) — live ``fields_get`` reads on
the same demo instance after installing ``purchase`` (+
``purchase_stock``). Two findings from that scan shape the
contract: ``purchase.order`` has NO ``done`` state in Odoo 19
(the plan's assumed ``done`` does not exist — the state map is
``draft`` / ``sent`` / ``to approve`` / ``purchase`` /
``cancel`` plus ``receipt_status``), and ``purchase.order``
carries no ``amount_total_signed`` (the unsigned ``amount_total``
is the only money Hasso stores, the 3A-3 rule). Product lines
carry ``display_type = False``, not ``'product'``.

The HR entries (``hr.employee`` / ``hr.version``) come from
the 3B-4 field scan (``3b4-hr-field-scan.md``) — live
``fields_get`` reads on the same demo instance after installing
``hr``. Three findings from that scan shape the contract:
``hr.employee`` carries NO salary field at all (the wage lives
on ``hr.version.wage`` via ``current_version_id``); there is
no ``hr_contract`` addon in Odoo 19 (the contract IS
``hr.version``); and ``wage`` is gated to the HR Manager group,
so the API user needs ``hr.group_hr_manager`` to read it.
"""
from __future__ import annotations

from dataclasses import dataclass

#: Contract identity, recorded in every scan report so a report can
#: be traced to the exact contract it was checked against.
CONTRACT_VERSION = "d4-study-2026-11-30"

#: The server major version this contract was verified against.
EXPECTED_SERVER_MAJOR = 19

#: model -> {field name: expected Odoo field type}. Only the fields
#: the connector reads (the D4 study's mapping tables, sections 2-3)
#: are pinned.
MODEL_CONTRACTS: dict[str, dict[str, str]] = {
    "res.partner": {
        "id": "integer",
        "name": "char",
        "email": "char",
        "phone": "char",
        "street": "char",
        "street2": "char",
        "city": "char",
        "zip": "char",
        "state_id": "many2one",
        "country_id": "many2one",
        "comment": "html",
        "active": "boolean",
        "vat": "char",
        "company_id": "many2one",
        "parent_id": "many2one",
        "child_ids": "one2many",
        "type": "selection",
        "ref": "char",
        "customer_rank": "integer",
        "supplier_rank": "integer",
        "is_company": "boolean",
        "company_type": "selection",
        "create_date": "datetime",
        "write_date": "datetime",
    },
    "account.move": {
        "id": "integer",
        "name": "char",
        "move_type": "selection",
        "state": "selection",
        "payment_state": "selection",
        "partner_id": "many2one",
        "invoice_date": "date",
        "invoice_date_due": "date",
        "currency_id": "many2one",
        "amount_untaxed": "monetary",
        "amount_tax": "monetary",
        "amount_total": "monetary",
        "amount_untaxed_signed": "monetary",
        "amount_tax_signed": "monetary",
        "amount_total_signed": "monetary",
        "amount_residual": "monetary",
        "narration": "html",
        "invoice_origin": "char",
        "ref": "char",
        "company_id": "many2one",
        "invoice_line_ids": "one2many",
        "reversed_entry_id": "many2one",
        "create_date": "datetime",
        "write_date": "datetime",
    },
    "account.move.line": {
        "id": "integer",
        "name": "char",
        "product_id": "many2one",
        "quantity": "float",
        "price_unit": "float",
        "price_subtotal": "monetary",
        "price_total": "monetary",
        "discount": "float",
        "tax_ids": "many2many",
        "display_type": "selection",
        "move_id": "many2one",
    },
    # POS orders (3B-1 scan, `3b1-pos-field-scan.md` — live fields_get
    # after installing point_of_sale on the demo instance, Odoo 19):
    # 84 live fields on pos.order, 41 on pos.order.line; only the
    # fields the sync reads are pinned. `lines` is the one2many the
    # sync reads for the batched line fetch (the invoice pattern).
    "pos.order": {
        "id": "integer",
        "name": "char",
        "state": "selection",
        "date_order": "datetime",
        "partner_id": "many2one",
        "company_id": "many2one",
        "currency_id": "many2one",
        "session_id": "many2one",
        "config_id": "many2one",
        "amount_tax": "monetary",
        "amount_total": "monetary",
        "amount_paid": "monetary",
        "amount_return": "monetary",
        "is_refund": "boolean",
        "invoice_status": "selection",
        "is_invoiced": "boolean",
        "account_move": "many2one",
        "to_invoice": "boolean",
        "pos_reference": "char",
        "write_date": "datetime",
        "lines": "one2many",
    },
    "pos.order.line": {
        "id": "integer",
        "order_id": "many2one",
        "name": "char",
        "full_product_name": "char",
        "product_id": "many2one",
        "qty": "float",
        "price_unit": "float",
        "discount": "float",
        "price_subtotal": "monetary",
        "price_subtotal_incl": "monetary",
        "company_id": "many2one",
        "write_date": "datetime",
    },
    # Stock (3B-2 scan, `3b2-stock-field-scan.md` — live fields_get
    # on the demo instance, Odoo 19): 154 live fields on
    # product.product, 95 on stock.move, 20 on uom.uom; only the
    # fields the sync reads are pinned. `qty_available` is the
    # computed on-hand the balance check verifies against;
    # `stock.quant` is NOT pinned — the sync never reads quants
    # (balances are derived from synced moves and verified against
    # `qty_available`, scan §6). `reordering_min_qty` is
    # deliberately NOT pinned: the API user cannot read it (the
    # field reads the orderpoint model, which needs the
    # Inventory/User group — Fault 4, scan §4).
    "product.product": {
        "id": "integer",
        "name": "char",
        "default_code": "char",
        "is_storable": "boolean",
        "uom_id": "many2one",
        "list_price": "float",
        "description_sale": "text",
        "active": "boolean",
        "company_id": "many2one",
        "qty_available": "float",
        "write_date": "datetime",
    },
    "stock.move": {
        "id": "integer",
        "product_id": "many2one",
        "product_uom": "many2one",
        "quantity": "float",
        "state": "selection",
        "date": "datetime",
        "location_usage": "selection",
        "location_dest_usage": "selection",
        "picking_code": "selection",
        "is_inventory": "boolean",
        "origin_returned_move_id": "many2one",
        "company_id": "many2one",
        "write_date": "datetime",
    },
    # uom.uom: only the fields the UoM resolver reads. Odoo 19 has
    # no `category_id` and no `uom_type` on this model (verified
    # in fields_get) — the family is the `relative_uom_id` chain.
    "uom.uom": {
        "id": "integer",
        "name": "char",
        "factor": "float",
        "relative_factor": "float",
        "relative_uom_id": "many2one",
    },
    # Purchase orders (3B-3 scan, `3b3-purchase-field-scan.md` —
    # live fields_get after installing purchase on the demo
    # instance, Odoo 19): 85 live fields on purchase.order, 60
    # on purchase.order.line; only the fields the sync reads are
    # pinned. `order_line` is the one2many the sync reads for the
    # batched line fetch (the invoice pattern). `invoice_status`
    # is pinned because the sync reads it — it is intentionally
    # NOT mapped (billing is derived from Hasso's own vendor
    # bills, which are not imported). `receipt_status` drives
    # the received / partially_received Hasso statuses; it is
    # False on some confirmed demo orders and the map treats
    # False as pending (scan §5).
    "purchase.order": {
        "id": "integer",
        "name": "char",
        "state": "selection",
        "receipt_status": "selection",
        "invoice_status": "selection",
        "date_order": "datetime",
        "partner_id": "many2one",
        "currency_id": "many2one",
        "amount_total": "monetary",
        "order_line": "one2many",
        "company_id": "many2one",
        "write_date": "datetime",
    },
    "purchase.order.line": {
        "id": "integer",
        "order_id": "many2one",
        "product_id": "many2one",
        "display_type": "selection",
        "product_qty": "float",
        "qty_received": "float",
        "price_unit": "float",
        "discount": "float",
        "product_uom_id": "many2one",
    },
    # Employees (3B-4 scan, `3b4-hr-field-scan.md` — live
    # fields_get after installing hr on the demo instance,
    # Odoo 19): 72 live fields on hr.employee, 77 on
    # hr.version; only the fields the sync reads are pinned.
    # `current_version_id` is the employee's current contract
    # version — the wage is read from that version row, never
    # from the employee row (hr.employee has no salary field).
    # `currency_id` on the version is pinned because the sync
    # reads it — it is intentionally NOT mapped (Employee
    # carries no salary currency; the wage syncs as the number
    # it is). `hr.job` / `hr.department` are NOT pinned: the
    # sync reads job/department names only through the
    # employee row's many2one display names.
    # `job_id` is pinned only as the `job_title` fallback (the
    # stored `job_title` char is empty on some demo rows).
    "hr.employee": {
        "id": "integer",
        "name": "char",
        "work_email": "char",
        "work_phone": "char",
        "mobile_phone": "char",
        "department_id": "many2one",
        "job_id": "many2one",
        "job_title": "char",
        "active": "boolean",
        "current_version_id": "many2one",
        "write_date": "datetime",
    },
    "hr.version": {
        "id": "integer",
        "employee_id": "many2one",
        "wage": "monetary",
        "currency_id": "many2one",
        "write_date": "datetime",
    },
}


@dataclass(frozen=True)
class ContractDeviation:
    """One way a live instance differs from the pinned contract."""

    model: str
    field: str
    kind: str  # "missing" | "type_mismatch" | "server_version"
    expected: str
    actual: str

    def as_dict(self) -> dict[str, str]:
        return {
            "model": self.model,
            "field": self.field,
            "kind": self.kind,
            "expected": self.expected,
            "actual": self.actual,
        }

    def describe(self) -> str:
        return (
            f"{self.model}.{self.field}: {self.kind} "
            f"(expected {self.expected}, got {self.actual})"
        )


def compare_fields_get(
    model: str,
    live_fields: dict[str, dict[str, object]],
    *,
    contract: dict[str, dict[str, str]] | None = None,
) -> list[ContractDeviation]:
    """Compare one model's live ``fields_get`` result to the contract.

    ``live_fields`` is the raw ``fields_get`` mapping (field name ->
    attribute dict). Only the field's ``type`` attribute is checked.
    """
    pinned = (contract if contract is not None else MODEL_CONTRACTS).get(
        model, {}
    )
    deviations: list[ContractDeviation] = []
    for field, expected_type in pinned.items():
        live = live_fields.get(field)
        if live is None:
            deviations.append(
                ContractDeviation(
                    model=model,
                    field=field,
                    kind="missing",
                    expected=expected_type,
                    actual="absent",
                )
            )
        elif live.get("type") != expected_type:
            deviations.append(
                ContractDeviation(
                    model=model,
                    field=field,
                    kind="type_mismatch",
                    expected=expected_type,
                    actual=str(live.get("type")),
                )
            )
    return deviations


def server_version_deviation(server_version: str) -> ContractDeviation | None:
    """A deviation when the server major version is not the one the
    contract was verified against (or cannot be parsed at all)."""
    major_text = (server_version or "").split(".", 1)[0]
    try:
        major = int(major_text)
    except ValueError:
        major = -1
    if major == EXPECTED_SERVER_MAJOR:
        return None
    return ContractDeviation(
        model="(server)",
        field="server_version",
        kind="server_version",
        expected=f"major {EXPECTED_SERVER_MAJOR}",
        actual=server_version or "unparseable",
    )
