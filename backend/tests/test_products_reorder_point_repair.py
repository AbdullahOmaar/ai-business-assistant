"""Repair of products.reorder_point on a database that diverged from the
migration chain (live incident 2026-11-30: GET /products -> 500 on
production because the column is missing there).

Why this test exists: every other test builds its schema with
``Base.metadata.create_all`` from the models, so a database whose schema
diverged from the migration chain is invisible to the suite — that is
exactly how production ended up with a missing column while CI stayed
green. These tests build the schema ONLY by running the Alembic
migrations on a scratch PostgreSQL database, then reproduce the live
symptom (drop the column -> 500) and prove migration 0029 repairs it
(-> 200) idempotently.

Needs a PostgreSQL server: skipped when ``DATABASE_URL`` is unset (CI
always sets it for the backend job). The scratch database is created
and dropped by the fixture, so the shared CI test database is untouched.
"""

import os
import subprocess
import sys
import uuid
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest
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

pytestmark = pytest.mark.skipif(
    "DATABASE_URL" not in os.environ,
    reason="needs a PostgreSQL server (CI sets DATABASE_URL)",
)


def _server_url():
    url = make_url(os.environ["DATABASE_URL"])
    return url.set(database="postgres")


def _scratch_url(name: str):
    return str(make_url(os.environ["DATABASE_URL"]).set(database=name))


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
    """Scratch PostgreSQL database migrated to 0028 by Alembic — the
    pre-repair state: the chain is at its old head and the repair
    migration 0029 has not run yet."""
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

    # Reproduce the live production state: the column is gone, so the
    # list endpoint (which selects every mapped Product column) 500s.
    # Upgrading to the then-head (0028) on this database is a no-op —
    # Alembic already believes it is there — which is why the column
    # could only come back through a repair migration.
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE products DROP COLUMN reorder_point"))
    assert _alembic("upgrade", "0028_ledger_schema",
                    database_url=api_env["database_url"]).returncode == 0
    assert client.get(_products_url(api_env)).status_code == 500

    # The repair migration restores the column (and the check constraint
    # the chain never created) on the diverged database.
    repaired = _alembic("upgrade", REPAIR_REVISION,
                        database_url=api_env["database_url"])
    assert repaired.returncode == 0, repaired.stdout + repaired.stderr
    current = _alembic("current", database_url=api_env["database_url"])
    assert REPAIR_REVISION in current.stdout, current.stdout

    listed = client.get(_products_url(api_env))
    assert listed.status_code == 200, listed.text
    assert listed.json()[0]["name"] == "Sand"
    assert listed.json()[0]["reorder_point"] is None

    # Idempotency: re-running the repair (and upgrade head) is a no-op.
    assert _alembic("upgrade", "head",
                    database_url=api_env["database_url"]).returncode == 0
    assert _alembic("upgrade", REPAIR_REVISION,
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
