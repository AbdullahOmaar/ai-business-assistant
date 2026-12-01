"""Second durable workflow task type: audit preparation (Wave A batch 3,
DRN-017, 3A-973).

Revision ID: 0034_audit_preparation
Revises: 0033_assistant_cost_basis
Create Date: 2026-12-01

Widening only, same constraint names — no column, no data change, no
rows seeded:

- ``ck_durable_runs_workflow``: ``workflow IN ('month_end_report',
  'audit_preparation')`` (was ``IN ('month_end_report')`` only).
- ``ck_model_routing_task_type``: ``task_type IN ('month_end_report',
  'audit_preparation')`` (was ``IN ('month_end_report')`` only).

Existing ``month_end_report`` rows stay valid — the widening only
admits the second type. The SQL text matches the model constraints
in ``app/models/durable.py`` exactly, so the drift guard
(``test_no_other_model_migration_drift``) and ``alembic check``
stay green.

Rollback/recovery: downgrade drops both constraints and recreates
them with the original single-value lists. Applying this migration
remains subject to the repository release gates (exact SQL review
and disposable PostgreSQL CI validation first); the app does not
auto-run migrations at startup.

Authorised by manager decision #244 (2026-12-01, option (أ)).
"""

import sqlalchemy as sa
from alembic import op

revision = "0034_audit_preparation"
down_revision = "0033_assistant_cost_basis"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_durable_runs_workflow", "durable_runs", type_="check",
    )
    op.create_check_constraint(
        "ck_durable_runs_workflow", "durable_runs",
        "workflow IN ('month_end_report', 'audit_preparation')",
    )
    op.drop_constraint(
        "ck_model_routing_task_type", "model_routing_policies", type_="check",
    )
    op.create_check_constraint(
        "ck_model_routing_task_type", "model_routing_policies",
        "task_type IN ('month_end_report', 'audit_preparation')",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_durable_runs_workflow", "durable_runs", type_="check",
    )
    op.create_check_constraint(
        "ck_durable_runs_workflow", "durable_runs",
        "workflow IN ('month_end_report')",
    )
    op.drop_constraint(
        "ck_model_routing_task_type", "model_routing_policies", type_="check",
    )
    op.create_check_constraint(
        "ck_model_routing_task_type", "model_routing_policies",
        "task_type IN ('month_end_report')",
    )
