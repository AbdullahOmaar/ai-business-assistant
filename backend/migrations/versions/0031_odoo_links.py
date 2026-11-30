"""Odoo external link store (Phase 3 task 3A-2).

Revision ID: 0031_odoo_links
Revises: 0029_reorder_point_repair
Create Date: 2026-11-30

One new table, additive — no existing table changes, no data
change, no rows seeded:

- ``odoo_links``: one Odoo record mapped to one Hasso record per
  business (business_id + source "odoo" + entity_type + odoo_id
  unique; hasso_id is the Hasso UUID). The store is the precondition
  for any replayable sync (Phase 3 plan section 2-2, D4 study
  section 6-3): without it a second sync run would duplicate every
  record. Entity types: "customer" | "invoice" |
  "customer_contact" (child contacts folded under their parent's
  Customer — several children may share one parent Hasso id, so
  the reverse uniqueness for the two 1:1 types is enforced in the
  sync service, not by a second table constraint).

Rollback/recovery: downgrade drops the table. Applying this
migration remains subject to the repository release gates (exact
SQL review and disposable PostgreSQL CI validation first); the app
does not auto-run migrations at startup.

Numbering note: this migration takes 0031 — the in-flight
products fix claims 0029 and C7 plans 0030 at rebase, so this
revision takes the next free number on main to avoid an id
collision. Rebased onto main 46739d61 after #521 merged, so it
chains on top of 0029 (down_revision
0029_reorder_point_repair), not 0028.
"""

import sqlalchemy as sa
from alembic import op

revision = "0031_odoo_links"
down_revision = "0029_reorder_point_repair"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "odoo_links",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("entity_type", sa.String(length=32), nullable=False),
        sa.Column("odoo_id", sa.Integer(), nullable=False),
        sa.Column("hasso_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "business_id",
            "source",
            "entity_type",
            "odoo_id",
            name="uq_odoo_link_business_source_entity_odoo",
        ),
    )
    op.create_index(
        "ix_odoo_links_business_entity",
        "odoo_links",
        ["business_id", "entity_type"],
    )


def downgrade() -> None:
    op.drop_index("ix_odoo_links_business_entity", table_name="odoo_links")
    op.drop_table("odoo_links")
