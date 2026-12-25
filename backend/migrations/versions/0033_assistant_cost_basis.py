"""Cost basis per assistant chat turn (Wave A batch 2, BYK-022, 3A-971).

Revision ID: 0033_assistant_cost_basis
Revises: 0032_odoo_write_proposals
Create Date: 2026-12-01

One additive column on ``assistant_messages`` — no existing table
changes, no data change, no rows seeded:

- ``assistant_messages.cost_basis``: which key paid for the turn
  (platform / byok / unconfigured), mirroring migration 0027's
  ``durable_runs.cost_basis`` pattern exactly (same type, same
  server default, same check constraint). Existing rows — every
  turn recorded before this migration — get ``unconfigured`` from
  the server default (they predate per-turn cost recording; the
  chat deliberately recorded no cost basis before, see
  ``assistant_api._answer_chat``). The assistant reply row of each
  new turn records the basis resolved for that turn; the user
  message row of the same turn keeps the default. The WhatsApp
  caller does not pass a basis and keeps the default.

Rollback/recovery: downgrade drops the check constraint and the
column. Applying this migration remains subject to the repository
release gates (exact SQL review and disposable PostgreSQL CI
validation first); the app does not auto-run migrations at startup.

Authorised by manager decision #230 (2026-12-01, option (أ)).
"""

import sqlalchemy as sa
from alembic import op

revision = "0033_assistant_cost_basis"
down_revision = "0032_odoo_write_proposals"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "assistant_messages",
        sa.Column("cost_basis", sa.String(length=16), nullable=False,
                  server_default="unconfigured"),
    )
    op.create_check_constraint(
        "ck_assistant_messages_cost_basis", "assistant_messages",
        "cost_basis IN ('platform', 'byok', 'unconfigured')",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_assistant_messages_cost_basis", "assistant_messages",
        type_="check",
    )
    op.drop_column("assistant_messages", "cost_basis")
