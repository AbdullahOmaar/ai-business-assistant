"""Odoo read sync (Phase 3 task 3A-2).

A full read sync in client-instance shape, built on 3A-1's connector:
customers + invoices, incremental by ``write_date``, count-matched
against ``search_count``, with a diff report per run. READ-ONLY:
the sync never calls an Odoo write method — the connector refuses
them locally — and it creates no Hasso records except the synced
Customer/Invoice rows and their link-store rows.

Sync semantics (all documented decisions):
- Source of truth is Odoo for the synced fields. A Hasso-side edit
  to a synced field is overwritten when Odoo's row changes again.
- Incremental: a per-entity ``write_date`` watermark (a
  BusinessSetting row). First run has no watermark and reads the
  whole domain; later runs read only rows with a newer
  ``write_date``. The watermark advances over EVERY fetched row —
  including folded children, skipped rows and refunds — so a row is
  never re-fetched once seen.
- Link store (``app.models.odoo.OdooLink``): one row per synced
  Odoo record. A second run finds the link and updates in place —
  never duplicates. Deletes in Odoo are NOT detected (no delete
  signal in the read API surface used here): a record deleted in
  Odoo stays in Hasso and the count check reports the mismatch.
- Child contacts (``parent_id`` set) are FOLDED under their
  parent's Customer (the plan's flatten policy): no independent
  Customer is created. The child's data lands as one contact line
  in the parent's notes, tagged ``[Odoo #<id>]`` so the line is
  findable and replaceable on later changes, and a
  ``customer_contact`` link row records the fold (idempotency).
  A child whose parent is not itself a synced customer is skipped
  with a diff entry (designed, never silent).
- Invoices: only ``out_invoice`` rows become Hasso Invoices.
  ``out_refund`` rows are COUNTED and reported as seen-not-
  imported — no credit-note alternative is implemented (the
  owner's decision is frozen) and no refund ever enters a total.
  Money: one invoice's amounts come from its UNSIGNED fields
  (the invoice's own currency — 3A-3 spike: an EGP invoice's
  signed total is the USD conversion, not the EGP amount);
  COMBINED-stream netting still uses the SIGNED fields only
  (``app.odoo_money`` — refunds enter with their negative sign).
- Invoice state map is CLOSED in 3A-3 with synthetic data on
  the demo instance (draft -> draft, posted -> issued, cancel
  -> void; posted lands as issued regardless of payment_state).
- Count matching: per entity, the live ``search_count`` of the
  full domain must equal the CURRENT Hasso state: linked rows +
  folded rows + skipped rows (+ refunds seen, on the invoice
  side). The totals are reconciled from current state every run
  — never accumulated — because a row can move from skipped to
  linked (an unnamed draft gets posted, a skipped child gains a
  synced parent). A mismatch is reported, never auto-fixed. The
  check has three parts: the equality, non-negative remainders
  (``skipped_total >= 0`` and ``refunds_seen >= 0``) — the
  remainder is derived, so the equality alone is an arithmetic
  identity (QA CR on #522: a deleted synced row left ``matched``
  True) — AND a per-row existence check (3A-3, closes the 3A-2
  residual limitation): every linked Odoo id is re-read against
  the full live domain in one id-only ``search_read``; a linked
  id the domain no longer returns fails the check even when
  existing skip-slack absorbs the deletion in the remainder.
  A negative skipped total means Hasso holds links for rows
  Odoo no longer returns (deletes), and fails the check. A
  missing link is reported in the diff (``link_missing``) and
  the Hasso row is KEPT — the check never auto-fixes, and it
  does not distinguish a deleted row from an archived/out-of-
  scope one: both simply leave the live domain.
- The diff report lists every material change of the run; an
  unchanged second run has an EMPTY diff (the plan's acceptance).
- Preconditions, in order: the ``odoo.link`` switch is ON, the
  handshake passes (``connect_business``), and only then does any
  data read happen. Flush-only persistence: the caller owns the
  transaction.
- POS orders (3B-1, scan report ``3b1-pos-field-scan.md``): the
  same contract as invoices, one more entity. Only non-refund
  ``pos.order`` rows become Hasso CustomerOrders (state map
  draft -> draft, paid -> confirmed, done -> fulfilled, cancel
  -> cancelled, verified live). ``is_refund`` rows are COUNTED
  and reported as seen-not-imported — a refund carries a
  negative header total and negative quantities, which would
  violate Hasso's nonnegative-totals and quantity CHECKs; no
  refund ever enters a total (same frozen credit-note decision
  as invoices). Unnamed drafts (name ``'/'``) are skipped and
  counted, like invoice drafts. A POS order has no
  ``amount_untaxed`` header field, so the subtotal is derived
  as the sum of the imported lines' ``price_subtotal``; the
  line description is ``full_product_name`` with fallback to
  the product display name. Lines with ``qty <= 0`` are skipped
  and counted (a zero-qty line is legal in Odoo, illegal in
  Hasso). Walk-in orders (no partner) sync with
  ``customer_id=None``; an order whose partner is not a synced
  customer is skipped. A POS order invoiced in Odoo also
  appears as an Invoice through the invoice stream (the
  double-stream is documented, not deduplicated — the two
  streams count their own domains).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    BusinessSetting,
    Customer,
    CustomerOrder,
    CustomerOrderLine,
    Invoice,
    InvoiceLine,
    OdooLink,
)
from app.odoo_client import OdooClient
from app.odoo_money import partition_customer_moves
from app.odoo_policies import (
    CUSTOMER_NAME_CAP,
    CUSTOMER_NOTES_CAP,
    INVOICE_NOTES_CAP,
    LINE_DESCRIPTION_CAP,
    compose_address,
    currency_code,
    line_discount_amount,
    many2one_id,
    map_invoice_state,
    map_pos_order_state,
    money_decimal,
    odoo_date_to_datetime,
    odoo_datetime_to_datetime,
    pos_order_line_description,
    quantity_decimal,
    strip_html,
    truncate_text,
)
from app.odoo_service import connect_business
from app.odoo_settings import odoo_connection_config, odoo_link_enabled

#: Odoo domains (the study's verified scopes).
CUSTOMER_DOMAIN: list = [("customer_rank", ">", 0)]
MOVE_DOMAIN: list = [("move_type", "in", ["out_invoice", "out_refund"])]
# The refund slice of MOVE_DOMAIN, counted live for reconciliation.
REFUND_DOMAIN: list = [("move_type", "=", "out_refund")]
#: POS orders: the whole company scope the API user can see —
#: company isolation is enforced server-side by the API user's
#: record rules (3B-1 scan: an explicit company-2 domain returns
#: 0 for the single-company API user), so no company filter is
#: applied here; adding one would hide a scope regression.
POS_DOMAIN: list = []
# The refund slice of POS_DOMAIN, counted live for reconciliation.
REFUND_POS_DOMAIN: list = [("is_refund", "=", True)]

#: Read page size (the study's pagination pattern).
PAGE_SIZE = 100

#: BusinessSetting keys for sync state.
WATERMARK_KEY_TEMPLATE = "odoo.watermark.{model}"
LAST_SYNC_REPORT_KEY = "odoo.last_sync_report"

#: Link-store entity types.
ENTITY_CUSTOMER = "customer"
ENTITY_INVOICE = "invoice"
ENTITY_CUSTOMER_CONTACT = "customer_contact"
ENTITY_POS_ORDER = "pos_order"

#: Contact-line marker: "[Odoo #<id>]" makes a folded line
#: findable and replaceable on later changes.
_CONTACT_LINE_PREFIX = "• [Odoo #"


class OdooSyncError(RuntimeError):
    """A sync refusal: a designed error, never a silent skip."""


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


@dataclass
class SyncDiff:
    """One material fact of a sync run."""

    entity: str
    odoo_id: int
    action: str
    detail: str

    def as_dict(self) -> dict[str, object]:
        return {
            "entity": self.entity,
            "odoo_id": self.odoo_id,
            "action": self.action,
            "detail": self.detail,
        }


@dataclass
class EntityCounts:
    """Per-entity accounting of one run + the current-state totals.

    ``created``/``updated``/``folded``/``skipped`` count what THIS
    run did; ``linked_total``/``folded_total``/``skipped_total`` /
    ``refunds_seen`` describe the CURRENT reconciled state (live
    domain vs what Hasso holds now)."""

    odoo_total: int = 0
    created: int = 0
    updated: int = 0
    folded: int = 0
    skipped: int = 0
    refunds_seen: int = 0
    linked_total: int = 0
    folded_total: int = 0
    skipped_total: int = 0
    #: Linked Odoo ids the live domain no longer returns (3A-3
    #: per-row existence check, catalog AB-T-ODO-015).
    missing_links: tuple[int, ...] = ()

    @property
    def matched(self) -> bool:
        """Live domain total == everything accounted for (refunds
        are counted on the invoice side: seen, never imported) —
        AND every derived remainder is non-negative AND no linked
        row is missing from the live domain. The remainder
        (``skipped_total``) is derived, so the equality alone is an
        arithmetic identity: a synced row deleted in Odoo drives
        the remainder negative while the equality still holds
        (QA CR on #522). A negative remainder means Hasso holds
        links for rows Odoo no longer returns (deletes), and fails
        the check. The per-row existence check (3A-3) closes the
        remaining hole: a deletion absorbed by existing skip-slack
        (the remainder stays >= 0 because a previously skipped
        row also left the domain) is caught because the deleted
        id is absent from the live id set."""
        return (
            self.odoo_total
            == self.linked_total
            + self.folded_total
            + self.skipped_total
            + self.refunds_seen
        ) and self.skipped_total >= 0 and self.refunds_seen >= 0 and not self.missing_links

    def as_dict(self) -> dict[str, object]:
        return {
            "odoo_total": self.odoo_total,
            "created": self.created,
            "updated": self.updated,
            "folded": self.folded,
            "skipped": self.skipped,
            "refunds_seen": self.refunds_seen,
            "linked_total": self.linked_total,
            "folded_total": self.folded_total,
            "skipped_total": self.skipped_total,
            "missing_links": sorted(self.missing_links),
            "matched": self.matched,
        }


@dataclass
class SyncReport:
    """The complete result of one sync run for one business."""

    business_id: str
    instance_url: str
    database: str
    ran_at: str
    customers: EntityCounts = field(default_factory=EntityCounts)
    invoices: EntityCounts = field(default_factory=EntityCounts)
    pos_orders: EntityCounts = field(default_factory=EntityCounts)
    diffs: list[SyncDiff] = field(default_factory=list)
    lines_filtered: int = 0

    @property
    def matched(self) -> bool:
        return (
            self.customers.matched
            and self.invoices.matched
            and self.pos_orders.matched
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "business_id": self.business_id,
            "instance_url": self.instance_url,
            "database": self.database,
            "ran_at": self.ran_at,
            "customers": self.customers.as_dict(),
            "invoices": self.invoices.as_dict(),
            "pos_orders": self.pos_orders.as_dict(),
            "matched": self.matched,
            "lines_filtered": self.lines_filtered,
            "diffs": [d.as_dict() for d in self.diffs],
        }

    def to_json(self) -> str:
        return json.dumps(self.as_dict(), ensure_ascii=False, sort_keys=True)


# ---------------------------------------------------------------------------
# Link store + sync state helpers
# ---------------------------------------------------------------------------


def _find_link(
    session: Session,
    *,
    business_id: UUID,
    entity_type: str,
    odoo_id: int,
) -> OdooLink | None:
    return session.scalar(
        select(OdooLink).where(
            OdooLink.business_id == business_id,
            OdooLink.source == "odoo",
            OdooLink.entity_type == entity_type,
            OdooLink.odoo_id == odoo_id,
        )
    )


def _link_count(
    session: Session, *, business_id: UUID, entity_type: str
) -> int:
    return session.scalar(
        select(func.count())
        .select_from(OdooLink)
        .where(
            OdooLink.business_id == business_id,
            OdooLink.source == "odoo",
            OdooLink.entity_type == entity_type,
        )
    ) or 0


def _link_ids(
    session: Session, *, business_id: UUID, entity_type: str
) -> set[int]:
    """All linked Odoo ids of one entity type for a business."""
    return set(
        session.scalars(
            select(OdooLink.odoo_id).where(
                OdooLink.business_id == business_id,
                OdooLink.source == "odoo",
                OdooLink.entity_type == entity_type,
            )
        )
    )


def _missing_link_ids(
    client: OdooClient,
    *,
    model: str,
    domain: list,
    linked_ids: set[int],
) -> list[int]:
    """Per-row existence check (3A-3, catalog AB-T-ODO-015): the
    linked ids the FULL live domain no longer returns, in one
    id-only ``search_read`` (not watermarked — a deleted row has
    no new write_date to fetch). A missing id means the row left
    the domain — deleted in Odoo, archived, or out of scope — and
    is reported, never auto-fixed; the check does not distinguish
    the causes. Empty when nothing is linked."""
    if not linked_ids:
        return []
    rows = client.execute_kw(
        model,
        "search_read",
        [list(domain) + [("id", "in", sorted(linked_ids))]],
        {"fields": ["id"]},
    )
    present = {int(row["id"]) for row in rows}
    return sorted(linked_ids - present)


def _report_missing_links(
    report_counts: EntityCounts,
    *,
    entity: str,
    missing: list[int],
    report: SyncReport,
) -> None:
    """Record missing links on the counts and as diff entries."""
    report_counts.missing_links = tuple(missing)
    for odoo_id in missing:
        report.diffs.append(
            SyncDiff(
                entity=entity,
                odoo_id=odoo_id,
                action="link_missing",
                detail=(
                    "linked row no longer returned by the live domain "
                    "(deleted in Odoo or out of scope); Hasso row kept "
                    "— no auto-fix"
                ),
            )
        )


def _create_link(
    session: Session,
    *,
    business_id: UUID,
    entity_type: str,
    odoo_id: int,
    hasso_id: UUID,
) -> OdooLink:
    """Insert a link row. For the 1:1 types (customer, invoice,
    pos_order) the reverse direction is enforced here too: a
    Hasso id already mapped to a DIFFERENT Odoo id is a loud
    refusal, not a silent second row. ``customer_contact`` rows
    are exempt by design — several children fold under one
    parent."""
    if entity_type in (ENTITY_CUSTOMER, ENTITY_INVOICE, ENTITY_POS_ORDER):
        clash = session.scalar(
            select(OdooLink).where(
                OdooLink.business_id == business_id,
                OdooLink.source == "odoo",
                OdooLink.entity_type == entity_type,
                OdooLink.hasso_id == hasso_id,
            )
        )
        if clash is not None and clash.odoo_id != odoo_id:
            raise OdooSyncError(
                f"Hasso {entity_type} {hasso_id} is already linked to "
                f"Odoo id {clash.odoo_id}; refusing to also link "
                f"Odoo id {odoo_id}"
            )
    link = OdooLink(
        business_id=business_id,
        source="odoo",
        entity_type=entity_type,
        odoo_id=odoo_id,
        hasso_id=hasso_id,
    )
    session.add(link)
    session.flush()
    return link


def _get_watermark(session: Session, *, business_id: UUID, model: str) -> str | None:
    return session.scalar(
        select(BusinessSetting.setting_value).where(
            BusinessSetting.business_id == business_id,
            BusinessSetting.setting_key
            == WATERMARK_KEY_TEMPLATE.format(model=model),
        )
    )


def _set_watermark(
    session: Session, *, business_id: UUID, model: str, value: str
) -> None:
    key = WATERMARK_KEY_TEMPLATE.format(model=model)
    row = session.scalar(
        select(BusinessSetting).where(
            BusinessSetting.business_id == business_id,
            BusinessSetting.setting_key == key,
        )
    )
    if row is None:
        session.add(
            BusinessSetting(
                business_id=business_id, setting_key=key, setting_value=value
            )
        )
    else:
        row.setting_value = value
    session.flush()


def _save_summary(
    session: Session, *, business_id: UUID, report: SyncReport
) -> None:
    """Persist the compact last-sync summary (counts only — the
    full diff list lives in the returned report, not in settings).
    Capped to the 1000-char setting value like the scan report."""
    payload = {
        "business_id": report.business_id,
        "ran_at": report.ran_at,
        "customers": {
            "linked_total": report.customers.linked_total,
            "folded_total": report.customers.folded_total,
            "skipped_total": report.customers.skipped_total,
            "missing_links": len(report.customers.missing_links),
            "matched": report.customers.matched,
        },
        "invoices": {
            "linked_total": report.invoices.linked_total,
            "refunds_seen_total": report.invoices.refunds_seen,
            "skipped_total": report.invoices.skipped_total,
            "missing_links": len(report.invoices.missing_links),
            "matched": report.invoices.matched,
        },
        "pos_orders": {
            "linked_total": report.pos_orders.linked_total,
            "refunds_seen_total": report.pos_orders.refunds_seen,
            "skipped_total": report.pos_orders.skipped_total,
            "missing_links": len(report.pos_orders.missing_links),
            "matched": report.pos_orders.matched,
        },
        "matched": report.matched,
    }
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    row = session.scalar(
        select(BusinessSetting).where(
            BusinessSetting.business_id == business_id,
            BusinessSetting.setting_key == LAST_SYNC_REPORT_KEY,
        )
    )
    if row is None:
        session.add(
            BusinessSetting(
                business_id=business_id,
                setting_key=LAST_SYNC_REPORT_KEY,
                setting_value=text,
            )
        )
    else:
        row.setting_value = text
    session.flush()


# ---------------------------------------------------------------------------
# Contact folding (the plan's flatten policy)
# ---------------------------------------------------------------------------


def _contact_line(child_row: dict) -> str:
    """One folded contact line, tagged with the child's Odoo id so
    it is findable and replaceable on later changes."""
    name = (child_row.get("name") or "").strip() or "(unnamed)"
    phone = (child_row.get("phone") or "").strip()
    line = f"{_CONTACT_LINE_PREFIX}{child_row['id']}] {name}"
    if phone:
        line += f" — {phone}"
    return line


def _split_notes(notes: str | None) -> tuple[str, dict[int, str]]:
    """Split stored notes into (base text, {child odoo id: line}).
    Contact lines are the ones starting with the marker."""
    base_lines: list[str] = []
    contacts: dict[int, str] = {}
    for line in (notes or "").split("\n"):
        stripped = line.strip()
        if stripped.startswith(_CONTACT_LINE_PREFIX):
            try:
                odoo_id = int(
                    stripped[len(_CONTACT_LINE_PREFIX) :].split("]", 1)[0]
                )
            except ValueError:
                base_lines.append(line)
                continue
            contacts[odoo_id] = line
        elif stripped:
            base_lines.append(line)
    return "\n".join(base_lines), contacts


def _join_notes(base: str, contacts: dict[int, str]) -> str:
    lines = [base] if base else []
    for odoo_id in sorted(contacts):
        lines.append(contacts[odoo_id])
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Row mapping
# ---------------------------------------------------------------------------


def _customer_fields(row: dict) -> tuple[dict, list[str]]:
    """Map one res.partner row to Customer fields. Returns
    (fields, truncation notes). The folded contact lines are NOT
    part of this mapping — the caller preserves them."""
    name, name_truncated = truncate_text(
        (row.get("name") or "").strip(), CUSTOMER_NAME_CAP
    )
    address, address_truncated = compose_address(row)
    notes, notes_truncated = truncate_text(
        strip_html(row.get("comment")), CUSTOMER_NOTES_CAP
    )
    truncations: list[str] = []
    if name_truncated:
        truncations.append("name cut at 160 chars")
    if address_truncated:
        truncations.append("address cut at 500 chars")
    if notes_truncated:
        truncations.append("notes cut at 1000 chars")
    phone = (row.get("phone") or "").strip() or None
    if phone and len(phone) > 32:
        phone, _ = truncate_text(phone, 32)
        truncations.append("phone cut at 32 chars")
    email = (row.get("email") or "").strip() or None
    return {
        "name": name,
        "email": email,
        "phone": phone,
        "address": address,
        "notes": notes,
        "is_active": bool(row.get("active", True)),
    }, truncations


def _invoice_fields(
    row: dict, *, customer_id: UUID | None, lines: list[dict]
) -> tuple[dict, list[dict], list[str]]:
    """Map one account.move row (+ its product lines) to Invoice
    fields and InvoiceLine field dicts. Returns (header, lines,
    truncation notes). Raises OdooPolicyError / OdooMoneyError on
    unmappable money, currency or state — loudly, never guessed."""
    status = map_invoice_state(row.get("state"))
    code = currency_code(row.get("currency_id"))
    # A single invoice's amounts come from the UNSIGNED fields —
    # the amounts in the invoice's own currency. The SIGNED fields
    # are the company-currency conversion (3A-3 spike, live: an
    # EGP invoice carries amount_total 5000 but
    # amount_total_signed 104.17 — storing the signed value under
    # the EGP code would mislabel USD as EGP). Signed fields stay
    # the rule for COMBINED-stream netting only (odoo_money:
    # refunds enter a net total with their negative sign); the
    # per-invoice header is one currency, one amount.
    subtotal = money_decimal(row.get("amount_untaxed"))
    tax_total = money_decimal(row.get("amount_tax"))
    total = money_decimal(row.get("amount_total"))
    discount_total = Decimal("0.00")
    line_dicts: list[dict] = []
    truncations: list[str] = []
    for line in lines:
        description, truncated = truncate_text(
            (line.get("name") or "").strip(), LINE_DESCRIPTION_CAP
        )
        if truncated:
            truncations.append(
                f"line {line.get('id')} description cut at 300 chars"
            )
        discount_total += line_discount_amount(
            line.get("quantity"), line.get("price_unit"), line.get("discount")
        )
        line_dicts.append(
            {
                "description": description,
                "quantity": quantity_decimal(line.get("quantity")),
                "unit_price": money_decimal(line.get("price_unit")),
                "line_total": money_decimal(line.get("price_subtotal")),
                "odoo_line_id": line.get("id"),
            }
        )
    notes, notes_truncated = truncate_text(
        strip_html(row.get("narration")), INVOICE_NOTES_CAP
    )
    if notes_truncated:
        truncations.append("notes cut at 2000 chars")
    header = {
        "customer_id": customer_id,
        "invoice_number": (row.get("name") or "").strip(),
        "status": status,
        "currency_code": code,
        "issue_date": odoo_date_to_datetime(row.get("invoice_date")),
        "due_date": odoo_date_to_datetime(row.get("invoice_date_due")),
        "subtotal": subtotal,
        "tax_total": tax_total,
        "discount_total": discount_total,
        "total": total,
        "notes": notes or None,
    }
    return header, line_dicts, truncations


def _pos_order_fields(
    row: dict, *, customer_id: UUID | None, lines: list[dict]
) -> tuple[dict, list[dict], list[str]]:
    """Map one pos.order row (+ its product lines) to
    CustomerOrder fields and CustomerOrderLine field dicts.
    Returns (header, lines, truncation notes). Raises
    OdooPolicyError on unmappable money, currency or state —
    loudly, never guessed.

    Money (3B-1 scan): a POS order has no ``amount_untaxed``
    header field, so the subtotal is derived as the sum of the
    imported lines' ``price_subtotal``; ``tax_total`` and
    ``total`` come from the UNSIGNED header fields (the order's
    own currency — the same rule as invoices, 3A-3). The
    discount_total is computed from the lines and is
    informational only: the discount is already inside
    ``price_subtotal``. Lines with ``qty <= 0`` never reach
    here — the caller skips them (a zero-qty line is legal in
    Odoo and would violate Hasso's quantity CHECK). Refund
    orders never reach here either (seen, never imported)."""
    status = map_pos_order_state(row.get("state"))
    code = currency_code(row.get("currency_id"))
    tax_total = money_decimal(row.get("amount_tax"))
    total = money_decimal(row.get("amount_total"))
    subtotal = Decimal("0.00")
    discount_total = Decimal("0.00")
    line_dicts: list[dict] = []
    truncations: list[str] = []
    for line in lines:
        description, truncated = truncate_text(
            pos_order_line_description(line), LINE_DESCRIPTION_CAP
        )
        if truncated:
            truncations.append(
                f"line {line.get('id')} description cut at 300 chars"
            )
        discount_total += line_discount_amount(
            line.get("qty"), line.get("price_unit"), line.get("discount")
        )
        line_total = money_decimal(line.get("price_subtotal"))
        subtotal += line_total
        line_dicts.append(
            {
                "description": description,
                "quantity": quantity_decimal(line.get("qty")),
                "unit_price": money_decimal(line.get("price_unit")),
                "line_total": line_total,
                "odoo_line_id": line.get("id"),
            }
        )
    header = {
        "customer_id": customer_id,
        "order_number": (row.get("name") or "").strip(),
        "status": status,
        "currency_code": code,
        "created_at": odoo_datetime_to_datetime(row.get("date_order")),
        "subtotal": subtotal,
        "tax_total": tax_total,
        "discount_total": discount_total,
        "total": total,
        "notes": None,
    }
    return header, line_dicts, truncations


# ---------------------------------------------------------------------------
# Paged reading
# ---------------------------------------------------------------------------


def _read_pages(
    client: OdooClient,
    *,
    model: str,
    domain: list,
    fields: list[str],
) -> list[dict]:
    """All rows of a domain, in id order, page by page (the study's
    count-then-read pattern)."""
    rows: list[dict] = []
    offset = 0
    while True:
        page = client.execute_kw(
            model,
            "search_read",
            [domain],
            {
                "fields": fields,
                "order": "id",
                "limit": PAGE_SIZE,
                "offset": offset,
            },
        )
        rows.extend(page)
        if len(page) < PAGE_SIZE:
            break
        offset += PAGE_SIZE
    return rows


def _max_write_date(rows: list[dict], current: str | None) -> str | None:
    """The newest write_date seen (Odoo datetimes compare
    lexicographically in their fixed format)."""
    best = current
    for row in rows:
        value = row.get("write_date")
        if isinstance(value, str) and value and (best is None or value > best):
            best = value
    return best


def _field_changed(current: object, new: object) -> bool:
    """Header comparison that treats datetimes as equal when their
    wall-clock values match: sqlite strips tzinfo on read-back
    (PostgreSQL keeps it), so a naive stored value and an aware
    new value for the same instant must not count as a change —
    otherwise every re-fetch of a changed row reports a spurious
    'updated' diff on sqlite-backed runs (the operator script's
    default database is sqlite). Odoo always sends UTC and the
    policies always attach UTC, so wall-clock equality IS
    semantic equality here."""
    if isinstance(current, datetime) and isinstance(new, datetime):
        return current.replace(tzinfo=None) != new.replace(tzinfo=None)
    return current != new


# ---------------------------------------------------------------------------
# Entity syncs
# ---------------------------------------------------------------------------


def _sync_customers(
    session: Session,
    *,
    business_id: UUID,
    client: OdooClient,
    report: SyncReport,
) -> str | None:
    from app.odoo_contracts import MODEL_CONTRACTS

    watermark = _get_watermark(session, business_id=business_id, model="res.partner")
    domain = list(CUSTOMER_DOMAIN)
    if watermark:
        domain.append(("write_date", ">", watermark))
    total = client.execute_kw(
        "res.partner", "search_count", [CUSTOMER_DOMAIN], {}
    )
    report.customers.odoo_total = int(total)
    rows = _read_pages(
        client,
        model="res.partner",
        domain=domain,
        fields=list(MODEL_CONTRACTS["res.partner"].keys()),
    )
    new_watermark = _max_write_date(rows, watermark)
    for row in rows:
        odoo_id = int(row["id"])
        parent_id = many2one_id(row.get("parent_id"))
        if parent_id is not None:
            _fold_child(
                session,
                business_id=business_id,
                row=row,
                parent_odoo_id=parent_id,
                report=report,
            )
            continue
        fields, truncations = _customer_fields(row)
        link = _find_link(
            session,
            business_id=business_id,
            entity_type=ENTITY_CUSTOMER,
            odoo_id=odoo_id,
        )
        if link is None:
            customer = Customer(business_id=business_id, **fields)
            session.add(customer)
            session.flush()
            _create_link(
                session,
                business_id=business_id,
                entity_type=ENTITY_CUSTOMER,
                odoo_id=odoo_id,
                hasso_id=customer.id,
            )
            report.customers.created += 1
            detail = f"customer {fields['name']!r} created"
            if truncations:
                detail += f" ({'; '.join(truncations)})"
            report.diffs.append(
                SyncDiff(
                    entity="customer",
                    odoo_id=odoo_id,
                    action="created",
                    detail=detail,
                )
            )
            continue
        customer = session.get(Customer, link.hasso_id)
        if customer is None or customer.business_id != business_id:
            raise OdooSyncError(
                f"link for Odoo partner {odoo_id} points at a missing "
                "or foreign Customer; refusing to recreate silently"
            )
        _, contacts = _split_notes(customer.notes)
        fields["notes"] = _join_notes(fields["notes"], contacts)
        changed = [
            key
            for key, value in fields.items()
            if getattr(customer, key) != value
        ]
        if changed:
            for key, value in fields.items():
                setattr(customer, key, value)
            session.flush()
            report.customers.updated += 1
            report.diffs.append(
                SyncDiff(
                    entity="customer",
                    odoo_id=odoo_id,
                    action="updated",
                    detail=f"fields changed: {', '.join(sorted(changed))}",
                )
            )
    report.customers.linked_total = _link_count(
        session, business_id=business_id, entity_type=ENTITY_CUSTOMER
    )
    report.customers.folded_total = _link_count(
        session, business_id=business_id, entity_type=ENTITY_CUSTOMER_CONTACT
    )
    # Current-state reconciliation, not a cumulative count: a row
    # can move from skipped to linked (an unnamed draft gets posted,
    # a skipped child gains a synced parent), so the totals are
    # derived from what Hasso holds NOW against the live domain.
    # A negative skipped_total means Hasso holds links for rows
    # Odoo no longer returns (deletes) — the check fails loudly.
    report.customers.skipped_total = (
        report.customers.odoo_total
        - report.customers.linked_total
        - report.customers.folded_total
    )
    # Per-row existence check (3A-3): a deletion absorbed by
    # existing skip-slack keeps the remainder >= 0, so the
    # remainder alone cannot see it — the missing id can.
    missing: list[int] = []
    for entity_type in (ENTITY_CUSTOMER, ENTITY_CUSTOMER_CONTACT):
        missing.extend(
            _missing_link_ids(
                client,
                model="res.partner",
                domain=CUSTOMER_DOMAIN,
                linked_ids=_link_ids(
                    session,
                    business_id=business_id,
                    entity_type=entity_type,
                ),
            )
        )
    _report_missing_links(
        report.customers,
        entity="customer",
        missing=sorted(set(missing)),
        report=report,
    )
    return new_watermark


def _fold_child(
    session: Session,
    *,
    business_id: UUID,
    row: dict,
    parent_odoo_id: int,
    report: SyncReport,
) -> None:
    """Fold one child contact under its parent's Customer (the
    flatten policy). The parent must already be a synced customer;
    parents are processed in id order, and Odoo ids grow with
    creation order, so a parent normally precedes its children —
    but the lookup below does not depend on order."""
    child_id = int(row["id"])
    parent_link = _find_link(
        session,
        business_id=business_id,
        entity_type=ENTITY_CUSTOMER,
        odoo_id=parent_odoo_id,
    )
    if parent_link is None:
        report.customers.skipped += 1
        report.diffs.append(
            SyncDiff(
                entity="customer",
                odoo_id=child_id,
                action="skipped",
                detail=(
                    f"child contact of Odoo partner {parent_odoo_id}, "
                    "whose parent is not a synced customer"
                ),
            )
        )
        return
    parent = session.get(Customer, parent_link.hasso_id)
    if parent is None or parent.business_id != business_id:
        raise OdooSyncError(
            f"link for Odoo partner {parent_odoo_id} points at a "
            "missing or foreign Customer; refusing to fold silently"
        )
    base, contacts = _split_notes(parent.notes)
    new_line = _contact_line(row)
    old_line = contacts.get(child_id)
    link = _find_link(
        session,
        business_id=business_id,
        entity_type=ENTITY_CUSTOMER_CONTACT,
        odoo_id=child_id,
    )
    is_new = link is None
    if old_line == new_line:
        # No material change (an unrelated field moved the row's
        # write_date): keep the existing line, ensure the link.
        if is_new:
            _create_link(
                session,
                business_id=business_id,
                entity_type=ENTITY_CUSTOMER_CONTACT,
                odoo_id=child_id,
                hasso_id=parent.id,
            )
        return
    contacts[child_id] = new_line
    merged, truncated = truncate_text(
        _join_notes(base, contacts), CUSTOMER_NOTES_CAP
    )
    if merged != parent.notes:
        parent.notes = merged
        session.flush()
    if is_new:
        _create_link(
            session,
            business_id=business_id,
            entity_type=ENTITY_CUSTOMER_CONTACT,
            odoo_id=child_id,
            hasso_id=parent.id,
        )
        report.customers.folded += 1
    detail = f"folded under parent Odoo #{parent_odoo_id}"
    if truncated:
        detail += " (parent notes cut at 1000 chars)"
    report.diffs.append(
        SyncDiff(
            entity="customer",
            odoo_id=child_id,
            action=(
                "child_contact_folded"
                if is_new
                else "child_contact_updated"
            ),
            detail=detail,
        )
    )


def _sync_invoices(
    session: Session,
    *,
    business_id: UUID,
    client: OdooClient,
    report: SyncReport,
) -> str | None:
    from app.odoo_contracts import MODEL_CONTRACTS

    watermark = _get_watermark(session, business_id=business_id, model="account.move")
    domain = list(MOVE_DOMAIN)
    if watermark:
        domain.append(("write_date", ">", watermark))
    total = client.execute_kw(
        "account.move", "search_count", [MOVE_DOMAIN], {}
    )
    report.invoices.odoo_total = int(total)
    rows = _read_pages(
        client,
        model="account.move",
        domain=domain,
        fields=list(MODEL_CONTRACTS["account.move"].keys()),
    )
    new_watermark = _max_write_date(rows, watermark)
    invoices, refunds = partition_customer_moves(rows)
    for row in refunds:
        report.diffs.append(
            SyncDiff(
                entity="invoice",
                odoo_id=int(row["id"]),
                action="refund_seen",
                detail=(
                    f"{row.get('name')} ({row.get('move_type')}) seen, "
                    "NOT imported — the credit-note decision is "
                    "owner-frozen; signed total "
                    f"{row.get('amount_total_signed')}"
                ),
            )
        )
    # One batched read for every invoice line on this page.
    line_ids: list[int] = []
    for row in invoices:
        value = row.get("invoice_line_ids") or []
        line_ids.extend(int(line_id) for line_id in value)
    lines_by_move: dict[int, list[dict]] = {}
    if line_ids:
        all_lines = client.execute_kw(
            "account.move.line",
            "read",
            [line_ids],
            {"fields": list(MODEL_CONTRACTS["account.move.line"].keys())},
        )
        for line in all_lines:
            if line.get("display_type") != "product":
                report.lines_filtered += 1
                continue
            move_id = many2one_id(line.get("move_id"))
            if move_id is None:
                continue
            lines_by_move.setdefault(move_id, []).append(line)
    for row in invoices:
        odoo_id = int(row["id"])
        if not row.get("name"):
            # Drafts have no number until Odoo assigns the sequence
            # on post — and no number may be invented (Hasso's
            # invoice_number is unique per business, so two unnamed
            # drafts would collide on ''). Skip it, counted: posting
            # moves its write_date, so the incremental run picks it
            # up with its real number.
            report.invoices.skipped += 1
            report.diffs.append(
                SyncDiff(
                    entity="invoice",
                    odoo_id=odoo_id,
                    action="skipped",
                    detail=(
                        "unnamed draft — no invoice number yet; "
                        "syncs when posted"
                    ),
                )
            )
            continue
        partner_odoo_id = many2one_id(row.get("partner_id"))
        customer_id = _resolve_invoice_customer(
            session, business_id=business_id, partner_odoo_id=partner_odoo_id
        )
        if customer_id is None:
            report.invoices.skipped += 1
            report.diffs.append(
                SyncDiff(
                    entity="invoice",
                    odoo_id=odoo_id,
                    action="skipped",
                    detail=(
                        f"{row.get('name')}: partner Odoo "
                        f"#{partner_odoo_id} is not a synced customer"
                    ),
                )
            )
            continue
        header, line_dicts, truncations = _invoice_fields(
            row,
            customer_id=customer_id,
            lines=lines_by_move.get(odoo_id, []),
        )
        link = _find_link(
            session,
            business_id=business_id,
            entity_type=ENTITY_INVOICE,
            odoo_id=odoo_id,
        )
        if link is None:
            invoice = Invoice(business_id=business_id, **header)
            session.add(invoice)
            session.flush()
            for line_fields in line_dicts:
                line_fields.pop("odoo_line_id", None)
                session.add(
                    InvoiceLine(
                        business_id=business_id,
                        invoice_id=invoice.id,
                        **line_fields,
                    )
                )
            session.flush()
            _create_link(
                session,
                business_id=business_id,
                entity_type=ENTITY_INVOICE,
                odoo_id=odoo_id,
                hasso_id=invoice.id,
            )
            report.invoices.created += 1
            detail = (
                f"invoice {header['invoice_number']} created "
                f"({len(line_dicts)} product lines)"
            )
            if truncations:
                detail += f" ({'; '.join(truncations)})"
            report.diffs.append(
                SyncDiff(
                    entity="invoice",
                    odoo_id=odoo_id,
                    action="created",
                    detail=detail,
                )
            )
            continue
        invoice = session.get(Invoice, link.hasso_id)
        if invoice is None or invoice.business_id != business_id:
            raise OdooSyncError(
                f"link for Odoo move {odoo_id} points at a missing or "
                "foreign Invoice; refusing to recreate silently"
            )
        changed = [
            key
            for key, value in header.items()
            if _field_changed(getattr(invoice, key), value)
        ]
        current_lines = [
            {
                "description": line.description,
                "quantity": line.quantity,
                "unit_price": line.unit_price,
                "line_total": line.line_total,
            }
            for line in invoice.lines
        ]
        new_lines = [
            {
                "description": line_fields["description"],
                "quantity": line_fields["quantity"],
                "unit_price": line_fields["unit_price"],
                "line_total": line_fields["line_total"],
            }
            for line_fields in line_dicts
        ]
        if changed or current_lines != new_lines:
            for key, value in header.items():
                setattr(invoice, key, value)
            invoice.lines.clear()
            for line_fields in line_dicts:
                line_fields.pop("odoo_line_id", None)
                session.add(
                    InvoiceLine(
                        business_id=business_id,
                        invoice_id=invoice.id,
                        **line_fields,
                    )
                )
            session.flush()
            report.invoices.updated += 1
            detail = "invoice updated"
            if changed:
                detail += f" (header: {', '.join(sorted(changed))})"
            if current_lines != new_lines:
                detail += f" ({len(new_lines)} product lines replaced)"
            if truncations:
                detail += f" ({'; '.join(truncations)})"
            report.diffs.append(
                SyncDiff(
                    entity="invoice",
                    odoo_id=odoo_id,
                    action="updated",
                    detail=detail,
                )
            )
    report.invoices.linked_total = _link_count(
        session, business_id=business_id, entity_type=ENTITY_INVOICE
    )
    # Current-state reconciliation (same reason as customers):
    # refunds are counted live from Odoo — a refund never becomes
    # an invoice, so the live refund count is the reconciled one.
    refunds_now = int(
        client.execute_kw(
            "account.move", "search_count", [REFUND_DOMAIN], {}
        )
    )
    report.invoices.refunds_seen = refunds_now
    report.invoices.skipped_total = (
        report.invoices.odoo_total
        - report.invoices.linked_total
        - refunds_now
    )
    # Per-row existence check (3A-3): same hole as customers — a
    # deletion absorbed by existing skip-slack is invisible to the
    # remainder, so the missing id is checked directly.
    _report_missing_links(
        report.invoices,
        entity="invoice",
        missing=_missing_link_ids(
            client,
            model="account.move",
            domain=MOVE_DOMAIN,
            linked_ids=_link_ids(
                session, business_id=business_id, entity_type=ENTITY_INVOICE
            ),
        ),
        report=report,
    )
    return new_watermark


def _sync_pos_orders(
    session: Session,
    *,
    business_id: UUID,
    client: OdooClient,
    report: SyncReport,
) -> str | None:
    """Sync POS orders (3B-1) on the invoice sync's contract:
    explicit pinned fields, ``order="id"``, ``search_count``
    before reading, lines in one batched read, incremental
    ``write_date`` watermark + count matching + diff report, and
    the per-row existence check (3A-3). Read-only: no Odoo
    write method is ever called."""
    from app.odoo_contracts import MODEL_CONTRACTS

    watermark = _get_watermark(session, business_id=business_id, model="pos.order")
    domain = list(POS_DOMAIN)
    if watermark:
        domain.append(("write_date", ">", watermark))
    total = client.execute_kw(
        "pos.order", "search_count", [POS_DOMAIN], {}
    )
    report.pos_orders.odoo_total = int(total)
    rows = _read_pages(
        client,
        model="pos.order",
        domain=domain,
        fields=list(MODEL_CONTRACTS["pos.order"].keys()),
    )
    new_watermark = _max_write_date(rows, watermark)
    refunds = [row for row in rows if row.get("is_refund")]
    orders = [row for row in rows if not row.get("is_refund")]
    for row in refunds:
        report.diffs.append(
            SyncDiff(
                entity="pos_order",
                odoo_id=int(row["id"]),
                action="refund_seen",
                detail=(
                    f"{row.get('name')} (is_refund) seen, NOT imported "
                    "— a refund carries a negative header total and "
                    "negative quantities, which would violate Hasso's "
                    "nonnegative-totals and quantity CHECKs; signed "
                    f"total {row.get('amount_total')}"
                ),
            )
        )
    # One batched read for every order line on this page (the
    # invoice pattern: ids collected from the header rows).
    line_ids: list[int] = []
    for row in orders:
        value = row.get("lines") or []
        line_ids.extend(int(line_id) for line_id in value)
    lines_by_order: dict[int, list[dict]] = {}
    if line_ids:
        all_lines = client.execute_kw(
            "pos.order.line",
            "read",
            [line_ids],
            {"fields": list(MODEL_CONTRACTS["pos.order.line"].keys())},
        )
        for line in all_lines:
            # A zero/negative-qty line is legal in Odoo (the 3B-1
            # spike shaped one: qty 0, subtotal 0) and illegal in
            # Hasso (quantity > 0 CHECK) — skip it, counted, never
            # silently. A zero-qty line contributes 0 to the
            # subtotal, so skipping it cannot diverge the totals.
            qty = line.get("qty")
            if qty is None or float(qty) <= 0:
                report.lines_filtered += 1
                continue
            order_id = many2one_id(line.get("order_id"))
            if order_id is None:
                continue
            lines_by_order.setdefault(order_id, []).append(line)
    for row in orders:
        odoo_id = int(row["id"])
        if not row.get("name") or row.get("name") == "/":
            # Drafts carry name '/' until Odoo assigns the sequence
            # on pay — and no number may be invented (Hasso's
            # order_number is unique per business, so unnamed
            # drafts would collide on ''). Skip it, counted:
            # paying moves its write_date, so the incremental run
            # picks it up with its real number. (Same rule as
            # invoice drafts, 3A-2.)
            report.pos_orders.skipped += 1
            report.diffs.append(
                SyncDiff(
                    entity="pos_order",
                    odoo_id=odoo_id,
                    action="skipped",
                    detail=(
                        "unnamed draft — no order number yet; "
                        "syncs when paid"
                    ),
                )
            )
            continue
        partner_odoo_id = many2one_id(row.get("partner_id"))
        customer_id = _resolve_invoice_customer(
            session, business_id=business_id, partner_odoo_id=partner_odoo_id
        ) if partner_odoo_id is not None else None
        if partner_odoo_id is not None and customer_id is None:
            report.pos_orders.skipped += 1
            report.diffs.append(
                SyncDiff(
                    entity="pos_order",
                    odoo_id=odoo_id,
                    action="skipped",
                    detail=(
                        f"{row.get('name')}: partner Odoo "
                        f"#{partner_odoo_id} is not a synced customer"
                    ),
                )
            )
            continue
        header, line_dicts, truncations = _pos_order_fields(
            row,
            customer_id=customer_id,
            lines=lines_by_order.get(odoo_id, []),
        )
        link = _find_link(
            session,
            business_id=business_id,
            entity_type=ENTITY_POS_ORDER,
            odoo_id=odoo_id,
        )
        if link is None:
            order = CustomerOrder(business_id=business_id, **header)
            session.add(order)
            session.flush()
            for line_fields in line_dicts:
                line_fields.pop("odoo_line_id", None)
                session.add(
                    CustomerOrderLine(
                        business_id=business_id,
                        order_id=order.id,
                        **line_fields,
                    )
                )
            session.flush()
            _create_link(
                session,
                business_id=business_id,
                entity_type=ENTITY_POS_ORDER,
                odoo_id=odoo_id,
                hasso_id=order.id,
            )
            report.pos_orders.created += 1
            detail = (
                f"POS order {header['order_number']} created "
                f"({len(line_dicts)} lines)"
            )
            if truncations:
                detail += f" ({'; '.join(truncations)})"
            report.diffs.append(
                SyncDiff(
                    entity="pos_order",
                    odoo_id=odoo_id,
                    action="created",
                    detail=detail,
                )
            )
            continue
        order = session.get(CustomerOrder, link.hasso_id)
        if order is None or order.business_id != business_id:
            raise OdooSyncError(
                f"link for Odoo POS order {odoo_id} points at a "
                "missing or foreign CustomerOrder; refusing to "
                "recreate silently"
            )
        changed = [
            key
            for key, value in header.items()
            if _field_changed(getattr(order, key), value)
        ]
        current_lines = [
            {
                "description": line.description,
                "quantity": line.quantity,
                "unit_price": line.unit_price,
                "line_total": line.line_total,
            }
            for line in order.lines
        ]
        new_lines = [
            {
                "description": line_fields["description"],
                "quantity": line_fields["quantity"],
                "unit_price": line_fields["unit_price"],
                "line_total": line_fields["line_total"],
            }
            for line_fields in line_dicts
        ]
        if changed or current_lines != new_lines:
            for key, value in header.items():
                setattr(order, key, value)
            order.lines.clear()
            for line_fields in line_dicts:
                line_fields.pop("odoo_line_id", None)
                session.add(
                    CustomerOrderLine(
                        business_id=business_id,
                        order_id=order.id,
                        **line_fields,
                    )
                )
            session.flush()
            report.pos_orders.updated += 1
            detail = "POS order updated"
            if changed:
                detail += f" (header: {', '.join(sorted(changed))})"
            if current_lines != new_lines:
                detail += f" ({len(new_lines)} lines replaced)"
            if truncations:
                detail += f" ({'; '.join(truncations)})"
            report.diffs.append(
                SyncDiff(
                    entity="pos_order",
                    odoo_id=odoo_id,
                    action="updated",
                    detail=detail,
                )
            )
    report.pos_orders.linked_total = _link_count(
        session, business_id=business_id, entity_type=ENTITY_POS_ORDER
    )
    # Current-state reconciliation (same reason as invoices):
    # refunds are counted live from Odoo — a refund never becomes
    # an order, so the live refund count is the reconciled one.
    refunds_now = int(
        client.execute_kw(
            "pos.order", "search_count", [REFUND_POS_DOMAIN], {}
        )
    )
    report.pos_orders.refunds_seen = refunds_now
    report.pos_orders.skipped_total = (
        report.pos_orders.odoo_total
        - report.pos_orders.linked_total
        - refunds_now
    )
    # Per-row existence check (3A-3): same hole as invoices — a
    # deletion absorbed by existing skip-slack is invisible to the
    # remainder, so the missing id is checked directly.
    _report_missing_links(
        report.pos_orders,
        entity="pos_order",
        missing=_missing_link_ids(
            client,
            model="pos.order",
            domain=POS_DOMAIN,
            linked_ids=_link_ids(
                session, business_id=business_id, entity_type=ENTITY_POS_ORDER
            ),
        ),
        report=report,
    )
    return new_watermark


def _resolve_invoice_customer(
    session: Session, *, business_id: UUID, partner_odoo_id: int | None
) -> UUID | None:
    """The Hasso Customer for an invoice's Odoo partner: the
    customer's own link first, then a folded child's parent link
    (an invoice written on a child contact belongs to the parent
    Customer). None when the partner is not synced at all."""
    if partner_odoo_id is None:
        return None
    link = _find_link(
        session,
        business_id=business_id,
        entity_type=ENTITY_CUSTOMER,
        odoo_id=partner_odoo_id,
    )
    if link is not None:
        return link.hasso_id
    folded = _find_link(
        session,
        business_id=business_id,
        entity_type=ENTITY_CUSTOMER_CONTACT,
        odoo_id=partner_odoo_id,
    )
    return folded.hasso_id if folded is not None else None


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def sync_business(
    session: Session,
    *,
    business_id: UUID,
    client: OdooClient | None = None,
) -> SyncReport:
    """Run one full read sync for a business. Preconditions, in
    order: ``odoo.link`` ON, then a passing handshake (through
    ``connect_business`` when no client is injected), and only then
    any data read. Flush-only persistence: the caller owns the
    transaction (commit)."""
    if not odoo_link_enabled(session, business_id=business_id):
        from app.odoo_service import OdooLinkDisabledError

        raise OdooLinkDisabledError(
            "the Odoo link is not enabled for this business "
            "(setting 'odoo.link' is off)"
        )
    if client is None:
        connect_business(session, business_id=business_id)
        config = odoo_connection_config(session, business_id=business_id)
        client = OdooClient(config)
    else:
        client.handshake()
    report = SyncReport(
        business_id=str(business_id),
        instance_url=client._config.base_url,
        database=client._config.database,
        ran_at=datetime.now(UTC).isoformat(),
    )
    customer_watermark = _sync_customers(
        session,
        business_id=business_id,
        client=client,
        report=report,
    )
    invoice_watermark = _sync_invoices(
        session,
        business_id=business_id,
        client=client,
        report=report,
    )
    pos_order_watermark = _sync_pos_orders(
        session,
        business_id=business_id,
        client=client,
        report=report,
    )
    if customer_watermark is not None:
        _set_watermark(
            session,
            business_id=business_id,
            model="res.partner",
            value=customer_watermark,
        )
    if invoice_watermark is not None:
        _set_watermark(
            session,
            business_id=business_id,
            model="account.move",
            value=invoice_watermark,
        )
    if pos_order_watermark is not None:
        _set_watermark(
            session,
            business_id=business_id,
            model="pos.order",
            value=pos_order_watermark,
        )
    _save_summary(session, business_id=business_id, report=report)
    session.flush()
    return report
