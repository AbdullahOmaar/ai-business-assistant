"""Platform plan catalogue, tenant assignments and audited overrides.

Commercial prices are nullable and never exposed to tenant workspaces.
No existing business is assigned by this schema; assignments are explicit.
"""
from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, JSON,
    Numeric, String, UniqueConstraint, Uuid, func, text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class PlatformPlan(Base):
    __tablename__ = "platform_plans"
    __table_args__ = (
        UniqueConstraint("plan_key", "version", name="uq_platform_plans_key_version"),
        CheckConstraint("version >= 1", name="ck_platform_plans_version_positive"),
        CheckConstraint("status IN ('draft', 'published', 'retired')", name="ck_platform_plans_status"),
        CheckConstraint("price_amount IS NULL OR price_amount >= 0", name="ck_platform_plans_price_nonnegative"),
        CheckConstraint("currency_code IS NULL OR length(currency_code) = 3", name="ck_platform_plans_currency_length"),
        Index(
            "uq_platform_plans_default_trial", "is_default_trial", unique=True,
            sqlite_where=text("is_default_trial = 1"),
            postgresql_where=text("is_default_trial = true"),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    plan_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    name_ar: Mapped[str] = mapped_column(String(120), nullable=False)
    name_en: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    is_default_trial: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    price_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    currency_code: Mapped[str | None] = mapped_column(String(3), nullable=True)
    created_by_subject: Mapped[str] = mapped_column(String(128), nullable=False)
    updated_by_subject: Mapped[str] = mapped_column(String(128), nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class PlatformPlanFeature(Base):
    __tablename__ = "platform_plan_features"
    __table_args__ = (
        UniqueConstraint("plan_id", "feature_key", name="uq_platform_plan_features_plan_key"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    plan_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("platform_plans.id", name="fk_platform_plan_features_plan", ondelete="CASCADE"), nullable=False, index=True)
    feature_key: Mapped[str] = mapped_column(String(80), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class PlatformPlanLimit(Base):
    __tablename__ = "platform_plan_limits"
    __table_args__ = (
        UniqueConstraint("plan_id", "limit_key", name="uq_platform_plan_limits_plan_key"),
        CheckConstraint("limit_value >= 1", name="ck_platform_plan_limits_positive"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    plan_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("platform_plans.id", name="fk_platform_plan_limits_plan", ondelete="CASCADE"), nullable=False, index=True)
    limit_key: Mapped[str] = mapped_column(String(80), nullable=False)
    limit_value: Mapped[int] = mapped_column(Integer, nullable=False)


class PlatformPlanAssignment(Base):
    __tablename__ = "platform_plan_assignments"
    __table_args__ = (
        CheckConstraint("status IN ('trialing', 'active', 'paused', 'expired')", name="ck_platform_plan_assignments_status"),
        CheckConstraint("status != 'trialing' OR trial_ends_at IS NOT NULL", name="ck_platform_plan_assignments_trial_end_required"),
        CheckConstraint("ends_at IS NULL OR ends_at > starts_at", name="ck_platform_plan_assignments_end_after_start"),
        Index(
            "uq_platform_plan_assignments_current_business", "business_id", unique=True,
            sqlite_where=text("is_current = 1"),
            postgresql_where=text("is_current = true"),
        ),
        Index("ix_platform_plan_assignments_plan_status", "plan_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    business_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("businesses.id", name="fk_platform_plan_assignments_business", ondelete="CASCADE"), nullable=False)
    plan_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("platform_plans.id", name="fk_platform_plan_assignments_plan", ondelete="RESTRICT"), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    trial_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    assigned_by_subject: Mapped[str] = mapped_column(String(128), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class PlatformTenantFeatureOverride(Base):
    __tablename__ = "platform_tenant_feature_overrides"
    __table_args__ = (
        UniqueConstraint("business_id", "feature_key", name="uq_platform_tenant_feature_override"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    business_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("businesses.id", name="fk_platform_tenant_feature_overrides_business", ondelete="CASCADE"), nullable=False, index=True)
    feature_key: Mapped[str] = mapped_column(String(80), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    actor_subject: Mapped[str] = mapped_column(String(128), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class PlatformTenantLimitOverride(Base):
    __tablename__ = "platform_tenant_limit_overrides"
    __table_args__ = (
        UniqueConstraint("business_id", "limit_key", name="uq_platform_tenant_limit_override"),
        CheckConstraint("limit_value IS NULL OR limit_value >= 1", name="ck_platform_tenant_limit_override_positive"),
        CheckConstraint("is_active = false OR limit_value IS NOT NULL", name="ck_platform_tenant_limit_override_active_value"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    business_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("businesses.id", name="fk_platform_tenant_limit_overrides_business", ondelete="CASCADE"), nullable=False, index=True)
    limit_key: Mapped[str] = mapped_column(String(80), nullable=False)
    limit_value: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    actor_subject: Mapped[str] = mapped_column(String(128), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class PlatformPlanAuditEvent(Base):
    __tablename__ = "platform_plan_audit_events"
    __table_args__ = (
        Index("ix_platform_plan_audit_events_created_at", "created_at"),
        Index("ix_platform_plan_audit_events_target", "target_type", "target_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    actor_subject: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    target_type: Mapped[str] = mapped_column(String(40), nullable=False)
    target_id: Mapped[str] = mapped_column(String(128), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
