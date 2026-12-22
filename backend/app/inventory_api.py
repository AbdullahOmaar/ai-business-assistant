"""Inventory count sessions, stock transfers and reorder points (3A-255 C5, T46).

A count session freezes the system quantity (the signed sum of the
stock movements ledger) per product at open; the counted quantity is
entered per product; the variance is COMPUTED (counted - system),
never typed. Closing posts one ``adjustment`` movement per non-zero
variance with reference_type 'stock_count' and the session id as its
reference, and returns the count report. One open session per
business (a second open is 409). Adjustments are owner-only.

A transfer posts exactly TWO ``transfer`` movements (out -q, then in
+q) with reference_type 'stock_transfer' and the same reference id,
through services.record_stock_transfer, so the business-wide total
is preserved and the pair is verifiable in the ledger. The source
and destination are free-text names — no locations table by design.

Reorder points are per-product thresholds (Product.reorder_point);
the low-stock list is a read-only COMPUTED list (current stock <=
reorder_point). No auto-purchase, no auto-order, no COGS.
"""
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.dependencies import get_principal, get_session
from app.feature_switches import require_feature
from app.models import (
    AuditEvent,
    Business,
    MembershipRole,
    Product,
    StockCountLine,
    StockCountSession,
    StockTransfer,
)
from app.security import (
    AuthenticatedPrincipal,
    AuthorizationError,
    authorize_membership,
)
from app.services import (
    WorkflowError,
    _current_stock,
    record_stock_movement,
    record_stock_transfer,
)

router = APIRouter(prefix="/api/v1/businesses/{business_id}", tags=["inventory"])


class CountSessionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, max_length=500)


class CountLineInput(BaseModel):
    product_id: UUID
    counted_quantity: Decimal = Field(ge=0, max_digits=14, decimal_places=3)
    reason: str | None = Field(default=None, max_length=500)


class CountInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    counts: list[CountLineInput] = Field(min_length=1, max_length=500)


class TransferCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: UUID
    quantity: Decimal = Field(gt=0, max_digits=14, decimal_places=3)
    from_name: str = Field(min_length=1, max_length=200)
    to_name: str = Field(min_length=1, max_length=200)
    reason: str | None = Field(default=None, max_length=500)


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
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    except (ValueError, KeyError) as exc:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The operation conflicts with existing inventory data.",
        ) from exc


def _member(session: Session, principal: AuthenticatedPrincipal, business_id: UUID) -> None:
    authorize_membership(session, principal=principal, business_id=business_id)
    require_feature(session, business_id=business_id, feature_key="inventory")


def _owner(session: Session, principal: AuthenticatedPrincipal, business_id: UUID) -> None:
    authorize_membership(
        session, principal=principal, business_id=business_id,
        allowed_roles={MembershipRole.OWNER},
    )
    require_feature(session, business_id=business_id, feature_key="inventory")


def _audit(session: Session, business_id: UUID, actor: str, action: str,
           target_type: str, target_id: UUID, summary: str) -> None:
    session.add(AuditEvent(
        business_id=business_id,
        actor_subject=actor,
        action=action,
        target_type=target_type,
        target_id=str(target_id),
        change_summary=summary,
    ))


def _get_business(session: Session, business_id: UUID) -> Business:
    business = session.scalars(select(Business).where(
        Business.id == business_id, Business.is_active.is_(True),
    )).one_or_none()
    if business is None:
        raise HTTPException(status_code=404, detail="Business not found")
    return business


def _load_lines(session: Session, count_session: StockCountSession) -> list[StockCountLine]:
    return session.scalars(select(StockCountLine).where(
        StockCountLine.session_id == count_session.id,
        StockCountLine.business_id == count_session.business_id,
    )).all()


def _product_name(session: Session, business_id: UUID, product_id: UUID) -> str | None:
    product = session.scalars(select(Product).where(
        Product.id == product_id, Product.business_id == business_id,
    )).one_or_none()
    return product.name if product is not None else None


def _line_dict(session: Session, business_id: UUID, line: StockCountLine,
               *, variance: Decimal | None = None, skipped: bool = False) -> dict:
    return {
        "id": str(line.id),
        "product_id": str(line.product_id),
        "product_name": _product_name(session, business_id, line.product_id),
        "system_quantity": str(line.system_quantity),
        "counted_quantity": str(line.counted_quantity) if line.counted_quantity is not None else None,
        "variance": str(variance) if variance is not None else None,
        "reason": line.reason,
        "skipped": skipped,
    }


def _session_dict(session: Session, count_session: StockCountSession,
                  lines: list[StockCountLine], *, variances: dict[UUID, Decimal] | None = None,
                  skipped_ids: set[UUID] | None = None) -> dict:
    variances = variances or {}
    skipped_ids = skipped_ids or set()
    return {
        "id": str(count_session.id),
        "business_id": str(count_session.business_id),
        "status": count_session.status,
        "note": count_session.note,
        "opened_by_subject": count_session.opened_by_subject,
        "opened_at": count_session.opened_at.isoformat() if count_session.opened_at else None,
        "closed_at": count_session.closed_at.isoformat() if count_session.closed_at else None,
        "closed_by_subject": count_session.closed_by_subject,
        "lines": [
            _line_dict(session, count_session.business_id, line,
                       variance=variances.get(line.product_id),
                       skipped=line.product_id in skipped_ids)
            for line in lines
        ],
    }


def _get_session(session: Session, business_id: UUID, session_id: UUID) -> StockCountSession:
    count_session = session.scalars(select(StockCountSession).where(
        StockCountSession.id == session_id, StockCountSession.business_id == business_id,
    )).one_or_none()
    if count_session is None:
        raise HTTPException(status_code=404, detail="Count session not found")
    return count_session


@router.post("/count-sessions", status_code=status.HTTP_201_CREATED)
def open_count_session(business_id: UUID, body: CountSessionCreate,
                       session: Session = Depends(get_session),
                       principal: AuthenticatedPrincipal = Depends(get_principal)):
    def operation():
        _owner(session, principal, business_id)
        _get_business(session, business_id)
        existing = session.scalars(select(StockCountSession).where(
            StockCountSession.business_id == business_id,
            StockCountSession.status == "open",
        )).one_or_none()
        if existing is not None:
            raise HTTPException(
                status_code=409,
                detail="A count session is already open for this business.",
            )
        count_session = StockCountSession(
            business_id=business_id,
            status="open",
            note=body.note.strip() if body.note and body.note.strip() else None,
            opened_by_subject=principal.subject,
        )
        session.add(count_session)
        session.flush()
        # Freeze the system quantity per product at open: the signed
        # sum of the movements ledger, one line per active
        # stock-tracked product.
        products = session.scalars(select(Product).where(
            Product.business_id == business_id,
            Product.is_active.is_(True),
            Product.is_stock_tracked.is_(True),
        ).order_by(Product.name)).all()
        rows = []
        for product in products:
            line = StockCountLine(
                business_id=business_id,
                session_id=count_session.id,
                product_id=product.id,
                system_quantity=_current_stock(
                    session, business_id=business_id, product_id=product.id),
            )
            session.add(line)
            rows.append(line)
        _audit(session, business_id, principal.subject, "stock.count_opened",
               "stock_count_session", count_session.id,
               f"Count session opened with {len(rows)} products.")
        return _session_dict(session, count_session, rows)

    return _run(session, operation)


@router.get("/count-sessions")
def list_count_sessions(business_id: UUID, limit: int = Query(default=50, ge=1, le=200),
                        offset: int = Query(default=0, ge=0),
                        session: Session = Depends(get_session),
                        principal: AuthenticatedPrincipal = Depends(get_principal)):
    def operation():
        _member(session, principal, business_id)
        sessions = session.scalars(select(StockCountSession).where(
            StockCountSession.business_id == business_id,
        ).order_by(StockCountSession.opened_at.desc()).offset(offset).limit(limit)).all()
        return [_session_dict(session, s, _load_lines(session, s)) for s in sessions]

    return _run(session, operation)


@router.get("/count-sessions/{count_session_id}")
def get_count_session(business_id: UUID, count_session_id: UUID,
                      session: Session = Depends(get_session),
                      principal: AuthenticatedPrincipal = Depends(get_principal)):
    def operation():
        _member(session, principal, business_id)
        count_session = _get_session(session, business_id, count_session_id)
        return _session_dict(session, count_session, _load_lines(session, count_session))

    return _run(session, operation)


@router.post("/count-sessions/{count_session_id}/count")
def record_counts(business_id: UUID, count_session_id: UUID, body: CountInput,
                  session: Session = Depends(get_session),
                  principal: AuthenticatedPrincipal = Depends(get_principal)):
    def operation():
        _owner(session, principal, business_id)
        count_session = _get_session(session, business_id, count_session_id)
        if count_session.status != "open":
            raise HTTPException(
                status_code=409, detail="Only an open count session can take counts.",
            )
        lines = {line.product_id: line for line in _load_lines(session, count_session)}
        seen: set[UUID] = set()
        for item in body.counts:
            if item.product_id in seen:
                raise WorkflowError("Each product may be counted once per request")
            seen.add(item.product_id)
            line = lines.get(item.product_id)
            if line is None:
                raise WorkflowError(
                    "Product is not part of this count session "
                    "(it was not stock-tracked when the session opened)")
            line.counted_quantity = item.counted_quantity
            line.reason = item.reason.strip() if item.reason and item.reason.strip() else None
            line.counted_by_subject = principal.subject
            line.counted_at = datetime.now(UTC)
        _audit(session, business_id, principal.subject, "stock.counted",
               "stock_count_session", count_session.id,
               f"Counted {len(body.counts)} products.")
        return _session_dict(session, count_session, _load_lines(session, count_session))

    return _run(session, operation)


@router.post("/count-sessions/{count_session_id}/close")
def close_count_session(business_id: UUID, count_session_id: UUID,
                        session: Session = Depends(get_session),
                        principal: AuthenticatedPrincipal = Depends(get_principal)):
    def operation():
        _owner(session, principal, business_id)
        count_session = _get_session(session, business_id, count_session_id)
        if count_session.status != "open":
            raise HTTPException(
                status_code=409, detail="Only an open count session can be closed.",
            )
        lines = _load_lines(session, count_session)
        uncounted = [line for line in lines if line.counted_quantity is None]
        if uncounted:
            raise HTTPException(
                status_code=422,
                detail=f"Close refused: {len(uncounted)} product(s) not counted yet.",
            )
        variances: dict[UUID, Decimal] = {}
        skipped_ids: set[UUID] = set()
        posted = 0
        total_variance = Decimal(0)
        for line in lines:
            # A product deactivated or untracked since the session
            # opened cannot take an adjustment movement — its line is
            # reported as skipped instead of blocking the close.
            product = session.scalars(select(Product).where(
                Product.id == line.product_id,
                Product.business_id == business_id,
                Product.is_active.is_(True),
                Product.is_stock_tracked.is_(True),
            )).one_or_none()
            if product is None:
                skipped_ids.add(line.product_id)
                continue
            variance = line.counted_quantity - line.system_quantity
            variances[line.product_id] = variance
            total_variance += variance
            if variance == 0:
                continue
            record_stock_movement(
                session, principal=principal, business_id=business_id,
                product_id=line.product_id, movement_type="adjustment",
                quantity_delta=variance,
                reason=line.reason or "Stock count adjustment",
                reference_type="stock_count", reference_id=count_session.id,
            )
            posted += 1
        count_session.status = "closed"
        count_session.closed_at = datetime.now(UTC)
        count_session.closed_by_subject = principal.subject
        _audit(session, business_id, principal.subject, "stock.count_closed",
               "stock_count_session", count_session.id,
               f"Count closed: {posted} variance adjustment(s) posted.")
        result = _session_dict(session, count_session, lines,
                               variances=variances, skipped_ids=skipped_ids)
        result["report"] = {
            "lines_counted": len(lines),
            "variances_posted": posted,
            "total_variance": str(total_variance),
            "skipped": len(skipped_ids),
        }
        return result

    return _run(session, operation)


@router.post("/transfers", status_code=status.HTTP_201_CREATED)
def create_transfer(business_id: UUID, body: TransferCreate,
                    session: Session = Depends(get_session),
                    principal: AuthenticatedPrincipal = Depends(get_principal)):
    def operation():
        _owner(session, principal, business_id)
        _get_business(session, business_id)
        transfer = record_stock_transfer(
            session, principal=principal, business_id=business_id,
            product_id=body.product_id, quantity=body.quantity,
            from_name=body.from_name, to_name=body.to_name, reason=body.reason,
        )
        return {
            "id": str(transfer.id),
            "business_id": str(transfer.business_id),
            "product_id": str(transfer.product_id),
            "quantity": str(transfer.quantity),
            "from_name": transfer.from_name,
            "to_name": transfer.to_name,
            "reason": transfer.reason,
            "created_at": transfer.created_at.isoformat() if transfer.created_at else None,
        }

    return _run(session, operation)


@router.get("/transfers")
def list_transfers(business_id: UUID, limit: int = Query(default=50, ge=1, le=200),
                   offset: int = Query(default=0, ge=0),
                   session: Session = Depends(get_session),
                   principal: AuthenticatedPrincipal = Depends(get_principal)):
    def operation():
        _member(session, principal, business_id)
        transfers = session.scalars(select(StockTransfer).where(
            StockTransfer.business_id == business_id,
        ).order_by(StockTransfer.created_at.desc()).offset(offset).limit(limit)).all()
        return [{
            "id": str(t.id),
            "business_id": str(t.business_id),
            "product_id": str(t.product_id),
            "product_name": _product_name(session, business_id, t.product_id),
            "quantity": str(t.quantity),
            "from_name": t.from_name,
            "to_name": t.to_name,
            "reason": t.reason,
            "created_at": t.created_at.isoformat() if t.created_at else None,
        } for t in transfers]

    return _run(session, operation)


@router.get("/transfers/{transfer_id}")
def get_transfer(business_id: UUID, transfer_id: UUID,
                 session: Session = Depends(get_session),
                 principal: AuthenticatedPrincipal = Depends(get_principal)):
    def operation():
        _member(session, principal, business_id)
        transfer = session.scalars(select(StockTransfer).where(
            StockTransfer.id == transfer_id, StockTransfer.business_id == business_id,
        )).one_or_none()
        if transfer is None:
            raise HTTPException(status_code=404, detail="Transfer not found")
        return {
            "id": str(transfer.id),
            "business_id": str(transfer.business_id),
            "product_id": str(transfer.product_id),
            "product_name": _product_name(session, business_id, transfer.product_id),
            "quantity": str(transfer.quantity),
            "from_name": transfer.from_name,
            "to_name": transfer.to_name,
            "reason": transfer.reason,
            "created_at": transfer.created_at.isoformat() if transfer.created_at else None,
        }

    return _run(session, operation)


@router.get("/low-stock")
def list_low_stock(business_id: UUID,
                   session: Session = Depends(get_session),
                   principal: AuthenticatedPrincipal = Depends(get_principal)):
    def operation():
        _member(session, principal, business_id)
        products = session.scalars(select(Product).where(
            Product.business_id == business_id,
            Product.is_active.is_(True),
            Product.is_stock_tracked.is_(True),
            Product.reorder_point.is_not(None),
        ).order_by(Product.name)).all()
        result = []
        for product in products:
            quantity = _current_stock(
                session, business_id=business_id, product_id=product.id)
            if quantity > product.reorder_point:
                continue
            result.append({
                "product_id": str(product.id),
                "name": product.name,
                "stock_quantity": str(quantity),
                "reorder_point": str(product.reorder_point),
                "state": "out_of_stock" if quantity <= 0 else "running_low",
            })
        return result

    return _run(session, operation)
