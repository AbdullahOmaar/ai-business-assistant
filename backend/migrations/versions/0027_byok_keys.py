"""Customer BYOK keys + tier -> provider-model mapping (D5, 3A-961).

Revision ID: 0027_byok_keys
Revises: 0026_durable_engine
Create Date: 2026-11-29

Two new tables, both additive, plus two additive columns on
``durable_runs`` — no existing table changes, no data change:

- ``byok_keys``: one row per customer key. The plaintext key is
  NEVER stored — only its Fernet ciphertext (see
  ``app.byok_keys``), a SHA-256 fingerprint and the last four
  characters. Rows are never deleted: rotation marks the old row
  ``rotated`` and revocation marks it ``revoked``. At most one row
  per (business, provider) is ``active`` (partial unique index).
- ``model_tier_models``: the global tier -> provider-model
  mapping, seeded here with the manager-approved D5 mapping
  (standard <- openai/gpt-4.1-mini, premium <- openai/gpt-4.1).
- ``durable_runs.cost_basis`` + ``durable_runs.key_id``: which key
  paid for a run (platform / byok / unconfigured) and the BYOK row
  it used. Existing rows get ``unconfigured`` (they predate BYOK);
  the FK is SET NULL so deleting a key row never breaks a run
  record (key rows are never deleted anyway).

Rollback/recovery: downgrade drops the two new tables and removes
the two columns (with their constraint + FK). Applying this
migration remains subject to the repository release gates (exact
SQL review and disposable PostgreSQL CI validation first); the app
does not auto-run migrations at startup.

Numbering note: this migration takes 0027, so C1's planned 0027
renumbers to 0028 when its slice opens (same pattern as D2 taking
0026 — see 0026_durable_engine.py).
"""

import sqlalchemy as sa
from alembic import op

revision = "0027_byok_keys"
down_revision = "0026_durable_engine"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "byok_keys",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("key_ciphertext", sa.Text(), nullable=False),
        sa.Column("key_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("key_last4", sa.String(length=4), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.CheckConstraint(
            "provider IN ('openai')",
            name="ck_byok_keys_provider",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'rotated', 'revoked')",
            name="ck_byok_keys_status",
        ),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_byok_keys_one_active", "byok_keys",
        ["business_id", "provider"], unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_index(
        "ix_byok_keys_business_provider", "byok_keys",
        ["business_id", "provider"],
    )

    op.create_table(
        "model_tier_models",
        sa.Column("tier", sa.String(length=16), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.CheckConstraint(
            "tier IN ('standard', 'premium')",
            name="ck_model_tier_models_tier",
        ),
        sa.PrimaryKeyConstraint("tier"),
    )

    # Seed the manager-approved D5 tier -> provider-model mapping.
    op.execute(sa.text(
        "INSERT INTO model_tier_models (tier, provider, model, updated_at)"
        " VALUES ('standard', 'openai', 'gpt-4.1-mini', now()),"
        " ('premium', 'openai', 'gpt-4.1', now())"
    ))

    # Durable runs record which key paid for them (D5 wiring).
    op.add_column(
        "durable_runs",
        sa.Column("cost_basis", sa.String(length=16), nullable=False,
                  server_default="unconfigured"),
    )
    op.add_column("durable_runs", sa.Column("key_id", sa.Uuid(), nullable=True))
    op.create_check_constraint(
        "ck_durable_runs_cost_basis", "durable_runs",
        "cost_basis IN ('platform', 'byok', 'unconfigured')",
    )
    op.create_foreign_key(
        "fk_durable_runs_key_id", "durable_runs", "byok_keys",
        ["key_id"], ["id"], ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_durable_runs_key_id", "durable_runs", type_="foreignkey"
    )
    op.drop_constraint(
        "ck_durable_runs_cost_basis", "durable_runs", type_="check"
    )
    op.drop_column("durable_runs", "key_id")
    op.drop_column("durable_runs", "cost_basis")
    op.drop_table("model_tier_models")
    op.drop_index("ix_byok_keys_business_provider", table_name="byok_keys")
    op.drop_index("uq_byok_keys_one_active", table_name="byok_keys")
    op.drop_table("byok_keys")
