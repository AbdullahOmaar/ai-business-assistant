"""Preserve legacy core module access when plan entitlements are introduced.

Revision ID: 0040_legacy_core_module_entitlements
Revises: 0039_tenant_identity_profiles

Existing workspaces without a current platform-plan assignment keep their
already-released invoice, inventory and accounting surfaces. New workspaces
remain fail-closed through the registry defaults; assigned plans continue to
control their own feature map.
"""
from uuid import uuid4

from alembic import op
import sqlalchemy as sa

revision = "0040_legacy_core_module_entitlements"
down_revision = "0039_tenant_identity_profiles"
branch_labels = None
depends_on = None

_FEATURE_KEYS = ("invoices.enabled", "inventory.enabled", "accounting.enabled")


def upgrade() -> None:
    bind = op.get_bind()
    businesses = sa.table(
        "businesses",
        sa.column("id", sa.Uuid(as_uuid=True)),
    )
    assignments = sa.table(
        "platform_plan_assignments",
        sa.column("business_id", sa.Uuid(as_uuid=True)),
        sa.column("is_current", sa.Boolean()),
    )
    settings = sa.table(
        "business_settings",
        sa.column("id", sa.Uuid(as_uuid=True)),
        sa.column("business_id", sa.Uuid(as_uuid=True)),
        sa.column("setting_key", sa.String(length=100)),
        sa.column("setting_value", sa.String(length=1000)),
    )

    # A current assignment, including a paused one, must remain governed by
    # the plan resolver. Do not let a compatibility grant override a plan.
    legacy_business_ids = bind.execute(
        sa.select(businesses.c.id).where(
            ~sa.exists(
                sa.select(1).where(
                    assignments.c.business_id == businesses.c.id,
                    assignments.c.is_current.is_(True),
                )
            )
        )
    ).scalars().all()

    rows = []
    for business_id in legacy_business_ids:
        existing_keys = set(
            bind.execute(
                sa.select(settings.c.setting_key).where(
                    settings.c.business_id == business_id
                )
            ).scalars()
        )
        for key in _FEATURE_KEYS:
            if key not in existing_keys:
                rows.append({
                    "id": uuid4(),
                    "business_id": business_id,
                    "setting_key": key,
                    "setting_value": "true",
                })

    if rows:
        op.bulk_insert(settings, rows)


def downgrade() -> None:
    # These rows are now part of each workspace's explicit configuration.
    # Keep them on downgrade rather than risk deleting a value an owner or
    # platform admin changed after the migration.
    pass
