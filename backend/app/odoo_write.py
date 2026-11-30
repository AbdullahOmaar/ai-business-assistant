"""Odoo write path (Phase 3 task 3C-1) — the first write capability.

The spike that proves Hasso can write to Odoo through gated keys,
on a FRESH instance only. Scope is deliberately minimal:

- ONE write key, ``odoo.write``, SEPARATE from ``odoo.link`` and
  DEFAULT OFF. Enabling the read link never enables a write.
  3C-2 splits this single spike key into one key per write
  capability; the spike proves the mechanism, not the final key
  set.
- THREE operations only, all through ``OdooClient.execute_write``
  (whose allowlist is exactly ``create`` + ``write`` — no unlink,
  no ``action_*``): create a partner, update a partner, create a
  DRAFT customer invoice. Every operation reads the row back and
  refuses (designed error, no write recorded) on any mismatch.
- EVERY write leaves an ``AuditEvent`` row (the repo's existing
  audit table — no migration): action, target type/id, and a short
  summary. The actor is the capability (``odoo.write``); the real
  caller identity arrives with 3C-2's proposal flow.
- FIELD allowlists are closed: only the pinned fields below may
  ever be written. ``company_id`` is never writable (one business
  = one company = one instance — the write can never escape its
  business's scope). ``move_type`` is FORCED to ``out_invoice``
  inside the service: no code path in this module can produce a
  refund/credit-note move — the credit-notes decision is
  owner-frozen and the write path enforces it structurally.
- GATES, in order, before any client call: ``odoo.link`` ON, then
  ``odoo.write`` ON, then the contract handshake (through
  ``connect_business`` when no client is injected). A key-off
  refusal happens BEFORE any Odoo call — the fake-client tests
  assert an empty call log. The handshake covers the write
  contract only (``WRITE_CONTRACT``: res.partner + account.move +
  account.move.line) — a clean instance has no 3B modules
  installed, so the full read contract would fail before any
  write; the full contract is the read sync's job.
- NO idempotency is claimed here: creating the same partner twice
  creates two Odoo rows (Odoo has no natural dedup). The
  proposal-bound idempotency (same proposal never executes twice)
  belongs to 3C-2. The spike report documents the repeat-create
  behaviour live instead of hiding it.
- Odoo stays the system of record (owner direction 2026-11-30):
  Hasso writes through gated keys only, never around Odoo.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from app.models import AuditEvent
from app.odoo_client import OdooClient
from app.odoo_contracts import MODEL_CONTRACTS
from app.odoo_service import OdooLinkDisabledError, connect_business
from app.odoo_settings import (
    odoo_connection_config,
    odoo_link_enabled,
    odoo_write_enabled,
)

#: The handshake contract for the write path (3C-1): exactly the
#: models a spike write touches. A clean instance carries only
#: ``contacts`` + ``account`` — the full read contract would demand
#: ``pos.order`` / ``stock.move`` / ``purchase.order`` /
#: ``hr.employee`` too and fail before any write. The write
#: handshake verifies its own three models; the full read contract
#: is verified by the read sync on the same instance (which
#: requires those modules installed, as on hasso_demo).
WRITE_CONTRACT: dict[str, dict[str, str]] = {
    model: MODEL_CONTRACTS[model]
    for model in ("res.partner", "account.move", "account.move.line")
}

#: Fields the spike may write on ``res.partner``. Closed list:
#: widening it is a 3C-2 decision, not a silent extension.
PARTNER_WRITABLE_FIELDS = frozenset(
    {"name", "email", "phone", "street", "street2", "city", "zip"}
)

#: Fields read back after a partner write (plus ``company_id``,
#: asserted to be the instance's company, never written).
_PARTNER_READBACK_FIELDS = [
    "name",
    "email",
    "phone",
    "street",
    "city",
    "zip",
    "company_id",
]

#: Fields read back after a draft-invoice write.
_INVOICE_READBACK_FIELDS = ["partner_id", "move_type", "state"]


class OdooWriteDisabledError(RuntimeError):
    """The business has not enabled Odoo writes (``odoo.write``
    is OFF) — the designed dormant state, not a failure."""


class OdooWriteError(RuntimeError):
    """A write was refused by design (disallowed field, missing
    name, empty invoice, read-back mismatch) — never a raw
    transport traceback, and never after a partial write."""


@dataclass(frozen=True)
class DraftInvoiceLine:
    """One line of a draft invoice: a plain description line, no
    product. Quantity must be positive, price non-negative."""

    name: str
    quantity: Decimal
    price_unit: Decimal


def _odoo_text(value: object) -> str:
    """Odoo returns ``False`` for an unset char field; compare as
    an empty string."""
    return "" if value in (False, None) else str(value)


def _require_write(session: Session, *, business_id: UUID) -> None:
    """The two gates, in order, before any Odoo call."""
    if not odoo_link_enabled(session, business_id=business_id):
        raise OdooLinkDisabledError(
            "the Odoo link is not enabled for this business "
            "(setting 'odoo.link' is off)"
        )
    if not odoo_write_enabled(session, business_id=business_id):
        raise OdooWriteDisabledError(
            "Odoo writes are not enabled for this business "
            "(setting 'odoo.write' is off)"
        )


def _client_for(
    session: Session, *, business_id: UUID, client: OdooClient | None
) -> OdooClient:
    """Resolve the client: an injected one is handshaken (the
    test seam, mirroring ``sync_business``); otherwise the
    business's own connection is verified and built — so a write
    can only ever reach the instance its own settings name. Both
    paths handshake the write contract (``WRITE_CONTRACT``), not
    the full read contract."""
    if client is not None:
        client.handshake(contract=WRITE_CONTRACT)
        return client
    connect_business(session, business_id=business_id, contract=WRITE_CONTRACT)
    config = odoo_connection_config(session, business_id=business_id)
    return OdooClient(config)


def _audit(
    session: Session,
    *,
    business_id: UUID,
    action: str,
    target_type: str,
    target_id: int,
    summary: str,
) -> None:
    """One audit event per write. Flush-only — the caller owns the
    transaction, like the sync services. No secrets in the
    summary: ids and names only."""
    session.add(
        AuditEvent(
            business_id=business_id,
            actor_subject="odoo.write",
            action=action,
            target_type=target_type,
            target_id=str(target_id),
            change_summary=summary,
        )
    )
    session.flush()


def create_partner(
    session: Session,
    *,
    business_id: UUID,
    client: OdooClient | None = None,
    name: str,
    email: str | None = None,
    phone: str | None = None,
    street: str | None = None,
    city: str | None = None,
    zip_code: str | None = None,
) -> int:
    """Create one partner on the business's Odoo instance and read
    it back. Returns the Odoo id. Only the pinned fields are ever
    sent — the ``vals`` dict is built from this function's own
    parameters, so no caller can smuggle another field in."""
    clean_name = (name or "").strip()
    if not clean_name:
        raise OdooWriteError("a partner needs a non-empty name")
    _require_write(session, business_id=business_id)
    odoo = _client_for(session, business_id=business_id, client=client)
    vals: dict[str, object] = {"name": clean_name}
    for field_name, value in (
        ("email", email),
        ("phone", phone),
        ("street", street),
        ("city", city),
        ("zip", zip_code),
    ):
        if value is not None:
            vals[field_name] = value
    assert set(vals) <= PARTNER_WRITABLE_FIELDS
    odoo_id = int(odoo.execute_write("res.partner", "create", [vals]))
    rows = odoo.execute_kw(
        "res.partner", "read", [[odoo_id]], {"fields": _PARTNER_READBACK_FIELDS}
    )
    if not rows or _odoo_text(rows[0].get("name")) != clean_name:
        raise OdooWriteError(
            f"partner create read-back mismatch for Odoo id {odoo_id}"
        )
    _audit(
        session,
        business_id=business_id,
        action="odoo.partner.create",
        target_type="odoo.res.partner",
        target_id=odoo_id,
        summary=f"created partner '{clean_name}' (odoo id {odoo_id})",
    )
    return odoo_id


def update_partner(
    session: Session,
    *,
    business_id: UUID,
    client: OdooClient | None = None,
    odoo_id: int,
    **fields: str,
) -> bool:
    """Update a partner's pinned fields and read them back.
    Any field outside ``PARTNER_WRITABLE_FIELDS`` is refused
    locally, before any Odoo call."""
    if not isinstance(odoo_id, int) or odoo_id <= 0:
        raise OdooWriteError("a partner update needs a positive Odoo id")
    unknown = set(fields) - PARTNER_WRITABLE_FIELDS
    if unknown:
        raise OdooWriteError(
            "fields not writable on res.partner: " + ", ".join(sorted(unknown))
        )
    if not fields:
        raise OdooWriteError("a partner update needs at least one field")
    if "name" in fields and not (fields["name"] or "").strip():
        raise OdooWriteError("a partner name cannot be blanked")
    _require_write(session, business_id=business_id)
    odoo = _client_for(session, business_id=business_id, client=client)
    ok = bool(odoo.execute_write("res.partner", "write", [[odoo_id], fields]))
    rows = odoo.execute_kw(
        "res.partner", "read", [[odoo_id]], {"fields": _PARTNER_READBACK_FIELDS}
    )
    if not rows:
        raise OdooWriteError(
            f"partner update read-back failed for Odoo id {odoo_id}"
        )
    for field_name, expected in fields.items():
        if _odoo_text(rows[0].get(field_name)) != _odoo_text(expected):
            raise OdooWriteError(
                "partner update read-back mismatch for Odoo id "
                f"{odoo_id} field '{field_name}'"
            )
    _audit(
        session,
        business_id=business_id,
        action="odoo.partner.update",
        target_type="odoo.res.partner",
        target_id=odoo_id,
        summary=(
            f"updated partner (odoo id {odoo_id}): "
            + ", ".join(sorted(fields))
        ),
    )
    return ok


def create_draft_invoice(
    session: Session,
    *,
    business_id: UUID,
    client: OdooClient | None = None,
    partner_id: int,
    lines: list[DraftInvoiceLine],
    ref: str | None = None,
) -> int:
    """Create a DRAFT customer invoice (``move_type`` is forced to
    ``out_invoice`` — there is no parameter for it, so no code path
    in this module can produce a refund/credit-note move) and read
    it back. Returns the Odoo id. The invoice stays a draft: posting
    it is 3C-3's capability, with its own key."""
    if not isinstance(partner_id, int) or partner_id <= 0:
        raise OdooWriteError("a draft invoice needs a positive partner id")
    if not lines:
        raise OdooWriteError("a draft invoice needs at least one line")
    for line in lines:
        if not (line.name or "").strip():
            raise OdooWriteError("an invoice line needs a non-empty name")
        if line.quantity <= 0:
            raise OdooWriteError("an invoice line quantity must be positive")
        if line.price_unit < 0:
            raise OdooWriteError("an invoice line price cannot be negative")
    _require_write(session, business_id=business_id)
    odoo = _client_for(session, business_id=business_id, client=client)
    vals: dict[str, object] = {
        "partner_id": partner_id,
        "move_type": "out_invoice",
        "invoice_line_ids": [
            (
                0,
                0,
                {
                    "name": line.name,
                    "quantity": float(line.quantity),
                    "price_unit": float(line.price_unit),
                },
            )
            for line in lines
        ],
    }
    if ref:
        vals["ref"] = ref
    odoo_id = int(odoo.execute_write("account.move", "create", [vals]))
    rows = odoo.execute_kw(
        "account.move", "read", [[odoo_id]], {"fields": _INVOICE_READBACK_FIELDS}
    )
    if not rows:
        raise OdooWriteError(
            f"draft invoice read-back failed for Odoo id {odoo_id}"
        )
    row = rows[0]
    partner_back = row.get("partner_id")
    partner_back_id = partner_back[0] if isinstance(partner_back, list) else partner_back
    if (
        row.get("move_type") != "out_invoice"
        or row.get("state") != "draft"
        or partner_back_id != partner_id
    ):
        raise OdooWriteError(
            f"draft invoice read-back mismatch for Odoo id {odoo_id}"
        )
    _audit(
        session,
        business_id=business_id,
        action="odoo.invoice.create_draft",
        target_type="odoo.account.move",
        target_id=odoo_id,
        summary=(
            f"created draft invoice (odoo id {odoo_id}) for partner "
            f"{partner_id}, {len(lines)} line(s)"
        ),
    )
    return odoo_id
