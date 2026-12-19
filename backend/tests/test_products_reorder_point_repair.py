"""Repair of products.reorder_point on a database behind the migration
chain (live incident 2026-11-30: production's schema was stuck at
migration 0022, so GET /products and 7 more endpoints returned 500;
the fix is migrations 0023-0029 + ``alembic upgrade head``).

Why this test exists: every other test builds its schema with
``Base.metadata.create_all`` from the models, so a database whose
schema lags the migration chain is invisible to the suite — that is
exactly how production ended up six migrations behind while CI stayed
green. These tests build the schema ONLY by running the Alembic
migrations on a scratch PostgreSQL database, then:

- prove the catch-up path works: a database at 0022 upgraded to head
  gains every object 0023-0029 adds (including
  ``products.reorder_point``, which 0024 adds) and lands on the current
  head (pinned in exactly one place: test_ledger_schema.py);
- reproduce the diverged-database symptom (drop the column on a
  database stamped at the old head -> 500) and prove migration 0029
  repairs it (-> 200) idempotently — 0029 is still needed for the
  check constraint no migration ever created, and for any database
  stamped at/above 0024 without the column;
- guard the whole migrated schema against the models (the drift
  check CI's ``alembic check`` failed to provide).

Needs a PostgreSQL server: skipped when ``DATABASE_URL`` is unset (CI
always sets it for the backend job). The scratch database is created
and dropped by the fixture, so the shared CI test database is untouched.
"""

import importlib.util
import os
import subprocess
import sys
import uuid
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.models import Base, Product
from app.security import AuthenticatedPrincipal

BACKEND_DIR = Path(__file__).resolve().parent.parent
OWNER = "reorder-point-repair-test-owner"
REPAIR_REVISION = "0029_reorder_point_repair"

# Captured at import time: an earlier test file in the full run
# (test_byok_keys.py) pops DATABASE_URL from the process environment
# in its teardown, so re-reading os.environ inside the fixtures
# raises KeyError even though the variable was set at collection.
_DATABASE_URL = os.environ.get("DATABASE_URL")

pytestmark = pytest.mark.skipif(
    _DATABASE_URL is None,
    reason="needs a PostgreSQL server (CI sets DATABASE_URL)",
)


def _server_url():
    url = make_url(_DATABASE_URL)
    return url.set(database="postgres")


def _scratch_url(name: str):
    # render_as_string(hide_password=False): str(URL) masks the
    # password as "***", which breaks password auth in the alembic
    # subprocess. (Invisible until now: the builder's local proof used
    # a passwordless peer-auth URL, and in CI the KeyError above fired
    # first.)
    return make_url(_DATABASE_URL).set(database=name).render_as_string(
        hide_password=False
    )


def _alembic(*args: str, database_url: str) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["DATABASE_URL"] = database_url
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(BACKEND_DIR),
        capture_output=True,
        text=True,
        env=env,
        timeout=180,
        check=False,
    )


@pytest.fixture
def migrated_db(monkeypatch):
    """Scratch PostgreSQL database migrated to 0028 for chain catch-up coverage."""
    scratch = f"aiba_repair_{uuid.uuid4().hex[:12]}"
    server = create_engine(_server_url(), isolation_level="AUTOCOMMIT")
    with server.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{scratch}"'))
    scratch_url = _scratch_url(scratch)
    try:
        upgraded = _alembic("upgrade", "0028_ledger_schema", database_url=scratch_url)
        assert upgraded.returncode == 0, upgraded.stdout + upgraded.stderr
        current = _alembic("current", database_url=scratch_url)
        assert "0028_ledger_schema" in current.stdout, current.stdout
        yield scratch_url
    finally:
        with server.connect() as conn:
            conn.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = :db AND pid <> pg_backend_pid()"
                ),
                {"db": scratch},
            )
            conn.execute(text(f'DROP DATABASE IF EXISTS "{scratch}"'))
        server.dispose()


@pytest.fixture
def api_env(migrated_db, monkeypatch):
    # The current ORM includes migration 0040's legacy_core_access column.
    # Bring this scratch database to the application schema before exercising
    # the deliberately divergent products.reorder_point column below.
    upgraded = _alembic("upgrade", "head", database_url=migrated_db)
    assert upgraded.returncode == 0, upgraded.stdout + upgraded.stderr
    engine = create_engine(migrated_db)
    previous_factory = getattr(app.state, "session_factory", None)
    previous_resolver = getattr(app.state, "principal_resolver", None)
    app.state.session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    app.state.principal_resolver = lambda request: AuthenticatedPrincipal(OWNER)
    monkeypatch.delenv("PLATFORM_SUPER_ADMIN_UIDS", raising=False)
    try:
        client = TestClient(app, raise_server_exceptions=False)
        created = client.post(
            "/api/v1/businesses",
            json={"name": "Repair test", "currency_code": "EGP"},
        )
        assert created.status_code == 201, created.text
        business_id = created.json()["id"]
        inventory_enabled = client.put(
            f"/api/v1/businesses/{business_id}/settings/inventory.enabled",
            json={"setting_value": "true"},
        )
        assert inventory_enabled.status_code == 200, inventory_enabled.text
        yield {"client": client, "business_id": business_id, "engine": engine,
               "database_url": migrated_db}
    finally:
        if previous_factory is None:
            if hasattr(app.state, "session_factory"):
                del app.state.session_factory
        else:
            app.state.session_factory = previous_factory
        if previous_resolver is None:
            if hasattr(app.state, "principal_resolver"):
                del app.state.principal_resolver
        else:
            app.state.principal_resolver = previous_resolver
        engine.dispose()


def _products_url(env):
    return f"/api/v1/businesses/{env['business_id']}/products"


def test_products_list_500_without_column_then_200_after_repair(api_env):
    client, engine = api_env["client"], api_env["engine"]
    created = client.post(
        _products_url(api_env),
        json={"name": "Sand", "unit_price": "10.00",
              "is_stock_tracked": True, "opening_quantity": "100"},
    )
    assert created.status_code == 201, created.text

    listed = client.get(_products_url(api_env))
    assert listed.status_code == 200, listed.text
    assert listed.json()[0]["reorder_point"] is None

    # Reproduce the diverged-database state: the column is gone, so the
    # list endpoint (which selects every mapped Product column) 500s.
    # Alembic already records the current head, so a normal upgrade is a
    # no-op and cannot repair this manually diverged schema.
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE products DROP COLUMN reorder_point"))
    assert _alembic("upgrade", "head",
                    database_url=api_env["database_url"]).returncode == 0
    assert client.get(_products_url(api_env)).status_code == 500

    # Re-run the idempotent repair migration against the diverged schema
    # without rewriting Alembic's already-current revision marker.
    migration_path = BACKEND_DIR / "migrations" / "versions" / "0029_reorder_point_repair.py"
    spec = importlib.util.spec_from_file_location("migration_0029_repair", migration_path)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with engine.begin() as connection:
        operations = Operations(MigrationContext.configure(connection))
        with patch.object(migration, "op", operations):
            migration.upgrade()
    current = _alembic("current", database_url=api_env["database_url"])
    assert "0040_legacy_core_access" in current.stdout, current.stdout

    listed = client.get(_products_url(api_env))
    assert listed.status_code == 200, listed.text
    assert listed.json()[0]["name"] == "Sand"
    assert listed.json()[0]["reorder_point"] is None

    # Idempotency: re-running the repair and upgrading head are no-ops.
    with engine.begin() as connection:
        operations = Operations(MigrationContext.configure(connection))
        with patch.object(migration, "op", operations):
            migration.upgrade()
    assert _alembic("upgrade", "head",
                    database_url=api_env["database_url"]).returncode == 0
    assert client.get(_products_url(api_env)).status_code == 200

    # The constraint the chain never created now exists and is enforced.
    checks = {c["name"] for c in inspect(engine).get_check_constraints("products")}
    assert "ck_products_reorder_point_nonnegative" in checks
    with app.state.session_factory() as session:
        session.add(Product(
            business_id=UUID(api_env["business_id"]), name="Bad",
            unit="unit", unit_price=Decimal(1), reorder_point=Decimal(-1),
        ))
        with pytest.raises(IntegrityError):
            session.commit()


def test_no_other_model_migration_drift(migrated_db):
    """After the repair, the migrated schema must match the models
    exactly (tables, columns incl. nullability, check constraints).
    This is the guard CI's `alembic check` failed to provide: it
    reported no drift on a database missing
    ck_products_reorder_point_nonnegative."""
    repaired = _alembic("upgrade", "head", database_url=migrated_db)
    assert repaired.returncode == 0, repaired.stdout + repaired.stderr
    engine = create_engine(migrated_db)
    try:
        insp = inspect(engine)
        db_tables = set(insp.get_table_names(schema="public"))
        for tname, table in Base.metadata.tables.items():
            assert tname in db_tables, f"table missing from migrated schema: {tname}"
            db_cols = {c["name"]: c for c in insp.get_columns(tname, schema="public")}
            for column in table.columns:
                assert column.name in db_cols, (
                    f"{tname}.{column.name} missing from migrated schema"
                )
                assert db_cols[column.name]["nullable"] == column.nullable, (
                    f"{tname}.{column.name} nullability drift"
                )
            db_checks = {
                c["name"] for c in insp.get_check_constraints(tname, schema="public")
            }
            for constraint in table.constraints:
                if constraint.__class__.__name__ == "CheckConstraint":
                    assert constraint.name in db_checks, (
                        f"{tname} check constraint missing from migrated "
                        f"schema: {constraint.name}"
                    )
    finally:
        engine.dispose()


# Objects added by the gap migrations 0023-0029. A database stuck at
# 0022 (the live production state, 2026-11-30) is missing all of them;
# that is what made 8 endpoints return 500.
_GAP_TABLES = (
    "customer_orders",
    "customer_order_lines",
    "stock_count_sessions",
    "stock_count_lines",
    "stock_transfers",
    "durable_runs",
    "model_routing_policies",
    "model_lifecycle_policies",
    "byok_keys",
    "model_tier_models",
    "ledger_accounts",
    "journal_entries",
    "journal_lines",
)
_GAP_COLUMNS = (
    ("products", "reorder_point"),
    ("notifications", "read_at"),
    ("notifications", "payload"),
    ("durable_runs", "key_id"),
    ("durable_runs", "cost_basis"),
)


@pytest.fixture
def empty_db():
    """Empty scratch PostgreSQL database (no migrations run yet)."""
    scratch = f"aiba_catchup_{uuid.uuid4().hex[:12]}"
    server = create_engine(_server_url(), isolation_level="AUTOCOMMIT")
    with server.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{scratch}"'))
    try:
        yield _scratch_url(scratch)
    finally:
        with server.connect() as conn:
            conn.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = :db AND pid <> pg_backend_pid()"
                ),
                {"db": scratch},
            )
            conn.execute(text(f'DROP DATABASE IF EXISTS "{scratch}"'))
        server.dispose()


def _missing_gap_objects(database_url: str) -> list[str]:
    engine = create_engine(database_url)
    try:
        insp = inspect(engine)
        tables = set(insp.get_table_names(schema="public"))
        missing = [t for t in _GAP_TABLES if t not in tables]
        for table, column in _GAP_COLUMNS:
            if table in tables:
                cols = {c["name"] for c in insp.get_columns(table, schema="public")}
            else:
                cols = set()
            if column not in cols:
                missing.append(f"{table}.{column}")
        return missing
    finally:
        engine.dispose()


def test_upgrade_from_0022_to_head_restores_gap_objects(empty_db):
    """The live catch-up remedy, proven end to end: a database at 0022
    (production, 2026-11-30) is missing every 0023-0029 object;
    ``alembic upgrade head`` restores all of them and lands on the
    current head (this test asserts the catch-up, not the head number —
    the head is pinned in test_ledger_schema.py only).
    ``products.reorder_point`` comes back via 0024 — migration 0029 is
    still required for the check constraint (and for any database
    stamped at/above 0024 without the column)."""
    upgraded = _alembic("upgrade", "0022_payroll_payments", database_url=empty_db)
    assert upgraded.returncode == 0, upgraded.stdout + upgraded.stderr
    current = _alembic("current", database_url=empty_db)
    assert "0022_payroll_payments" in current.stdout, current.stdout

    missing_at_0022 = _missing_gap_objects(empty_db)
    assert missing_at_0022 == [
        *_GAP_TABLES,
        *[f"{t}.{c}" for t, c in _GAP_COLUMNS],
    ], missing_at_0022

    upgraded = _alembic("upgrade", "head", database_url=empty_db)
    assert upgraded.returncode == 0, upgraded.stdout + upgraded.stderr
    current = _alembic("current", database_url=empty_db)
    # Head-agnostic by design (manager decision #60): the migration head
    # is pinned in exactly one place — test_ledger_schema.py — so this
    # catch-up test asserts the restored objects, not the head number.
    # (0029 stays the repair revision: the check constraint it adds is
    # asserted below.)
    assert "(head)" in current.stdout, current.stdout
    assert _missing_gap_objects(empty_db) == []

    engine = create_engine(empty_db)
    try:
        checks = {c["name"] for c in inspect(engine).get_check_constraints("products")}
        assert "ck_products_reorder_point_nonnegative" in checks
    finally:
        engine.dispose()
