"""Double-entry ledger schema (C1 phase 1, 3A-964).

Revision ID: 0028_ledger_schema
Revises: 0027_byok_keys
Create Date: 2026-11-29

Three new tables, all additive — no existing table changes, no data
change, and NO rows seeded here: the fixed chart-of-accounts
template v1.0 is per-business data, seeded by
``app.ledger_template.seed_chart_of_accounts`` when a business's
ledger is first set up (a later phase), not by this migration.

- ``ledger_accounts``: one chart-of-accounts row per business.
  Unique (business_id, code); a composite unique (id, business_id)
  so journal lines can force the account into the same business.
  Account types include ``contra_revenue`` (design section 3 +
  the adopted chart template's account 4100).
- ``journal_entries``: entry headers. Unique (business_id,
  entry_number); unique (business_id, source_event) and
  (business_id, idempotency_key) so a source event is posted at
  most once (NULL keys never collide). Status is fixed to
  draft/posted/reversed/void. Reversals reference the original
  entry through a same-business composite FK.
- ``journal_lines``: one-sided lines — a CHECK forces exactly one
  of debit/credit to be positive and both to be nonnegative, with
  fixed-precision Numeric(14, 2) amounts. Composite FKs force the
  entry and the account into the line's own business.

Phase 1 is schema only: no posting service, no event hooks, no API
— nothing writes these tables yet. The cross-line balance invariant
cannot be a row CHECK; the phase-2 posting service enforces it in
its transaction, as the design prescribes.

Rollback/recovery: downgrade drops the three tables (lines, then
entries, then accounts). Applying this migration remains subject
to the repository release gates (exact SQL review and disposable
PostgreSQL CI validation first); the app does not auto-run
migrations at startup.

Numbering note: this migration takes 0028 — D5 took 0027 first
(see 0027_byok_keys.py), the same renumbering pattern as D2/C1
before.
"""

import sqlalchemy as sa
from alembic import op

revision = "0028_ledger_schema"
down_revision = "0027_byok_keys"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ledger_accounts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("account_type", sa.String(length=24), nullable=False),
        sa.Column("normal_balance", sa.String(length=16), nullable=False),
        sa.Column("currency_policy", sa.String(length=32), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.CheckConstraint(
            "account_type IN ('asset', 'liability', 'equity', 'revenue',"
            " 'expense', 'contra_revenue')",
            name="ck_ledger_accounts_type",
        ),
        sa.CheckConstraint(
            "normal_balance IN ('debit', 'credit')",
            name="ck_ledger_accounts_normal_balance",
        ),
        sa.CheckConstraint(
            "currency_policy IN ('transaction')",
            name="ck_ledger_accounts_currency_policy",
        ),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "business_id", "code", name="uq_ledger_accounts_business_code"
        ),
        sa.UniqueConstraint(
            "id", "business_id", name="uq_ledger_accounts_id_business"
        ),
    )

    op.create_table(
        "journal_entries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column("entry_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("entry_date", sa.Date(), nullable=False),
        sa.Column("currency_code", sa.String(length=3), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=True),
        sa.Column("source_id", sa.Uuid(), nullable=True),
        sa.Column("source_event", sa.String(length=255), nullable=True),
        sa.Column("idempotency_key", sa.String(length=255), nullable=True),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("created_by_subject", sa.String(length=255), nullable=True),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reversal_of_entry_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.CheckConstraint(
            "status IN ('draft', 'posted', 'reversed', 'void')",
            name="ck_journal_entries_status",
        ),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["reversal_of_entry_id", "business_id"],
            ["journal_entries.id", "journal_entries.business_id"],
            name="fk_journal_entries_reversal_business",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "business_id", "entry_number", name="uq_journal_entries_business_number"
        ),
        sa.UniqueConstraint(
            "id", "business_id", name="uq_journal_entries_id_business"
        ),
        sa.UniqueConstraint(
            "business_id", "source_event",
            name="uq_journal_entries_business_source_event",
        ),
        sa.UniqueConstraint(
            "business_id", "idempotency_key",
            name="uq_journal_entries_business_idempotency_key",
        ),
    )

    op.create_table(
        "journal_lines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column("journal_entry_id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("debit_amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("credit_amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("currency_code", sa.String(length=3), nullable=False),
        sa.Column("source_line_id", sa.Uuid(), nullable=True),
        sa.Column("memo", sa.String(length=500), nullable=True),
        sa.CheckConstraint(
            "debit_amount >= 0 AND credit_amount >= 0",
            name="ck_journal_lines_amounts_nonnegative",
        ),
        sa.CheckConstraint(
            "(debit_amount > 0 AND credit_amount = 0)"
            " OR (debit_amount = 0 AND credit_amount > 0)",
            name="ck_journal_lines_one_side",
        ),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["journal_entry_id", "business_id"],
            ["journal_entries.id", "journal_entries.business_id"],
            name="fk_journal_lines_entry_business",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["account_id", "business_id"],
            ["ledger_accounts.id", "ledger_accounts.business_id"],
            name="fk_journal_lines_account_business",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "journal_entry_id", "line_number",
            name="uq_journal_lines_entry_line_number",
        ),
    )


def downgrade() -> None:
    op.drop_table("journal_lines")
    op.drop_table("journal_entries")
    op.drop_table("ledger_accounts")
