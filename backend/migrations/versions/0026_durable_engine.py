"""Durable assistant engine tables (D2, 3A-960).

Revision ID: 0026_durable_engine
Revises: 0025_scheduled_summaries
Create Date: 2026-11-29

Three new tables, all additive — no existing table changes, no data
change:

- ``durable_runs``: one row per durable workflow run (month-end
  report in D2). ``run_id`` is the Vercel run id (written back after
  ``workflow.start()``); ``approval_token`` is the one-use hook claim
  and never leaves the server. ``result`` holds the recorded draft
  until publish, then the published summary.
- ``model_routing_policies``: per-business routing overrides (task
  type -> model tier -> monthly budget in cents). One row per
  (business, task type); absent a row, the code defaults apply.
- ``model_lifecycle_policies``: append-only policy versions. Version
  1 is seeded here: tiers only — the tier -> provider-model mapping
  arrives with D5 (BYOK).

Rollback/recovery: downgrade drops all three tables. Applying this
migration remains subject to the repository release gates (exact SQL
review and disposable PostgreSQL CI validation first); the app does
not auto-run migrations at startup.

Numbering note: this migration takes 0026, so C1's planned 0026
renumbers to 0027 when its slice opens (same pattern as C6 taking
0025 — see 0025_scheduled_summaries.py).
"""

import sqlalchemy as sa
from alembic import op

revision = "0026_durable_engine"
down_revision = "0025_scheduled_summaries"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "durable_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column("workflow", sa.String(length=40), nullable=False),
        sa.Column("run_id", sa.String(length=128), nullable=True),
        sa.Column("approval_token", sa.String(length=128), nullable=False),
        sa.Column("period", sa.String(length=7), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("requester_subject", sa.String(length=128), nullable=False),
        sa.Column("requester_role", sa.String(length=16), nullable=False),
        sa.Column("model_tier", sa.String(length=16), nullable=False),
        sa.Column("estimated_cost_cents", sa.Integer(), nullable=False),
        sa.Column("steps_completed", sa.Integer(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
        server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
        server_default=sa.text("now()")),
        sa.CheckConstraint(
            "status IN ('running', 'completed', 'failed', 'cancelled', 'changes_requested')",
            name="ck_durable_runs_status",
        ),
        sa.CheckConstraint(
            "workflow IN ('month_end_report')",
            name="ck_durable_runs_workflow",
        ),
        sa.CheckConstraint(
            "model_tier IN ('standard', 'premium')",
            name="ck_durable_runs_model_tier",
        ),
        sa.CheckConstraint(
            "steps_completed >= 0 AND steps_completed <= 3",
            name="ck_durable_runs_steps_range",
        ),
        sa.CheckConstraint(
            "estimated_cost_cents >= 0",
            name="ck_durable_runs_cost_nonnegative",
        ),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id", name="uq_durable_runs_run_id"),
        sa.UniqueConstraint("approval_token", name="uq_durable_runs_approval_token"),
    )
    op.create_index(
        "ix_durable_runs_business_created", "durable_runs",
        ["business_id", "created_at"],
    )
    op.create_index(
        "ix_durable_runs_business_status", "durable_runs",
        ["business_id", "status"],
    )

    op.create_table(
        "model_routing_policies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column("task_type", sa.String(length=40), nullable=False),
        sa.Column("model_tier", sa.String(length=16), nullable=False),
        sa.Column("monthly_budget_cents", sa.Integer(), nullable=False),
        sa.Column("updated_by_subject", sa.String(length=128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
        server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
        server_default=sa.text("now()")),
        sa.CheckConstraint(
            "task_type IN ('month_end_report')",
            name="ck_model_routing_task_type",
        ),
        sa.CheckConstraint(
            "model_tier IN ('standard', 'premium')",
            name="ck_model_routing_model_tier",
        ),
        sa.CheckConstraint(
            "monthly_budget_cents >= 0",
            name="ck_model_routing_budget_nonnegative",
        ),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "business_id", "task_type",
            name="uq_model_routing_business_task",
        ),
    )
    op.create_index(
        "ix_model_routing_business", "model_routing_policies", ["business_id"]
    )

    op.create_table(
        "model_lifecycle_policies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("allowed_tiers", sa.JSON(), nullable=False),
        sa.Column("deprecated_tiers", sa.JSON(), nullable=False),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column("created_by_subject", sa.String(length=128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
        server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("version", name="uq_model_lifecycle_version"),
    )
    op.create_index(
        "ix_model_lifecycle_version", "model_lifecycle_policies", ["version"]
    )

    # Seed policy v1 (tiers only; provider mapping arrives with D5).
    op.execute(sa.text(
        "INSERT INTO model_lifecycle_policies"
        " (id, version, allowed_tiers, deprecated_tiers, notes,"
        " created_by_subject, created_at)"
        " VALUES (gen_random_uuid(), 1,"
        " '[\"standard\", \"premium\"]'::jsonb, '[]'::jsonb,"
        " 'Initial policy (D2, 3A-960): tiers only; the tier ->"
        " provider-model mapping arrives with D5 (BYOK).',"
        " 'system:d2-seed', now())"
    ))


def downgrade() -> None:
    op.drop_index("ix_model_lifecycle_version", table_name="model_lifecycle_policies")
    op.drop_table("model_lifecycle_policies")
    op.drop_index("ix_model_routing_business", table_name="model_routing_policies")
    op.drop_table("model_routing_policies")
    op.drop_index("ix_durable_runs_business_status", table_name="durable_runs")
    op.drop_index("ix_durable_runs_business_created", table_name="durable_runs")
    op.drop_table("durable_runs")
