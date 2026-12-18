"""Additive platform plan catalogue, assignments, overrides and audit.

Revision ID: 0038_platform_plan_catalog
Revises: 0037_csv_import_idempotency
"""
from alembic import op
import sqlalchemy as sa

revision = "0038_platform_plan_catalog"
down_revision = "0037_csv_import_idempotency"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "platform_plans",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("plan_key", sa.String(length=64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("name_ar", sa.String(length=120), nullable=False),
        sa.Column("name_en", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("price_amount", sa.Numeric(12, 2), nullable=True),
        sa.Column("currency_code", sa.String(length=3), nullable=True),
        sa.Column("created_by_subject", sa.String(length=128), nullable=False),
        sa.Column("updated_by_subject", sa.String(length=128), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("version >= 1", name="ck_platform_plans_version_positive"),
        sa.CheckConstraint("status IN ('draft', 'published', 'retired')", name="ck_platform_plans_status"),
        sa.CheckConstraint("price_amount IS NULL OR price_amount >= 0", name="ck_platform_plans_price_nonnegative"),
        sa.CheckConstraint("currency_code IS NULL OR length(currency_code) = 3", name="ck_platform_plans_currency_length"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("plan_key", "version", name="uq_platform_plans_key_version"),
    )
    op.create_index("ix_platform_plans_plan_key", "platform_plans", ["plan_key"])

    op.create_table(
        "platform_plan_features",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("plan_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("feature_key", sa.String(length=80), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["plan_id"], ["platform_plans.id"], name="fk_platform_plan_features_plan", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("plan_id", "feature_key", name="uq_platform_plan_features_plan_key"),
    )
    op.create_index("ix_platform_plan_features_plan_id", "platform_plan_features", ["plan_id"])

    op.create_table(
        "platform_plan_limits",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("plan_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("limit_key", sa.String(length=80), nullable=False),
        sa.Column("limit_value", sa.Integer(), nullable=False),
        sa.CheckConstraint("limit_value >= 1", name="ck_platform_plan_limits_positive"),
        sa.ForeignKeyConstraint(["plan_id"], ["platform_plans.id"], name="fk_platform_plan_limits_plan", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("plan_id", "limit_key", name="uq_platform_plan_limits_plan_key"),
    )
    op.create_index("ix_platform_plan_limits_plan_id", "platform_plan_limits", ["plan_id"])

    op.create_table(
        "platform_plan_assignments",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("business_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("plan_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("trial_ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("assigned_by_subject", sa.String(length=128), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("status IN ('trialing', 'active', 'paused', 'expired')", name="ck_platform_plan_assignments_status"),
        sa.CheckConstraint("status != 'trialing' OR trial_ends_at IS NOT NULL", name="ck_platform_plan_assignments_trial_end_required"),
        sa.CheckConstraint("ends_at IS NULL OR ends_at > starts_at", name="ck_platform_plan_assignments_end_after_start"),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"], name="fk_platform_plan_assignments_business", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["plan_id"], ["platform_plans.id"], name="fk_platform_plan_assignments_plan", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_platform_plan_assignments_current_business", "platform_plan_assignments",
        ["business_id"], unique=True, postgresql_where=sa.text("is_current = true"),
        sqlite_where=sa.text("is_current = 1"),
    )
    op.create_index("ix_platform_plan_assignments_plan_status", "platform_plan_assignments", ["plan_id", "status"])

    op.create_table(
        "platform_tenant_feature_overrides",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("business_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("feature_key", sa.String(length=80), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("actor_subject", sa.String(length=128), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"], name="fk_platform_tenant_feature_overrides_business", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_id", "feature_key", name="uq_platform_tenant_feature_override"),
    )
    op.create_index("ix_platform_tenant_feature_overrides_business_id", "platform_tenant_feature_overrides", ["business_id"])

    op.create_table(
        "platform_tenant_limit_overrides",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("business_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("limit_key", sa.String(length=80), nullable=False),
        sa.Column("limit_value", sa.Integer(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("actor_subject", sa.String(length=128), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("limit_value IS NULL OR limit_value >= 1", name="ck_platform_tenant_limit_override_positive"),
        sa.CheckConstraint("is_active = false OR limit_value IS NOT NULL", name="ck_platform_tenant_limit_override_active_value"),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"], name="fk_platform_tenant_limit_overrides_business", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_id", "limit_key", name="uq_platform_tenant_limit_override"),
    )
    op.create_index("ix_platform_tenant_limit_overrides_business_id", "platform_tenant_limit_overrides", ["business_id"])

    op.create_table(
        "platform_plan_audit_events",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("actor_subject", sa.String(length=128), nullable=False),
        sa.Column("action", sa.String(length=80), nullable=False),
        sa.Column("target_type", sa.String(length=40), nullable=False),
        sa.Column("target_id", sa.String(length=128), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_platform_plan_audit_events_created_at", "platform_plan_audit_events", ["created_at"])
    op.create_index("ix_platform_plan_audit_events_target", "platform_plan_audit_events", ["target_type", "target_id"])


def downgrade() -> None:
    op.drop_index("ix_platform_plan_audit_events_target", table_name="platform_plan_audit_events")
    op.drop_index("ix_platform_plan_audit_events_created_at", table_name="platform_plan_audit_events")
    op.drop_table("platform_plan_audit_events")
    op.drop_index("ix_platform_tenant_limit_overrides_business_id", table_name="platform_tenant_limit_overrides")
    op.drop_table("platform_tenant_limit_overrides")
    op.drop_index("ix_platform_tenant_feature_overrides_business_id", table_name="platform_tenant_feature_overrides")
    op.drop_table("platform_tenant_feature_overrides")
    op.drop_index("ix_platform_plan_assignments_plan_status", table_name="platform_plan_assignments")
    op.drop_index("uq_platform_plan_assignments_current_business", table_name="platform_plan_assignments")
    op.drop_table("platform_plan_assignments")
    op.drop_index("ix_platform_plan_limits_plan_id", table_name="platform_plan_limits")
    op.drop_table("platform_plan_limits")
    op.drop_index("ix_platform_plan_features_plan_id", table_name="platform_plan_features")
    op.drop_table("platform_plan_features")
    op.drop_index("ix_platform_plans_plan_key", table_name="platform_plans")
    op.drop_table("platform_plans")
