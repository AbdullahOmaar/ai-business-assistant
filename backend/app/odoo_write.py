"""Odoo write path (Phase 3 tasks 3C-1 + 3C-2) — gated writes behind B6.

3C-1 proved Hasso can write to Odoo through gated keys on a FRESH
instance only. 3C-2 turns the spike into the governed write path:

- ONE key per write capability, each DEFAULT OFF and separate
  from ``odoo.link`` and from each other: ``odoo.write.partner.create``,
  ``odoo.write.partner.update``, ``odoo.write.invoice.create``.
  The single 3C-1 spike key ``odoo.write`` is retired — a business
  that only has it set enables NO write. Enabling the read link
  never enables a write, and enabling one capability never enables
  another.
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
- THREE operations only, all through ``OdooClient.execute_write``
  (whose allowlist is exactly ``create`` + ``write`` — no unlink,
  no ``action_*``): create a partner, update a partner, create a
  DRAFT customer invoice. Every operation reads the row back and
  refuses (designed error, no write recorded) on any mismatch.
  The execution primitives (``_create_partner`` etc.) are internal:
  no write path exists outside the proposal flow.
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
  contract only (``WRITE_CONTRACT``: res.partner + account.move +
  account.move.line) — a clean instance has no 3B modules
  installed, so the full read contract would fail before any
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
    CAPABILITY_PARTNER_CREATE,
    CAPABILITY_PARTNER_UPDATE,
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
    session: Session, *, business_id: UUID, proposal_id: UUID
) -> OdooWriteProposal:
    proposal = get_proposal(session, business_id=business_id, proposal_id=proposal_id)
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
    - The claim to ``executing`` is flushed before dispatch, so a
      second concurrent execute cannot dispatch the same payload
      again. A failed dispatch releases the claim back to
      ``approved`` — the approval is not burned.
    - The gates are re-checked at execution time (a key switched
      off between approval and execution refuses), and an update
      re-reads the row's ``write_date`` first: a moved value is a
      conflict refusal, not a write.
    """
    proposal = _load_proposal(session, business_id=business_id, proposal_id=proposal_id)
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
        odoo = _client_for(session, business_id=business_id, client=client)
        payload = proposal.payload
        if proposal.capability == CAPABILITY_PARTNER_UPDATE:
            _check_conflict(odoo, odoo_id=int(payload["odoo_id"]),
                            expected_write_date=str(payload["expected_write_date"]))
        if proposal.capability == CAPABILITY_PARTNER_CREATE:
            odoo_id = _create_partner(
                session,
                business_id=business_id,
                client=odoo,
                actor_subject=proposal.approver_subject or "odoo.write",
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
                actor_subject=proposal.approver_subject or "odoo.write",
                odoo_id=int(payload["odoo_id"]),
                **fields,
            )
            odoo_id = int(payload["odoo_id"])
            target_type = "odoo.res.partner"
        else:  # CAPABILITY_INVOICE_CREATE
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
                actor_subject=proposal.approver_subject or "odoo.write",
                partner_id=int(payload["partner_id"]),
                lines=lines,
                ref=payload.get("ref"),
            )
            target_type = "odoo.account.move"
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
