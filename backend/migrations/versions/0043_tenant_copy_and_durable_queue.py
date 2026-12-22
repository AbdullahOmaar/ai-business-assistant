"""Add tenant-copy idempotency and tenant-bound durable queue tables.

Revision ID: 0043_tenant_copy_and_durable_queue
Revises: 0042_default_trial_plan
"""
from alembic import op
import sqlalchemy as sa

revision = "0043_tenant_copy_and_durable_queue"
down_revision = "0042_default_trial_plan"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tenant_copy_operations",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("source_business_id", sa.Uuid(), sa.ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False),
        sa.Column("target_business_id", sa.Uuid(), sa.ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False),
        sa.Column("requested_by_subject", sa.String(128), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("source_business_id", "target_business_id", "idempotency_key", name="uq_tenant_copy_source_target_key"),
    )
    op.create_table(
        "durable_queue_jobs",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("business_id", sa.Uuid(), sa.ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False),
        sa.Column("job_type", sa.String(80), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("status", sa.String(16), server_default="queued", nullable=False),
        sa.Column("run_after", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default="5", nullable=False),
        sa.Column("lease_owner", sa.String(128), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_code", sa.String(64), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('queued', 'leased', 'completed', 'failed')", name="ck_durable_queue_job_status"),
        sa.CheckConstraint("attempts >= 0 AND max_attempts >= 1 AND attempts <= max_attempts", name="ck_durable_queue_attempts"),
        sa.CheckConstraint("(status = 'leased' AND lease_owner IS NOT NULL AND lease_expires_at IS NOT NULL) OR (status != 'leased' AND lease_owner IS NULL AND lease_expires_at IS NULL)", name="ck_durable_queue_lease_state"),
        sa.UniqueConstraint("business_id", "job_type", "idempotency_key", name="uq_durable_queue_tenant_job_key"),
    )
    op.create_index("ix_durable_queue_claim", "durable_queue_jobs", ["business_id", "status", "run_after", "created_at"])
    op.create_index("ix_durable_queue_lease_expiry", "durable_queue_jobs", ["status", "lease_expires_at"])
    op.create_table(
        "durable_queue_steps",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("business_id", sa.Uuid(), sa.ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False),
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("durable_queue_jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("step_key", sa.String(128), nullable=False),
        sa.Column("input_fingerprint", sa.String(64), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("job_id", "step_key", name="uq_durable_queue_step_key"),
    )
    op.create_index("ix_durable_queue_steps_tenant_job", "durable_queue_steps", ["business_id", "job_id"])


def downgrade() -> None:
    op.drop_index("ix_durable_queue_steps_tenant_job", table_name="durable_queue_steps")
    op.drop_table("durable_queue_steps")
    op.drop_index("ix_durable_queue_lease_expiry", table_name="durable_queue_jobs")
    op.drop_index("ix_durable_queue_claim", table_name="durable_queue_jobs")
    op.drop_table("durable_queue_jobs")
    op.drop_table("tenant_copy_operations")
