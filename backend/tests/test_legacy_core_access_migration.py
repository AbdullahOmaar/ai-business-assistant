from __future__ import annotations

import importlib.util
from pathlib import Path
from uuid import UUID, uuid4
from unittest.mock import patch

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine


BACKEND_DIR = Path(__file__).resolve().parent.parent


def test_migration_0040_grandfathers_only_preexisting_unassigned_tenants():
    engine = create_engine("sqlite+pysqlite://")
    metadata = sa.MetaData()
    businesses = sa.Table(
        "businesses",
        metadata,
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
    )
    assignments = sa.Table(
        "platform_plan_assignments",
        metadata,
        sa.Column("business_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False),
    )
    settings = sa.Table(
        "business_settings",
        metadata,
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("business_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("setting_key", sa.String(100), nullable=False),
        sa.Column("setting_value", sa.String(1000), nullable=False),
    )
    metadata.create_all(engine)

    legacy_with_explicit_off = uuid4()
    legacy_without_settings = uuid4()
    assigned = uuid4()
    with engine.begin() as connection:
        connection.execute(businesses.insert(), [
            {"id": legacy_with_explicit_off},
            {"id": legacy_without_settings},
            {"id": assigned},
        ])
        connection.execute(assignments.insert(), {
            "business_id": assigned,
            "is_current": True,
        })
        connection.execute(settings.insert(), {
            "id": uuid4(),
            "business_id": legacy_with_explicit_off,
            "setting_key": "invoices.enabled",
            "setting_value": "false",
        })

        migration_path = (
            BACKEND_DIR / "migrations" / "versions"
            / "0040_legacy_core_module_entitlements.py"
        )
        spec = importlib.util.spec_from_file_location("migration_0040", migration_path)
        assert spec is not None and spec.loader is not None
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        operations = Operations(MigrationContext.configure(connection))
        with patch.object(migration, "op", operations):
            migration.upgrade()

        reflected_businesses = sa.Table(
            "businesses", sa.MetaData(), autoload_with=connection
        )
        marker_values = {
            UUID(str(business_id)): enabled
            for business_id, enabled in connection.execute(
                sa.select(reflected_businesses.c.id, reflected_businesses.c.legacy_core_access)
            ).all()
        }
        assert marker_values == {
            legacy_with_explicit_off: True,
            legacy_without_settings: True,
            assigned: False,
        }

        reflected_settings = sa.Table(
            "business_settings", sa.MetaData(), autoload_with=connection
        )
        legacy_rows = {
            row.setting_key: row.setting_value
            for row in connection.execute(
                sa.select(
                    reflected_settings.c.setting_key,
                    reflected_settings.c.setting_value,
                ).where(
                    reflected_settings.c.business_id == legacy_with_explicit_off
                )
            )
        }
        assert legacy_rows == {
            "invoices.enabled": "false",
            "inventory.enabled": "true",
            "accounting.enabled": "true",
        }

        assigned_rows = connection.execute(
            sa.select(sa.func.count()).select_from(reflected_settings).where(
                reflected_settings.c.business_id == assigned
            )
        ).scalar_one()
        assert assigned_rows == 0

        # Tenants created after migration inherit the database's safe default.
        new_business = uuid4()
        connection.execute(businesses.insert(), {"id": new_business})
        new_marker = connection.scalar(
            sa.select(reflected_businesses.c.legacy_core_access).where(
                reflected_businesses.c.id == new_business
            )
        )
        assert new_marker is False

    engine.dispose()
