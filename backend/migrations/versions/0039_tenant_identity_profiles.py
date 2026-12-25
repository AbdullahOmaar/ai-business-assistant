"""Add tenant-scoped identity and theme presets.

Revision ID: 0039_tenant_identity_profiles
Revises: 0038_platform_plan_catalog
"""
from alembic import op
import sqlalchemy as sa

revision = "0039_tenant_identity_profiles"
down_revision = "0038_platform_plan_catalog"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tenant_identity_profiles",
        sa.Column("business_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("display_name_ar", sa.String(length=120), nullable=True),
        sa.Column("display_name_en", sa.String(length=120), nullable=True),
        sa.Column("brand_mark", sa.String(length=32), server_default="monogram", nullable=False),
        sa.Column("theme_preset", sa.String(length=32), server_default="modern-hybrid", nullable=False),
        sa.Column("show_platform_name", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("updated_by_subject", sa.String(length=128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("brand_mark IN ('monogram', 'spark', 'store', 'briefcase')", name="ck_tenant_identity_brand_mark"),
        sa.CheckConstraint("theme_preset IN ('modern-hybrid', 'ocean', 'forest', 'warm')", name="ck_tenant_identity_theme_preset"),
        sa.CheckConstraint("version >= 1", name="ck_tenant_identity_version_positive"),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"], name="fk_tenant_identity_business", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("business_id"),
    )


def downgrade() -> None:
    op.drop_table("tenant_identity_profiles")
