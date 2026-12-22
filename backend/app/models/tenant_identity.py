"""Typed tenant identity profile; all display values are allowlisted and non-executable."""
from datetime import datetime
from uuid import UUID

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Integer, String, Uuid, func, true
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class TenantIdentityProfile(Base):
    __tablename__ = "tenant_identity_profiles"
    __table_args__ = (
        CheckConstraint("brand_mark IN ('monogram', 'spark', 'store', 'briefcase')", name="ck_tenant_identity_brand_mark"),
        CheckConstraint("theme_preset IN ('modern-hybrid', 'ocean', 'forest', 'warm')", name="ck_tenant_identity_theme_preset"),
        CheckConstraint("version >= 1", name="ck_tenant_identity_version_positive"),
    )

    business_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("businesses.id", name="fk_tenant_identity_business", ondelete="CASCADE"),
        primary_key=True,
    )
    display_name_ar: Mapped[str | None] = mapped_column(String(120), nullable=True)
    display_name_en: Mapped[str | None] = mapped_column(String(120), nullable=True)
    brand_mark: Mapped[str] = mapped_column(String(32), nullable=False, default="monogram", server_default="monogram")
    theme_preset: Mapped[str] = mapped_column(String(32), nullable=False, default="modern-hybrid", server_default="modern-hybrid")
    show_platform_name: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    updated_by_subject: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
