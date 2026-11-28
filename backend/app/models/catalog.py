"""Database models: catalog domain (3A-921 B2).

Extracted verbatim from the former app/models.py; the classes
register on the same Base metadata, and app.models re-exports
every name so no import site changes.
"""
from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Product(Base):
    """Business-scoped catalog item; stock quantity is not stored on this row."""

    __tablename__ = "products"
    __table_args__ = (
        UniqueConstraint("business_id", "sku", name="uq_products_business_sku"),
        # Composite target lets stock movements enforce matching business ownership.
        UniqueConstraint("id", "business_id", name="uq_products_id_business"),
        CheckConstraint("unit_price >= 0", name="ck_products_unit_price_nonnegative"),
        CheckConstraint(
            "(second_unit_name IS NULL) = (conversion_factor IS NULL)",
            name="ck_products_second_unit_pair",
        ),
        CheckConstraint(
            "conversion_factor IS NULL OR conversion_factor > 0",
            name="ck_products_conversion_factor_positive",
        ),
        CheckConstraint(
            "reorder_point IS NULL OR reorder_point >= 0",
            name="ck_products_reorder_point_nonnegative",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    business_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    sku: Mapped[str | None] = mapped_column(String(80), nullable=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    unit: Mapped[str] = mapped_column(String(32), nullable=False, default="unit")
    # 3A-920 step 3: the second selling unit + how many base units one
    # second unit holds (company data, never a code constant). Both set
    # together or both null; only settable while transport.enabled is on
    # (enforced in app.services / app.extended_api).
    second_unit_name: Mapped[str | None] = mapped_column(String(32), nullable=True)
    conversion_factor: Mapped[Decimal | None] = mapped_column(Numeric(14, 3), nullable=True)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    # 3A-255 C5: the per-product reorder threshold. NULL = no threshold
    # (the product never appears in the low-stock signal); the
    # low-stock list compares current stock against this value, and
    # the morning brief falls back to its global threshold when unset.
    reorder_point: Mapped[Decimal | None] = mapped_column(Numeric(14, 3), nullable=True)
    is_stock_tracked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class StockMovement(Base):
    """Append-only stock event; current stock is derived from signed quantities."""

    __tablename__ = "stock_movements"
    __table_args__ = (
        ForeignKeyConstraint(
            ["product_id", "business_id"],
            ["products.id", "products.business_id"],
            name="fk_stock_movements_product_business",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "movement_type IN ('opening', 'receipt', 'sale', 'return', 'adjustment', 'transfer')",
            name="ck_stock_movements_type",
        ),
        CheckConstraint("quantity_delta <> 0", name="ck_stock_movements_nonzero_quantity"),
        UniqueConstraint(
            "id", "business_id", name="uq_stock_movements_id_business"
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    business_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("businesses.id", ondelete="RESTRICT"), nullable=False
    )
    product_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    movement_type: Mapped[str] = mapped_column(String(16), nullable=False)
    # Positive adds stock; negative removes stock. Use Decimal, never float.
    quantity_delta: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    reference_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reference_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    created_by_subject: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class StockMovementIdempotency(Base):
    """Durable replay identity for one intentional manual stock movement.

    Mirrors PurchaseReceiptIdempotency: the unique key is scoped to a
    business, the canonical request hash prevents reuse of a key for a
    different payload, and the response snapshot lets the route replay the
    original result without recording a second movement or audit event.
    """

    __tablename__ = "stock_movement_idempotency"
    __table_args__ = (
        UniqueConstraint(
            "business_id", "idempotency_key",
            name="uq_stock_movement_idempotency_scope_key",
        ),
        UniqueConstraint(
            "id", "business_id",
            name="uq_stock_movement_idempotency_id_business",
        ),
        Index(
            "ix_stock_movement_idempotency_business_created",
            "business_id", "created_at",
        ),
        CheckConstraint(
            "length(idempotency_key) = 36",
            name="ck_stock_movement_idempotency_key_length",
        ),
        CheckConstraint(
            "length(request_hash) = 64",
            name="ck_stock_movement_idempotency_hash_length",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    business_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("businesses.id", ondelete="RESTRICT"), nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(String(36), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    response_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class StockCountSession(Base):
    """One inventory count run (3A-255 C5).

    Opening freezes the system quantity per product (the SUM of the
    movements ledger at open time) on the session's lines; counted
    quantities are entered afterwards, and the variance is always
    COMPUTED (counted - system), never typed. Closing posts each
    non-zero variance as an auditable ``adjustment`` movement
    (reference_type ``stock_count``) and returns the count report.
    At most one session per business is open at a time (enforced in
    the service: a second open is a 409).
    """

    __tablename__ = "stock_count_sessions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('open', 'closed')",
            name="ck_stock_count_sessions_status",
        ),
        UniqueConstraint(
            "id", "business_id", name="uq_stock_count_sessions_id_business"
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    business_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("businesses.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    opened_by_subject: Mapped[str | None] = mapped_column(String(128), nullable=True)
    opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_by_subject: Mapped[str | None] = mapped_column(String(128), nullable=True)


class StockCountLine(Base):
    """One product inside a count session: the frozen system quantity
    plus the counted quantity entered during the count (NULL until
    counted). The variance is derived, never stored."""

    __tablename__ = "stock_count_lines"
    __table_args__ = (
        ForeignKeyConstraint(
            ["session_id", "business_id"],
            ["stock_count_sessions.id", "stock_count_sessions.business_id"],
            name="fk_stock_count_lines_session_business",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["product_id", "business_id"],
            ["products.id", "products.business_id"],
            name="fk_stock_count_lines_product_business",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "counted_quantity IS NULL OR counted_quantity >= 0",
            name="ck_stock_count_lines_counted_nonnegative",
        ),
        UniqueConstraint(
            "session_id", "product_id",
            name="uq_stock_count_lines_session_product",
        ),
        UniqueConstraint(
            "id", "business_id", name="uq_stock_count_lines_id_business"
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    business_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("businesses.id", ondelete="RESTRICT"), nullable=False
    )
    session_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    product_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    system_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    counted_quantity: Mapped[Decimal | None] = mapped_column(Numeric(14, 3), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    counted_by_subject: Mapped[str | None] = mapped_column(String(128), nullable=True)
    counted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class StockTransfer(Base):
    """A transfer of stock between two named points inside one
    business (3A-255 C5). The points are free-text names — there is
    no locations table by design (the owner's simplicity condition);
    the transfer itself is the auditable record, and it always posts
    exactly TWO ``transfer`` movements (out -q, in +q) sharing this
    row's id as their reference, so the business-wide total is
    preserved and verifiable in the ledger."""

    __tablename__ = "stock_transfers"
    __table_args__ = (
        ForeignKeyConstraint(
            ["product_id", "business_id"],
            ["products.id", "products.business_id"],
            name="fk_stock_transfers_product_business",
            ondelete="RESTRICT",
        ),
        CheckConstraint("quantity > 0", name="ck_stock_transfers_quantity_positive"),
        UniqueConstraint(
            "id", "business_id", name="uq_stock_transfers_id_business"
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    business_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("businesses.id", ondelete="RESTRICT"), nullable=False
    )
    product_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    from_name: Mapped[str] = mapped_column(String(200), nullable=False)
    to_name: Mapped[str] = mapped_column(String(200), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_by_subject: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Supplier(Base):
    """Supplier directory record scoped to one business."""

    __tablename__ = "suppliers"
    __table_args__ = (
        UniqueConstraint("id", "business_id", name="uq_suppliers_id_business"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    business_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    address: Mapped[str | None] = mapped_column(String(500), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

