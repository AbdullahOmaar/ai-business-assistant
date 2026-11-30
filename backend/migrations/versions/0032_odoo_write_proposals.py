"""Odoo write proposals (Phase 3 task 3C-2, B6 confirmation pattern).

Revision ID: 0032_odoo_write_proposals
Revises: 0031_odoo_links
Create Date: 2026-11-30

One new table, additive — no existing table changes, no data
change, no rows seeded:

- ``odoo_write_proposals``: one proposed Odoo write, bound to its
  exact payload, per business (requester + capability + payload +
  payload hash + status lifecycle proposed/approved/executing/
  executed/expired/rejected + approver + expiry + execution
  result). The table is the durable state the B6 pattern needs:
  a proposal is created, a second owner approval is recorded
  against its hash, and execution claims the row before dispatch
  so the same proposal can never write twice (idempotent replay
  returns the recorded Odoo id).

Rollback/recovery: downgrade drops the table. Applying this
migration remains subject to the repository release gates (exact
SQL review and disposable PostgreSQL CI validation first); the app
does not auto-run migrations at startup.
"""

import sqlalchemy as sa
from alembic import op

revision = "0032_odoo_write_proposals"
down_revision = "0031_odoo_links"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "odoo_write_proposals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column("requester_subject", sa.String(length=128), nullable=False),
        sa.Column("capability", sa.String(length=80), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("approver_subject", sa.String(length=128), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("result_target_type", sa.String(length=80), nullable=True),
        sa.Column("result_target_id", sa.String(length=128), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "status IN ('proposed', 'approved', 'executing', 'executed', 'expired', 'rejected')",
            name="ck_odoo_write_proposals_status",
        ),
    )
    op.create_index(
        "ix_odoo_write_proposals_business_created",
        "odoo_write_proposals",
        ["business_id", "created_at"],
    )
    op.create_index(
        "ix_odoo_write_proposals_business_status",
        "odoo_write_proposals",
        ["business_id", "status"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_odoo_write_proposals_business_status",
        table_name="odoo_write_proposals",
    )
    op.drop_index(
        "ix_odoo_write_proposals_business_created",
        table_name="odoo_write_proposals",
    )
    op.drop_table("odoo_write_proposals")
