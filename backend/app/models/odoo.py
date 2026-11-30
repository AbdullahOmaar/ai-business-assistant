"""Database model: external Odoo link store (Phase 3 task 3A-2).

The external link store is the precondition for any replayable sync
(Phase 3 plan section 2-2, D4 study section 6-3): one row maps one
Odoo record to one Hasso record inside one business. Hasso models
carry UUIDs only — no external id of their own — so without this
store a second sync run would duplicate every record.

Rows:
- ``business_id``: the Hasso business (one Odoo company per
  business — the study's proven isolation).
- ``source``: always ``"odoo"`` for now; the column exists so a
  second source could share the table later without a schema change.
- ``entity_type``: ``"customer"`` | ``"invoice"`` |
  ``"customer_contact"``. ``"customer_contact"`` rows record child
  contacts folded under their parent's Customer (the plan's flatten
  policy, 3A-2): several children may fold under one parent, so
  this type has no reverse-unique — several ``odoo_id`` values may
  point at one ``hasso_id``.
- ``odoo_id``: the Odoo integer id. Unique per (business, source,
  entity_type) — one Hasso record per Odoo record, always.
- ``hasso_id``: the Hasso UUID. For the two 1:1 types (customer,
  invoice) the sync service additionally enforces one Odoo record
  per Hasso record in code before inserting (the table cannot
  express that exemption for ``customer_contact`` in a single
  constraint).

The store is the seed D4 was to build in Phase 2: D4's link store
does not exist yet on main, so 3A-2 builds the minimal store this
sync needs. When D4's store lands it must converge with this one,
not duplicate it (recorded in TASKS.md and the PR body).
"""
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class OdooLink(Base):
    """One Odoo record mapped to one Hasso record, per business."""

    __tablename__ = "odoo_links"
    __table_args__ = (
        UniqueConstraint(
            "business_id",
            "source",
            "entity_type",
            "odoo_id",
            name="uq_odoo_link_business_source_entity_odoo",
        ),
        Index("ix_odoo_links_business_entity", "business_id", "entity_type"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    business_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="odoo")
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    odoo_id: Mapped[int] = mapped_column(Integer, nullable=False)
    hasso_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
