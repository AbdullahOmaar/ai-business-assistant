"""Add a safe tenant identity profile managed by Platform Admin.

Revision ID: 0039_platform_tenant_identity
Revises: 0038_platform_plan_catalog
"""
from alembic import op
import sqlalchemy as sa

revision = "0039_platform_tenant_identity"
down_revision = "0038_platform_plan_catalog"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "platform_tenant_identity_profiles",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("business_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("display_name_ar", sa.String(length=120), nullable=True),
        sa.Column("display_name_en", sa.String(length=120), nullable=True),
        sa.Column("brand_mark", sa.String(length=24), server_default="initials", nullable=False),
        sa.Column("theme_preset", sa.String(length=24), server_default="classic", nullable=False),
        sa.Column("show_platform_name", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("updated_by_subject", sa.String(length=128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "brand_mark IN ('initials', 'briefcase', 'store', 'factory', 'sparkles', 'leaf')",
            name="ck_platform_tenant_identity_brand_mark",
        ),
        sa.CheckConstraint(
            "theme_preset IN ('classic', 'ocean', 'forest', 'violet', 'sand')",
            name="ck_platform_tenant_identity_theme",
        ),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.id"],
            name="fk_platform_tenant_identity_business", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_id", name="uq_platform_tenant_identity_business"),
    )
    op.create_index(
        "ix_platform_tenant_identity_profiles_business_id",
        "platform_tenant_identity_profiles", ["business_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_platform_tenant_identity_profiles_business_id",
        table_name="platform_tenant_identity_profiles",
    )
    op.drop_table("platform_tenant_identity_profiles")
