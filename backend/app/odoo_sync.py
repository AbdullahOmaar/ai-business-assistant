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
- Products + stock (3B-2, scan report
  ``3b2-stock-field-scan.md``): the same contract, two more
  entities. ``product.product`` rows become Hasso Products at
  variant granularity (templates are never rows); a duplicate
  ``default_code`` (SKU) is skipped + counted — Hasso's
  ``uq_products_business_sku`` would collide and no SKU is ever
  invented. Only ``state = "done"`` ``stock.move`` rows become
  Hasso StockMovements, classified usage-first (both internal =
  internal transfer, skipped; neither internal = dropship,
  skipped; inbound = adjustment / return / receipt; outbound =
  adjustment / return / sale); only ``quantity`` (the done
  quantity) is synced, converted into the product's default UoM
  through the UoM factor ratio (same-family only — a move in a
  different UoM family refuses loudly). A zero-quantity done
  move is skipped (Hasso's ``quantity_delta <> 0`` CHECK). No
  quant row is imported: Hasso stock IS the signed movement
  sum, and the sync verifies it per product against live
  ``qty_available`` (the balance check) — a mismatch is
  reported as a ``balance_mismatch`` diff and fails ``matched``,
  never auto-fixed. ``reordering_min_qty`` is not synced (the
  API user cannot read it — orderpoint model, scan §4), so
  Hasso ``reorder_point`` stays Hasso-managed.
- Suppliers + purchase orders (3B-3, scan report
  ``3b3-purchase-field-scan.md``): the same contract, two more
  entities. ``res.partner`` rows with ``supplier_rank > 0``
  become Hasso Suppliers (name / email / phone / composed
  address; a partner that is also a customer syncs in both
  streams — separate tables, no conflict); a supplier's child
  contacts are skipped + counted (``Supplier`` has no notes
  field to fold them into). ``purchase.order`` rows become
  Hasso PurchaseOrders with PurchaseOrderLines (state map
  draft / sent / to approve -> draft, purchase + receipt
  pending (or False) -> approved, purchase + partial ->
  partially_received, purchase + full -> received, cancel ->
  cancelled — verified live; there is NO ``done`` purchase
  state in Odoo 19). The header total is the UNSIGNED
  ``amount_total`` in the order's own currency (3A-3 rule —
  ``purchase.order`` carries no signed total); ``invoice_status``
  is read but not mapped. Lines convert into the product's
  default UoM through the 3B-2 UoM resolver (quantities by the
  factor ratio, unit prices by the INVERSE ratio after folding
  the discount in — the effective price); ``qty_received``
  converts the same way into ``received_quantity``. Lines with
  ``qty <= 0`` or a ``display_type`` (section / note) are
  skipped and counted; a line whose product is not a synced
  product is skipped and counted. Vendor bills (``in_invoice``
  / ``in_refund``) are COUNTED live and reported as seen, never
  imported — Hasso has no vendor-bill model and the
  customer-invoice stream must stay clean (the plan's
  "structurally separate" point); the credit-note decision is
  alternative (ب) — read-only display.
- Employees (3B-4, scan report ``3b4-hr-field-scan.md``): the same
  contract, one more entity. ``hr.employee`` rows become Hasso
  Employees (name / email / phone / department / job_title /
  ``monthly_salary`` / is_active); the wage is read from the
  employee's current ``hr.version`` row (``hr.employee`` has no
  salary field in Odoo 19), in ONE batched read by
  ``current_version_id``. A wage change lands on the version's
  ``write_date``, not the employee's — so the stream keeps TWO
  watermarks (``hr.employee`` + ``hr.version``) and re-reads
  employees whose version changed. A wage ``<= 0`` or a missing
  version is skipped + counted (Hasso's ``monthly_salary > 0``
  CHECK); a duplicate work_email is skipped + counted (Hasso's
  per-business email unique); a missing work_email syncs as
  NULL. ``employee_code`` has no Odoo source and is never
  written (a manual code survives the sync untouched). The
  employee reads pass ``active_test: False`` — the default
  context hides inactive employees entirely (scan §2), and an
  inactive employee is a real Hasso row (``is_active=False``),
  not a deletion; this is the opposite of the products posture,
  where archived rows leave the domain and are flagged missing.
  Payroll-adjacent fields beyond the wage (contract type,
  salary structure) are seen, never imported.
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
    Employee,
    Invoice,
    InvoiceLine,
    OdooLink,
    Product,
    PurchaseOrder,
    PurchaseOrderLine,
    StockMovement,
    Supplier,
)
from app.odoo_client import OdooClient
from app.odoo_money import partition_customer_moves
from app.odoo_policies import (
    CUSTOMER_NAME_CAP,
    CUSTOMER_NOTES_CAP,
    EMPLOYEE_TEXT_CAP,
    INVOICE_NOTES_CAP,
    LINE_DESCRIPTION_CAP,
    PRODUCT_DESCRIPTION_CAP,
    PRODUCT_NAME_CAP,
    PRODUCT_SKU_CAP,
    PRODUCT_UNIT_CAP,
    OdooPolicyError,
    classify_stock_move,
    compose_address,
    convert_unit_price,
    convert_uom_quantity,
    currency_code,
    line_discount_amount,
    many2one_id,
    many2one_name,
    map_invoice_state,
    map_pos_order_state,
    map_purchase_order_state,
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
#: Products: the whole company scope the API user can see —
#: same reasoning as POS_DOMAIN (3B-2 scan §7: an explicit
#: company-2 domain returns 0). `search_read` applies the
#: default active_test, so archived products leave the domain
#: and are flagged by the per-row existence check.
PRODUCT_DOMAIN: list = []
#: Stock moves: done moves only. A non-done move has moved no
#: stock (an assigned move may already carry `quantity` = demand
#: while the stock is still on the shelf — 3B-2 scan §3), and a
#: cancelled move is out of scope.
STOCK_MOVE_DOMAIN: list = [("state", "=", "done")]
#: Suppliers: partners with a supplier rank. A child contact's
#: rank is 0 (ranks are computed from the partner's own orders),
#: so children never enter this domain — the child-contact skip
#: rule in `_sync_suppliers` is unit-test-only on live data.
SUPPLIER_DOMAIN: list = [("supplier_rank", ">", 0)]
#: Purchase orders: the whole company scope the API user can
#: see — same reasoning as POS_DOMAIN (3B-3 scan §7: an
#: explicit company-2 domain returns 0).
PURCHASE_DOMAIN: list = []
#: Vendor bills: counted live and reported as seen, never
#: imported (3B-3 scan §4 — Hasso has no vendor-bill model).
#: They are account.move rows, NOT purchase.order rows, so they
#: never enter the purchase-order count reconciliation — the
#: live count is reported on the purchase counts as `bills_seen`.
PURCHASE_BILL_DOMAIN: list = [
    ("move_type", "in", ["in_invoice", "in_refund"])
]
#: Employees: the whole company scope the API user can see —
#: same reasoning as POS_DOMAIN (3B-4 scan §2: an explicit
#: company-2 domain returns 0 on both hr.employee and
#: hr.version, re-verified after the Manager grant). Unlike
#: products, inactive employees STAY in this domain: the sync
#: passes `active_test: False` on every employee read (scan §2
#: — the default context hides inactive employees entirely),
#: because an inactive employee syncs as is_active=False.
EMPLOYEE_DOMAIN: list = []
#: Contract versions: the whole company scope — read only for
#: their write_date watermark (a wage change moves the version,
#: not the employee) and for the batched wage fetch. Versions
#: with no employee (templates / orphans after an employee
#: delete — employee_id ondelete is SET NULL, scan §2) are
#: never read through this domain: the sync only ever resolves
#: a version through an employee's current_version_id.
VERSION_DOMAIN: list = []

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
ENTITY_PRODUCT = "product"
ENTITY_STOCK_MOVE = "stock_move"
ENTITY_SUPPLIER = "supplier"
ENTITY_PURCHASE_ORDER = "purchase_order"
ENTITY_EMPLOYEE = "employee"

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
    #: Vendor bills seen, never imported (purchase orders only):
    #: the live count of `in_invoice` + `in_refund` moves. They
    #: are account.move rows, not purchase.order rows, so this
    #: count never enters the `matched` equality — it is reported
    #: so the bills are accounted for, not silently dropped.
    bills_seen: int = 0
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
            "bills_seen": self.bills_seen,
            "linked_total": self.linked_total,
            "folded_total": self.folded_total,
            "skipped_total": self.skipped_total,
            "missing_links": sorted(self.missing_links),
            "matched": self.matched,
        }


@dataclass
class StockBalanceMismatch:
    """One product whose Hasso derived stock (Odoo-sourced
    movements only) does not equal live `qty_available` (3B-2
    scan §6). Reported, never auto-fixed."""

    product_odoo_id: int
    hasso_qty: str
    odoo_qty: str

    def as_dict(self) -> dict[str, object]:
        return {
            "product_odoo_id": self.product_odoo_id,
            "hasso_qty": self.hasso_qty,
            "odoo_qty": self.odoo_qty,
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
    products: EntityCounts = field(default_factory=EntityCounts)
    stock_moves: EntityCounts = field(default_factory=EntityCounts)
    suppliers: EntityCounts = field(default_factory=EntityCounts)
    purchase_orders: EntityCounts = field(default_factory=EntityCounts)
    employees: EntityCounts = field(default_factory=EntityCounts)
    #: Products whose balance check ran (linked products with a
    #: live `qty_available` read-back).
    balances_checked: int = 0
    #: Mismatches only — a matching product is counted, not listed.
    balance_mismatches: list[StockBalanceMismatch] = field(
        default_factory=list
    )
    diffs: list[SyncDiff] = field(default_factory=list)
    lines_filtered: int = 0

    @property
    def balances_matched(self) -> bool:
        return not self.balance_mismatches

    @property
    def matched(self) -> bool:
        return (
            self.customers.matched
            and self.invoices.matched
            and self.pos_orders.matched
            and self.products.matched
            and self.stock_moves.matched
            and self.suppliers.matched
            and self.purchase_orders.matched
            and self.employees.matched
            and self.balances_matched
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
            "products": self.products.as_dict(),
            "stock_moves": self.stock_moves.as_dict(),
            "suppliers": self.suppliers.as_dict(),
            "purchase_orders": self.purchase_orders.as_dict(),
            "employees": self.employees.as_dict(),
            "balances_checked": self.balances_checked,
            "balances_matched": self.balances_matched,
            "balance_mismatches": [
                m.as_dict() for m in self.balance_mismatches
            ],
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
    context: dict | None = None,
) -> list[int]:
    """Per-row existence check (3A-3, catalog AB-T-ODO-015): the
    linked ids the FULL live domain no longer returns, in one
    id-only ``search_read`` (not watermarked — a deleted row has
    no new write_date to fetch). A missing id means the row left
    the domain — deleted in Odoo, archived, or out of scope — and
    is reported, never auto-fixed; the check does not distinguish
    the causes. Empty when nothing is linked. ``context`` is
    passed through when given — the employee check passes
    ``{"active_test": False}`` so an inactive employee is not
    reported missing (it syncs as ``is_active=False``)."""
    if not linked_ids:
        return []
    kwargs: dict = {"fields": ["id"]}
    if context is not None:
        kwargs["context"] = context
    rows = client.execute_kw(
        model,
        "search_read",
        [list(domain) + [("id", "in", sorted(linked_ids))]],
        kwargs,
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
    pos_order, product, stock_move, supplier, purchase_order) the
    reverse direction is enforced here too: a Hasso id already
    mapped to a DIFFERENT Odoo id is a loud refusal, not a
    silent second row. ``customer_contact`` rows are exempt by
    design — several children fold under one parent."""
    if entity_type in (
        ENTITY_CUSTOMER,
        ENTITY_INVOICE,
        ENTITY_POS_ORDER,
        ENTITY_PRODUCT,
        ENTITY_STOCK_MOVE,
        ENTITY_SUPPLIER,
        ENTITY_PURCHASE_ORDER,
    ):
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
    Capped to the 1000-char setting value like the scan report:
    the business id is NOT repeated inside the payload (the
    setting row is already scoped to the business) — with the
    3B-4 employees block the stored payload measures 959 chars,
    and the redundant uuid would have pushed it past the cap."""
    payload = {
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
        "products": {
            "linked_total": report.products.linked_total,
            "skipped_total": report.products.skipped_total,
            "missing_links": len(report.products.missing_links),
            "matched": report.products.matched,
        },
        "stock_moves": {
            "linked_total": report.stock_moves.linked_total,
            "skipped_total": report.stock_moves.skipped_total,
            "missing_links": len(report.stock_moves.missing_links),
            "matched": report.stock_moves.matched,
        },
        "suppliers": {
            "linked_total": report.suppliers.linked_total,
            "skipped_total": report.suppliers.skipped_total,
            "missing_links": len(report.suppliers.missing_links),
            "matched": report.suppliers.matched,
        },
        "purchase_orders": {
            "linked_total": report.purchase_orders.linked_total,
            "skipped_total": report.purchase_orders.skipped_total,
            "bills_seen_total": report.purchase_orders.bills_seen,
            "missing_links": len(report.purchase_orders.missing_links),
            "matched": report.purchase_orders.matched,
        },
        "employees": {
            "linked_total": report.employees.linked_total,
            "skipped_total": report.employees.skipped_total,
            "missing_links": len(report.employees.missing_links),
            "matched": report.employees.matched,
        },
        "balances": {
            "checked": report.balances_checked,
            "mismatches": len(report.balance_mismatches),
            "matched": report.balances_matched,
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


def _product_fields(row: dict) -> tuple[dict, list[str]]:
    """Map one product.product row to Product fields. Returns
    (fields, truncation notes). Raises OdooPolicyError on
    unmappable money — loudly, never guessed.

    Not mapped, deliberately (3B-2 scan §4): `standard_price`
    (Hasso has no cost field), `reordering_min_qty` (the API user
    cannot read it — orderpoint model), `second_unit_name` /
    `conversion_factor` (Hasso-side selling-unit feature),
    `type` (no Hasso field — `is_storable` is the operative
    flag). The description comes from `description_sale`
    (`description` is empty on demo data)."""
    name, name_truncated = truncate_text(
        (row.get("name") or "").strip(), PRODUCT_NAME_CAP
    )
    sku = (row.get("default_code") or "").strip() or None
    truncations: list[str] = []
    if name_truncated:
        truncations.append("name cut at 160 chars")
    if sku is not None and len(sku) > PRODUCT_SKU_CAP:
        sku, _ = truncate_text(sku, PRODUCT_SKU_CAP)
        truncations.append("sku cut at 80 chars")
    description, description_truncated = truncate_text(
        (row.get("description_sale") or "").strip(),
        PRODUCT_DESCRIPTION_CAP,
    )
    if description_truncated:
        truncations.append("description cut at 1000 chars")
    unit, unit_truncated = truncate_text(
        many2one_name(row.get("uom_id")) or "unit", PRODUCT_UNIT_CAP
    )
    if unit_truncated:
        truncations.append("unit cut at 32 chars")
    list_price = row.get("list_price")
    try:
        list_price_number = float(list_price)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise OdooPolicyError(
            f"product {row.get('id')} carries an unreadable "
            f"list_price {list_price!r}; money is never synced "
            "without its amount"
        ) from exc
    if list_price_number < 0:
        raise OdooPolicyError(
            f"product {row.get('id')} carries a negative list_price "
            f"{list_price_number}; refusing to sync a negative price"
        )
    return {
        "name": name,
        "sku": sku,
        "description": description or None,
        "unit": unit,
        "unit_price": money_decimal(list_price),
        "is_stock_tracked": bool(row.get("is_storable", False)),
        "is_active": bool(row.get("active", True)),
    }, truncations


def _stock_move_fields(
    row: dict,
    *,
    product_id: UUID,
    movement_type: str,
    sign: int,
    resolver: UomResolver,
    product_uom_id: int,
) -> dict | None:
    """Map one done stock.move row to StockMovement fields.

    Returns the field dict, or None when the move changes
    nothing Hasso can observe (a quantity that is zero, or that
    converts to zero at 3dp) — the caller skips it + counts it.
    Raises OdooPolicyError on an unmappable quantity or UoM —
    loudly, never guessed. The caller has already classified the
    move (non-None) and resolved its product; `product_uom_id`
    is the product's default UoM id (from the batched product
    read — the move's `product_uom` may differ from it, 3B-2
    scan §5)."""
    odoo_id = row.get("id")
    raw_qty = row.get("quantity")
    if raw_qty is None:
        raise OdooPolicyError(
            f"stock move {odoo_id} carries no quantity; refusing "
            "to guess one"
        )
    try:
        raw = float(raw_qty)
    except (TypeError, ValueError) as exc:
        raise OdooPolicyError(
            f"stock move {odoo_id} has an unreadable quantity "
            f"{raw_qty!r}"
        ) from exc
    if raw < 0:
        raise OdooPolicyError(
            f"stock move {odoo_id} has a negative done quantity "
            f"{raw}; refusing to guess a direction"
        )
    if raw == 0:
        return None
    move_uom_id = many2one_id(row.get("product_uom"))
    if move_uom_id is None:
        raise OdooPolicyError(
            f"stock move {odoo_id} carries no UoM; refusing to "
            "convert without one"
        )
    converted = resolver.convert(
        raw, from_uom_id=move_uom_id, to_uom_id=product_uom_id
    )
    signed = converted * sign
    if signed == 0:
        # A conversion that rounds to zero (a sub-milliunit
        # quantity) changes nothing and would violate the
        # quantity_delta <> 0 CHECK.
        return None
    picking_code = row.get("picking_code") or (
        "inventory" if row.get("is_inventory") else "move"
    )
    reason = (
        f"Odoo stock.move #{odoo_id} ({picking_code} "
        f"{row.get('location_usage')}->"
        f"{row.get('location_dest_usage')})"
    )
    return {
        "product_id": product_id,
        "movement_type": movement_type,
        "quantity_delta": signed,
        "reason": reason,
        "reference_type": "odoo_stock_move",
        "reference_id": None,
        "created_at": odoo_datetime_to_datetime(row.get("date")),
    }


def _move_skip_detail(row: dict) -> str:
    """Why a done move was skipped (the classification returned
    None): internal transfer or a move that never touches own
    stock."""
    src = row.get("location_usage")
    dst = row.get("location_dest_usage")
    if src == "internal" and dst == "internal":
        return "internal transfer — net zero; Hasso has no location dimension"
    return (
        f"{src}->{dst} — neither side is own stock "
        "(dropship/transit); no Hasso stock change"
    )


def _supplier_fields(row: dict) -> tuple[dict, list[str]]:
    """Map one res.partner row to Supplier fields. Returns
    (fields, truncation notes). Same caps and address rule as
    customers (3A-2); there is no notes field on Supplier, so
    the partner comment is not mapped at all."""
    name, name_truncated = truncate_text(
        (row.get("name") or "").strip(), CUSTOMER_NAME_CAP
    )
    address, address_truncated = compose_address(row)
    truncations: list[str] = []
    if name_truncated:
        truncations.append("name cut at 160 chars")
    if address_truncated:
        truncations.append("address cut at 500 chars")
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
        "is_active": bool(row.get("active", True)),
    }, truncations


def _purchase_order_fields(row: dict, *, supplier_id: UUID) -> dict:
    """Map one purchase.order row to PurchaseOrder fields.
    Raises OdooPolicyError on unmappable money, currency or
    state — loudly, never guessed. The header total is the
    UNSIGNED `amount_total` in the order's own currency (the
    3A-3 rule — `purchase.order` carries no signed total);
    `invoice_status` is read by the caller but intentionally NOT
    mapped (billing is derived from Hasso's own vendor bills,
    which are not imported)."""
    status = map_purchase_order_state(
        row.get("state"), row.get("receipt_status")
    )
    code = currency_code(row.get("currency_id"))
    total = money_decimal(row.get("amount_total"))
    return {
        "supplier_id": supplier_id,
        "order_number": (row.get("name") or "").strip(),
        "status": status,
        "currency_code": code,
        "total": total,
        "created_at": odoo_datetime_to_datetime(row.get("date_order")),
    }


def _purchase_order_line_fields(
    line: dict,
    *,
    product_id: UUID,
    resolver: UomResolver,
    product_uom_id: int,
) -> dict | None:
    """Map one purchase.order.line row to PurchaseOrderLine
    fields.

    Returns the field dict, or None when the line changes
    nothing Hasso can observe (a quantity that is zero, or that
    converts to zero at 3dp) — the caller skips it + counts it.
    Raises OdooPolicyError on an unmappable quantity, price or
    UoM — loudly, never guessed. Quantities convert into the
    product's default UoM through the 3B-2 resolver (factor
    ratio, same family only); the unit cost is the EFFECTIVE
    price — the discount folded in first
    (``price_unit * (1 - discount/100)``) — converted by the
    INVERSE ratio (3B-3 scan §6: a price per Dozen becomes a
    price per Unit by dividing by 12). `qty_received` converts
    the same way as the ordered quantity."""
    odoo_id = line.get("id")
    raw_qty = line.get("product_qty")
    if raw_qty is None:
        raise OdooPolicyError(
            f"purchase order line {odoo_id} carries no quantity; "
            "refusing to guess one"
        )
    try:
        raw = float(raw_qty)
    except (TypeError, ValueError) as exc:
        raise OdooPolicyError(
            f"purchase order line {odoo_id} has an unreadable "
            f"quantity {raw_qty!r}"
        ) from exc
    if raw < 0:
        raise OdooPolicyError(
            f"purchase order line {odoo_id} has a negative quantity "
            f"{raw}; refusing to guess a direction"
        )
    if raw == 0:
        return None
    line_uom_id = many2one_id(line.get("product_uom_id"))
    if line_uom_id is None:
        raise OdooPolicyError(
            f"purchase order line {odoo_id} carries no UoM; "
            "refusing to convert without one"
        )
    quantity = resolver.convert(
        raw, from_uom_id=line_uom_id, to_uom_id=product_uom_id
    )
    if quantity == 0:
        # A conversion that rounds to zero (a sub-milliunit
        # quantity) changes nothing and would violate the
        # quantity > 0 CHECK.
        return None
    try:
        price_number = Decimal(str(line.get("price_unit")))
        discount_number = Decimal(str(line.get("discount") or 0))
    except (ArithmeticError, ValueError, TypeError) as exc:
        raise OdooPolicyError(
            f"purchase order line {odoo_id} has an unreadable "
            f"price/discount "
            f"({line.get('price_unit')!r} / {line.get('discount')!r})"
        ) from exc
    effective_price = price_number * (
        Decimal(100) - discount_number
    ) / Decimal(100)
    if effective_price < 0:
        raise OdooPolicyError(
            f"purchase order line {odoo_id} has a negative "
            f"effective price {effective_price} (price "
            f"{price_number}, discount {discount_number}%); "
            "refusing to sync a negative cost"
        )
    unit_cost = resolver.convert_price(
        effective_price,
        from_uom_id=line_uom_id,
        to_uom_id=product_uom_id,
    )
    received_raw = line.get("qty_received")
    if received_raw is None:
        raise OdooPolicyError(
            f"purchase order line {odoo_id} carries no received "
            "quantity; refusing to guess one"
        )
    try:
        received_number = float(received_raw)
    except (TypeError, ValueError) as exc:
        raise OdooPolicyError(
            f"purchase order line {odoo_id} has an unreadable "
            f"received quantity {received_raw!r}"
        ) from exc
    if received_number < 0:
        raise OdooPolicyError(
            f"purchase order line {odoo_id} has a negative received "
            f"quantity {received_number}; refusing to guess"
        )
    received = resolver.convert(
        received_number,
        from_uom_id=line_uom_id,
        to_uom_id=product_uom_id,
    )
    return {
        "product_id": product_id,
        "quantity": quantity,
        "unit_cost": unit_cost,
        "received_quantity": received,
    }


def _resolve_purchase_supplier(
    session: Session, *, business_id: UUID, partner_odoo_id: int | None
) -> UUID | None:
    """The Hasso Supplier for a purchase order's Odoo partner.
    None when the partner is not a synced supplier."""
    if partner_odoo_id is None:
        return None
    link = _find_link(
        session,
        business_id=business_id,
        entity_type=ENTITY_SUPPLIER,
        odoo_id=partner_odoo_id,
    )
    return link.hasso_id if link is not None else None


# ---------------------------------------------------------------------------
# Paged reading
# ---------------------------------------------------------------------------


def _read_pages(
    client: OdooClient,
    *,
    model: str,
    domain: list,
    fields: list[str],
    context: dict | None = None,
) -> list[dict]:
    """All rows of a domain, in id order, page by page (the study's
    count-then-read pattern). ``context`` is passed through to
    ``search_read`` when given — the employee stream passes
    ``{"active_test": False}`` (3B-4 scan §2: the default context
    hides inactive employees entirely)."""
    rows: list[dict] = []
    offset = 0
    while True:
        kwargs: dict = {
            "fields": fields,
            "order": "id",
            "limit": PAGE_SIZE,
            "offset": offset,
        }
        if context is not None:
            kwargs["context"] = context
        page = client.execute_kw(
            model,
            "search_read",
            [domain],
            kwargs,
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


class UomResolver:
    """Resolve UoM factors + family references for one sync run.

    Reads ``uom.uom`` rows **by id** (``read`` ignores the
    active_test filter, so an inactive UoM like Dozens still
    resolves — 3B-2 scan §5). Two UoMs convert iff their
    ``relative_uom_id`` chains reach the same reference UoM
    (``relative_uom_id`` is False on a family reference). Odoo 19
    has no UoM category, so the chain IS the grouping mechanism.
    Rows are cached per run — a sync touches at most a handful
    of distinct UoMs."""

    def __init__(self, client: OdooClient) -> None:
        self._client = client
        self._rows: dict[int, dict] = {}

    def _row(self, uom_id: int) -> dict:
        if uom_id not in self._rows:
            from app.odoo_contracts import MODEL_CONTRACTS

            rows = self._client.execute_kw(
                "uom.uom",
                "read",
                [[uom_id]],
                {"fields": list(MODEL_CONTRACTS["uom.uom"].keys())},
            )
            if not rows:
                raise OdooPolicyError(
                    f"UoM {uom_id} cannot be read from Odoo; refusing "
                    "to convert a quantity without its factor"
                )
            self._rows[uom_id] = rows[0]
        return self._rows[uom_id]

    def _reference_id(self, uom_id: int) -> int:
        """The family reference UoM id: follow `relative_uom_id`
        until it is False. A cycle or a chain that never
        terminates refuses loudly."""
        current = uom_id
        seen: set[int] = set()
        for _ in range(20):
            if current in seen:
                raise OdooPolicyError(
                    f"UoM chain for {uom_id} loops; refusing to "
                    "convert without a family reference"
                )
            seen.add(current)
            relative = many2one_id(self._row(current).get("relative_uom_id"))
            if relative is None:
                return current
            current = relative
        raise OdooPolicyError(
            f"UoM chain for {uom_id} does not terminate within 20 "
            "links; refusing to convert without a family reference"
        )

    def convert_price(
        self, price: object, *, from_uom_id: int, to_uom_id: int
    ) -> Decimal:
        """A unit price from one UoM into another of the same
        family — the INVERSE ratio of `convert` (3B-3 scan §6:
        a price per Dozen becomes a price per Unit by dividing
        by the factor ratio). Same UoM in/out is a no-op (no
        factor read). A different family refuses loudly — the
        sync never guesses a conversion. The caller folds the
        line discount into the price first."""
        if from_uom_id == to_uom_id:
            return money_decimal(price)
        from_row = self._row(from_uom_id)
        to_row = self._row(to_uom_id)
        if self._reference_id(from_uom_id) != self._reference_id(to_uom_id):
            raise OdooPolicyError(
                f"UoM {from_uom_id} ({from_row.get('name')}) and "
                f"UoM {to_uom_id} ({to_row.get('name')}) are in "
                "different families; refusing to convert between "
                "them (map closed in 3B-2)"
            )
        return convert_unit_price(
            price,
            from_factor=from_row.get("factor"),
            to_factor=to_row.get("factor"),
        )

    def convert(
        self, quantity: object, *, from_uom_id: int, to_uom_id: int
    ) -> Decimal:
        """A quantity from one UoM into another of the same family,
        rounded to Hasso's 3dp quantity cap. Same UoM in/out is a
        no-op (no factor read). A different family refuses loudly
        — the sync never guesses a conversion."""
        if from_uom_id == to_uom_id:
            return quantity_decimal(quantity)
        from_row = self._row(from_uom_id)
        to_row = self._row(to_uom_id)
        if self._reference_id(from_uom_id) != self._reference_id(to_uom_id):
            raise OdooPolicyError(
                f"UoM {from_uom_id} ({from_row.get('name')}) and "
                f"UoM {to_uom_id} ({to_row.get('name')}) are in "
                "different families; refusing to convert between "
                "them (map closed in 3B-2)"
            )
        return convert_uom_quantity(
            quantity,
            from_factor=from_row.get("factor"),
            to_factor=to_row.get("factor"),
        )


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
                    "alternative (ب), read-only display; signed total "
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


def _sync_products(
    session: Session,
    *,
    business_id: UUID,
    client: OdooClient,
    report: SyncReport,
) -> str | None:
    """Sync products (3B-2) on the customer sync's contract:
    explicit pinned fields, ``order="id"``, ``search_count``
    before reading, incremental ``write_date`` watermark + count
    matching + diff report, and the per-row existence check
    (3A-3). Read-only: no Odoo write method is ever called.

    Variant granularity: one Hasso Product per `product.product`
    row (templates are never rows). A duplicate SKU is skipped +
    counted — Hasso's ``uq_products_business_sku`` would collide
    and no SKU is ever invented."""
    from app.odoo_contracts import MODEL_CONTRACTS

    watermark = _get_watermark(
        session, business_id=business_id, model="product.product"
    )
    domain = list(PRODUCT_DOMAIN)
    if watermark:
        domain.append(("write_date", ">", watermark))
    total = client.execute_kw(
        "product.product", "search_count", [PRODUCT_DOMAIN], {}
    )
    report.products.odoo_total = int(total)
    rows = _read_pages(
        client,
        model="product.product",
        domain=domain,
        fields=list(MODEL_CONTRACTS["product.product"].keys()),
    )
    new_watermark = _max_write_date(rows, watermark)
    # Existing SKUs of this business (Hasso-side), keyed by sku
    # so an update of the same row is not mistaken for a
    # collision.
    sku_owner: dict[str, UUID] = {}
    for product_id, sku in session.execute(
        select(Product.id, Product.sku).where(
            Product.business_id == business_id,
            Product.sku.isnot(None),
        )
    ):
        sku_owner[str(sku)] = product_id
    for row in rows:
        odoo_id = int(row["id"])
        fields, truncations = _product_fields(row)
        sku = fields.get("sku")
        link = _find_link(
            session,
            business_id=business_id,
            entity_type=ENTITY_PRODUCT,
            odoo_id=odoo_id,
        )
        if link is None:
            if sku is not None and sku in sku_owner:
                report.products.skipped += 1
                report.diffs.append(
                    SyncDiff(
                        entity="product",
                        odoo_id=odoo_id,
                        action="skipped",
                        detail=(
                            f"duplicate SKU {sku!r} — already used by "
                            "a Hasso product; no SKU is ever invented"
                        ),
                    )
                )
                continue
            product = Product(business_id=business_id, **fields)
            session.add(product)
            session.flush()
            _create_link(
                session,
                business_id=business_id,
                entity_type=ENTITY_PRODUCT,
                odoo_id=odoo_id,
                hasso_id=product.id,
            )
            if sku is not None:
                sku_owner[sku] = product.id
            report.products.created += 1
            detail = f"product {fields['name']!r} created"
            if truncations:
                detail += f" ({'; '.join(truncations)})"
            report.diffs.append(
                SyncDiff(
                    entity="product",
                    odoo_id=odoo_id,
                    action="created",
                    detail=detail,
                )
            )
            continue
        product = session.get(Product, link.hasso_id)
        if product is None or product.business_id != business_id:
            raise OdooSyncError(
                f"link for Odoo product {odoo_id} points at a "
                "missing or foreign Product; refusing to recreate "
                "silently"
            )
        if sku is not None and sku in sku_owner and sku_owner[sku] != product.id:
            report.products.skipped += 1
            report.diffs.append(
                SyncDiff(
                    entity="product",
                    odoo_id=odoo_id,
                    action="skipped",
                    detail=(
                        f"duplicate SKU {sku!r} — already used by "
                        "another Hasso product; update refused"
                    ),
                )
            )
            continue
        changed = [
            key
            for key, value in fields.items()
            if _field_changed(getattr(product, key), value)
        ]
        if changed:
            old_sku = product.sku
            for key, value in fields.items():
                setattr(product, key, value)
            session.flush()
            if (
                old_sku is not None
                and old_sku in sku_owner
                and sku_owner[old_sku] == product.id
            ):
                del sku_owner[old_sku]
            if sku is not None:
                sku_owner[sku] = product.id
            report.products.updated += 1
            detail = f"fields changed: {', '.join(sorted(changed))}"
            if truncations:
                detail += f" ({'; '.join(truncations)})"
            report.diffs.append(
                SyncDiff(
                    entity="product",
                    odoo_id=odoo_id,
                    action="updated",
                    detail=detail,
                )
            )
    report.products.linked_total = _link_count(
        session, business_id=business_id, entity_type=ENTITY_PRODUCT
    )
    report.products.skipped_total = (
        report.products.odoo_total - report.products.linked_total
    )
    _report_missing_links(
        report.products,
        entity="product",
        missing=_missing_link_ids(
            client,
            model="product.product",
            domain=PRODUCT_DOMAIN,
            linked_ids=_link_ids(
                session, business_id=business_id, entity_type=ENTITY_PRODUCT
            ),
        ),
        report=report,
    )
    return new_watermark


def _sync_stock_moves(
    session: Session,
    *,
    business_id: UUID,
    client: OdooClient,
    report: SyncReport,
) -> str | None:
    """Sync done stock moves (3B-2) on the invoice sync's
    contract: explicit pinned fields, ``order="id"``,
    ``search_count`` before reading, incremental ``write_date``
    watermark + count matching + diff report, and the per-row
    existence check (3A-3). Read-only: no Odoo write method is
    ever called.

    Only ``state = "done"`` moves are in the domain. Each move
    becomes one Hasso StockMovement with its signed quantity in
    the product's default UoM (the UoM factor ratio, same-family
    only — 3B-2 scan §5). A move whose product is not a synced
    product is skipped + counted; a zero-quantity move is
    skipped + counted (the ``quantity_delta <> 0`` CHECK)."""
    from app.odoo_contracts import MODEL_CONTRACTS

    watermark = _get_watermark(
        session, business_id=business_id, model="stock.move"
    )
    domain = list(STOCK_MOVE_DOMAIN)
    if watermark:
        domain.append(("write_date", ">", watermark))
    total = client.execute_kw(
        "stock.move", "search_count", [STOCK_MOVE_DOMAIN], {}
    )
    report.stock_moves.odoo_total = int(total)
    rows = _read_pages(
        client,
        model="stock.move",
        domain=domain,
        fields=list(MODEL_CONTRACTS["stock.move"].keys()),
    )
    new_watermark = _max_write_date(rows, watermark)
    # One batched read for the products these moves touch — the
    # resolver needs each product's default UoM id (the move's
    # product_uom may differ from it, 3B-2 scan §5).
    product_ids = {
        many2one_id(row.get("product_id")) for row in rows
    }
    product_ids.discard(None)
    product_uoms: dict[int, int | None] = {}
    if product_ids:
        product_rows = client.execute_kw(
            "product.product",
            "read",
            [sorted(product_ids)],
            {"fields": ["id", "uom_id"]},
        )
        for product_row in product_rows:
            product_uoms[int(product_row["id"])] = many2one_id(
                product_row.get("uom_id")
            )
    resolver = UomResolver(client)
    for row in rows:
        odoo_id = int(row["id"])
        classified = classify_stock_move(row)
        if classified is None:
            report.stock_moves.skipped += 1
            report.diffs.append(
                SyncDiff(
                    entity="stock_move",
                    odoo_id=odoo_id,
                    action="skipped",
                    detail=_move_skip_detail(row),
                )
            )
            continue
        movement_type, sign = classified
        product_odoo_id = many2one_id(row.get("product_id"))
        product_link = (
            _find_link(
                session,
                business_id=business_id,
                entity_type=ENTITY_PRODUCT,
                odoo_id=product_odoo_id,
            )
            if product_odoo_id is not None
            else None
        )
        if product_link is None:
            report.stock_moves.skipped += 1
            report.diffs.append(
                SyncDiff(
                    entity="stock_move",
                    odoo_id=odoo_id,
                    action="skipped",
                    detail=(
                        f"product Odoo #{product_odoo_id} is not a "
                        "synced product"
                    ),
                )
            )
            continue
        if product_odoo_id not in product_uoms:
            # The product row was not returned by the batched read
            # (archived in Odoo since sync — the product entity's
            # existence check flags it); the move cannot be
            # converted without the product's default UoM.
            report.stock_moves.skipped += 1
            report.diffs.append(
                SyncDiff(
                    entity="stock_move",
                    odoo_id=odoo_id,
                    action="skipped",
                    detail=(
                        f"product Odoo #{product_odoo_id} is not "
                        "readable in Odoo (archived?) — the move "
                        "cannot be converted without its default UoM"
                    ),
                )
            )
            continue
        product_uom_id = product_uoms[product_odoo_id]
        if product_uom_id is None:
            # uom_id is required on product.product — a False here
            # is pathological; the move cannot be converted.
            report.stock_moves.skipped += 1
            report.diffs.append(
                SyncDiff(
                    entity="stock_move",
                    odoo_id=odoo_id,
                    action="skipped",
                    detail=(
                        f"product Odoo #{product_odoo_id} carries no "
                        "default UoM — the move cannot be converted"
                    ),
                )
            )
            continue
        fields = _stock_move_fields(
            row,
            product_id=product_link.hasso_id,
            movement_type=movement_type,
            sign=sign,
            resolver=resolver,
            product_uom_id=product_uom_id,
        )
        if fields is None:
            report.stock_moves.skipped += 1
            report.diffs.append(
                SyncDiff(
                    entity="stock_move",
                    odoo_id=odoo_id,
                    action="skipped",
                    detail=(
                        "zero quantity (or converts to zero at 3dp) "
                        "— changes nothing (quantity_delta <> 0 CHECK)"
                    ),
                )
            )
            continue
        link = _find_link(
            session,
            business_id=business_id,
            entity_type=ENTITY_STOCK_MOVE,
            odoo_id=odoo_id,
        )
        if link is None:
            movement = StockMovement(business_id=business_id, **fields)
            session.add(movement)
            session.flush()
            _create_link(
                session,
                business_id=business_id,
                entity_type=ENTITY_STOCK_MOVE,
                odoo_id=odoo_id,
                hasso_id=movement.id,
            )
            report.stock_moves.created += 1
            report.diffs.append(
                SyncDiff(
                    entity="stock_move",
                    odoo_id=odoo_id,
                    action="created",
                    detail=(
                        f"{movement_type} "
                        f"{fields['quantity_delta']} "
                        f"({fields['reason']})"
                    ),
                )
            )
            continue
        movement = session.get(StockMovement, link.hasso_id)
        if movement is None or movement.business_id != business_id:
            raise OdooSyncError(
                f"link for Odoo stock move {odoo_id} points at a "
                "missing or foreign StockMovement; refusing to "
                "recreate silently"
            )
        changed = [
            key
            for key, value in fields.items()
            if _field_changed(getattr(movement, key), value)
        ]
        if changed:
            for key, value in fields.items():
                setattr(movement, key, value)
            session.flush()
            report.stock_moves.updated += 1
            report.diffs.append(
                SyncDiff(
                    entity="stock_move",
                    odoo_id=odoo_id,
                    action="updated",
                    detail=f"fields changed: {', '.join(sorted(changed))}",
                )
            )
    report.stock_moves.linked_total = _link_count(
        session, business_id=business_id, entity_type=ENTITY_STOCK_MOVE
    )
    report.stock_moves.skipped_total = (
        report.stock_moves.odoo_total - report.stock_moves.linked_total
    )
    _report_missing_links(
        report.stock_moves,
        entity="stock_move",
        missing=_missing_link_ids(
            client,
            model="stock.move",
            domain=STOCK_MOVE_DOMAIN,
            linked_ids=_link_ids(
                session,
                business_id=business_id,
                entity_type=ENTITY_STOCK_MOVE,
            ),
        ),
        report=report,
    )
    return new_watermark


def _check_stock_balances(
    session: Session,
    *,
    business_id: UUID,
    client: OdooClient,
    report: SyncReport,
) -> None:
    """Per-product balance check (3B-2 scan §6): Hasso derived
    stock from Odoo-sourced movements only vs live
    ``qty_available``. A mismatch is reported as a
    ``balance_mismatch`` diff and fails ``matched`` — the Hasso
    rows are kept, never auto-fixed. Only movements carrying a
    ``stock_move`` link count toward the Hasso side, so a
    business that also adjusts stock in Hasso does not fail the
    check. Products the live read does not return (archived
    since sync) are skipped — the product entity's existence
    check already flags them."""
    product_links = {
        link.odoo_id: link.hasso_id
        for link in session.scalars(
            select(OdooLink).where(
                OdooLink.business_id == business_id,
                OdooLink.source == "odoo",
                OdooLink.entity_type == ENTITY_PRODUCT,
            )
        )
    }
    if not product_links:
        return
    rows = client.execute_kw(
        "product.product",
        "search_read",
        [[("id", "in", sorted(product_links))]],
        {"fields": ["id", "qty_available"]},
    )
    movement_rows = session.execute(
        select(
            StockMovement.product_id,
            func.coalesce(func.sum(StockMovement.quantity_delta), 0),
        )
        .join(OdooLink, OdooLink.hasso_id == StockMovement.id)
        .where(
            StockMovement.business_id == business_id,
            OdooLink.business_id == business_id,
            OdooLink.source == "odoo",
            OdooLink.entity_type == ENTITY_STOCK_MOVE,
        )
        .group_by(StockMovement.product_id)
    ).all()
    hasso_qty_by_product: dict[UUID, Decimal] = {
        product_id: Decimal(str(total))
        for product_id, total in movement_rows
    }
    for row in rows:
        odoo_id = int(row["id"])
        hasso_product_id = product_links[odoo_id]
        hasso_qty = hasso_qty_by_product.get(
            hasso_product_id, 0
        )
        odoo_qty = quantity_decimal(row.get("qty_available"))
        report.balances_checked += 1
        if hasso_qty != odoo_qty:
            report.balance_mismatches.append(
                StockBalanceMismatch(
                    product_odoo_id=odoo_id,
                    hasso_qty=str(hasso_qty),
                    odoo_qty=str(odoo_qty),
                )
            )
            report.diffs.append(
                SyncDiff(
                    entity="stock_balance",
                    odoo_id=odoo_id,
                    action="balance_mismatch",
                    detail=(
                        f"Hasso derived stock {hasso_qty} != live "
                        f"qty_available {odoo_qty} — Hasso row kept, "
                        "no auto-fix"
                    ),
                )
            )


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


def _sync_suppliers(
    session: Session,
    *,
    business_id: UUID,
    client: OdooClient,
    report: SyncReport,
) -> str | None:
    """Sync suppliers (3B-3) on the customer sync's contract:
    explicit pinned fields, ``order="id"``, ``search_count``
    before reading, incremental ``write_date`` watermark + count
    matching + diff report, and the per-row existence check
    (3A-3). Read-only: no Odoo write method is ever called.

    The watermark key is ``res.partner.supplier`` — NOT the
    customers' ``res.partner`` key. Both streams read the same
    model under different domains; sharing the key would let
    one stream's watermark hide the other's rows (a supplier-only
    change never moves the customer domain's watermark). A
    partner that is both customer and supplier syncs in both
    streams — separate tables, no conflict. A supplier's child
    contacts are skipped + counted: ``Supplier`` has no notes
    field to fold them into (the customer fold policy does not
    apply here)."""
    from app.odoo_contracts import MODEL_CONTRACTS

    watermark = _get_watermark(
        session, business_id=business_id, model="res.partner.supplier"
    )
    domain = list(SUPPLIER_DOMAIN)
    if watermark:
        domain.append(("write_date", ">", watermark))
    total = client.execute_kw(
        "res.partner", "search_count", [SUPPLIER_DOMAIN], {}
    )
    report.suppliers.odoo_total = int(total)
    rows = _read_pages(
        client,
        model="res.partner",
        domain=domain,
        fields=list(MODEL_CONTRACTS["res.partner"].keys()),
    )
    new_watermark = _max_write_date(rows, watermark)
    for row in rows:
        odoo_id = int(row["id"])
        if many2one_id(row.get("parent_id")) is not None:
            report.suppliers.skipped += 1
            report.diffs.append(
                SyncDiff(
                    entity="supplier",
                    odoo_id=odoo_id,
                    action="skipped",
                    detail=(
                        "child contact of a supplier — Supplier "
                        "has no notes field to fold it into"
                    ),
                )
            )
            continue
        fields, truncations = _supplier_fields(row)
        link = _find_link(
            session,
            business_id=business_id,
            entity_type=ENTITY_SUPPLIER,
            odoo_id=odoo_id,
        )
        if link is None:
            supplier = Supplier(business_id=business_id, **fields)
            session.add(supplier)
            session.flush()
            _create_link(
                session,
                business_id=business_id,
                entity_type=ENTITY_SUPPLIER,
                odoo_id=odoo_id,
                hasso_id=supplier.id,
            )
            report.suppliers.created += 1
            detail = f"supplier {fields['name']!r} created"
            if truncations:
                detail += f" ({'; '.join(truncations)})"
            report.diffs.append(
                SyncDiff(
                    entity="supplier",
                    odoo_id=odoo_id,
                    action="created",
                    detail=detail,
                )
            )
            continue
        supplier = session.get(Supplier, link.hasso_id)
        if supplier is None or supplier.business_id != business_id:
            raise OdooSyncError(
                f"link for Odoo partner {odoo_id} points at a missing "
                "or foreign Supplier; refusing to recreate silently"
            )
        changed = [
            key
            for key, value in fields.items()
            if getattr(supplier, key) != value
        ]
        if changed:
            for key, value in fields.items():
                setattr(supplier, key, value)
            session.flush()
            report.suppliers.updated += 1
            report.diffs.append(
                SyncDiff(
                    entity="supplier",
                    odoo_id=odoo_id,
                    action="updated",
                    detail=f"fields changed: {', '.join(sorted(changed))}",
                )
            )
    report.suppliers.linked_total = _link_count(
        session, business_id=business_id, entity_type=ENTITY_SUPPLIER
    )
    # Current-state reconciliation (same reason as customers):
    # a row can move from skipped to linked (a child contact's
    # parent gains a supplier rank), so the totals are derived
    # from what Hasso holds NOW against the live domain.
    report.suppliers.skipped_total = (
        report.suppliers.odoo_total - report.suppliers.linked_total
    )
    # Per-row existence check (3A-3): same hole as customers.
    _report_missing_links(
        report.suppliers,
        entity="supplier",
        missing=_missing_link_ids(
            client,
            model="res.partner",
            domain=SUPPLIER_DOMAIN,
            linked_ids=_link_ids(
                session, business_id=business_id, entity_type=ENTITY_SUPPLIER
            ),
        ),
        report=report,
    )
    return new_watermark


def _sync_purchase_orders(
    session: Session,
    *,
    business_id: UUID,
    client: OdooClient,
    report: SyncReport,
) -> tuple[str | None, str | None]:
    """Sync purchase orders (3B-3) on the invoice sync's
    contract: explicit pinned fields, ``order="id"``,
    ``search_count`` before reading, lines in one batched read,
    incremental ``write_date`` watermark + count matching + diff
    report, and the per-row existence check (3A-3). Read-only:
    no Odoo write method is ever called.

    Returns ``(purchase_order_watermark, vendor_bill_watermark)``
    — the vendor bills are a second stream inside this function
    (their own watermark key, ``account.move.purchase_bills``),
    because they are account.move rows read on their own domain
    and must not share the invoice stream's ``account.move`` key.

    Vendor bills (``in_invoice`` / ``in_refund``) are counted
    live and reported as ``vendor_bill_seen`` diffs, never
    imported — Hasso has no vendor-bill model and the
    customer-invoice stream must stay clean. The live bill count
    is reported on the purchase counts as ``bills_seen``; it
    never enters the purchase-order count reconciliation (bills
    are account.move rows, not purchase.order rows)."""
    from app.odoo_contracts import MODEL_CONTRACTS

    watermark = _get_watermark(
        session, business_id=business_id, model="purchase.order"
    )
    domain = list(PURCHASE_DOMAIN)
    if watermark:
        domain.append(("write_date", ">", watermark))
    total = client.execute_kw(
        "purchase.order", "search_count", [PURCHASE_DOMAIN], {}
    )
    report.purchase_orders.odoo_total = int(total)
    rows = _read_pages(
        client,
        model="purchase.order",
        domain=domain,
        fields=list(MODEL_CONTRACTS["purchase.order"].keys()),
    )
    new_watermark = _max_write_date(rows, watermark)
    # Vendor bills, incremental on their own watermark: only
    # newly seen / changed bills get a diff entry, so the second
    # run stays empty — the live count below is authoritative.
    bill_watermark = _get_watermark(
        session, business_id=business_id, model="account.move.purchase_bills"
    )
    bill_domain = list(PURCHASE_BILL_DOMAIN)
    if bill_watermark:
        bill_domain.append(("write_date", ">", bill_watermark))
    bill_rows = _read_pages(
        client,
        model="account.move",
        domain=bill_domain,
        fields=["id", "name", "move_type", "amount_total_signed", "write_date"],
    )
    new_bill_watermark = _max_write_date(bill_rows, bill_watermark)
    for bill in bill_rows:
        report.diffs.append(
            SyncDiff(
                entity="purchase_order",
                odoo_id=int(bill["id"]),
                action="vendor_bill_seen",
                detail=(
                    f"{bill.get('move_type')} {bill.get('name')} seen, "
                    "NOT imported — Hasso has no vendor-bill model; "
                    f"signed total {bill.get('amount_total_signed')}"
                ),
            )
        )
    report.purchase_orders.bills_seen = int(
        client.execute_kw(
            "account.move", "search_count", [PURCHASE_BILL_DOMAIN], {}
        )
    )
    # One batched read for every order line on this page (the
    # invoice pattern: ids collected from the header rows).
    line_ids: list[int] = []
    for row in rows:
        value = row.get("order_line") or []
        line_ids.extend(int(line_id) for line_id in value)
    lines_by_order: dict[int, list[dict]] = {}
    if line_ids:
        all_lines = client.execute_kw(
            "purchase.order.line",
            "read",
            [line_ids],
            {"fields": list(MODEL_CONTRACTS["purchase.order.line"].keys())},
        )
        for line in all_lines:
            order_id = many2one_id(line.get("order_id"))
            if order_id is None:
                continue
            lines_by_order.setdefault(order_id, []).append(line)
    # One batched read for the products these lines touch — the
    # resolver needs each product's default UoM id (the line's
    # product_uom may differ from it, 3B-2 scan §5).
    product_ids = {
        many2one_id(line.get("product_id"))
        for lines in lines_by_order.values()
        for line in lines
    }
    product_ids.discard(None)
    product_uoms: dict[int, int | None] = {}
    if product_ids:
        product_rows = client.execute_kw(
            "product.product",
            "read",
            [sorted(product_ids)],
            {"fields": ["id", "uom_id"]},
        )
        for product_row in product_rows:
            product_uoms[int(product_row["id"])] = many2one_id(
                product_row.get("uom_id")
            )
    resolver = UomResolver(client)
    for row in rows:
        odoo_id = int(row["id"])
        if not row.get("name") or row.get("name") == "/":
            # POs are numbered at creation, so a nameless row is
            # defensive only (same rule as invoice drafts, 3A-2):
            # Hasso's order_number is unique per business, so an
            # unnamed order has no number to sync under.
            report.purchase_orders.skipped += 1
            report.diffs.append(
                SyncDiff(
                    entity="purchase_order",
                    odoo_id=odoo_id,
                    action="skipped",
                    detail=(
                        "unnamed purchase order — no order number "
                        "yet; syncs when numbered"
                    ),
                )
            )
            continue
        partner_odoo_id = many2one_id(row.get("partner_id"))
        if partner_odoo_id is None:
            report.purchase_orders.skipped += 1
            report.diffs.append(
                SyncDiff(
                    entity="purchase_order",
                    odoo_id=odoo_id,
                    action="skipped",
                    detail=(
                        f"{row.get('name')}: no supplier partner — "
                        "the Hasso supplier FK cannot be satisfied"
                    ),
                )
            )
            continue
        supplier_id = _resolve_purchase_supplier(
            session, business_id=business_id, partner_odoo_id=partner_odoo_id
        )
        if supplier_id is None:
            report.purchase_orders.skipped += 1
            report.diffs.append(
                SyncDiff(
                    entity="purchase_order",
                    odoo_id=odoo_id,
                    action="skipped",
                    detail=(
                        f"{row.get('name')}: partner Odoo "
                        f"#{partner_odoo_id} is not a synced supplier"
                    ),
                )
            )
            continue
        line_dicts: list[dict] = []
        for line in lines_by_order.get(odoo_id, []):
            if line.get("display_type"):
                # Section / subsection / note: no product, no
                # quantity Hasso can hold — skipped, counted.
                report.lines_filtered += 1
                continue
            product_odoo_id = many2one_id(line.get("product_id"))
            if product_odoo_id is None:
                report.lines_filtered += 1
                continue
            product_link = _find_link(
                session,
                business_id=business_id,
                entity_type=ENTITY_PRODUCT,
                odoo_id=product_odoo_id,
            )
            if product_link is None:
                report.lines_filtered += 1
                report.diffs.append(
                    SyncDiff(
                        entity="purchase_order",
                        odoo_id=odoo_id,
                        action="line_skipped",
                        detail=(
                            f"line {line.get('id')}: product Odoo "
                            f"#{product_odoo_id} is not a synced "
                            "product"
                        ),
                    )
                )
                continue
            if product_odoo_id not in product_uoms:
                report.lines_filtered += 1
                report.diffs.append(
                    SyncDiff(
                        entity="purchase_order",
                        odoo_id=odoo_id,
                        action="line_skipped",
                        detail=(
                            f"line {line.get('id')}: product Odoo "
                            f"#{product_odoo_id} is not readable in "
                            "Odoo (archived?) — the line cannot be "
                            "converted without its default UoM"
                        ),
                    )
                )
                continue
            product_uom_id = product_uoms[product_odoo_id]
            if product_uom_id is None:
                report.lines_filtered += 1
                report.diffs.append(
                    SyncDiff(
                        entity="purchase_order",
                        odoo_id=odoo_id,
                        action="line_skipped",
                        detail=(
                            f"line {line.get('id')}: product Odoo "
                            f"#{product_odoo_id} carries no default "
                            "UoM — the line cannot be converted"
                        ),
                    )
                )
                continue
            fields = _purchase_order_line_fields(
                line,
                product_id=product_link.hasso_id,
                resolver=resolver,
                product_uom_id=product_uom_id,
            )
            if fields is None:
                # Zero quantity (or converts to zero at 3dp):
                # legal in Odoo, illegal in Hasso (quantity > 0
                # CHECK) — skipped, counted, never silently.
                report.lines_filtered += 1
                continue
            line_dicts.append(fields)
        header = _purchase_order_fields(row, supplier_id=supplier_id)
        link = _find_link(
            session,
            business_id=business_id,
            entity_type=ENTITY_PURCHASE_ORDER,
            odoo_id=odoo_id,
        )
        if link is None:
            order = PurchaseOrder(business_id=business_id, **header)
            session.add(order)
            session.flush()
            for line_fields in line_dicts:
                session.add(
                    PurchaseOrderLine(
                        business_id=business_id,
                        purchase_order_id=order.id,
                        **line_fields,
                    )
                )
            session.flush()
            _create_link(
                session,
                business_id=business_id,
                entity_type=ENTITY_PURCHASE_ORDER,
                odoo_id=odoo_id,
                hasso_id=order.id,
            )
            report.purchase_orders.created += 1
            report.diffs.append(
                SyncDiff(
                    entity="purchase_order",
                    odoo_id=odoo_id,
                    action="created",
                    detail=(
                        f"purchase order {header['order_number']} "
                        f"created ({len(line_dicts)} lines)"
                    ),
                )
            )
            continue
        order = session.get(PurchaseOrder, link.hasso_id)
        if order is None or order.business_id != business_id:
            raise OdooSyncError(
                f"link for Odoo purchase order {odoo_id} points at a "
                "missing or foreign PurchaseOrder; refusing to "
                "recreate silently"
            )
        changed = [
            key
            for key, value in header.items()
            if _field_changed(getattr(order, key), value)
        ]
        current_lines = [
            {
                "product_id": line.product_id,
                "quantity": line.quantity,
                "unit_cost": line.unit_cost,
                "received_quantity": line.received_quantity,
            }
            for line in order.lines
        ]
        new_lines = [
            {
                "product_id": line_fields["product_id"],
                "quantity": line_fields["quantity"],
                "unit_cost": line_fields["unit_cost"],
                "received_quantity": line_fields["received_quantity"],
            }
            for line_fields in line_dicts
        ]
        if changed or current_lines != new_lines:
            for key, value in header.items():
                setattr(order, key, value)
            order.lines.clear()
            for line_fields in line_dicts:
                session.add(
                    PurchaseOrderLine(
                        business_id=business_id,
                        purchase_order_id=order.id,
                        **line_fields,
                    )
                )
            session.flush()
            report.purchase_orders.updated += 1
            detail = "purchase order updated"
            if changed:
                detail += f" (header: {', '.join(sorted(changed))})"
            if current_lines != new_lines:
                detail += f" ({len(new_lines)} lines replaced)"
            report.diffs.append(
                SyncDiff(
                    entity="purchase_order",
                    odoo_id=odoo_id,
                    action="updated",
                    detail=detail,
                )
            )
    report.purchase_orders.linked_total = _link_count(
        session, business_id=business_id, entity_type=ENTITY_PURCHASE_ORDER
    )
    # Current-state reconciliation (same reason as invoices):
    # vendor bills are NOT part of this equality — they are
    # account.move rows, counted live as `bills_seen` above.
    report.purchase_orders.skipped_total = (
        report.purchase_orders.odoo_total
        - report.purchase_orders.linked_total
    )
    # Per-row existence check (3A-3): same hole as invoices — a
    # deletion absorbed by existing skip-slack is invisible to
    # the remainder, so the missing id is checked directly.
    _report_missing_links(
        report.purchase_orders,
        entity="purchase_order",
        missing=_missing_link_ids(
            client,
            model="purchase.order",
            domain=PURCHASE_DOMAIN,
            linked_ids=_link_ids(
                session,
                business_id=business_id,
                entity_type=ENTITY_PURCHASE_ORDER,
            ),
        ),
        report=report,
    )
    return new_watermark, new_bill_watermark


def _employee_fields(row: dict, *, wage: Decimal) -> tuple[dict, list[str]]:
    """Map one hr.employee row + its current version's wage to
    Employee fields. Returns (fields, truncation notes). Only
    Odoo-sourced fields are returned: ``employee_code`` has no
    Odoo source and is deliberately ABSENT (a manual code must
    survive the sync untouched — writing None on every update
    would wipe it); ``wage_basis`` / ``is_driver`` /
    ``trip_wage`` likewise keep their Hasso defaults. The
    department display name is Odoo's complete path
    (``Management / Sales``)."""
    name, name_truncated = truncate_text(
        (row.get("name") or "").strip(), CUSTOMER_NAME_CAP
    )
    department, department_truncated = truncate_text(
        many2one_name(row.get("department_id")) or "", EMPLOYEE_TEXT_CAP
    )
    job_title, job_title_truncated = truncate_text(
        (row.get("job_title") or "").strip()
        or many2one_name(row.get("job_id"))
        or "",
        EMPLOYEE_TEXT_CAP,
    )
    truncations: list[str] = []
    if name_truncated:
        truncations.append("name cut at 160 chars")
    if department_truncated:
        truncations.append("department cut at 120 chars")
    if job_title_truncated:
        truncations.append("job_title cut at 120 chars")
    phone = (row.get("work_phone") or row.get("mobile_phone") or "")
    phone = (phone or "").strip() or None
    if phone and len(phone) > 32:
        phone, _ = truncate_text(phone, 32)
        truncations.append("phone cut at 32 chars")
    email = (row.get("work_email") or "").strip() or None
    return {
        "name": name,
        "email": email,
        "phone": phone,
        "department": department or None,
        "job_title": job_title or None,
        "monthly_salary": wage,
        "is_active": bool(row.get("active", True)),
    }, truncations


def _sync_employees(
    session: Session,
    *,
    business_id: UUID,
    client: OdooClient,
    report: SyncReport,
) -> tuple[str | None, str | None]:
    """Sync employees (3B-4) on the customer sync's contract:
    explicit pinned fields, ``order="id"``, ``search_count``
    before reading, incremental ``write_date`` watermark + count
    matching + diff report, and the per-row existence check
    (3A-3). Read-only: no Odoo write method is ever called.

    Returns ``(employee_watermark, version_watermark)`` — a
    wage change lands on the version's ``write_date``, not the
    employee's, so the version stream has its own watermark
    key (``hr.version``). Employees whose version changed since
    the version watermark are re-read even when their employee
    row did not move (scan §6).

    Every employee read passes ``active_test: False`` — the
    default context hides inactive employees entirely (scan
    §2), and an inactive employee syncs as ``is_active=False``.
    The wage comes from ONE batched ``read`` of the current
    versions by id; a wage ``<= 0`` or a missing version is
    skipped + counted (Hasso's ``monthly_salary > 0`` CHECK),
    as is a duplicate work_email (Hasso's per-business email
    unique). A missing work_email syncs as NULL.
    ``employee_code`` has no Odoo source and is never written.
    """
    from app.odoo_contracts import MODEL_CONTRACTS

    employee_context = {"active_test": False}
    watermark = _get_watermark(
        session, business_id=business_id, model="hr.employee"
    )
    domain = list(EMPLOYEE_DOMAIN)
    if watermark:
        domain.append(("write_date", ">", watermark))
    total = client.execute_kw(
        "hr.employee",
        "search_count",
        [EMPLOYEE_DOMAIN],
        {"context": employee_context},
    )
    report.employees.odoo_total = int(total)
    rows = _read_pages(
        client,
        model="hr.employee",
        domain=domain,
        fields=list(MODEL_CONTRACTS["hr.employee"].keys()),
        context=employee_context,
    )
    new_watermark = _max_write_date(rows, watermark)
    # Version stream: versions changed since their watermark —
    # their employees re-sync even when the employee row itself
    # did not move (a wage edit moves only the version).
    version_watermark = _get_watermark(
        session, business_id=business_id, model="hr.version"
    )
    version_domain = list(VERSION_DOMAIN)
    if version_watermark:
        version_domain.append(("write_date", ">", version_watermark))
    version_rows = _read_pages(
        client,
        model="hr.version",
        domain=version_domain,
        fields=list(MODEL_CONTRACTS["hr.version"].keys()),
        context=employee_context,
    )
    new_version_watermark = _max_write_date(version_rows, version_watermark)
    # Employees whose version changed but whose row is NOT on
    # this page (their write_date did not move): re-read them by
    # id so the new wage lands. Their write_dates predate the
    # employee watermark by construction (the page holds every
    # row newer than it), so the watermark above is unaffected.
    page_ids = {int(row["id"]) for row in rows}
    changed_employee_ids = {
        many2one_id(version.get("employee_id")) for version in version_rows
    } - {None}
    extra_ids = sorted(changed_employee_ids - page_ids)
    if extra_ids:
        rows.extend(
            client.execute_kw(
                "hr.employee",
                "read",
                [extra_ids],
                {
                    "fields": list(MODEL_CONTRACTS["hr.employee"].keys()),
                    "context": employee_context,
                },
            )
        )
    # One batched read for every current version these rows
    # point at (the purchase-order line pattern).
    version_ids = sorted(
        {many2one_id(row.get("current_version_id")) for row in rows}
        - {None}
    )
    wages: dict[int, Decimal | None] = {}
    if version_ids:
        for version in client.execute_kw(
            "hr.version",
            "read",
            [version_ids],
            {"fields": ["id", "wage"]},
        ):
            raw_wage = version.get("wage")
            wages[int(version["id"])] = (
                money_decimal(raw_wage) if raw_wage is not None else None
            )
    # Existing emails of this business (Hasso-side), keyed by
    # email so an update of the same row is not mistaken for a
    # collision (the product SKU pattern).
    email_owner: dict[str, UUID] = {}
    for employee_id, email in session.execute(
        select(Employee.id, Employee.email).where(
            Employee.business_id == business_id,
            Employee.email.isnot(None),
        )
    ):
        email_owner[str(email)] = employee_id
    for row in rows:
        odoo_id = int(row["id"])
        version_id = many2one_id(row.get("current_version_id"))
        if version_id is None:
            report.employees.skipped += 1
            report.diffs.append(
                SyncDiff(
                    entity="employee",
                    odoo_id=odoo_id,
                    action="skipped",
                    detail=(
                        "no current version — no wage to sync; "
                        "monthly_salary has no default"
                    ),
                )
            )
            continue
        if version_id not in wages:
            report.employees.skipped += 1
            report.diffs.append(
                SyncDiff(
                    entity="employee",
                    odoo_id=odoo_id,
                    action="skipped",
                    detail=(
                        f"current version {version_id} was not "
                        "returned by the batched read; refusing "
                        "to sync without a wage"
                    ),
                )
            )
            continue
        wage = wages[version_id]
        if wage is None or wage <= 0:
            report.employees.skipped += 1
            report.diffs.append(
                SyncDiff(
                    entity="employee",
                    odoo_id=odoo_id,
                    action="skipped",
                    detail=(
                        f"wage {wage} on current version {version_id} "
                        "cannot satisfy monthly_salary > 0"
                    ),
                )
            )
            continue
        fields, truncations = _employee_fields(row, wage=wage)
        email = fields.get("email")
        link = _find_link(
            session,
            business_id=business_id,
            entity_type=ENTITY_EMPLOYEE,
            odoo_id=odoo_id,
        )
        if link is None:
            if email is not None and email in email_owner:
                report.employees.skipped += 1
                report.diffs.append(
                    SyncDiff(
                        entity="employee",
                        odoo_id=odoo_id,
                        action="skipped",
                        detail=(
                            f"duplicate work_email {email!r} — already "
                            "used by a Hasso employee; no email is "
                            "ever invented"
                        ),
                    )
                )
                continue
            employee = Employee(business_id=business_id, **fields)
            session.add(employee)
            session.flush()
            _create_link(
                session,
                business_id=business_id,
                entity_type=ENTITY_EMPLOYEE,
                odoo_id=odoo_id,
                hasso_id=employee.id,
            )
            if email is not None:
                email_owner[email] = employee.id
            report.employees.created += 1
            detail = f"employee {fields['name']!r} created"
            if truncations:
                detail += f" ({'; '.join(truncations)})"
            report.diffs.append(
                SyncDiff(
                    entity="employee",
                    odoo_id=odoo_id,
                    action="created",
                    detail=detail,
                )
            )
            continue
        employee = session.get(Employee, link.hasso_id)
        if employee is None or employee.business_id != business_id:
            raise OdooSyncError(
                f"link for Odoo employee {odoo_id} points at a missing "
                "or foreign Employee; refusing to recreate silently"
            )
        if (
            email is not None
            and email in email_owner
            and email_owner[email] != employee.id
        ):
            report.employees.skipped += 1
            report.diffs.append(
                SyncDiff(
                    entity="employee",
                    odoo_id=odoo_id,
                    action="skipped",
                    detail=(
                        f"duplicate work_email {email!r} — already used "
                        "by another Hasso employee; update refused"
                    ),
                )
            )
            continue
        changed = [
            key
            for key, value in fields.items()
            if _field_changed(getattr(employee, key), value)
        ]
        if changed:
            old_email = employee.email
            for key, value in fields.items():
                setattr(employee, key, value)
            session.flush()
            if (
                old_email is not None
                and old_email in email_owner
                and email_owner[old_email] == employee.id
            ):
                del email_owner[old_email]
            if email is not None:
                email_owner[email] = employee.id
            report.employees.updated += 1
            detail = f"fields changed: {', '.join(sorted(changed))}"
            if truncations:
                detail += f" ({'; '.join(truncations)})"
            report.diffs.append(
                SyncDiff(
                    entity="employee",
                    odoo_id=odoo_id,
                    action="updated",
                    detail=detail,
                )
            )
    report.employees.linked_total = _link_count(
        session, business_id=business_id, entity_type=ENTITY_EMPLOYEE
    )
    # Current-state reconciliation (same reason as customers):
    # a row can move from skipped to linked (a wage-0 employee
    # gains a wage), so the totals are derived from what Hasso
    # holds NOW against the live domain.
    report.employees.skipped_total = (
        report.employees.odoo_total - report.employees.linked_total
    )
    # Per-row existence check (3A-3): same hole as customers.
    # The check passes the employee context — with the default
    # context an inactive employee would read as missing.
    _report_missing_links(
        report.employees,
        entity="employee",
        missing=_missing_link_ids(
            client,
            model="hr.employee",
            domain=EMPLOYEE_DOMAIN,
            linked_ids=_link_ids(
                session, business_id=business_id, entity_type=ENTITY_EMPLOYEE
            ),
            context=employee_context,
        ),
        report=report,
    )
    return new_watermark, new_version_watermark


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
    supplier_watermark = _sync_suppliers(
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
    product_watermark = _sync_products(
        session,
        business_id=business_id,
        client=client,
        report=report,
    )
    stock_move_watermark = _sync_stock_moves(
        session,
        business_id=business_id,
        client=client,
        report=report,
    )
    purchase_order_watermark, purchase_bill_watermark = (
        _sync_purchase_orders(
            session,
            business_id=business_id,
            client=client,
            report=report,
        )
    )
    employee_watermark, version_watermark = _sync_employees(
        session,
        business_id=business_id,
        client=client,
        report=report,
    )
    _check_stock_balances(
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
    if supplier_watermark is not None:
        _set_watermark(
            session,
            business_id=business_id,
            model="res.partner.supplier",
            value=supplier_watermark,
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
    if product_watermark is not None:
        _set_watermark(
            session,
            business_id=business_id,
            model="product.product",
            value=product_watermark,
        )
    if stock_move_watermark is not None:
        _set_watermark(
            session,
            business_id=business_id,
            model="stock.move",
            value=stock_move_watermark,
        )
    if purchase_order_watermark is not None:
        _set_watermark(
            session,
            business_id=business_id,
            model="purchase.order",
            value=purchase_order_watermark,
        )
    if purchase_bill_watermark is not None:
        _set_watermark(
            session,
            business_id=business_id,
            model="account.move.purchase_bills",
            value=purchase_bill_watermark,
        )
    if employee_watermark is not None:
        _set_watermark(
            session,
            business_id=business_id,
            model="hr.employee",
            value=employee_watermark,
        )
    if version_watermark is not None:
        _set_watermark(
            session,
            business_id=business_id,
            model="hr.version",
            value=version_watermark,
        )
    _save_summary(session, business_id=business_id, report=report)
    session.flush()
    return report
