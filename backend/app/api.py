"""HTTP API for core business workflows.

All write endpoints use a server-verified principal, enforce membership in the
service layer, and commit one database transaction per request.
"""
import hashlib
import json
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.dependencies import get_principal, get_session
from app.email_validation import normalize_supplier_email
from app.ledger_period_locks import (
    lock_period,
    parse_period,
    period_label,
    unlock_period,
)
from app.models import Product, StockMovementIdempotency
from app.feature_switches import require_feature
from app.security import (
    AuthenticatedPrincipal,
    AuthorizationError,
    MembershipRole,
    authorize_membership,
)
from app.services import (
    WorkflowError,
    allocate_payment,
    create_customer,
    create_invoice,
    create_product,
    create_supplier,
    duplicate_invoice,
    issue_invoice,
    record_payment,
    record_stock_movement,
    replace_draft_invoice,
    void_invoice,
)

router = APIRouter(prefix="/api/v1", tags=["business"])


class CustomerCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    email: str | None = Field(default=None, max_length=254)
    phone: str | None = Field(default=None, max_length=32)
    address: str | None = Field(default=None, max_length=500)
    notes: str | None = Field(default=None, max_length=1000)


class SupplierCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    email: str | None = Field(default=None, max_length=254)
    phone: str | None = Field(default=None, max_length=32)
    address: str | None = Field(default=None, max_length=500)

    @field_validator("email", mode="before")
    @classmethod
    def validate_optional_email(cls, value: object) -> str | None:
        return normalize_supplier_email(value)


class ProductCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    unit_price: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    sku: str | None = Field(default=None, max_length=80)
    description: str | None = Field(default=None, max_length=1000)
    unit: str = Field(default="unit", min_length=1, max_length=32)
    # 3A-920 step 3: the second selling unit + its factor (company data,
    # both together or both absent; the gate lives in create_product).
    second_unit_name: str | None = Field(default=None, max_length=32)
    conversion_factor: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=3)
    is_stock_tracked: bool = False
    opening_quantity: Decimal = Field(default=Decimal(0), ge=0, max_digits=14, decimal_places=3)


class InvoiceLineInput(BaseModel):
    description: str | None = Field(default=None, max_length=300)
    quantity: Decimal = Field(gt=0, max_digits=14, decimal_places=3)
    unit_price: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    product_id: UUID | None = None
    # 3A-920 step 3: the unit the line is sold in — the product's base
    # unit or its second unit name; absent = base unit. Product lines
    # only; the server prices from the catalogue.
    unit: str | None = Field(default=None, max_length=32)


class InvoiceCreate(BaseModel):
    invoice_number: str = Field(min_length=1, max_length=64)
    currency_code: str = Field(min_length=3, max_length=3)
    customer_id: UUID | None = None
    lines: list[InvoiceLineInput] = Field(min_length=1, max_length=500)
    discount_rate: Decimal = Field(default=Decimal(0), ge=0, le=100)
    tax_rate: Decimal = Field(default=Decimal(0), ge=0, le=100)
    notes: str | None = Field(default=None, max_length=2000)
    # 3A-920 step 4: the optional transport/delivery block — driver +
    # trip count + from/to free text, all absent for an ordinary
    # invoice. The pair rule, the driver-tag check and the master
    # switch gate live in the service (_apply_transport_block).
    driver_employee_id: UUID | None = None
    transport_trips: int | None = Field(default=None, ge=1)
    transport_from: str | None = Field(default=None, max_length=200)
    transport_to: str | None = Field(default=None, max_length=200)


class IssueInvoiceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class InvoiceDraftUpdate(InvoiceCreate):
    model_config = ConfigDict(extra="forbid")


class VoidInvoiceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str | None = Field(default=None, max_length=500)


class StockMovementInput(BaseModel):
    product_id: UUID
    movement_type: str = Field(pattern="^(opening|receipt|sale|return|adjustment)$")
    quantity_delta: Decimal = Field(ne=0, max_digits=14, decimal_places=3)
    reason: str | None = Field(default=None, max_length=500)


class PaymentAllocationInput(BaseModel):
    invoice_id: UUID
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)


class PaymentCreate(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    currency_code: str = Field(min_length=3, max_length=3)
    idempotency_key: str = Field(min_length=1, max_length=128)
    customer_id: UUID
    allocations: list[PaymentAllocationInput] = Field(default_factory=list, max_length=500)
    method: str | None = Field(default=None, max_length=32)
    reference: str | None = Field(default=None, max_length=128)


class PaymentAllocationCreate(BaseModel):
    """Wave B batch 1 (LEDG-026): allocate a previously
    unapplied receipt remainder to an issued invoice, later."""

    invoice_id: UUID
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)


class PeriodLockCreate(BaseModel):
    """Wave B batch 2 (LEDG-028): lock a calendar month of the
    ledger. ``period`` is a strict ``YYYY-MM`` label; anything else
    is refused with a designed 422."""

    period: str = Field(min_length=7, max_length=7)


def _require_owner(session: Session, principal: AuthenticatedPrincipal, business_id: UUID) -> None:
    authorize_membership(
        session, principal=principal, business_id=business_id,
        allowed_roles={MembershipRole.OWNER},
    )


def _run(session: Session, operation):
    try:
        result = operation()
        session.commit()
        return result
    except AuthorizationError as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except WorkflowError as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except (ValueError, KeyError) as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="The operation conflicts with existing business data.") from exc
    except Exception:
        session.rollback()
        raise


def _record(obj) -> dict:
    """Serialize a domain object without leaking ORM internals."""
    fields = ("id", "business_id", "name", "email", "phone", "address", "notes",
              "sku", "description", "unit", "second_unit_name", "conversion_factor",
              "unit_price", "is_stock_tracked",
              "invoice_number", "status", "currency_code", "subtotal",
              "discount_total", "tax_total", "total", "customer_id",
              # 3A-920 step 4: the transport block's operational fields.
              # The trip-wage snapshot + payroll link are wage data and
              # are deliberately NOT serialized here (owner surfaces
              # only — see the entitlement endpoints + get_invoice).
              "driver_employee_id", "transport_trips", "transport_from",
              "transport_to", "transport_entitlement_status",
              "product_id", "movement_type", "quantity_delta", "amount",
              "idempotency_key", "created_at")
    result = {}
    for key in fields:
        if hasattr(obj, key):
            value = getattr(obj, key)
            result[key] = str(value) if isinstance(value, (UUID, Decimal)) else value
    return result


@router.post("/businesses/{business_id}/customers", status_code=201)
def post_customer(business_id: UUID, body: CustomerCreate,
                  session: Session = Depends(get_session),
                  principal: AuthenticatedPrincipal = Depends(get_principal)):
    result = _run(session, lambda: create_customer(
        session, principal=principal, business_id=business_id, **body.model_dump()))
    return _record(result)


@router.post("/businesses/{business_id}/suppliers", status_code=201)
def post_supplier(business_id: UUID, body: SupplierCreate,
                  session: Session = Depends(get_session),
                  principal: AuthenticatedPrincipal = Depends(get_principal)):
    result = _run(session, lambda: create_supplier(
        session, principal=principal, business_id=business_id, **body.model_dump()))
    return _record(result)


@router.post("/businesses/{business_id}/products", status_code=201)
def post_product(business_id: UUID, body: ProductCreate,
                 session: Session = Depends(get_session),
                 principal: AuthenticatedPrincipal = Depends(get_principal)):
    result = _run(session, lambda: create_product(
        session, principal=principal, business_id=business_id, **body.model_dump()))
    return _record(result)


@router.post("/businesses/{business_id}/invoices", status_code=201)
def post_invoice(business_id: UUID, body: InvoiceCreate,
                 session: Session = Depends(get_session),
                 principal: AuthenticatedPrincipal = Depends(get_principal)):
    payload = body.model_dump()
    payload["lines"] = [line.model_dump(exclude_none=True) for line in body.lines]
    result = _run(session, lambda: create_invoice(
        session, principal=principal, business_id=business_id, **payload))
    return _record(result)


@router.post("/businesses/{business_id}/invoices/{invoice_id}/duplicate",
             status_code=201)
def post_duplicate_invoice(business_id: UUID, invoice_id: UUID,
                           session: Session = Depends(get_session),
                           principal: AuthenticatedPrincipal = Depends(get_principal)):
    """Re-create an invoice as a new draft (3A-435 / T38 «إعادة الطلب»)."""
    result = _run(session, lambda: duplicate_invoice(
        session, principal=principal, business_id=business_id,
        invoice_id=invoice_id))
    return _record(result)


@router.post("/businesses/{business_id}/invoices/issue", status_code=201)
def post_create_and_issue_invoice(
    business_id: UUID,
    body: InvoiceCreate,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    """Create and issue an invoice in one transaction, linking an optional customer."""
    payload = body.model_dump()
    payload["lines"] = [line.model_dump(exclude_none=True) for line in body.lines]

    def create_and_issue():
        _require_owner(session, principal, business_id)
        invoice = create_invoice(
            session, principal=principal, business_id=business_id, **payload
        )
        return issue_invoice(
            session, principal=principal, business_id=business_id, invoice_id=invoice.id
        )

    result = _run(session, create_and_issue)
    return _record(result)


@router.post("/businesses/{business_id}/invoices/{invoice_id}/issue")
def post_issue_invoice(business_id: UUID, invoice_id: UUID,
                       session: Session = Depends(get_session),
                       principal: AuthenticatedPrincipal = Depends(get_principal)):
    def op():
        _require_owner(session, principal, business_id)
        return issue_invoice(
            session, principal=principal, business_id=business_id, invoice_id=invoice_id
        )
    result = _run(session, op)
    return _record(result)
@router.patch("/businesses/{business_id}/invoices/{invoice_id}")
def patch_draft_invoice(business_id: UUID, invoice_id: UUID, body: InvoiceDraftUpdate,
                        session: Session = Depends(get_session),
                        principal: AuthenticatedPrincipal = Depends(get_principal)):
    payload = body.model_dump()
    payload["lines"] = [line.model_dump(exclude_none=True) for line in body.lines]
    result = _run(session, lambda: replace_draft_invoice(
        session, principal=principal, business_id=business_id,
        invoice_id=invoice_id, **payload))
    return _record(result)


@router.post("/businesses/{business_id}/invoices/{invoice_id}/void")
def post_void_invoice(business_id: UUID, invoice_id: UUID, body: VoidInvoiceInput,
                      session: Session = Depends(get_session),
                      principal: AuthenticatedPrincipal = Depends(get_principal)):
    def op():
        _require_owner(session, principal, business_id)
        return void_invoice(
            session, principal=principal, business_id=business_id,
            invoice_id=invoice_id, reason=body.reason
        )
    result = _run(session, op)
    return _record(result)


@router.post("/businesses/{business_id}/stock-movements", status_code=201)
def post_stock_movement(business_id: UUID, body: StockMovementInput,
                        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
                        session: Session = Depends(get_session),
                        principal: AuthenticatedPrincipal = Depends(get_principal)):
    """Record one manual stock movement exactly once.

    Follows the purchase-receipt idempotency precedent: a canonical UUID
    ``Idempotency-Key`` header is required, a retry with the same key and
    payload replays the original response, and reuse of the key with a
    different payload is a 409 conflict. Authorization and the scoped
    product check run first so existing denial behaviour is unchanged.
    """
    request_hash: str | None = None

    def op():
        nonlocal request_hash
        _require_owner(session, principal, business_id)
        require_feature(session, business_id=business_id, feature_key="inventory")
        product = session.scalars(select(Product).where(
            Product.id == body.product_id, Product.business_id == business_id,
            Product.is_active.is_(True), Product.is_stock_tracked.is_(True),
        )).one_or_none()
        if product is None:
            raise WorkflowError("Active stock-tracked product not found in this business")
        if not idempotency_key:
            raise HTTPException(status_code=422, detail="A canonical UUID Idempotency-Key header is required.")
        try:
            parsed_key = UUID(idempotency_key)
        except (ValueError, TypeError, AttributeError) as exc:
            raise HTTPException(status_code=422, detail="Idempotency-Key must be a canonical UUID.") from exc
        if str(parsed_key) != idempotency_key:
            raise HTTPException(status_code=422, detail="Idempotency-Key must be a lowercase canonical UUID.")

        canonical_payload = {
            "product_id": str(body.product_id),
            "movement_type": body.movement_type,
            "quantity_delta": format(body.quantity_delta.normalize(), "f"),
            "reason": body.reason,
        }
        request_hash = hashlib.sha256(
            json.dumps(canonical_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

        previous = session.scalars(select(StockMovementIdempotency).where(
            StockMovementIdempotency.business_id == business_id,
            StockMovementIdempotency.idempotency_key == idempotency_key,
        ).with_for_update().execution_options(populate_existing=True)).one_or_none()
        if previous is not None:
            if previous.request_hash != request_hash:
                raise HTTPException(status_code=409, detail="Idempotency-Key was already used with a different stock movement payload.")
            return previous.response_snapshot

        # Claim the key before the stock/audit side effects. The unique
        # database constraint is the final arbiter for concurrent requests
        # using one key; a validation failure rolls the claim back too, so
        # a rejected movement never burns its key.
        claim = StockMovementIdempotency(
            business_id=business_id,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            response_snapshot={},
        )
        session.add(claim)
        session.flush()

        movement = record_stock_movement(
            session, principal=principal, business_id=business_id, **body.model_dump()
        )
        # Store the snapshot in JSON-safe form so a later replay returns
        # exactly the body the first response produced.
        snapshot = {
            key: (value.isoformat() if isinstance(value, datetime) else value)
            for key, value in _record(movement).items()
        }
        claim.response_snapshot = snapshot
        session.flush()
        return snapshot

    try:
        return _run(session, op)
    except HTTPException as exc:
        # A concurrent request with the same key may win the unique insert
        # after both transactions observed no prior claim. Re-read after
        # rollback and replay only when the committed payload hash matches.
        if exc.status_code != 409 or request_hash is None:
            raise
        session.rollback()
        try:
            _require_owner(session, principal, business_id)
        except AuthorizationError as auth_exc:
            raise HTTPException(status_code=403, detail=str(auth_exc)) from auth_exc
        previous = session.scalars(select(StockMovementIdempotency).where(
            StockMovementIdempotency.business_id == business_id,
            StockMovementIdempotency.idempotency_key == idempotency_key,
        ).execution_options(populate_existing=True)).one_or_none()
        if previous is None:
            raise
        if previous.request_hash != request_hash:
            raise HTTPException(
                status_code=409,
                detail="Idempotency-Key was already used with a different stock movement payload.",
            ) from exc
        return previous.response_snapshot


@router.post("/businesses/{business_id}/payments", status_code=201)
def post_payment(business_id: UUID, body: PaymentCreate,
                 session: Session = Depends(get_session),
                 principal: AuthenticatedPrincipal = Depends(get_principal)):
    def op():
        _require_owner(session, principal, business_id)
        require_feature(session, business_id=business_id, feature_key="accounting")
        return record_payment(
            session, principal=principal, business_id=business_id,
            amount=body.amount, currency_code=body.currency_code,
            idempotency_key=body.idempotency_key,
            customer_id=body.customer_id,
            allocations=[(item.invoice_id, item.amount) for item in body.allocations],
            method=body.method, reference=body.reference
        )
    result = _run(session, op)
    return _record(result)


@router.post("/businesses/{business_id}/payments/{payment_id}/allocations", status_code=201)
def post_payment_allocation(business_id: UUID, payment_id: UUID, body: PaymentAllocationCreate,
                            session: Session = Depends(get_session),
                            principal: AuthenticatedPrincipal = Depends(get_principal)):
    """Wave B batch 1 (LEDG-026): allocate a previously
    unapplied receipt remainder to an issued invoice. Owner-only;
    a replay with the same amount returns the existing row."""
    def op():
        _require_owner(session, principal, business_id)
        require_feature(session, business_id=business_id, feature_key="accounting")
        return allocate_payment(
            session, principal=principal, business_id=business_id,
            payment_id=payment_id, invoice_id=body.invoice_id, amount=body.amount,
        )
    allocation = _run(session, op)
    # Explicit dict (not _record): the serializer has no
    # payment_id / invoice_id fields.
    return {
        "id": str(allocation.id),
        "business_id": str(allocation.business_id),
        "payment_id": str(allocation.payment_id),
        "invoice_id": str(allocation.invoice_id),
        "amount": str(allocation.amount),
        "created_at": allocation.created_at.isoformat() if allocation.created_at else None,
    }


@router.post("/businesses/{business_id}/ledger/period-locks", status_code=201)
def lock_ledger_period(business_id: UUID, body: PeriodLockCreate,
                       session: Session = Depends(get_session),
                       principal: AuthenticatedPrincipal = Depends(get_principal)):
    """Wave B batch 2 (LEDG-028): lock a calendar month of the
    ledger. Owner-only; locking an already-locked period returns
    the existing lock. While locked, the posting guard refuses any
    posting — and any reversal — dated inside the period."""
    def op():
        _require_owner(session, principal, business_id)
        require_feature(session, business_id=business_id, feature_key="accounting")
        return lock_period(
            session, business_id=business_id,
            period=parse_period(body.period),
            actor_subject=principal.subject,
        )
    lock = _run(session, op)
    return {
        "id": str(lock.id),
        "business_id": str(lock.business_id),
        "period": period_label(lock.period_start),
        "locked_by_subject": lock.locked_by_subject,
        "locked_at": lock.locked_at.isoformat() if lock.locked_at else None,
    }


@router.delete("/businesses/{business_id}/ledger/period-locks/{period}")
def unlock_ledger_period(business_id: UUID, period: str,
                         session: Session = Depends(get_session),
                         principal: AuthenticatedPrincipal = Depends(get_principal)):
    """Wave B batch 2 (LEDG-028): unlock a locked period. Owner
    ONLY (decision #251 (د)) — unlocking deletes the lock row; the
    unlock audit event carries the history. Unlocking a period
    that is not locked is a designed 422."""
    def op():
        _require_owner(session, principal, business_id)
        require_feature(session, business_id=business_id, feature_key="accounting")
        return unlock_period(
            session, business_id=business_id,
            period=parse_period(period),
            actor_subject=principal.subject,
        )
    start = _run(session, op)
    return {
        "business_id": str(business_id),
        "period": period_label(start),
        "unlocked": True,
    }
