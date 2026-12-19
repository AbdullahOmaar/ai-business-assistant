"""Tenant-controlled identity profiles managed by the platform control plane."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class PlatformTenantIdentityProfile(Base):
    """Safe, tenant-scoped display identity; never stores executable styling or remote assets."""

    __tablename__ = "platform_tenant_identity_profiles"
    __table_args__ = (
        UniqueConstraint("business_id", name="uq_platform_tenant_identity_business"),
        CheckConstraint(
            "brand_mark IN ('initials', 'briefcase', 'store', 'factory', 'sparkles', 'leaf')",
            name="ck_platform_tenant_identity_brand_mark",
        ),
        CheckConstraint(
            "theme_preset IN ('classic', 'ocean', 'forest', 'violet', 'sand')",
            name="ck_platform_tenant_identity_theme",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    business_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("businesses.id", name="fk_platform_tenant_identity_business", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    display_name_ar: Mapped[str | None] = mapped_column(String(120), nullable=True)
    display_name_en: Mapped[str | None] = mapped_column(String(120), nullable=True)
    brand_mark: Mapped[str] = mapped_column(String(24), nullable=False, default="initials")
    theme_preset: Mapped[str] = mapped_column(String(24), nullable=False, default="classic")
    show_platform_name: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_by_subject: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
