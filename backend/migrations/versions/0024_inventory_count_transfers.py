"""Add inventory count sessions, transfers and reorder points (3A-255 C5: T46).

Revision ID: 0024_inventory_count_transfers
Revises: 0023_customer_orders
Create Date: 2026-11-29

Three new tables plus two additive changes to existing ones:

- ``stock_count_sessions``: one count run per business (open/closed).
  Opening freezes the system quantity per product on the session's
  lines; the variance is always computed (counted - system), never
  typed, and closing posts each non-zero variance as an auditable
  ``adjustment`` movement.
- ``stock_count_lines``: one line per product per session — the frozen
  system quantity plus the counted quantity (NULL until counted) and
  the count reason. One line per (session, product).
- ``stock_transfers``: the auditable header of a transfer between two
  named points (free-text names — there is no locations table by
  design). Every transfer posts exactly TWO ``transfer`` movements
  (out -q, in +q) sharing this row's id as their reference, so the
  business-wide total is preserved and verifiable in the ledger.
- ``products.reorder_point``: the per-product reorder threshold
  (NULL = no threshold). The low-stock signal compares current stock
  against it; no automatic purchase or order is created.
- ``stock_movements`` movement-type CHECK gains ``'transfer'``. The
  manual stock-movement endpoint keeps its own allow-list (no
  ``transfer`` there) so a transfer can only be created as a pair
  through the transfers endpoint.

Rollback/recovery: downgrade drops the three tables, drops the
column and restores the movement-type CHECK. Applying this migration
remains subject to the repository release gates (exact SQL review and
disposable PostgreSQL CI validation first); the app does not
auto-run migrations at startup.
"""
import sqlalchemy as sa
from alembic import op

revision = "0024_inventory_count_transfers"
down_revision = "0023_customer_orders"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "stock_count_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("opened_by_subject", sa.String(length=128), nullable=True),
        sa.Column(
            "opened_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_by_subject", sa.String(length=128), nullable=True),
        sa.CheckConstraint(
            "status IN ('open', 'closed')",
            name="ck_stock_count_sessions_status",
        ),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id", "business_id", name="uq_stock_count_sessions_id_business"),
    )
    op.create_table(
        "stock_count_lines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("system_quantity", sa.Numeric(14, 3), nullable=False),
        sa.Column("counted_quantity", sa.Numeric(14, 3), nullable=True),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("counted_by_subject", sa.String(length=128), nullable=True),
        sa.Column("counted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "counted_quantity IS NULL OR counted_quantity >= 0",
            name="ck_stock_count_lines_counted_nonnegative",
        ),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["session_id", "business_id"],
            ["stock_count_sessions.id", "stock_count_sessions.business_id"],
            name="fk_stock_count_lines_session_business",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["product_id", "business_id"],
            ["products.id", "products.business_id"],
            name="fk_stock_count_lines_product_business",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "session_id", "product_id",
            name="uq_stock_count_lines_session_product",
        ),
        sa.UniqueConstraint("id", "business_id", name="uq_stock_count_lines_id_business"),
    )
    op.create_table(
        "stock_transfers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("quantity", sa.Numeric(14, 3), nullable=False),
        sa.Column("from_name", sa.String(length=200), nullable=False),
        sa.Column("to_name", sa.String(length=200), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("created_by_subject", sa.String(length=128), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("quantity > 0", name="ck_stock_transfers_quantity_positive"),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["product_id", "business_id"],
            ["products.id", "products.business_id"],
            name="fk_stock_transfers_product_business",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id", "business_id", name="uq_stock_transfers_id_business"),
    )
    op.add_column("products", sa.Column("reorder_point", sa.Numeric(14, 3), nullable=True))
    op.drop_constraint("ck_stock_movements_type", "stock_movements")
    op.create_check_constraint(
        "ck_stock_movements_type",
        "stock_movements",
        "movement_type IN ('opening', 'receipt', 'sale', 'return', 'adjustment', 'transfer')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_stock_movements_type", "stock_movements")
    op.create_check_constraint(
        "ck_stock_movements_type",
        "stock_movements",
        "movement_type IN ('opening', 'receipt', 'sale', 'return', 'adjustment')",
    )
    op.drop_column("products", "reorder_point")
    op.drop_table("stock_transfers")
    op.drop_table("stock_count_lines")
    op.drop_table("stock_count_sessions")
