"""Add explicit default trial plan selection.

Revision ID: 0040_default_trial_plan
Revises: 0039_tenant_identity_profiles
"""
from alembic import op
import sqlalchemy as sa

revision = "0040_default_trial_plan"
down_revision = "0039_tenant_identity_profiles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "platform_plans",
        sa.Column("is_default_trial", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.create_index(
        "uq_platform_plans_default_trial",
        "platform_plans",
        ["is_default_trial"],
        unique=True,
        postgresql_where=sa.text("is_default_trial = true"),
        sqlite_where=sa.text("is_default_trial = 1"),
    )


def downgrade() -> None:
    op.drop_index("uq_platform_plans_default_trial", table_name="platform_plans")
    op.drop_column("platform_plans", "is_default_trial")
