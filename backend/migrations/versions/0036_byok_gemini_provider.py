"""BYOK (3A-967): let the deployed provider check accept ``gemini``.

Migration ``0027_byok_keys`` created ``ck_byok_keys_provider`` with
``provider IN ('openai')``. The model (``app/models/byok.py``) and the
runtime (``app/byok_keys.py`` + ``app/provider_registry.py``) already
treat ``gemini`` as a storable provider, but the deployed constraint
still rejected every gemini row — ``POST /byok-keys`` failed with a
check-constraint violation, which the API surfaces as a generic 409
("The operation conflicts with existing business data") even though
``GET /byok-keys`` is empty. This migration relaxes the deployed
constraint to the two supported providers, matching the model exactly.

Revision ID: 0036_byok_gemini_provider
Revises: 0035_period_locks
Create Date: 2026-12-07
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "0036_byok_gemini_provider"
down_revision = "0035_period_locks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_byok_keys_provider", "byok_keys", type_="check")
    op.create_check_constraint(
        "ck_byok_keys_provider",
        "byok_keys",
        "provider IN ('openai', 'gemini')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_byok_keys_provider", "byok_keys", type_="check")
    op.create_check_constraint(
        "ck_byok_keys_provider",
        "byok_keys",
        "provider IN ('openai')",
    )
