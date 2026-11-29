"""Add in-app delivery markers to notifications (3A-256 C6: T47).

Revision ID: 0025_scheduled_summaries
Revises: 0024_inventory_count_transfers
Create Date: 2026-11-29

Two additive, nullable columns on the existing ``notifications`` table —
no new table, no data change, no constraint change:

- ``notifications.read_at``: NULL until a member marks the row read
  (opening the notification center marks delivered summaries read).
  The bell badge counts ``status = 'sent'`` rows with ``read_at IS NULL``.
  The table has no read marker today, so the bell rule cannot be
  expressed with the existing columns — this column is the reason the
  migration exists.
- ``notifications.payload`` (JSON, NULL): the generated brief snapshot
  (sections + counts) of a scheduled summary, so a delivered summary
  keeps its detail and its CSV download renders the snapshot instead
  of recomputed live data. Manual notifications (created before this
  migration or through the manual form) never carry a payload.

Scheduled summaries themselves are ``Notification`` rows
(``kind = 'scheduled_summary'``) created with ``status = 'sent'`` and
``sent_at`` set at generation — in-app publication IS the delivery, so
no provider or worker is involved. The schedule lives in business
settings keys (``summaries.schedule.*``); nothing else is stored.

Rollback/recovery: downgrade drops both columns. Applying this
migration remains subject to the repository release gates (exact SQL
review and disposable PostgreSQL CI validation first); the app does
not auto-run migrations at startup.

Numbering note: this migration takes 0025, so C1's planned 0025
renumbers to 0026 when its slice opens (C1 drafts are updated then,
not here).
"""

import sqlalchemy as sa
from alembic import op

revision = "0025_scheduled_summaries"
down_revision = "0024_inventory_count_transfers"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "notifications",
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("notifications", sa.Column("payload", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("notifications", "payload")
    op.drop_column("notifications", "read_at")
