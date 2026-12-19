"""Transactional business workflows.

All functions require a verified principal and an active business membership.
They flush but never commit: callers must wrap each workflow in one DB transaction.
Do not build AuthenticatedPrincipal from request data; use a trusted token verifier.
"""
from collections.abc import Iterable
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.confirmation_guard import require_text
from app.feature_switches import require_feature
from app.email_validation import normalize_supplier_email
from app.domain_rules import (
    calculate_invoice_totals,
    money,
    validate_payment_allocation,
)
from app.ledger_hooks import (
    post_invoice_issued,
    post_invoice_voided,
    post_receipt_allocation,
    post_receipt_recorded,
)
from app.models import (
    AuditEvent,
    BusinessMembership,
    Customer,
    CustomerOrder,
    Employee,
    Expense,
    Invoice,
    InvoiceLine,
    MembershipRole,
    Payment,
    PaymentAllocation,
    Product,
    SalesReturn,
    StockMovement,
    StockTransfer,
    Supplier,
)
from app.security import AuthenticatedPrincipal, authorize_membership
from app.transport_settings import transport_enabled

ZERO = Decimal(0)


class WorkflowError(ValueError):
    """A business workflow cannot be completed in its current state."""


def _membership(
    session: Session, principal: AuthenticatedPrincipal, business_id: UUID,
    *, owner_only: bool = False,
) -> BusinessMembership:
    return authorize_membership(
        session,
        principal=principal,
        business_id=business_id,
        allowed_roles={MembershipRole.OWNER} if owner_only else None,
    )


def _audit(
    session: Session, *, business_id: UUID, principal: AuthenticatedPrincipal,
    action: str, target_type: str, target_id: UUID | str, summary: str | None = None,
) -> None:
    session.add(AuditEvent(
        business_id=business_id,
        actor_subject=principal.subject,
        action=action,
        target_type=target_type,
        target_id=str(target_id),
        change_summary=summary,
    ))


def create_customer(
    session: Session, *, principal: AuthenticatedPrincipal, business_id: UUID,
    name: str, email: str | None = None, phone: str | None = None,
    address: str | None = None, notes: str | None = None,
) -> Customer:
    _membership(session, principal, business_id)
    clean_name = name.strip()
    if not clean_name:
        raise WorkflowError("Customer name is required")
    customer = Customer(
        business_id=business_id, name=clean_name, email=email, phone=phone,
        address=address, notes=notes,
    )
    session.add(customer)
    session.flush()
    _audit(session, business_id=business_id, principal=principal,
           action="customer.created", target_type="customer", target_id=customer.id)
    return customer


def create_supplier(
    session: Session, *, principal: AuthenticatedPrincipal, business_id: UUID,
    name: str, email: str | None = None, phone: str | None = None,
    address: str | None = None,
) -> Supplier:
    _membership(session, principal, business_id)
    require_feature(session, business_id=business_id, feature_key="inventory")
    clean_name = name.strip()
    if not clean_name:
        raise WorkflowError("Supplier name is required")
    try:
        clean_email = normalize_supplier_email(email)
    except ValueError as exc:
        raise WorkflowError(str(exc)) from exc
    supplier = Supplier(
        business_id=business_id, name=clean_name, email=clean_email, phone=phone,
        address=address,
    )
    session.add(supplier)
    session.flush()
    _audit(session, business_id=business_id, principal=principal,
           action="supplier.created", target_type="supplier", target_id=supplier.id)
    return supplier


def create_product(
    session: Session, *, principal: AuthenticatedPrincipal, business_id: UUID,
    name: str, unit_price: Decimal, sku: str | None = None,
    description: str | None = None, unit: str = "unit",
    is_stock_tracked: bool = False, opening_quantity: Decimal = ZERO,
    second_unit_name: str | None = None,
    conversion_factor: Decimal | None = None,
) -> Product:
    _membership(session, principal, business_id)
    require_feature(session, business_id=business_id, feature_key="catalog")
    if is_stock_tracked or opening_quantity > ZERO:
        require_feature(session, business_id=business_id, feature_key="inventory")
    if not name.strip() or unit_price < ZERO:
        raise WorkflowError("Product name is required and price cannot be negative")
    if opening_quantity < ZERO:
        raise WorkflowError("Opening stock quantity cannot be negative")
    if opening_quantity > ZERO and not is_stock_tracked:
        raise WorkflowError("Opening stock requires stock tracking to be enabled")
    # 3A-920 step 3: the second unit is company data set together with
    # its factor, and only while transport is on (off = the switch has
    # not been turned on for this business at all).
    second_unit = second_unit_name.strip() if second_unit_name else None
    if (second_unit is None) != (conversion_factor is None):
        raise WorkflowError("Second unit name and conversion factor must be set together")
    if conversion_factor is not None and conversion_factor <= ZERO:
        raise WorkflowError("Conversion factor must be positive")
    if second_unit is not None and not transport_enabled(session, business_id=business_id):
        raise WorkflowError("Transport is disabled for this business.")
    if opening_quantity > ZERO:
        # Authorize before any product/audit/stock writes to prevent STAFF side effects.
        _membership(session, principal, business_id, owner_only=True)
    product = Product(
        business_id=business_id, name=name.strip(), unit_price=unit_price,
        sku=sku.strip() or None if sku else None, description=description,
        unit=unit.strip() or "unit", is_stock_tracked=is_stock_tracked,
        second_unit_name=second_unit, conversion_factor=conversion_factor,
    )
    session.add(product)
    session.flush()
    _audit(session, business_id=business_id, principal=principal,
           action="product.created", target_type="product", target_id=product.id)
    if opening_quantity > ZERO:
        record_stock_movement(
            session, principal=principal, business_id=business_id,
            product_id=product.id, movement_type="opening",
            quantity_delta=opening_quantity, reason="Initial stock on product creation",
            reference_type="product_opening", reference_id=product.id,
        )
    return product


def record_stock_movement(
    session: Session, *, principal: AuthenticatedPrincipal, business_id: UUID,
    product_id: UUID, movement_type: str, quantity_delta: Decimal,
    reason: str | None = None, reference_type: str | None = None,
    reference_id: UUID | None = None,
) -> StockMovement:
    _membership(session, principal, business_id, owner_only=True)
    require_feature(session, business_id=business_id, feature_key="inventory")
    # 3A-255 C5: 'transfer' joins the set — a transfer posts two
    # movements (out -q, in +q) through record_stock_transfer, never
    # through the manual endpoint (its input pattern excludes it, so
    # a transfer can only be created as a pair). Like 'adjustment' it
    # takes either sign; the negative-stock check below still applies.
    allowed = {"opening", "receipt", "sale", "return", "adjustment", "transfer"}
    if movement_type not in allowed:
        raise WorkflowError("Unsupported stock movement type")
    if quantity_delta == ZERO:
        raise WorkflowError("Stock movement quantity cannot be zero")
    if movement_type in {"opening", "receipt", "return"} and quantity_delta < ZERO:
        raise WorkflowError(f"{movement_type} movements must add stock")
    if movement_type == "sale" and quantity_delta > ZERO:
        raise WorkflowError("Sale movements must remove stock")
    product = session.scalars(select(Product).where(
        Product.id == product_id, Product.business_id == business_id,
        Product.is_active.is_(True), Product.is_stock_tracked.is_(True),
    ).with_for_update()).one_or_none()
    if product is None:
        raise WorkflowError("Active stock-tracked product not found in this business")
    current = session.scalar(select(func.coalesce(func.sum(StockMovement.quantity_delta), 0))
        .where(StockMovement.business_id == business_id,
               StockMovement.product_id == product_id))
    if Decimal(str(current or 0)) + quantity_delta < ZERO:
        raise WorkflowError("Stock movement would make inventory negative")
    movement = StockMovement(
        business_id=business_id, product_id=product_id, movement_type=movement_type,
        quantity_delta=quantity_delta, reason=reason, reference_type=reference_type,
        reference_id=reference_id, created_by_subject=principal.subject,
    )
    session.add(movement)
    session.flush()
    _audit(session, business_id=business_id, principal=principal,
           action="stock.movement_recorded", target_type="stock_movement",
           target_id=movement.id, summary=f"{movement_type}: {quantity_delta}")
    return movement


def _current_stock(session: Session, *, business_id: UUID, product_id: UUID) -> Decimal:
    """Current stock of one product = the signed sum of its movements
    (the ledger is the source; no quantity is stored on the product)."""
    total = session.scalar(select(func.coalesce(func.sum(StockMovement.quantity_delta), 0))
        .where(StockMovement.business_id == business_id,
               StockMovement.product_id == product_id))
    return Decimal(str(total or 0))


def record_stock_transfer(
    session: Session, *, principal: AuthenticatedPrincipal, business_id: UUID,
    product_id: UUID, quantity: Decimal,
    from_name: str, to_name: str, reason: str | None = None,
) -> StockTransfer:
    """Record one transfer between two named points (3A-255 C5).

    The transfer is atomic: the header plus exactly TWO ``transfer``
    movements (out -q, then in +q) sharing the header's id as their
    reference, so the business-wide total is preserved and the pair
    is verifiable in the ledger. The out leg reuses
    ``record_stock_movement``, whose negative-stock check enforces
    "the source must have the quantity". Owner-only, like every
    stock adjustment.
    """
    _membership(session, principal, business_id, owner_only=True)
    require_feature(session, business_id=business_id, feature_key="inventory")
    if quantity <= ZERO:
        raise WorkflowError("Transfer quantity must be positive")
    clean_from = (from_name or "").strip()
    clean_to = (to_name or "").strip()
    if not clean_from or not clean_to:
        raise WorkflowError("Transfer source and destination names are required")
    product = session.scalars(select(Product).where(
        Product.id == product_id, Product.business_id == business_id,
        Product.is_active.is_(True), Product.is_stock_tracked.is_(True),
    ).with_for_update()).one_or_none()
    if product is None:
        raise WorkflowError("Active stock-tracked product not found in this business")
    transfer = StockTransfer(
        business_id=business_id, product_id=product_id, quantity=quantity,
        from_name=clean_from, to_name=clean_to, reason=reason,
        created_by_subject=principal.subject,
    )
    session.add(transfer)
    session.flush()
    # Out first: its negative-stock check is the "source must have
    # the quantity" rule. The in leg then restores the total.
    record_stock_movement(
        session, principal=principal, business_id=business_id,
        product_id=product_id, movement_type="transfer",
        quantity_delta=-quantity,
        reason=reason, reference_type="stock_transfer", reference_id=transfer.id,
    )
    record_stock_movement(
        session, principal=principal, business_id=business_id,
        product_id=product_id, movement_type="transfer",
        quantity_delta=quantity,
        reason=reason, reference_type="stock_transfer", reference_id=transfer.id,
    )
    _audit(session, business_id=business_id, principal=principal,
           action="stock.transfer_recorded", target_type="stock_transfer",
           target_id=transfer.id,
           summary=f"{quantity} {product.unit} from {clean_from} to {clean_to}")
    return transfer


def _line_base_quantity(line: InvoiceLine) -> Decimal:
    """Quantity of a line in the product's BASE unit (3A-920 step 3).

    The movements ledger is base-unit only: a line sold in the second
    unit deducts / returns quantity x factor. A base-unit line (factor
    None) is unchanged.
    """
    factor = line.conversion_factor if line.conversion_factor is not None else Decimal(1)
    return line.quantity * factor


def _prepare_invoice_lines(
    session: Session, *, business_id: UUID, lines: Iterable[dict],
) -> list[tuple[Decimal, Decimal, str, UUID | None, str | None, Decimal | None]]:
    """Validate + price invoice lines once, shared by create and replace.

    Returns (quantity, unit_price, description, product_id, sold_unit,
    conversion_factor) per line. Product lines are always priced from
    the catalogue (never client-supplied); a line sold in the product's
    second unit is priced at unit_price x factor, and the sold unit +
    factor are snapshotted on the line so issue / void / return math
    stays exact if the product's factor changes later. Selling in the
    second unit while transport is off is rejected; manual (service)
    lines take no unit.
    """
    requested_lines = list(lines)
    if not requested_lines:
        raise WorkflowError("At least one invoice line is required")
    prepared: list[tuple[Decimal, Decimal, str, UUID | None, str | None, Decimal | None]] = []
    for item in requested_lines:
        quantity = Decimal(str(item["quantity"]))
        product_id = UUID(str(item["product_id"])) if item.get("product_id") else None
        if product_id:
            require_feature(session, business_id=business_id, feature_key="catalog")
            product = session.scalars(select(Product).where(
                Product.id == product_id, Product.business_id == business_id,
                Product.is_active.is_(True),
            )).one_or_none()
            if product is None:
                raise WorkflowError("Invoice product not found in this business")
            if product.is_stock_tracked:
                require_feature(session, business_id=business_id, feature_key="inventory")
            requested_unit = str(item.get("unit") or "").strip() or None
            if requested_unit is None or requested_unit == product.unit:
                sold_unit = None
                factor = None
                unit_price = product.unit_price
            elif product.second_unit_name and requested_unit == product.second_unit_name:
                if not transport_enabled(session, business_id=business_id):
                    raise WorkflowError("Transport is disabled for this business.")
                sold_unit = product.second_unit_name
                factor = product.conversion_factor
                unit_price = money(product.unit_price * factor)
            else:
                raise WorkflowError("Unknown selling unit for this product")
            description = str(item.get("description") or product.name).strip()
        else:
            if item.get("unit"):
                raise WorkflowError("Only product lines take a selling unit")
            if "unit_price" not in item:
                raise WorkflowError("Manual invoice lines require a unit price")
            unit_price = Decimal(str(item["unit_price"]))
            description = str(item.get("description") or "").strip()
            sold_unit = None
            factor = None
        if not description:
            raise WorkflowError("Invoice line description is required")
        prepared.append((quantity, unit_price, description, product_id, sold_unit, factor))
    return prepared


def _apply_transport_block(
    session: Session, *, business_id: UUID, invoice: Invoice | CustomerOrder,
    driver_employee_id: UUID | None, transport_trips: int | None,
    transport_from: str | None, transport_to: str | None,
) -> None:
    """Validate + store the optional transport/delivery block (3A-920
    step 4) on a draft invoice — or on a customer order (3A-923 C4,
    which carries the same four columns). The target is set by
    attribute only, so one validation path serves both documents.

    All-absent clears the block (a full draft replacement that omits
    it means the company removed it). Any value present requires the
    master switch ON and the driver + trips pair together: the driver
    must be an employee of this business carrying the driver tag —
    that tag, never a job title, is what enrolls them. The trip wage
    is NOT read here: it is snapshotted at issue time, the delivery
    moment, so a draft never freezes a wage that later changes.
    """
    if (
        driver_employee_id is None and transport_trips is None
        and not (transport_from or "").strip() and not (transport_to or "").strip()
    ):
        invoice.driver_employee_id = None
        invoice.transport_trips = None
        invoice.transport_from = None
        invoice.transport_to = None
        return
    if not transport_enabled(session, business_id=business_id):
        raise WorkflowError("Transport is disabled for this business.")
    if driver_employee_id is None or transport_trips is None:
        raise WorkflowError("Transport details need both a driver and a trip count.")
    if transport_trips < 1:
        raise WorkflowError("Trip count must be at least 1.")
    driver = session.scalars(select(Employee).where(
        Employee.id == driver_employee_id, Employee.business_id == business_id,
    )).one_or_none()
    if driver is None:
        raise WorkflowError("Driver not found in this business")
    if not driver.is_driver:
        raise WorkflowError("The selected employee is not a driver/delivery agent.")
    invoice.driver_employee_id = driver.id
    invoice.transport_trips = transport_trips
    invoice.transport_from = (transport_from or "").strip()[:200] or None
    invoice.transport_to = (transport_to or "").strip()[:200] or None


def create_invoice(
    session: Session, *, principal: AuthenticatedPrincipal, business_id: UUID,
    invoice_number: str, currency_code: str,
    lines: Iterable[dict], customer_id: UUID | None = None,
    discount_rate: Decimal = ZERO, tax_rate: Decimal = ZERO,
    notes: str | None = None,
    driver_employee_id: UUID | None = None, transport_trips: int | None = None,
    transport_from: str | None = None, transport_to: str | None = None,
) -> Invoice:
    _membership(session, principal, business_id)
    require_feature(session, business_id=business_id, feature_key="invoices")
    if not invoice_number.strip():
        raise WorkflowError("Invoice number is required")
    currency = currency_code.strip().upper()
    if len(currency) != 3 or not currency.isalpha():
        raise WorkflowError("Currency must be a three-letter code")
    if customer_id is not None:
        customer = session.scalars(select(Customer).where(
            Customer.id == customer_id, Customer.business_id == business_id,
            Customer.is_active.is_(True),
        )).one_or_none()
        if customer is None:
            raise WorkflowError("Active customer not found in this business")

    prepared = _prepare_invoice_lines(session, business_id=business_id, lines=lines)

    totals = calculate_invoice_totals(
        [(quantity, price) for quantity, price, _, _, _, _ in prepared],
        discount_rate=discount_rate, tax_rate=tax_rate,
    )
    invoice = Invoice(
        business_id=business_id, customer_id=customer_id,
        invoice_number=invoice_number.strip(), status="draft", currency_code=currency,
        subtotal=totals.subtotal, discount_total=totals.discount_total,
        tax_total=totals.tax_total, total=totals.total, notes=notes,
    )
    _apply_transport_block(
        session, business_id=business_id, invoice=invoice,
        driver_employee_id=driver_employee_id, transport_trips=transport_trips,
        transport_from=transport_from, transport_to=transport_to,
    )
    session.add(invoice)
    session.flush()
    for quantity, price, description, product_id, sold_unit, factor in prepared:
        session.add(InvoiceLine(
            business_id=business_id, invoice_id=invoice.id, product_id=product_id,
            description=description, quantity=quantity, unit_price=price,
            sold_unit=sold_unit, conversion_factor=factor,
            line_total=money(quantity * price),
        ))
    session.flush()
    _audit(session, business_id=business_id, principal=principal,
           action="invoice.created", target_type="invoice", target_id=invoice.id,
           summary=f"Draft {invoice.invoice_number}")
    return invoice


def duplicate_invoice(
    session: Session, *, principal: AuthenticatedPrincipal, business_id: UUID,
    invoice_id: UUID,
) -> Invoice:
    """Re-create an existing invoice as a new draft (3A-435 / T38 «إعادة الطلب»).

    The copy carries the source's lines (with product linkage, priced at the
    current catalogue price — a re-order at today's prices), customer,
    currency and notes; rates are re-derived from the source's stored
    totals so the draft's totals match when prices are unchanged. Payments,
    returns and credit notes stay on the source; the new draft is issued
    through the normal flow (stock is deducted only on issue). The number
    is ``<source>-COPY`` (suffixed on collision), unique per business.
    """
    _membership(session, principal, business_id)
    require_feature(session, business_id=business_id, feature_key="invoices")
    source = session.scalars(select(Invoice).where(
        Invoice.id == invoice_id, Invoice.business_id == business_id,
    )).one_or_none()
    if source is None:
        raise WorkflowError("Invoice not found in this business")
    source_lines = session.scalars(select(InvoiceLine).where(
        InvoiceLine.invoice_id == source.id,
        InvoiceLine.business_id == business_id,
    )).all()
    if not source_lines:
        raise WorkflowError("Source invoice has no lines")
    # Rates are percentages (0–100) in calculate_invoice_totals; re-derive
    # them from the stored snapshots so the draft's totals match.
    subtotal = source.subtotal
    discount_rate = (
        source.discount_total / subtotal * Decimal(100)
        if subtotal > 0 else ZERO
    )
    after_discount = subtotal - source.discount_total
    tax_rate = (
        source.tax_total / after_discount * Decimal(100)
        if after_discount > 0 else ZERO
    )
    base_number = source.invoice_number.strip()
    candidate = f"{base_number}-COPY"[:64]
    suffix = 2
    while session.scalars(select(Invoice.id).where(
        Invoice.business_id == business_id,
        Invoice.invoice_number == candidate,
    )).first() is not None:
        tail = f"-COPY-{suffix}"
        candidate = f"{base_number[:64 - len(tail)]}{tail}"
        suffix += 1
    return create_invoice(
        session, principal=principal, business_id=business_id,
        invoice_number=candidate, currency_code=source.currency_code,
        lines=[
            {
                "quantity": str(line.quantity),
                "description": line.description,
                **({"product_id": str(line.product_id)} if line.product_id else {}),
                **({"unit": line.sold_unit} if line.product_id and line.sold_unit else {}),
                **({"unit_price": str(line.unit_price)} if not line.product_id else {}),
            }
            for line in source_lines
        ],
        customer_id=source.customer_id,
        discount_rate=discount_rate, tax_rate=tax_rate, notes=source.notes,
    )


def replace_draft_invoice(
    session: Session, *, principal: AuthenticatedPrincipal, business_id: UUID,
    invoice_id: UUID, invoice_number: str, currency_code: str,
    lines: Iterable[dict], customer_id: UUID | None = None,
    discount_rate: Decimal = ZERO, tax_rate: Decimal = ZERO,
    notes: str | None = None,
    driver_employee_id: UUID | None = None, transport_trips: int | None = None,
    transport_from: str | None = None, transport_to: str | None = None,
) -> Invoice:
    """Replace all lines/totals on a draft invoice in the caller's transaction."""
    _membership(session, principal, business_id)
    require_feature(session, business_id=business_id, feature_key="invoices")
    invoice = session.scalars(select(Invoice).where(
        Invoice.id == invoice_id, Invoice.business_id == business_id,
    ).with_for_update()).one_or_none()
    if invoice is None:
        raise WorkflowError("Invoice not found in this business")
    if invoice.status != "draft":
        raise WorkflowError("Only draft invoices can be edited")
    clean_number = invoice_number.strip()
    if not clean_number:
        raise WorkflowError("Invoice number is required")
    currency = currency_code.strip().upper()
    if len(currency) != 3 or not currency.isalpha():
        raise WorkflowError("Currency must be a three-letter code")
    if customer_id is not None:
        customer = session.scalars(select(Customer).where(
            Customer.id == customer_id, Customer.business_id == business_id,
            Customer.is_active.is_(True),
        )).one_or_none()
        if customer is None:
            raise WorkflowError("Active customer not found in this business")

    prepared = _prepare_invoice_lines(session, business_id=business_id, lines=lines)

    totals = calculate_invoice_totals(
        [(quantity, price) for quantity, price, _, _, _, _ in prepared],
        discount_rate=discount_rate, tax_rate=tax_rate,
    )
    invoice.invoice_number = clean_number
    invoice.currency_code = currency
    invoice.customer_id = customer_id
    invoice.subtotal = totals.subtotal
    invoice.discount_total = totals.discount_total
    invoice.tax_total = totals.tax_total
    invoice.total = totals.total
    invoice.notes = notes
    _apply_transport_block(
        session, business_id=business_id, invoice=invoice,
        driver_employee_id=driver_employee_id, transport_trips=transport_trips,
        transport_from=transport_from, transport_to=transport_to,
    )
    # Flush the header before deleting existing lines. In particular, a
    # business-scoped invoice-number conflict must fail before destructive
    # line replacement begins, even on SQLite's legacy transaction mode.
    session.flush()
    session.execute(delete(InvoiceLine).where(
        InvoiceLine.invoice_id == invoice.id,
        InvoiceLine.business_id == business_id,
    ))
    session.flush()
    for quantity, price, description, product_id, sold_unit, factor in prepared:
        session.add(InvoiceLine(
            business_id=business_id, invoice_id=invoice.id, product_id=product_id,
            description=description, quantity=quantity, unit_price=price,
            sold_unit=sold_unit, conversion_factor=factor,
            line_total=money(quantity * price),
        ))
    session.flush()
    _audit(session, business_id=business_id, principal=principal,
           action="invoice.draft_updated", target_type="invoice", target_id=invoice.id,
           summary=f"Draft {invoice.invoice_number} updated")
    return invoice


def void_invoice(
    session: Session, *, principal: AuthenticatedPrincipal, business_id: UUID,
    invoice_id: UUID, reason: str | None = None,
) -> Invoice:
    """Void a draft or unpaid issued invoice; restore tracked stock atomically."""
    _membership(session, principal, business_id, owner_only=True)
    require_feature(session, business_id=business_id, feature_key="invoices")
    # Wave A GUARD-002: a void needs a meaningful reason — a NULL,
    # empty or whitespace-only reason used to slip through and void
    # silently. The guard runs after the owner check, so a non-owner
    # still gets 403 first; the stripped reason is what the audit
    # row records below.
    try:
        reason = require_text(reason, what="A void reason", min_length=3)
    except ValueError as exc:
        raise WorkflowError(str(exc)) from exc
    invoice = session.scalars(select(Invoice).where(
        Invoice.id == invoice_id, Invoice.business_id == business_id,
    ).with_for_update()).one_or_none()
    if invoice is None:
        raise WorkflowError("Invoice not found in this business")
    if invoice.status not in {"draft", "issued"}:
        raise WorkflowError("Only draft or issued invoices can be voided")
    if invoice.status == "issued":
        allocated = session.scalar(select(func.coalesce(
            func.sum(PaymentAllocation.amount), 0
        )).where(
            PaymentAllocation.business_id == business_id,
            PaymentAllocation.invoice_id == invoice.id,
        ))
        if Decimal(str(allocated or 0)) > ZERO:
            raise WorkflowError(
                "This invoice has allocated payments; record a refund or credit note before correction"
            )
        approved_returns = session.scalar(select(func.count()).select_from(SalesReturn).where(
            SalesReturn.business_id == business_id,
            SalesReturn.invoice_id == invoice.id,
            SalesReturn.status == "approved",
        ))
        if approved_returns:
            raise WorkflowError(
                "Invoice has approved sales returns; use a credit note instead of voiding"
            )
        lines = session.scalars(select(InvoiceLine).where(
            InvoiceLine.invoice_id == invoice.id,
            InvoiceLine.business_id == business_id,
        )).all()
        product_ids = sorted({line.product_id for line in lines if line.product_id}, key=str)
        products = {}
        for product_id in product_ids:
            product = session.scalars(select(Product).where(
                Product.id == product_id,
                Product.business_id == business_id,
            ).with_for_update()).one_or_none()
            if product is not None:
                products[product_id] = product
        for line in lines:
            product = products.get(line.product_id)
            if product is not None and product.is_stock_tracked:
                session.add(StockMovement(
                    business_id=business_id,
                    product_id=product.id,
                    movement_type="return",
                    # 3A-920 step 3: the return is in base units — a line
                    # sold in the second unit returns quantity x factor.
                    quantity_delta=_line_base_quantity(line),
                    reason=f"Void invoice {invoice.invoice_number}",
                    reference_type="invoice_void",
                    reference_id=invoice.id,
                    created_by_subject=principal.subject,
                ))
    was_issued = invoice.status == "issued"
    invoice.status = "void"
    # 3A-920 step 4: voiding cancels a still-proposed entitlement. A
    # confirmed one already became a payroll record, which stands on
    # its own in payroll and is never touched from here.
    if invoice.transport_entitlement_status == "proposed":
        invoice.transport_entitlement_status = "cancelled"
    session.flush()
    _audit(session, business_id=business_id, principal=principal,
           action="invoice.voided", target_type="invoice", target_id=invoice.id,
           summary=reason[:500])
    # C1 phase 3 (3A-964): ledger event hook — voiding an ISSUED
    # invoice reverses its posted entry; voiding a draft never had
    # one. No-op unless the business enabled the ledger.
    if was_issued:
        post_invoice_voided(session, invoice=invoice, actor_subject=principal.subject)
    return invoice


def issue_invoice(
    session: Session, *, principal: AuthenticatedPrincipal, business_id: UUID,
    invoice_id: UUID,
) -> Invoice:
    """Issue a draft invoice and atomically deduct stock-tracked items.

    Stock is represented only by append-only movements. If any tracked item
    lacks stock, the workflow raises before the caller commits, so the whole
    request transaction can be rolled back without a partial invoice issue.
    """
    _membership(session, principal, business_id, owner_only=True)
    require_feature(session, business_id=business_id, feature_key="invoices")
    invoice = session.scalars(select(Invoice).where(
        Invoice.id == invoice_id, Invoice.business_id == business_id,
    ).with_for_update()).one_or_none()
    if invoice is None:
        raise WorkflowError("Invoice not found in this business")
    if invoice.status != "draft":
        raise WorkflowError("Only draft invoices can be issued")
    if invoice.customer_id is None:
        raise WorkflowError("Select a customer before issuing an invoice")
    customer = session.scalars(select(Customer).where(
        Customer.id == invoice.customer_id, Customer.business_id == business_id,
    )).one_or_none()
    if customer is None:
        raise WorkflowError("Invoice customer not found in this business")

    lines = session.scalars(select(InvoiceLine).where(
        InvoiceLine.invoice_id == invoice.id,
        InvoiceLine.business_id == business_id,
    )).all()
    if not lines:
        raise WorkflowError("An invoice needs at least one line before issue")

    # Lock tracked products in a stable order to reduce deadlock risk when
    # invoices contain multiple products.
    product_ids = sorted({line.product_id for line in lines if line.product_id}, key=str)
    products = {}
    for product_id in product_ids:
        product = session.scalars(select(Product).where(
            Product.id == product_id,
            Product.business_id == business_id,
            Product.is_active.is_(True),
        ).with_for_update()).one_or_none()
        if product is None:
            raise WorkflowError("Invoice product not found in this business")
        products[product_id] = product

    # Aggregate requested quantity per product before validating stock.
    # Repeated lines for the same SKU must not spend the same available balance.
    required_by_product: dict[UUID, Decimal] = {}
    for line in lines:
        product = products.get(line.product_id)
        if product is not None and product.is_stock_tracked:
            required_by_product[product.id] = (
                required_by_product.get(product.id, ZERO) + _line_base_quantity(line)
            )

    if required_by_product:
        require_feature(session, business_id=business_id, feature_key="inventory")

    for product_id, required in required_by_product.items():
        product = products[product_id]
        current = session.scalar(select(func.coalesce(
            func.sum(StockMovement.quantity_delta), 0
        )).where(
            StockMovement.business_id == business_id,
            StockMovement.product_id == product_id,
        ))
        available = Decimal(str(current or 0))
        if available < required:
            raise WorkflowError(
                f"Insufficient stock for {product.name}: available {available}, required {required}"
            )

    # Do not write movements until every tracked product passed stock validation.
    for line in lines:
        product = products.get(line.product_id)
        if product is None or not product.is_stock_tracked:
            continue
        session.add(StockMovement(
            business_id=business_id,
            product_id=product.id,
            movement_type="sale",
            # 3A-920 step 3: the sale movement is in base units — a line
            # sold in the second unit deducts quantity x factor.
            quantity_delta=-_line_base_quantity(line),
            reason=f"Invoice {invoice.invoice_number}",
            reference_type="invoice",
            reference_id=invoice.id,
            created_by_subject=principal.subject,
        ))

    invoice.status = "issued"
    invoice.issue_date = datetime.now(UTC)
    # 3A-920 step 4: issuing an invoice that carries a transport block
    # raises the PROPOSED driver entitlement — a proposal for payroll
    # confirmation only, never an automatic posting. The driver's
    # trip wage is snapshotted now (the delivery moment), so a later
    # wage change never rewrites the proposal.
    if invoice.driver_employee_id is not None and invoice.transport_trips:
        driver = session.scalars(select(Employee).where(
            Employee.id == invoice.driver_employee_id,
            Employee.business_id == business_id,
        )).one_or_none()
        invoice.transport_trip_wage = driver.trip_wage if driver is not None else None
        invoice.transport_entitlement_status = "proposed"
    session.flush()
    _audit(session, business_id=business_id, principal=principal,
           action="invoice.issued", target_type="invoice", target_id=invoice.id)
    # C1 phase 3 (3A-964): ledger event hook — a no-op unless the
    # business enabled the ledger; shares this transaction, so a
    # posting failure rolls the issue back rather than losing the
    # event silently.
    post_invoice_issued(session, invoice=invoice, actor_subject=principal.subject)
    return invoice


def _resolve_payment_replay(
    session: Session,
    existing: Payment,
    *,
    amount: Decimal,
    currency: str,
    customer_id: UUID,
    method: str | None,
    reference: str | None,
    requested_map: dict[UUID, Decimal],
) -> Payment:
    """Return a matching idempotent payment or reject key reuse with new details."""
    prior_allocations = session.scalars(select(PaymentAllocation).where(
        PaymentAllocation.business_id == existing.business_id,
        PaymentAllocation.payment_id == existing.id,
    )).all()
    prior_map = {item.invoice_id: item.amount for item in prior_allocations}
    if (
        existing.amount != amount
        or existing.currency_code != currency
        or existing.customer_id != customer_id
        or existing.method != method
        or existing.reference != reference
        or prior_map != requested_map
    ):
        raise WorkflowError("Idempotency key was already used for different payment details")
    return existing


def record_payment(
    session: Session, *, principal: AuthenticatedPrincipal, business_id: UUID,
    amount: Decimal, currency_code: str, idempotency_key: str,
    allocations: Iterable[tuple[UUID, Decimal]],
    customer_id: UUID | None = None, method: str | None = None,
    reference: str | None = None,
) -> Payment:
    _membership(session, principal, business_id, owner_only=True)
    require_feature(session, business_id=business_id, feature_key="invoices")
    if amount <= ZERO or not idempotency_key.strip():
        raise WorkflowError("Payment amount and idempotency key are required")
    currency = currency_code.strip().upper()
    if len(currency) != 3 or not currency.isalpha():
        raise WorkflowError("Currency must be a three-letter code")
    if customer_id is None:
        raise WorkflowError("Select a customer for every recorded payment")
    if session.scalars(select(Customer).where(
        Customer.id == customer_id, Customer.business_id == business_id,
    )).one_or_none() is None:
        raise WorkflowError("Customer not found in this business")
    requested = [(UUID(str(invoice_id)), Decimal(str(allocation_amount)))
                 for invoice_id, allocation_amount in allocations]
    requested_map = {invoice_id: allocation_amount for invoice_id, allocation_amount in requested}
    if len(requested_map) != len(requested):
        raise WorkflowError("Each invoice may appear only once in a payment allocation list")
    existing = session.scalars(select(Payment).where(
        Payment.business_id == business_id,
        Payment.idempotency_key == idempotency_key.strip(),
    ).with_for_update()).one_or_none()
    if existing is not None:
        return _resolve_payment_replay(
            session,
            existing,
            amount=amount,
            currency=currency,
            customer_id=customer_id,
            method=method,
            reference=reference,
            requested_map=requested_map,
        )

    # Validate every allocation before persisting the payment. This keeps rejected
    # cross-business, wrong-customer, currency, and over-allocation requests from
    # leaving a payment row behind, including on SQLite test connections.
    # Acquire all invoice row locks in deterministic order. Different payment
    # requests may list the same invoices in opposite orders; sorting prevents
    # an A→B / B→A row-lock deadlock while preserving caller order for validation
    # and allocation creation below.
    locked_invoices = {}
    for invoice_id in sorted(requested_map, key=str):
        invoice = session.scalars(select(Invoice).where(
            Invoice.id == invoice_id, Invoice.business_id == business_id,
        ).with_for_update()).one_or_none()
        if invoice is None or invoice.status != "issued":
            raise WorkflowError("Payment can only be allocated to an issued invoice in this business")
        locked_invoices[invoice_id] = invoice

    validated_allocations = []
    allocated_total = ZERO
    for invoice_id, allocation_amount in requested:
        invoice = locked_invoices[invoice_id]
        if invoice.currency_code != currency:
            raise WorkflowError("Payment and invoice currencies must match")
        if invoice.customer_id != customer_id:
            raise WorkflowError("Payment customer must match the allocated invoice customer")
        already_allocated = session.scalar(select(func.coalesce(
            func.sum(PaymentAllocation.amount), 0
        )).where(PaymentAllocation.invoice_id == invoice.id,
                 PaymentAllocation.business_id == business_id))
        validate_payment_allocation(
            payment_amount=amount, already_allocated=allocated_total,
            requested_allocation=allocation_amount,
            invoice_outstanding=max(ZERO, invoice.total - Decimal(str(already_allocated or 0))),
        )
        allocated_total += allocation_amount
        validated_allocations.append((invoice.id, allocation_amount))

    payment = Payment(
        business_id=business_id, customer_id=customer_id, amount=amount,
        currency_code=currency, idempotency_key=idempotency_key.strip(),
        method=method, reference=reference,
    )
    # The initial lookup does not lock a missing key. Two concurrent retries can
    # therefore both attempt the insert. Savepoint isolation lets us recover from
    # the unique-key race without leaving the caller's outer transaction unusable.
    try:
        with session.begin_nested():
            session.add(payment)
            session.flush()
    except IntegrityError:
        existing = session.scalars(select(Payment).where(
            Payment.business_id == business_id,
            Payment.idempotency_key == idempotency_key.strip(),
        ).with_for_update()).one_or_none()
        if existing is None:
            # The integrity error was unrelated to an idempotency-key race.
            raise
        return _resolve_payment_replay(
            session,
            existing,
            amount=amount,
            currency=currency,
            customer_id=customer_id,
            method=method,
            reference=reference,
            requested_map=requested_map,
        )
    created_allocations = []
    for invoice_id, allocation_amount in validated_allocations:
        allocation = PaymentAllocation(
            business_id=business_id, payment_id=payment.id,
            invoice_id=invoice_id, amount=allocation_amount,
        )
        session.add(allocation)
        created_allocations.append(allocation)
    session.flush()
    _audit(session, business_id=business_id, principal=principal,
           action="payment.recorded", target_type="payment", target_id=payment.id,
           summary=f"{currency} {amount}")
    # C1 phase 3 (3A-964): ledger event hook — the full receipt
    # posts once, here at record time (the idempotent-replay path
    # above returns earlier and never re-fires it; the posting
    # service's source-event idempotency is the backstop). No-op
    # unless the business enabled the ledger.
    post_receipt_recorded(
        session, payment=payment, allocations=created_allocations,
        actor_subject=principal.subject,
    )
    return payment


def allocate_payment(
    session: Session, *, principal: AuthenticatedPrincipal, business_id: UUID,
    payment_id: UUID, invoice_id: UUID, amount: Decimal,
) -> PaymentAllocation:
    """Allocate a previously unapplied receipt remainder to an
    issued invoice (Wave B batch 1, LEDG-026).

    The operational mutation point for ledger event 3: allocations
    are otherwise created atomically inside ``record_payment``
    and never mutated, so a remainder can only be allocated later
    through here. Owner-only, same validation as the record-time
    path (issued invoice, same business/customer/currency, the
    payment remainder and the invoice outstanding via
    ``validate_payment_allocation``), amount in whole cents —
    never silently rounded.

    Idempotency is natural on the (payment, invoice) pair: a
    replay with the same amount returns the existing row (no new
    audit event, no new entry — the hook's source-event
    idempotency is the backstop); a different amount is a 422,
    because the delta needs its own allocation event. A
    concurrent double-submit for the same pair surfaces the
    unique-constraint conflict as a 409; the client retries and
    gets the existing row. Effects — the allocation row, one
    ``payment.allocated`` audit event, and the event-3 entry
    (Dr 1150 / Cr 1100, no-op while the ledger is OFF) — happen
    in one transaction, so a posting failure rolls the
    allocation back.
    """
    _membership(session, principal, business_id, owner_only=True)
    require_feature(session, business_id=business_id, feature_key="invoices")
    amount = Decimal(str(amount))
    if amount <= ZERO or amount != money(amount):
        raise WorkflowError("Allocation amount must be a positive amount in whole cents")
    payment = session.scalars(select(Payment).where(
        Payment.id == payment_id, Payment.business_id == business_id,
    ).with_for_update()).one_or_none()
    if payment is None:
        raise WorkflowError("Payment not found in this business")
    invoice = session.scalars(select(Invoice).where(
        Invoice.id == invoice_id, Invoice.business_id == business_id,
    ).with_for_update()).one_or_none()
    if invoice is None or invoice.status != "issued":
        raise WorkflowError("Payment can only be allocated to an issued invoice in this business")
    if invoice.customer_id != payment.customer_id:
        raise WorkflowError("Payment customer must match the allocated invoice customer")
    if invoice.currency_code != payment.currency_code:
        raise WorkflowError("Payment and invoice currencies must match")
    existing = session.scalars(select(PaymentAllocation).where(
        PaymentAllocation.business_id == business_id,
        PaymentAllocation.payment_id == payment.id,
        PaymentAllocation.invoice_id == invoice.id,
    ).with_for_update()).one_or_none()
    if existing is not None:
        if Decimal(str(existing.amount)) == amount:
            return existing
        raise WorkflowError(
            "This payment is already allocated to that invoice; "
            "allocate the remaining amount to a different invoice."
        )
    already_allocated = session.scalar(select(func.coalesce(
        func.sum(PaymentAllocation.amount), 0
    )).where(PaymentAllocation.payment_id == payment.id,
             PaymentAllocation.business_id == business_id)) or ZERO
    already_on_invoice = session.scalar(select(func.coalesce(
        func.sum(PaymentAllocation.amount), 0
    )).where(PaymentAllocation.invoice_id == invoice.id,
             PaymentAllocation.business_id == business_id)) or ZERO
    try:
        validate_payment_allocation(
            payment_amount=Decimal(str(payment.amount)),
            already_allocated=Decimal(str(already_allocated)),
            requested_allocation=amount,
            invoice_outstanding=max(
                ZERO,
                Decimal(str(invoice.total)) - Decimal(str(already_on_invoice)),
            ),
        )
    except ValueError as exc:
        # One uniform rejection type from this service (the endpoint
        # maps both to 422, as it does for record_payment).
        raise WorkflowError(str(exc)) from exc
    allocation = PaymentAllocation(
        business_id=business_id, payment_id=payment.id,
        invoice_id=invoice.id, amount=amount,
    )
    session.add(allocation)
    session.flush()
    _audit(session, business_id=business_id, principal=principal,
           action="payment.allocated", target_type="payment_allocation",
           target_id=allocation.id,
           summary=f"{payment.currency_code} {amount} to invoice {invoice.invoice_number}")
    post_receipt_allocation(
        session, payment=payment, allocation=allocation,
        invoice=invoice, actor_subject=principal.subject,
    )
    return allocation


def create_expense(
    session: Session, *, principal: AuthenticatedPrincipal, business_id: UUID,
    category: str, description: str, amount: Decimal, currency_code: str,
    incurred_at: datetime, vendor_name: str | None = None,
    reference: str | None = None,
) -> Expense:
    _membership(session, principal, business_id)
    if not category.strip() or not description.strip() or amount <= ZERO:
        raise WorkflowError("Expense category, description and positive amount are required")
    currency = currency_code.strip().upper()
    if len(currency) != 3 or not currency.isalpha():
        raise WorkflowError("Currency must be a three-letter code")
    expense = Expense(
        business_id=business_id, category=category.strip(), description=description.strip(),
        amount=amount, currency_code=currency, incurred_at=incurred_at,
        vendor_name=vendor_name, reference=reference,
    )
    session.add(expense)
    session.flush()
    _audit(session, business_id=business_id, principal=principal,
           action="expense.created", target_type="expense", target_id=expense.id)
    return expense
