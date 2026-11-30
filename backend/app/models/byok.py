"""Customer BYOK keys + tier -> provider-model mapping (D5, 3A-961).

``ByokKey`` holds one customer key per (business, provider). The
plaintext key NEVER lives here — only its Fernet ciphertext (see
``app.byok_keys``), a SHA-256 fingerprint and the last four
characters, both safe to show. Rows are never deleted: rotation
marks the old row ``rotated`` and revocation marks it ``revoked``,
so the audit trail keeps the full key lifecycle. At most one row
per (business, provider) is ``active`` — enforced by the partial
unique index below (PostgreSQL + SQLite both render it) AND in
code (add/rotate retire the previous active row first).

``ModelTierModel`` is the global tier -> provider-model mapping
the durable engine consults when it needs a real model name
(standard <- openai/gpt-4.1-mini, premium <- openai/gpt-4.1 — the
manager-approved D5 mapping). The code defaults in
``app.durable_policies`` mirror the seeded rows, so a database
built with ``create_all`` (tests) behaves the same without the
migration seed.

GEMINI (3A-967): ``gemini`` joins ``openai`` as a storable
provider (the owner's free-key trial — see
``app.provider_registry``). The check constraint below names both
providers; migration 0027 created the deployed constraint with
``openai`` only, so relaxing the DEPLOYED constraint is a
follow-up migration whose numbering is coordinated outside this
change — this model is the code truth the migration will match.
"""
from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.models.base import Base


class ByokKey(Base):
    """One customer-supplied provider key (encrypted at rest)."""

    __tablename__ = "byok_keys"
    __table_args__ = (
        CheckConstraint(
            "provider IN ('openai', 'gemini')",
            name="ck_byok_keys_provider",
        ),
        CheckConstraint(
            "status IN ('active', 'rotated', 'revoked')",
            name="ck_byok_keys_status",
        ),
        Index(
            "uq_byok_keys_one_active",
            "business_id",
            "provider",
            unique=True,
            postgresql_where=text("status = 'active'"),
            sqlite_where=text("status = 'active'"),
        ),
        Index("ix_byok_keys_business_provider", "business_id", "provider"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    business_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="openai")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    key_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    key_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    key_last4: Mapped[str] = mapped_column(String(4), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=func.now(), onupdate=func.now(),
    )


class ModelTierModel(Base):
    """Global tier -> provider-model mapping (one row per tier)."""

    __tablename__ = "model_tier_models"
    __table_args__ = (
        CheckConstraint(
            "tier IN ('standard', 'premium')",
            name="ck_model_tier_models_tier",
        ),
    )

    tier: Mapped[str] = mapped_column(String(16), primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="openai")
    model: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=func.now(), onupdate=func.now(),
    )
