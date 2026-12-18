"""Add durable idempotency records for committed CSV imports.

Revision ID: 0037_csv_import_idempotency
Revises: 0036_byok_gemini_provider
Create Date: 2026-12-19
"""
from alembic import op
import sqlalchemy as sa

revision = "0037_csv_import_idempotency"
down_revision = "0036_byok_gemini_provider"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "csv_import_idempotency",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("business_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("entity_type", sa.String(length=40), nullable=False),
        sa.Column("idempotency_key", sa.String(length=36), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("response_snapshot", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("entity_type IN ('customers', 'products')",
                           name="ck_csv_import_idempotency_entity_type"),
        sa.CheckConstraint("length(idempotency_key) = 36",
                           name="ck_csv_import_idempotency_key_length"),
        sa.CheckConstraint("length(request_hash) = 64",
                           name="ck_csv_import_idempotency_hash_length"),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.id"],
            name="fk_csv_import_idempotency_business", ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_id", "entity_type", "idempotency_key",
                            name="uq_csv_import_idempotency_scope_key"),
    )
    op.create_index("ix_csv_import_idempotency_business_created",
                    "csv_import_idempotency", ["business_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_csv_import_idempotency_business_created",
                  table_name="csv_import_idempotency")
    op.drop_table("csv_import_idempotency")
