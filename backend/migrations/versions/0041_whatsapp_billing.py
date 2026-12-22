"""Add tenant-scoped WhatsApp monthly counters and prepaid credit ledger.

Revision ID: 0041_whatsapp_billing
Revises: 0040_legacy_core_access
"""
from alembic import op
import sqlalchemy as sa

revision = "0041_whatsapp_billing"
down_revision = "0040_legacy_core_access"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "whatsapp_usage_counters",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("business_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("category", sa.String(12), nullable=False),
        sa.Column("used", sa.Integer(), server_default="0", nullable=False),
        sa.CheckConstraint("category IN ('service', 'offer')", name="ck_wa_usage_category"),
        sa.CheckConstraint("used >= 0", name="ck_wa_usage_nonnegative"),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_id", "period_start", "category", name="uq_wa_usage_period_category"),
    )
    op.create_index("ix_wa_usage_business_period", "whatsapp_usage_counters", ["business_id", "period_start"])

    op.create_table(
        "whatsapp_message_reservations",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("business_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("category", sa.String(12), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.CheckConstraint("category IN ('service', 'offer')", name="ck_wa_reservation_category"),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_id", "idempotency_key", name="uq_wa_message_reservation_key"),
    )
    op.create_index("ix_wa_reservations_business_period", "whatsapp_message_reservations", ["business_id", "period_start"])

    op.create_table(
        "whatsapp_credit_accounts",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("business_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("currency_code", sa.String(3), nullable=False),
        sa.Column("balance", sa.Integer(), server_default="0", nullable=False),
        sa.CheckConstraint("balance >= 0", name="ck_wa_credit_balance_nonnegative"),
        sa.CheckConstraint("currency_code IN ('EGP', 'SAR')", name="ck_wa_credit_currency"),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_id", "currency_code", name="uq_wa_credit_account_currency"),
    )

    op.create_table(
        "whatsapp_credit_events",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("business_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("event_type", sa.String(12), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("currency_code", sa.String(3), nullable=False),
        sa.Column("provider_event_id", sa.String(160), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.CheckConstraint("event_type IN ('top_up', 'spend', 'refund')", name="ck_wa_credit_event_type"),
        sa.CheckConstraint("quantity > 0", name="ck_wa_credit_event_quantity_positive"),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_id", "idempotency_key", name="uq_wa_credit_event_idempotency"),
        sa.UniqueConstraint("provider_event_id", name="uq_wa_credit_provider_event"),
    )
    op.create_index("ix_wa_credit_events_business_created", "whatsapp_credit_events", ["business_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_wa_reservations_business_period", table_name="whatsapp_message_reservations")
    op.drop_table("whatsapp_message_reservations")
    op.drop_index("ix_wa_credit_events_business_created", table_name="whatsapp_credit_events")
    op.drop_table("whatsapp_credit_events")
    op.drop_table("whatsapp_credit_accounts")
    op.drop_index("ix_wa_usage_business_period", table_name="whatsapp_usage_counters")
    op.drop_table("whatsapp_usage_counters")
