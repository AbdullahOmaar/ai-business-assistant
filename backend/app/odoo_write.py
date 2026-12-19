"""Odoo write path (Phase 3 tasks 3C-1 + 3C-2 + 3C-3) — gated writes
behind B6.

3C-1 proved Hasso can write to Odoo through gated keys on a FRESH
instance only. 3C-2 turns the spike into the governed write path:

- ONE key per write capability, each DEFAULT OFF and separate
  from ``odoo.link`` and from each other: ``odoo.write.partner.create``,
  ``odoo.write.partner.update``, ``odoo.write.invoice.create``.
  The single 3C-1 spike key ``odoo.write`` is retired — a business
  that only has it set enables NO write. Enabling the read link
  never enables a write, and enabling one capability never enables
  another.
- 3C-3 adds three more capabilities on the SAME pattern, each
  with its own key: invoice posting (``odoo.invoice.post`` —
  ``action_post`` on a draft invoice, explicitly OUTSIDE 3C-2's
  allowlist), purchase-order create (``odoo.purchase.create``)
  and stock-move create (``odoo.stock.move.create``). A POS-order
  write is NOT in this module: it needs an open cash-register
  session plus a payment step, so it is out of scope with its
  evidence in the 3C-3 spike report, not silently skipped.
- B6 confirmation (the Phase 2 pattern from ``app.assistant_execution``,
  mirrored here for Odoo writes): every write is a PROPOSAL bound
  to its exact payload, then a SECOND APPROVAL by a business OWNER
  who is not the requester, then execution. A write without a
  recorded proposal + second approval is refused before any Odoo
  call. The approval binds to the proposal's payload hash, so a
  tampered or re-issued payload can never ride an old approval.
  Proposals expire 5 minutes after creation (the assistant B6
  owner decision 2026-11-25); expiry is derived on read.
- IDEMPOTENCY: executing an already-executed proposal returns the
  recorded Odoo id without any Odoo call — the same proposal never
  writes twice. A repeat create with the same payload but a NEW
  proposal is a new write (Odoo has no natural dedup); callers
  dedup by reusing the proposal, not by re-proposing.
- CONFLICT DETECTION: a partner-update proposal carries the row's
  ``write_date`` as of proposal time. Execution re-reads it; if the
  row changed in Odoo since the proposal, the write is refused with
  a designed error and the approval is NOT burned — the caller
  re-proposes with the fresh ``write_date``.
- SIX operations, all through the proposal flow. Three ride
  ``OdooClient.execute_write`` (whose allowlist is exactly
  ``create`` + ``write`` — no unlink, no ``action_*``): create a
  partner, update a partner, create a DRAFT customer invoice,
  create a DRAFT purchase order, create a stock move (Odoo
  confirms + assigns it on create — it reserves stock; see
  ``_create_stock_move``).
  One rides ``OdooClient.execute_action`` (whose allowlist is
  exactly ``action_post``): post a draft invoice. Every
  operation reads the row back and refuses (designed error, no
  write recorded) on any mismatch. The execution primitives
  (``_create_partner`` etc.) are internal: no write path exists
  outside the proposal flow.
- EVERY executed write leaves an ``AuditEvent`` row (the repo's
  existing audit table — no migration for audit): action, target
  type/id, and a short summary. The actor is the approver — the
  real caller identity 3C-1 promised for 3C-2.
- FIELD allowlists are closed: only the pinned fields below may
  ever be written. ``company_id`` is never writable (one business
  = one company = one instance — the write can never escape its
  business's scope). ``move_type`` is FORCED to ``out_invoice``
  inside the service: no code path in this module can produce a
  refund/credit-note move. Credit notes are read-only display by
  owner decision (ب) 2026-11-30 — external credit-note documents
  are imported for display with signed amounts and never become
  CreditNote rows; the write path enforces that structurally.
- GATES, in order, before any client call: ``odoo.link`` ON, then
  the capability's own key ON, then the contract handshake (through
  ``connect_business`` when no client is injected). A key-off
  refusal happens BEFORE any Odoo call — the fake-client tests
  assert an empty call log. The handshake covers the write
  contract for the capability (``WRITE_CONTRACT`` for the 3C-2
  capabilities; a per-capability contract for the 3C-3 ones —
  posting needs only ``account.move``, purchase needs
  ``purchase.order`` + ``purchase.order.line``, a stock move needs
  ``stock.move`` + ``product.product`` for the UoM resolution) —
  never the full read contract: a clean instance has no 3B
  modules installed, so the full contract would fail before any
  write; the full contract is the read sync's job.
- Odoo stays the system of record (owner direction 2026-11-30):
  Hasso writes through gated keys only, never around Odoo.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    AuditEvent,
    BusinessMembership,
    OdooWriteProposal,
)
from app.models.base import MembershipRole
from app.odoo_client import OdooClient
from app.odoo_contracts import MODEL_CONTRACTS
from app.odoo_service import OdooLinkDisabledError, connect_business
from app.odoo_settings import (
    CAPABILITY_INVOICE_CREATE,
    CAPABILITY_INVOICE_POST,
    CAPABILITY_PARTNER_CREATE,
    CAPABILITY_PARTNER_UPDATE,
    CAPABILITY_POS_SALE,
    CAPABILITY_PURCHASE_CREATE,
    CAPABILITY_STOCK_MOVE_CREATE,
    WRITE_CAPABILITIES,
    odoo_connection_config,
    odoo_link_enabled,
    odoo_write_capability_enabled,
)

#: The handshake contract for the write path (3C-1): exactly the
#: models a write touches. A clean instance carries only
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

#: Per-capability handshake contracts (3C-3). Each 3C-3
#: capability handshakes ONLY the models its own execution reads
#: or writes — a purchase proposal must not demand ``stock.move``
#: and a stock-move proposal must not demand ``purchase.order``.
#: Posting reads only ``account.move`` (state + write_date for
#: the conflict check, state + move_type for the read-back).
#: A purchase create writes ``purchase.order`` +
#: ``purchase.order.line``. A stock move writes ``stock.move``
#: and reads ``product.product`` (the product's default UoM is
#: resolved at execution — the proposal carries no UoM id).
INVOICE_POST_CONTRACT: dict[str, dict[str, str]] = {
    model: MODEL_CONTRACTS[model] for model in ("account.move",)
}
PURCHASE_CONTRACT: dict[str, dict[str, str]] = {
    model: MODEL_CONTRACTS[model]
    for model in ("purchase.order", "purchase.order.line", "product.product")
}
STOCK_MOVE_CONTRACT: dict[str, dict[str, str]] = {
    model: MODEL_CONTRACTS[model]
    for model in ("stock.move", "product.product")
}
#: The cashier sale writes ``pos.order`` + ``pos.order.line`` and
#: reads ``product.product`` (the line's display name; the price
#: comes from the approved proposal, never from a live re-read).
POS_SALE_CONTRACT: dict[str, dict[str, str]] = {
    model: MODEL_CONTRACTS[model]
    for model in ("pos.order", "pos.order.line", "product.product")
}

#: Handshake contract per capability. Unknown capabilities never
#: reach here (``propose_write`` refuses them first); the mapping
#: is total over ``WRITE_CAPABILITIES``.
CONTRACT_FOR_CAPABILITY: dict[str, dict[str, dict[str, str]]] = {
    CAPABILITY_PARTNER_CREATE: WRITE_CONTRACT,
    CAPABILITY_PARTNER_UPDATE: WRITE_CONTRACT,
    CAPABILITY_INVOICE_CREATE: WRITE_CONTRACT,
    CAPABILITY_INVOICE_POST: INVOICE_POST_CONTRACT,
    CAPABILITY_PURCHASE_CREATE: PURCHASE_CONTRACT,
    CAPABILITY_STOCK_MOVE_CREATE: STOCK_MOVE_CONTRACT,
    CAPABILITY_POS_SALE: POS_SALE_CONTRACT,
}

#: Fields the write path may send on ``res.partner``. Closed list:
#: widening it is a 3C-3 decision, not a silent extension.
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

#: Fields read back after a purchase-order write (plus
#: ``order_line``, read separately per line).
_PURCHASE_READBACK_FIELDS = ["partner_id", "state", "amount_total", "order_line"]
_PURCHASE_LINE_READBACK_FIELDS = ["product_id", "product_qty", "price_unit"]

#: Fields read back after a stock-move write.
_STOCK_MOVE_READBACK_FIELDS = [
    "product_id",
    "product_uom",
    "quantity",
    "state",
    "location_id",
    "location_dest_id",
    "origin",
]

#: Fields read back after a cashier sale (plus ``lines``, read
#: separately per line).
_POS_ORDER_READBACK_FIELDS = [
    "state",
    "amount_total",
    "amount_tax",
    "amount_paid",
    "session_id",
    "lines",
]
_POS_LINE_READBACK_FIELDS = ["product_id", "qty", "price_unit"]

#: Upper bound on a cashier sale's lines: a proposal is reviewed by
#: a human owner, and an unbounded list is not reviewable.
_POS_SALE_MAX_LINES = 50

#: Proposal lifetime (the assistant B6 owner decision 2026-11-25).
PROPOSAL_TTL = timedelta(minutes=5)

#: Payload shapes, per capability. The proposal stores the
#: canonical (normalised) payload; the approval binds to its hash.
#:
#: - ``odoo.partner.create``: ``{"name": str, "email"?: str,
#:   "phone"?: str, "street"?: str, "city"?: str, "zip"?: str}``
#: - ``odoo.partner.update``: ``{"odoo_id": int, "fields": {field:
#:   value, ...}, "expected_write_date": str}`` — the row's
#:   ``write_date`` as of proposal time; required, so an update is
#:   never a blind overwrite.
#: - ``odoo.invoice.create_draft``: ``{"partner_id": int, "lines":
#:   [{"name": str, "quantity": str, "price_unit": str}, ...],
#:   "ref"?: str}`` — quantities/prices are decimal strings in the
#:   stored JSON (JSON has no Decimal) and are converted on dispatch.
#: - ``odoo.invoice.post``: ``{"odoo_id": int,
#:   "expected_write_date": str}`` — the invoice's ``write_date``
#:   as of proposal time; execution re-reads state + write_date
#:   and refuses unless the move is still a draft with the same
#:   write_date.
#: - ``odoo.purchase.create``: ``{"partner_id": int, "lines":
#:   [{"product_id": int, "name": str, "quantity": str,
#:   "price_unit": str}, ...], "ref"?: str}`` — a DRAFT purchase
#:   order for one supplier; the line name is required (a plain
#:   description, like the invoice lines).
#: - ``odoo.stock.move.create``: ``{"product_id": int,
#:   "quantity": str, "location_id": int, "location_dest_id": int,
#:   "ref"?: str}`` — a stock move; the product's default UoM is
#:   resolved at execution, so the proposal carries no UoM id.
#:   Odoo confirms + assigns the move on create (proven live:
#:   5/5 probe moves land in ``assigned`` even with
#:   ``state='draft'`` passed explicitly) — it RESERVES the
#:   quantity at the source location, so the move is NOT a
#:   harmless draft; the B6 approval covers that real effect.
#:   Confirming it further (which would move real stock) is out
#:   of scope — a separate capability decision, not a silent
#:   extension.


class OdooWriteDisabledError(RuntimeError):
    """The business has not enabled this Odoo write capability
    (its key is OFF) — the designed dormant state, not a failure."""


class OdooWriteError(RuntimeError):
    """A write was refused by design (disallowed field, missing
    name, empty invoice, read-back mismatch) — never a raw
    transport traceback, and never after a partial write."""


class OdooWriteProposalError(RuntimeError):
    """A proposal-flow refusal by design (unknown capability, no
    such proposal for this business, wrong state, expired, second
    approval by the wrong person) — never a raw traceback."""


class OdooWriteConflictError(OdooWriteProposalError):
    """The Odoo record changed since the proposal was made (its
    ``write_date`` moved) — the write is refused, the approval is
    NOT burned, and the caller re-proposes with the fresh state."""


@dataclass(frozen=True)
class DraftInvoiceLine:
    """One line of a draft invoice: a plain description line, no
    product. Quantity must be positive, price non-negative."""

    name: str
    quantity: Decimal
    price_unit: Decimal


@dataclass(frozen=True)
class PurchaseOrderLine:
    """One line of a draft purchase order: a product line with a
    plain description. Quantity must be positive, price
    non-negative."""

    product_id: int
    name: str
    quantity: Decimal
    price_unit: Decimal


@dataclass(frozen=True)
class PosSaleLine:
    """One line of a cashier sale: a product, a quantity and the
    unit price the approval binds. The price is REQUIRED in the
    proposal (never re-read from the product at execution), so the
    approver sees the exact amount that will be charged."""

    product_id: int
    quantity: Decimal
    price_unit: Decimal


def _positive_odoo_id(value: object, label: str) -> int:
    """A positive Odoo id, or a designed refusal — booleans are
    not ids (``isinstance(True, int)`` is True in Python)."""
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise OdooWriteError(f"{label} needs a positive Odoo id")
    return value


def _decimal_amount(value: object, label: str) -> Decimal:
    """A decimal amount from a JSON payload value, or a designed
    refusal on anything non-numeric."""
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise OdooWriteError(f"{label} needs a numeric value") from exc


def _odoo_text(value: object) -> str:
    """Odoo returns ``False`` for an unset char field; compare as
    an empty string."""
    return "" if value in (False, None) else str(value)


def _payload_hash(payload: dict) -> str:
    """The binding hash: sha256 of the canonical JSON of the
    payload. The approval binds to this hash, never to a
    re-supplied payload."""
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


def _naive_utc(value: datetime) -> datetime:
    """Compare datetimes across SQLite (naive) and PostgreSQL
    (aware) without a TypeError: drop tzinfo, both sides UTC."""
    return value.replace(tzinfo=None) if value.tzinfo is not None else value


# ---------------------------------------------------------------------------
# Proposal flow (B6)
# ---------------------------------------------------------------------------


def _validate_payload(capability: str, payload: object) -> dict:
    """Validate + normalise a proposal payload for its capability.
    Returns the canonical payload to store. Raises OdooWriteError
    on any shape problem — a proposal can never hold an invalid
    payload, so execution never has to re-validate the shape."""
    if not isinstance(payload, dict):
        raise OdooWriteError("a write proposal needs a payload object")
    if capability == CAPABILITY_PARTNER_CREATE:
        name = payload.get("name")
        if not isinstance(name, str) or not name.strip():
            raise OdooWriteError("a partner needs a non-empty name")
        unknown = set(payload) - PARTNER_WRITABLE_FIELDS
        if unknown:
            raise OdooWriteError(
                "fields not writable on res.partner: " + ", ".join(sorted(unknown))
            )
        canonical: dict[str, object] = {"name": name.strip()}
        for field_name in ("email", "phone", "street", "city", "zip"):
            value = payload.get(field_name)
            if value is not None:
                if not isinstance(value, str):
                    raise OdooWriteError(f"partner field '{field_name}' must be text")
                canonical[field_name] = value
        return canonical
    if capability == CAPABILITY_PARTNER_UPDATE:
        odoo_id = payload.get("odoo_id")
        if not isinstance(odoo_id, int) or isinstance(odoo_id, bool) or odoo_id <= 0:
            raise OdooWriteError("a partner update needs a positive Odoo id")
        fields = payload.get("fields")
        if not isinstance(fields, dict) or not fields:
            raise OdooWriteError("a partner update needs at least one field")
        unknown = set(fields) - PARTNER_WRITABLE_FIELDS
        if unknown:
            raise OdooWriteError(
                "fields not writable on res.partner: " + ", ".join(sorted(unknown))
            )
        if "name" in fields and not (fields["name"] or "").strip():
            raise OdooWriteError("a partner name cannot be blanked")
        for field_name, value in fields.items():
            if not isinstance(value, str):
                raise OdooWriteError(f"partner field '{field_name}' must be text")
        expected = payload.get("expected_write_date")
        if not isinstance(expected, str) or not expected.strip():
            raise OdooWriteError(
                "a partner update needs the row's write_date as of proposal time "
                "(expected_write_date) — an update is never a blind overwrite"
            )
        return {
            "odoo_id": odoo_id,
            "fields": {k: v for k, v in fields.items()},
            "expected_write_date": expected.strip(),
        }
    if capability == CAPABILITY_INVOICE_CREATE:
        partner_id = payload.get("partner_id")
        if (
            not isinstance(partner_id, int)
            or isinstance(partner_id, bool)
            or partner_id <= 0
        ):
            raise OdooWriteError("a draft invoice needs a positive partner id")
        lines = payload.get("lines")
        if not isinstance(lines, list) or not lines:
            raise OdooWriteError("a draft invoice needs at least one line")
        canonical_lines: list[dict[str, str]] = []
        for line in lines:
            if not isinstance(line, dict):
                raise OdooWriteError("an invoice line needs a name, quantity and price")
            line_name = line.get("name")
            if not isinstance(line_name, str) or not line_name.strip():
                raise OdooWriteError("an invoice line needs a non-empty name")
            try:
                quantity = Decimal(str(line.get("quantity")))
                price = Decimal(str(line.get("price_unit")))
            except (InvalidOperation, ValueError, TypeError) as exc:
                raise OdooWriteError("an invoice line needs numeric quantity/price") from exc
            if quantity <= 0:
                raise OdooWriteError("an invoice line quantity must be positive")
            if price < 0:
                raise OdooWriteError("an invoice line price cannot be negative")
            canonical_lines.append(
                {
                    "name": line_name.strip(),
                    "quantity": str(quantity),
                    "price_unit": str(price),
                }
            )
        canonical_invoice: dict[str, object] = {
            "partner_id": partner_id,
            "lines": canonical_lines,
        }
        ref = payload.get("ref")
        if ref is not None:
            if not isinstance(ref, str):
                raise OdooWriteError("an invoice ref must be text")
            canonical_invoice["ref"] = ref
        unknown = set(payload) - {"partner_id", "lines", "ref"}
        if unknown:
            raise OdooWriteError(
                "unknown invoice payload keys: " + ", ".join(sorted(unknown))
            )
        return canonical_invoice
    if capability == CAPABILITY_INVOICE_POST:
        odoo_id = _positive_odoo_id(payload.get("odoo_id"), "an invoice post")
        expected = payload.get("expected_write_date")
        if not isinstance(expected, str) or not expected.strip():
            raise OdooWriteError(
                "an invoice post needs the move's write_date as of "
                "proposal time (expected_write_date) — a post is "
                "never a blind state change"
            )
        unknown = set(payload) - {"odoo_id", "expected_write_date"}
        if unknown:
            raise OdooWriteError(
                "unknown invoice-post payload keys: " + ", ".join(sorted(unknown))
            )
        return {
            "odoo_id": odoo_id,
            "expected_write_date": expected.strip(),
        }
    if capability == CAPABILITY_PURCHASE_CREATE:
        partner_id = _positive_odoo_id(
            payload.get("partner_id"), "a purchase order"
        )
        lines = payload.get("lines")
        if not isinstance(lines, list) or not lines:
            raise OdooWriteError("a purchase order needs at least one line")
        canonical_lines: list[dict[str, object]] = []
        for line in lines:
            if not isinstance(line, dict):
                raise OdooWriteError(
                    "a purchase line needs a product, name, quantity and price"
                )
            product_id = _positive_odoo_id(
                line.get("product_id"), "a purchase line product"
            )
            line_name = line.get("name")
            if not isinstance(line_name, str) or not line_name.strip():
                raise OdooWriteError("a purchase line needs a non-empty name")
            quantity = _decimal_amount(line.get("quantity"), "a purchase line quantity")
            price = _decimal_amount(line.get("price_unit"), "a purchase line price")
            if quantity <= 0:
                raise OdooWriteError("a purchase line quantity must be positive")
            if price < 0:
                raise OdooWriteError("a purchase line price cannot be negative")
            unknown_line = set(line) - {
                "product_id",
                "name",
                "quantity",
                "price_unit",
            }
            if unknown_line:
                raise OdooWriteError(
                    "unknown purchase line keys: " + ", ".join(sorted(unknown_line))
                )
            canonical_lines.append(
                {
                    "product_id": product_id,
                    "name": line_name.strip(),
                    "quantity": str(quantity),
                    "price_unit": str(price),
                }
            )
        canonical_purchase: dict[str, object] = {
            "partner_id": partner_id,
            "lines": canonical_lines,
        }
        ref = payload.get("ref")
        if ref is not None:
            if not isinstance(ref, str):
                raise OdooWriteError("a purchase order ref must be text")
            canonical_purchase["ref"] = ref
        unknown = set(payload) - {"partner_id", "lines", "ref"}
        if unknown:
            raise OdooWriteError(
                "unknown purchase payload keys: " + ", ".join(sorted(unknown))
            )
        return canonical_purchase
    if capability == CAPABILITY_STOCK_MOVE_CREATE:
        product_id = _positive_odoo_id(
            payload.get("product_id"), "a stock move product"
        )
        quantity = _decimal_amount(payload.get("quantity"), "a stock move quantity")
        if quantity <= 0:
            raise OdooWriteError("a stock move quantity must be positive")
        location_id = _positive_odoo_id(
            payload.get("location_id"), "a stock move source location"
        )
        location_dest_id = _positive_odoo_id(
            payload.get("location_dest_id"), "a stock move destination location"
        )
        canonical_move: dict[str, object] = {
            "product_id": product_id,
            "quantity": str(quantity),
            "location_id": location_id,
            "location_dest_id": location_dest_id,
        }
        ref = payload.get("ref")
        if ref is not None:
            if not isinstance(ref, str):
                raise OdooWriteError("a stock move ref must be text")
            canonical_move["ref"] = ref
        unknown = set(payload) - {
            "product_id",
            "quantity",
            "location_id",
            "location_dest_id",
            "ref",
        }
        if unknown:
            raise OdooWriteError(
                "unknown stock move payload keys: " + ", ".join(sorted(unknown))
            )
        return canonical_move
    if capability == CAPABILITY_POS_SALE:
        session_id = _positive_odoo_id(
            payload.get("session_id"), "a POS sale session"
        )
        payment_method_id = _positive_odoo_id(
            payload.get("payment_method_id"), "a POS sale payment method"
        )
        raw_lines = payload.get("lines")
        if not isinstance(raw_lines, list) or not raw_lines:
            raise OdooWriteError("a POS sale needs at least one line")
        if len(raw_lines) > _POS_SALE_MAX_LINES:
            raise OdooWriteError(
                f"a POS sale holds at most {_POS_SALE_MAX_LINES} lines"
            )
        canonical_pos_lines: list[dict[str, object]] = []
        for line in raw_lines:
            if not isinstance(line, dict):
                raise OdooWriteError("a POS sale line must be an object")
            product_id = _positive_odoo_id(
                line.get("product_id"), "a POS sale line product"
            )
            quantity = _decimal_amount(
                line.get("quantity"), "a POS sale line quantity"
            )
            price = _decimal_amount(
                line.get("price_unit"), "a POS sale line price"
            )
            if quantity <= 0:
                raise OdooWriteError("a POS sale line quantity must be positive")
            if price < 0:
                raise OdooWriteError("a POS sale line price cannot be negative")
            unknown_line = set(line) - {"product_id", "quantity", "price_unit"}
            if unknown_line:
                raise OdooWriteError(
                    "unknown POS sale line keys: "
                    + ", ".join(sorted(unknown_line))
                )
            canonical_pos_lines.append(
                {
                    "product_id": product_id,
                    "quantity": str(quantity),
                    "price_unit": str(price),
                }
            )
        unknown = set(payload) - {
            "session_id",
            "payment_method_id",
            "lines",
        }
        if unknown:
            raise OdooWriteError(
                "unknown POS sale payload keys: " + ", ".join(sorted(unknown))
            )
        return {
            "session_id": session_id,
            "payment_method_id": payment_method_id,
            "lines": canonical_pos_lines,
        }
    raise OdooWriteProposalError(f"unknown write capability '{capability}'")


def propose_write(
    session: Session,
    *,
    business_id: UUID,
    capability: str,
    payload: dict,
    requester_subject: str,
) -> UUID:
    """Create a write proposal, bound to its exact (validated,
    canonical) payload. The capability's key must be ON — proposing
    a disabled capability is refused before anything is stored.
    Returns the proposal id. No Odoo call happens here."""
    if capability not in WRITE_CAPABILITIES:
        raise OdooWriteProposalError(f"unknown write capability '{capability}'")
    if not (requester_subject or "").strip():
        raise OdooWriteProposalError("a write proposal needs a requester subject")
    _require_capability(session, business_id=business_id, capability=capability)
    canonical = _validate_payload(capability, payload)
    proposal = OdooWriteProposal(
        business_id=business_id,
        requester_subject=requester_subject.strip(),
        capability=capability,
        payload=canonical,
        payload_hash=_payload_hash(canonical),
        status="proposed",
        expires_at=_now() + PROPOSAL_TTL,
    )
    session.add(proposal)
    session.flush()
    return proposal.id


def get_proposal(
    session: Session, *, business_id: UUID, proposal_id: UUID
) -> OdooWriteProposal | None:
    """Business-scoped proposal read — a proposal of another
    business is simply not found."""
    return session.scalar(
        select(OdooWriteProposal).where(
            OdooWriteProposal.id == proposal_id,
            OdooWriteProposal.business_id == business_id,
        )
    )


def derived_status(proposal: OdooWriteProposal, *, now: datetime | None = None) -> str:
    """The proposal's readable status: ``expired`` once the
    deadline passes while it is still ``proposed``/``approved``
    (expiry is derived on read — no lazy write mutates the row,
    mirroring ``AssistantProposal``)."""
    if proposal.status in ("proposed", "approved"):
        moment = _naive_utc(now or _now())
        if moment > _naive_utc(proposal.expires_at):
            return "expired"
    return proposal.status


def _load_proposal(
    session: Session,
    *,
    business_id: UUID,
    proposal_id: UUID,
    for_update: bool = False,
) -> OdooWriteProposal:
    """Business-scoped proposal load. ``for_update=True`` takes a
    row lock (``SELECT ... FOR UPDATE``) — the executing claim in
    ``execute_proposal``: a second concurrent execute blocks on
    the lock, then re-reads the committed row, so it can only ever
    replay the recorded id, never dispatch the payload twice.
    SQLite ignores FOR UPDATE (no row locks); the lock is real
    on PostgreSQL, which is what production and CI run."""
    stmt = select(OdooWriteProposal).where(
        OdooWriteProposal.id == proposal_id,
        OdooWriteProposal.business_id == business_id,
    )
    if for_update:
        stmt = stmt.with_for_update()
    proposal = session.scalar(stmt)
    if proposal is None:
        raise OdooWriteProposalError("no such write proposal for this business")
    return proposal


def _is_owner(session: Session, *, business_id: UUID, subject: str) -> bool:
    row = session.scalar(
        select(BusinessMembership).where(
            BusinessMembership.business_id == business_id,
            BusinessMembership.user_subject == subject,
        )
    )
    return row is not None and row.role == MembershipRole.OWNER


def approve_proposal(
    session: Session,
    *,
    business_id: UUID,
    proposal_id: UUID,
    approver_subject: str,
) -> None:
    """The second approval. The approver must be a business OWNER
    and a different person than the requester — a "second" approval
    is a second person. The approval binds to the stored payload
    hash, so it can only ever execute the exact proposed payload."""
    proposal = _load_proposal(session, business_id=business_id, proposal_id=proposal_id)
    if derived_status(proposal) != "proposed":
        raise OdooWriteProposalError(
            f"proposal {proposal_id} cannot be approved from status "
            f"'{derived_status(proposal)}'"
        )
    if not (approver_subject or "").strip():
        raise OdooWriteProposalError("an approval needs an approver subject")
    approver = approver_subject.strip()
    if approver == proposal.requester_subject:
        raise OdooWriteProposalError(
            "a second approval must come from a different person than the proposer"
        )
    if not _is_owner(session, business_id=business_id, subject=approver):
        raise OdooWriteProposalError(
            "a write proposal can only be approved by a business owner"
        )
    proposal.status = "approved"
    proposal.approver_subject = approver
    proposal.approved_at = _now()
    session.flush()


def reject_proposal(
    session: Session,
    *,
    business_id: UUID,
    proposal_id: UUID,
    subject: str,
) -> None:
    """Reject a proposed write. The requester may withdraw their
    own proposal; anyone else must be a business owner."""
    proposal = _load_proposal(session, business_id=business_id, proposal_id=proposal_id)
    if derived_status(proposal) != "proposed":
        raise OdooWriteProposalError(
            f"proposal {proposal_id} cannot be rejected from status "
            f"'{derived_status(proposal)}'"
        )
    if not (subject or "").strip():
        raise OdooWriteProposalError("a rejection needs a subject")
    subject = subject.strip()
    if subject != proposal.requester_subject and not _is_owner(
        session, business_id=business_id, subject=subject
    ):
        raise OdooWriteProposalError(
            "only the requester or a business owner can reject a proposal"
        )
    proposal.status = "rejected"
    session.flush()


def execute_proposal(
    session: Session,
    *,
    business_id: UUID,
    proposal_id: UUID,
    client: OdooClient | None = None,
) -> int:
    """Execute an approved proposal. Returns the Odoo id.

    - An already-executed proposal returns its recorded Odoo id
      without any Odoo call (idempotent replay).
    - The row is locked (``SELECT ... FOR UPDATE``) for the whole
      execution transaction and the claim to ``executing`` is
      flushed before dispatch, so a second concurrent execute
      blocks on the lock, then re-reads the committed row and
      replays the recorded id — it can never dispatch the same
      payload again. A failed dispatch releases the claim back
      to ``approved`` — the approval is not burned.
    - The gates are re-checked at execution time (a key switched
      off between approval and execution refuses), and an update
      re-reads the row's ``write_date`` first: a moved value is a
      conflict refusal, not a write. A post re-reads the move's
      state + ``write_date`` the same way.
    """
    proposal = _load_proposal(
        session, business_id=business_id, proposal_id=proposal_id, for_update=True
    )
    status = derived_status(proposal)
    if status == "executed":
        return int(proposal.result_target_id)
    if status != "approved":
        raise OdooWriteProposalError(
            f"proposal {proposal_id} cannot execute from status '{status}'"
        )
    if _payload_hash(proposal.payload) != proposal.payload_hash:
        raise OdooWriteProposalError(
            f"proposal {proposal_id} payload hash mismatch — refusing to execute"
        )
    proposal.status = "executing"
    session.flush()
    try:
        _require_capability(
            session, business_id=business_id, capability=proposal.capability
        )
        contract = CONTRACT_FOR_CAPABILITY[proposal.capability]
        odoo = _client_for(
            session, business_id=business_id, client=client, contract=contract
        )
        payload = proposal.payload
        actor = proposal.approver_subject or "odoo.write"
        if proposal.capability == CAPABILITY_PARTNER_UPDATE:
            _check_conflict(odoo, odoo_id=int(payload["odoo_id"]),
                            expected_write_date=str(payload["expected_write_date"]))
        if proposal.capability == CAPABILITY_INVOICE_POST:
            _check_move_postable(
                odoo,
                odoo_id=int(payload["odoo_id"]),
                expected_write_date=str(payload["expected_write_date"]),
            )
        if proposal.capability == CAPABILITY_PARTNER_CREATE:
            odoo_id = _create_partner(
                session,
                business_id=business_id,
                client=odoo,
                actor_subject=actor,
                name=str(payload["name"]),
                email=payload.get("email"),
                phone=payload.get("phone"),
                street=payload.get("street"),
                city=payload.get("city"),
                zip_code=payload.get("zip"),
            )
            target_type = "odoo.res.partner"
        elif proposal.capability == CAPABILITY_PARTNER_UPDATE:
            fields = {k: str(v) for k, v in dict(payload["fields"]).items()}
            _update_partner(
                session,
                business_id=business_id,
                client=odoo,
                actor_subject=actor,
                odoo_id=int(payload["odoo_id"]),
                **fields,
            )
            odoo_id = int(payload["odoo_id"])
            target_type = "odoo.res.partner"
        elif proposal.capability == CAPABILITY_INVOICE_CREATE:
            lines = [
                DraftInvoiceLine(
                    name=str(line["name"]),
                    quantity=Decimal(str(line["quantity"])),
                    price_unit=Decimal(str(line["price_unit"])),
                )
                for line in payload["lines"]
            ]
            odoo_id = _create_draft_invoice(
                session,
                business_id=business_id,
                client=odoo,
                actor_subject=actor,
                partner_id=int(payload["partner_id"]),
                lines=lines,
                ref=payload.get("ref"),
            )
            target_type = "odoo.account.move"
        elif proposal.capability == CAPABILITY_INVOICE_POST:
            odoo_id = _post_invoice(
                session,
                business_id=business_id,
                client=odoo,
                actor_subject=actor,
                odoo_id=int(payload["odoo_id"]),
            )
            target_type = "odoo.account.move"
        elif proposal.capability == CAPABILITY_PURCHASE_CREATE:
            lines = [
                PurchaseOrderLine(
                    product_id=int(line["product_id"]),
                    name=str(line["name"]),
                    quantity=Decimal(str(line["quantity"])),
                    price_unit=Decimal(str(line["price_unit"])),
                )
                for line in payload["lines"]
            ]
            odoo_id = _create_purchase_order(
                session,
                business_id=business_id,
                client=odoo,
                actor_subject=actor,
                partner_id=int(payload["partner_id"]),
                lines=lines,
                ref=payload.get("ref"),
            )
            target_type = "odoo.purchase.order"
        elif proposal.capability == CAPABILITY_STOCK_MOVE_CREATE:
            odoo_id = _create_stock_move(
                session,
                business_id=business_id,
                client=odoo,
                actor_subject=actor,
                product_id=int(payload["product_id"]),
                quantity=Decimal(str(payload["quantity"])),
                location_id=int(payload["location_id"]),
                location_dest_id=int(payload["location_dest_id"]),
                ref=payload.get("ref"),
            )
            target_type = "odoo.stock.move"
        elif proposal.capability == CAPABILITY_POS_SALE:
            pos_lines = [
                PosSaleLine(
                    product_id=int(line["product_id"]),
                    quantity=Decimal(str(line["quantity"])),
                    price_unit=Decimal(str(line["price_unit"])),
                )
                for line in payload["lines"]
            ]
            odoo_id = _create_pos_sale(
                session,
                business_id=business_id,
                client=odoo,
                actor_subject=actor,
                session_id=int(payload["session_id"]),
                payment_method_id=int(payload["payment_method_id"]),
                lines=pos_lines,
            )
            target_type = "odoo.pos.order"
        else:  # pragma: no cover - propose_write refuses unknown
            # capabilities first, so the dispatch is total.
            raise OdooWriteProposalError(
                f"unknown write capability '{proposal.capability}'"
            )
    except Exception:
        # Release the claim: the approval is not burned by a failed
        # dispatch (gates, conflict, read-back, transport). A retry
        # re-runs the same checks; a replay after success returns
        # the recorded id without a second write.
        proposal.status = "approved"
        session.flush()
        raise
    proposal.status = "executed"
    proposal.executed_at = _now()
    proposal.result_target_type = target_type
    proposal.result_target_id = str(odoo_id)
    session.flush()
    return odoo_id


def _check_conflict(
    odoo: OdooClient, *, odoo_id: int, expected_write_date: str
) -> None:
    """Conflict detection for updates: re-read the row's
    ``write_date`` and refuse (designed error, no write) when it
    moved since the proposal. A missing row is a designed error
    too — the target vanished under the proposal."""
    rows = odoo.execute_kw(
        "res.partner", "read", [[odoo_id]], {"fields": ["write_date"]}
    )
    if not rows:
        raise OdooWriteError(
            f"conflict check failed: partner {odoo_id} no longer exists in Odoo"
        )
    current = _odoo_text(rows[0].get("write_date"))
    if current != expected_write_date:
        raise OdooWriteConflictError(
            f"partner {odoo_id} changed in Odoo since the proposal "
            f"(write_date {current!r} != expected {expected_write_date!r}) — "
            "re-propose with the fresh state"
        )


def _check_move_postable(
    odoo: OdooClient, *, odoo_id: int, expected_write_date: str
) -> None:
    """Conflict detection for posting: re-read the move's state +
    ``write_date`` and refuse (designed error, no action) when the
    move is no longer a draft or changed since the proposal. A
    moved ``write_date`` is a conflict (approval NOT burned — the
    caller re-proposes with the fresh state); a posted move is the
    same refusal with the state named. A missing row is a designed
    error too — the target vanished under the proposal."""
    rows = odoo.execute_kw(
        "account.move", "read", [[odoo_id]], {"fields": ["state", "write_date"]}
    )
    if not rows:
        raise OdooWriteError(
            f"conflict check failed: invoice {odoo_id} no longer exists in Odoo"
        )
    current = _odoo_text(rows[0].get("write_date"))
    state = rows[0].get("state")
    if state != "draft":
        raise OdooWriteConflictError(
            f"invoice {odoo_id} is no longer a draft in Odoo "
            f"(state {state!r}) — re-propose only if it returns to draft"
        )
    if current != expected_write_date:
        raise OdooWriteConflictError(
            f"invoice {odoo_id} changed in Odoo since the proposal "
            f"(write_date {current!r} != expected {expected_write_date!r}) — "
            "re-propose with the fresh state"
        )


# ---------------------------------------------------------------------------
# Gates + client (unchanged from 3C-1, per-capability)
# ---------------------------------------------------------------------------


def _require_capability(
    session: Session, *, business_id: UUID, capability: str
) -> None:
    """The gates, in order, before any Odoo call: ``odoo.link``
    ON, then the capability's own key ON."""
    if not odoo_link_enabled(session, business_id=business_id):
        raise OdooLinkDisabledError(
            "the Odoo link is not enabled for this business "
            "(setting 'odoo.link' is off)"
        )
    if not odoo_write_capability_enabled(
        session, business_id=business_id, capability=capability
    ):
        raise OdooWriteDisabledError(
            "Odoo writes are not enabled for this business "
            f"(setting for '{capability}' is off)"
        )


def _client_for(
    session: Session,
    *,
    business_id: UUID,
    client: OdooClient | None,
    contract: dict[str, dict[str, str]] | None = None,
) -> OdooClient:
    """Resolve the client: an injected one is handshaken (the
    test seam, mirroring ``sync_business``); otherwise the
    business's own connection is verified and built — so a write
    can only ever reach the instance its own settings name. Both
    paths handshake the capability's contract
    (``CONTRACT_FOR_CAPABILITY``), not the full read contract."""
    pinned = contract if contract is not None else WRITE_CONTRACT
    if client is not None:
        client.handshake(contract=pinned)
        return client
    connect_business(session, business_id=business_id, contract=pinned)
    config = odoo_connection_config(session, business_id=business_id)
    return OdooClient(config)


def _audit(
    session: Session,
    *,
    business_id: UUID,
    actor_subject: str,
    action: str,
    target_type: str,
    target_id: int,
    summary: str,
) -> None:
    """One audit event per executed write. Flush-only — the caller
    owns the transaction, like the sync services. The actor is the
    approver: the real caller identity. No secrets in the
    summary: ids and names only."""
    session.add(
        AuditEvent(
            business_id=business_id,
            actor_subject=actor_subject,
            action=action,
            target_type=target_type,
            target_id=str(target_id),
            change_summary=summary,
        )
    )
    session.flush()


# ---------------------------------------------------------------------------
# Execution primitives (internal — no write path exists outside the
# proposal flow; execute_proposal is the only caller)
# ---------------------------------------------------------------------------


def _create_partner(
    session: Session,
    *,
    business_id: UUID,
    client: OdooClient | None = None,
    actor_subject: str = "odoo.write",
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
    _require_capability(
        session, business_id=business_id, capability=CAPABILITY_PARTNER_CREATE
    )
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
        actor_subject=actor_subject,
        action="odoo.partner.create",
        target_type="odoo.res.partner",
        target_id=odoo_id,
        summary=f"created partner '{clean_name}' (odoo id {odoo_id})",
    )
    return odoo_id


def _update_partner(
    session: Session,
    *,
    business_id: UUID,
    client: OdooClient | None = None,
    actor_subject: str = "odoo.write",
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
    _require_capability(
        session, business_id=business_id, capability=CAPABILITY_PARTNER_UPDATE
    )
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
        actor_subject=actor_subject,
        action="odoo.partner.update",
        target_type="odoo.res.partner",
        target_id=odoo_id,
        summary=(
            f"updated partner (odoo id {odoo_id}): "
            + ", ".join(sorted(fields))
        ),
    )
    return ok


def _create_draft_invoice(
    session: Session,
    *,
    business_id: UUID,
    client: OdooClient | None = None,
    actor_subject: str = "odoo.write",
    partner_id: int,
    lines: list[DraftInvoiceLine],
    ref: str | None = None,
) -> int:
    """Create a DRAFT customer invoice (``move_type`` is forced to
    ``out_invoice`` — there is no parameter for it, so no code path
    in this module can produce a refund/credit-note move) and read
    it back. Returns the Odoo id. The invoice stays a draft:
    posting it is the ``odoo.invoice.post`` capability
    (``_post_invoice``), with its own key."""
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
    _require_capability(
        session, business_id=business_id, capability=CAPABILITY_INVOICE_CREATE
    )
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
        actor_subject=actor_subject,
        action="odoo.invoice.create_draft",
        target_type="odoo.account.move",
        target_id=odoo_id,
        summary=(
            f"created draft invoice (odoo id {odoo_id}) for partner "
            f"{partner_id}, {len(lines)} line(s)"
        ),
    )
    return odoo_id


def _product_uom_id(odoo: OdooClient, *, product_id: int) -> int:
    """Resolve a product's default UoM id (the ``product_uom`` /
    ``product_uom_id`` a write must send — the proposal carries no
    UoM, so it is resolved live at execution). A missing product
    is a designed error, never a silent default."""
    rows = odoo.execute_kw(
        "product.product", "read", [[product_id]], {"fields": ["uom_id"]}
    )
    if not rows:
        raise OdooWriteError(
            f"product {product_id} does not exist in Odoo"
        )
    uom = rows[0].get("uom_id")
    uom_id = uom[0] if isinstance(uom, list) else uom
    if not isinstance(uom_id, int):
        raise OdooWriteError(
            f"product {product_id} has no default UoM in Odoo"
        )
    return uom_id


def _post_invoice(
    session: Session,
    *,
    business_id: UUID,
    client: OdooClient | None = None,
    actor_subject: str = "odoo.write",
    odoo_id: int,
) -> int:
    """Post a DRAFT customer invoice via ``action_post`` — the one
    action method the write path allows — and read it back.
    Returns the Odoo id. Only a draft ``out_invoice`` may be
    posted: the conflict check in ``execute_proposal`` already
    refused a non-draft or moved row, and the read-back refuses
    anything that is not a posted ``out_invoice``. Posting never
    creates a CreditNote row: ``action_post`` on an ``out_invoice``
    posts the invoice itself; a refund move is never the target
    (there is no capability for it)."""
    if not isinstance(odoo_id, int) or odoo_id <= 0:
        raise OdooWriteError("an invoice post needs a positive Odoo id")
    _require_capability(
        session, business_id=business_id, capability=CAPABILITY_INVOICE_POST
    )
    odoo = _client_for(
        session, business_id=business_id, client=client,
        contract=INVOICE_POST_CONTRACT,
    )
    # Odoo 19's action_post returns False on success
    # (account/models/account_move.py — it returns a wizard dict
    # only when a confirmation is needed, False otherwise): the
    # return value says nothing about the post. A failed post
    # raises a Fault (surfaced as OdooError by the client); the
    # read-back below is the real verification.
    odoo.execute_action("account.move", "action_post", [[odoo_id]])
    rows = odoo.execute_kw(
        "account.move",
        "read",
        [[odoo_id]],
        {"fields": _INVOICE_READBACK_FIELDS},
    )
    if not rows:
        raise OdooWriteError(
            f"invoice post read-back failed for Odoo id {odoo_id}"
        )
    row = rows[0]
    if row.get("move_type") != "out_invoice" or row.get("state") != "posted":
        raise OdooWriteError(
            f"invoice post read-back mismatch for Odoo id {odoo_id}: "
            f"state {row.get('state')!r}, move_type {row.get('move_type')!r}"
        )
    _audit(
        session,
        business_id=business_id,
        actor_subject=actor_subject,
        action="odoo.invoice.post",
        target_type="odoo.account.move",
        target_id=odoo_id,
        summary=f"posted invoice (odoo id {odoo_id})",
    )
    return odoo_id


def _create_purchase_order(
    session: Session,
    *,
    business_id: UUID,
    client: OdooClient | None = None,
    actor_subject: str = "odoo.write",
    partner_id: int,
    lines: list[PurchaseOrderLine],
    ref: str | None = None,
) -> int:
    """Create a DRAFT purchase order for one supplier and read it
    back. Returns the Odoo id. The order stays a draft:
    confirming it (which would commit the supplier) is out of
    scope — a separate capability decision, not a silent
    extension. The vendor reference rides ``partner_ref`` (the
    purchase order's own field — there is no ``ref`` on it)."""
    if not isinstance(partner_id, int) or partner_id <= 0:
        raise OdooWriteError("a purchase order needs a positive partner id")
    if not lines:
        raise OdooWriteError("a purchase order needs at least one line")
    for line in lines:
        if not (line.name or "").strip():
            raise OdooWriteError("a purchase line needs a non-empty name")
        if line.quantity <= 0:
            raise OdooWriteError("a purchase line quantity must be positive")
        if line.price_unit < 0:
            raise OdooWriteError("a purchase line price cannot be negative")
    _require_capability(
        session, business_id=business_id, capability=CAPABILITY_PURCHASE_CREATE
    )
    odoo = _client_for(
        session, business_id=business_id, client=client,
        contract=PURCHASE_CONTRACT,
    )
    vals: dict[str, object] = {
        "partner_id": partner_id,
        "order_line": [
            (
                0,
                0,
                {
                    "product_id": line.product_id,
                    "name": line.name,
                    "product_qty": float(line.quantity),
                    "price_unit": float(line.price_unit),
                    "product_uom_id": _product_uom_id(
                        odoo, product_id=line.product_id
                    ),
                },
            )
            for line in lines
        ],
    }
    if ref:
        vals["partner_ref"] = ref
    odoo_id = int(odoo.execute_write("purchase.order", "create", [vals]))
    rows = odoo.execute_kw(
        "purchase.order",
        "read",
        [[odoo_id]],
        {"fields": _PURCHASE_READBACK_FIELDS},
    )
    if not rows:
        raise OdooWriteError(
            f"purchase order read-back failed for Odoo id {odoo_id}"
        )
    row = rows[0]
    partner_back = row.get("partner_id")
    partner_back_id = partner_back[0] if isinstance(partner_back, list) else partner_back
    expected_total = sum(
        (line.quantity * line.price_unit for line in lines), Decimal(0)
    )
    if (
        row.get("state") != "draft"
        or partner_back_id != partner_id
        or Decimal(str(row.get("amount_total"))) != expected_total
    ):
        raise OdooWriteError(
            f"purchase order read-back mismatch for Odoo id {odoo_id}"
        )
    line_ids = row.get("order_line") or []
    line_rows = odoo.execute_kw(
        "purchase.order.line",
        "read",
        [line_ids],
        {"fields": _PURCHASE_LINE_READBACK_FIELDS},
    )
    if len(line_rows) != len(lines):
        raise OdooWriteError(
            f"purchase order line read-back mismatch for Odoo id {odoo_id}"
        )
    for line_row, line in zip(line_rows, lines):
        product_back = line_row.get("product_id")
        product_back_id = (
            product_back[0] if isinstance(product_back, list) else product_back
        )
        if (
            product_back_id != line.product_id
            or Decimal(str(line_row.get("product_qty"))) != line.quantity
            or Decimal(str(line_row.get("price_unit"))) != line.price_unit
        ):
            raise OdooWriteError(
                f"purchase order line read-back mismatch for Odoo id {odoo_id}"
            )
    _audit(
        session,
        business_id=business_id,
        actor_subject=actor_subject,
        action="odoo.purchase.create",
        target_type="odoo.purchase.order",
        target_id=odoo_id,
        summary=(
            f"created draft purchase order (odoo id {odoo_id}) for "
            f"partner {partner_id}, {len(lines)} line(s)"
        ),
    )
    return odoo_id


def _create_stock_move(
    session: Session,
    *,
    business_id: UUID,
    client: OdooClient | None = None,
    actor_subject: str = "odoo.write",
    product_id: int,
    quantity: Decimal,
    location_id: int,
    location_dest_id: int,
    ref: str | None = None,
) -> int:
    """Create a stock move and read it back. Returns the Odoo id.
    Odoo confirms + assigns the move on create (proven live on
    hasso_write_4: 5/5 probe moves land in ``assigned`` even with
    ``state='draft'`` passed explicitly) — the move RESERVES the
    quantity at the source location, so this is a real operational
    effect covered by the B6 approval, not a harmless draft. The
    read-back therefore accepts any pre-done state (draft /
    confirmed / assigned) and refuses done/cancelled. Confirming
    it further (which would move real stock) is out of scope — a
    separate capability decision, not a silent extension. The
    product must be storable (a move for a service product is a
    junk row), and the reference rides ``origin`` (the move's own
    field — there is no ``ref`` on it)."""
    if not isinstance(product_id, int) or product_id <= 0:
        raise OdooWriteError("a stock move needs a positive product id")
    if quantity <= 0:
        raise OdooWriteError("a stock move quantity must be positive")
    if not isinstance(location_id, int) or location_id <= 0:
        raise OdooWriteError("a stock move needs a positive source location id")
    if not isinstance(location_dest_id, int) or location_dest_id <= 0:
        raise OdooWriteError(
            "a stock move needs a positive destination location id"
        )
    _require_capability(
        session, business_id=business_id, capability=CAPABILITY_STOCK_MOVE_CREATE
    )
    odoo = _client_for(
        session, business_id=business_id, client=client,
        contract=STOCK_MOVE_CONTRACT,
    )
    product_rows = odoo.execute_kw(
        "product.product",
        "read",
        [[product_id]],
        {"fields": ["uom_id", "is_storable"]},
    )
    if not product_rows:
        raise OdooWriteError(f"product {product_id} does not exist in Odoo")
    if not product_rows[0].get("is_storable"):
        raise OdooWriteError(
            f"product {product_id} is not storable — a stock move needs "
            "a storable product"
        )
    uom = product_rows[0].get("uom_id")
    uom_id = uom[0] if isinstance(uom, list) else uom
    if not isinstance(uom_id, int):
        raise OdooWriteError(
            f"product {product_id} has no default UoM in Odoo"
        )
    vals: dict[str, object] = {
        "product_id": product_id,
        "product_uom": uom_id,
        "quantity": float(quantity),
        "location_id": location_id,
        "location_dest_id": location_dest_id,
    }
    if ref:
        vals["origin"] = ref
    odoo_id = int(odoo.execute_write("stock.move", "create", [vals]))
    rows = odoo.execute_kw(
        "stock.move",
        "read",
        [[odoo_id]],
        {"fields": _STOCK_MOVE_READBACK_FIELDS},
    )
    if not rows:
        raise OdooWriteError(
            f"stock move read-back failed for Odoo id {odoo_id}"
        )
    row = rows[0]
    product_back = row.get("product_id")
    product_back_id = (
        product_back[0] if isinstance(product_back, list) else product_back
    )
    location_back = row.get("location_id")
    location_back_id = (
        location_back[0] if isinstance(location_back, list) else location_back
    )
    location_dest_back = row.get("location_dest_id")
    location_dest_back_id = (
        location_dest_back[0]
        if isinstance(location_dest_back, list)
        else location_dest_back
    )
    if (
        product_back_id != product_id
        or Decimal(str(row.get("quantity"))) != quantity
        or row.get("state") not in ("draft", "confirmed", "assigned")
        or location_back_id != location_id
        or location_dest_back_id != location_dest_id
    ):
        raise OdooWriteError(
            f"stock move read-back mismatch for Odoo id {odoo_id}"
        )
    _audit(
        session,
        business_id=business_id,
        actor_subject=actor_subject,
        action="odoo.stock.move.create",
        target_type="odoo.stock.move",
        target_id=odoo_id,
        summary=(
            f"created draft stock move (odoo id {odoo_id}) for product "
            f"{product_id}, qty {quantity}"
        ),
    )
    return odoo_id


def _create_pos_sale(
    session: Session,
    *,
    business_id: UUID,
    client: OdooClient | None = None,
    actor_subject: str = "odoo.write",
    session_id: int,
    payment_method_id: int,
    lines: list[PosSaleLine],
) -> int:
    """Run one cashier sale on an OPEN point-of-sale session and
    read it back. Returns the Odoo ``pos.order`` id.

    The order is created with the approved line prices (never a
    live product re-read), one payment for the exact total, then
    confirmed with the POS module's own ``action_pos_order_paid``
    — the same three steps a cashier performs at the till. The
    session must already be open and the payment method must
    belong to that session's config: this capability does not open
    a till session or create payment methods (both are operational
    setup decisions outside a sale).

    Read-back refuses on any mismatch (state other than ``paid``,
    a total that differs from the approved sum, a different
    session, a different line set). As with a stock move, a
    refusal after the order exists leaves that order in Odoo —
    the audit row is only written on a verified sale.
    """
    if not isinstance(session_id, int) or session_id <= 0:
        raise OdooWriteError("a POS sale needs a positive session id")
    if not isinstance(payment_method_id, int) or payment_method_id <= 0:
        raise OdooWriteError("a POS sale needs a positive payment method id")
    if not lines:
        raise OdooWriteError("a POS sale needs at least one line")
    total = Decimal("0")
    for line in lines:
        if line.quantity <= 0:
            raise OdooWriteError("a POS sale line quantity must be positive")
        if line.price_unit < 0:
            raise OdooWriteError("a POS sale line price cannot be negative")
        total += line.quantity * line.price_unit
    _require_capability(
        session, business_id=business_id, capability=CAPABILITY_POS_SALE
    )
    odoo = _client_for(
        session, business_id=business_id, client=client,
        contract=POS_SALE_CONTRACT,
    )
    session_rows = odoo.execute_kw(
        "pos.session", "read", [[session_id]], {"fields": ["state", "config_id"]}
    )
    if not session_rows:
        raise OdooWriteError(f"POS session {session_id} does not exist in Odoo")
    if session_rows[0].get("state") != "opened":
        raise OdooWriteError(
            f"POS session {session_id} is not open in Odoo "
            f"(state '{session_rows[0].get('state')}') - a sale needs an open till"
        )
    config_ref = session_rows[0].get("config_id")
    config_id = config_ref[0] if isinstance(config_ref, list) else config_ref
    if not isinstance(config_id, int):
        raise OdooWriteError(f"POS session {session_id} has no config in Odoo")
    config_rows = odoo.execute_kw(
        "pos.config", "read", [[config_id]], {"fields": ["payment_method_ids"]}
    )
    if not config_rows:
        raise OdooWriteError(f"POS config {config_id} does not exist in Odoo")
    allowed_methods = config_rows[0].get("payment_method_ids") or []
    if payment_method_id not in allowed_methods:
        raise OdooWriteError(
            f"payment method {payment_method_id} does not belong to the "
            f"session's point of sale (config {config_id})"
        )
    product_ids = [line.product_id for line in lines]
    products = odoo.execute_kw(
        "product.product",
        "read",
        [product_ids],
        {"fields": ["display_name"]},
    )
    names = {
        int(row["id"]): str(row.get("display_name") or row["id"])
        for row in products
        if row.get("id") is not None
    }
    missing = [pid for pid in product_ids if pid not in names]
    if missing:
        raise OdooWriteError(
            "product(s) missing from Odoo: "
            + ", ".join(str(pid) for pid in missing)
        )
    order_vals: dict[str, object] = {
        "session_id": session_id,
        "amount_total": float(total),
        "amount_tax": 0.0,
        "amount_paid": float(total),
        "amount_return": 0.0,
    }
    odoo_id = int(odoo.execute_write("pos.order", "create", [order_vals]))
    line_ids: list[int] = []
    for line in lines:
        subtotal = line.quantity * line.price_unit
        line_ids.append(
            int(
                odoo.execute_write(
                    "pos.order.line",
                    "create",
                    [
                        {
                            "order_id": odoo_id,
                            "product_id": line.product_id,
                            "qty": float(line.quantity),
                            "price_unit": float(line.price_unit),
                            "price_subtotal": float(subtotal),
                            "price_subtotal_incl": float(subtotal),
                            "name": names[line.product_id],
                            "tax_ids": [(6, 0, [])],
                        }
                    ],
                )
            )
        )
    odoo.execute_write(
        "pos.payment",
        "create",
        [
            {
                "pos_order_id": odoo_id,
                "amount": float(total),
                "payment_method_id": payment_method_id,
                "payment_date": _now().strftime("%Y-%m-%d %H:%M:%S"),
            }
        ],
    )
    odoo.execute_pos_confirm("pos.order", "action_pos_order_paid", [[odoo_id]])
    rows = odoo.execute_kw(
        "pos.order", "read", [[odoo_id]], {"fields": _POS_ORDER_READBACK_FIELDS}
    )
    if not rows:
        raise OdooWriteError(f"POS order read-back failed for Odoo id {odoo_id}")
    row = rows[0]
    session_back = row.get("session_id")
    session_back_id = session_back[0] if isinstance(session_back, list) else session_back
    if (
        row.get("state") != "paid"
        or Decimal(str(row.get("amount_total"))) != total
        or Decimal(str(row.get("amount_paid"))) != total
        or session_back_id != session_id
    ):
        raise OdooWriteError(
            f"POS order read-back mismatch for Odoo id {odoo_id} "
            f"(state '{row.get('state')}', total {row.get('amount_total')})"
        )
    back_ids = row.get("lines") or []
    back_lines = odoo.execute_kw(
        "pos.order.line",
        "read",
        [list(back_ids)],
        {"fields": _POS_LINE_READBACK_FIELDS},
    )
    if len(back_lines) != len(lines):
        raise OdooWriteError(
            f"POS order {odoo_id} read back {len(back_lines)} line(s), "
            f"the proposal holds {len(lines)}"
        )

    def _key_product(row_item: dict) -> int:
        ref = row_item.get("product_id")
        return ref[0] if isinstance(ref, list) else int(ref)

    proposed_sorted = sorted(lines, key=lambda item: (item.product_id, item.quantity))
    back_sorted = sorted(
        back_lines, key=lambda item: (_key_product(item), Decimal(str(item["qty"])))
    )
    for proposed, back in zip(proposed_sorted, back_sorted, strict=False):
        if (
            _key_product(back) != proposed.product_id
            or Decimal(str(back.get("qty"))) != proposed.quantity
            or Decimal(str(back.get("price_unit"))) != proposed.price_unit
        ):
            raise OdooWriteError(
                f"POS order {odoo_id} line read-back mismatch "
                f"(product {_key_product(back)})"
            )
    _audit(
        session,
        business_id=business_id,
        actor_subject=actor_subject,
        action="odoo.pos.sale",
        target_type="odoo.pos.order",
        target_id=odoo_id,
        summary=(
            f"cashier sale on POS session {session_id}: "
            f"{len(lines)} line(s), total {total}"
        ),
    )
    return odoo_id
