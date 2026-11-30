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
