"""Repair products.reorder_point on databases that diverged from the chain.

Revision ID: 0029_reorder_point_repair
Revises: 0028_ledger_schema
Create Date: 2026-11-30

Live incident (reported by Sanad 2026-11-30 ~04:33 EET): ``GET /products``
returns 500 on production — ``products.reorder_point`` is missing from
the production database, and the UI shows the "could not reach the data
server" banner.

Corrected diagnosis (verified against main ``0f137fde``): the migration
chain is NOT missing the column. Commit ``087b0ed`` (C5 step 1, 3A-255)
added the model field AND migration 0024, which runs
``op.add_column("products", sa.Column("reorder_point", ...))`` — and a
fresh ``alembic upgrade head`` on a scratch PostgreSQL proves the column
lands. The production database therefore diverged from the chain (built
or stamped without 0024's column); a plain ``upgrade head`` on such a
database is a no-op, so the column can only come back through a repair
migration. A non-idempotent ``ADD COLUMN`` would break every healthy
database (0024 already added it there), so both steps below are
guarded by an inspector check and are a no-op where the object exists.

The same probe found the one real model-vs-migration drift in the repo:
the model declares check constraint ``ck_products_reorder_point_nonnegative``
(``models/catalog.py``) but no migration ever created it — and CI's
``alembic check`` does NOT detect a missing CHECK constraint (verified:
it reports "No new upgrade operations detected" on a database without
it). This migration adds the constraint too, so the migrated schema
matches the model exactly.

Rollback/recovery: downgrade drops the constraint and the column, both
guarded. The column is nullable and no product code depends on it
being populated, so dropping it is safe; re-running upgrade restores it.
"""
import sqlalchemy as sa
from alembic import op

revision = "0029_reorder_point_repair"
down_revision = "0028_ledger_schema"
branch_labels = None
depends_on = None

CONSTRAINT_NAME = "ck_products_reorder_point_nonnegative"
CONSTRAINT_SQL = "reorder_point IS NULL OR reorder_point >= 0"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {column["name"] for column in inspector.get_columns("products")}
    if "reorder_point" not in columns:
        op.add_column(
            "products", sa.Column("reorder_point", sa.Numeric(14, 3), nullable=True)
        )
    checks = {
        check["name"] for check in inspector.get_check_constraints("products")
    }
    if CONSTRAINT_NAME not in checks:
        op.create_check_constraint(CONSTRAINT_NAME, "products", CONSTRAINT_SQL)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    checks = {
        check["name"] for check in inspector.get_check_constraints("products")
    }
    if CONSTRAINT_NAME in checks:
        op.drop_constraint(CONSTRAINT_NAME, "products", type_="check")
    columns = {column["name"] for column in inspector.get_columns("products")}
    if "reorder_point" in columns:
        op.drop_column("products", "reorder_point")
