"""Wave B batch 2 LEDG-028 (3A, manager decision #251): period locks.

Creates ``ledger_period_locks``: one row per locked accounting period
(business + first day of the locked month). While the row exists the
posting guard in ``app.ledger_posting`` refuses any posting — and any
reversal — dated inside the period, so a reviewed trial balance can
never be rewritten by a late entry. Unlocking deletes the row; the
lock / unlock audit events carry the history.

Revision ID: 0035_period_locks
Revises: 0034_audit_preparation
Create Date: 2026-12-01
"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "0035_period_locks"
down_revision = "0034_audit_preparation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ledger_period_locks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("locked_by_subject", sa.String(length=255), nullable=True),
        sa.Column(
            "locked_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "business_id", "period_start",
            name="uq_ledger_period_locks_business_period",
        ),
    )


def downgrade() -> None:
    op.drop_table("ledger_period_locks")
