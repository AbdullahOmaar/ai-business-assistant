"""C1 phase 1 (3A-964): ledger schema + chart template seed tests.

Phase 1 is schema only — no posting service, no hooks, no API — so
these tests pin the database contract from section 2 of
``docs/ACCOUNTING_LEDGER_DESIGN.md`` directly against the models:

- the exact field sets of the three tables;
- the constraints a row-level rule can express (unique code per
  business, one-sided nonnegative lines, same-business composite
  FKs, source-event / idempotency uniqueness, status/type domains);
- the fixed template v1.0 seed: exactly 9 accounts, idempotent,
  per-business, with inventory/COGS/FX deferred by decision;
- migration 0028: single head on top of 0027 at C1 time (C7 moved
  the head to 0030; 3A-2 moved it to 0031; 3C-2 moved it to 0032,
  pinned in the head test below), and its offline
  SQL creates/drops exactly the three tables (the live PostgreSQL
  upgrade + ``alembic check`` run in CI);
- migration 0029 (products.reorder_point repair, live /products 500)
  sits on top of 0028; migration 0030 (C7) sits on top of 0029.
- migration 0031 (odoo_links link store, Phase 3 3A-2):
  the new single head, on top of 0030.
- migration 0032 (odoo_write_proposals, Phase 3 3C-2, B6
  confirmation pattern): the new single head, on top of 0031.

The DB is a local SQLite file with foreign keys enforced; CI's
disposable PostgreSQL exercises the same constraints through the
migration itself.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.ledger_template import CHART_OF_ACCOUNTS_TEMPLATE, seed_chart_of_accounts
from app.models import (
    Base,
    Business,
    JournalEntry,
    JournalLine,
    LedgerAccount,
)

BACKEND_DIR = Path(__file__).resolve().parent.parent

_TMP = tempfile.mkdtemp(prefix="aiba-ledger-test-")
_ENGINE = create_engine(f"sqlite:///{os.path.join(_TMP, 'ledger.db')}")


@event.listens_for(_ENGINE, "connect")
def _foreign_keys_on(dbapi_connection, _record) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


Base.metadata.create_all(
    _ENGINE,
    tables=[
        Business.__table__,
        LedgerAccount.__table__,
        JournalEntry.__table__,
        JournalLine.__table__,
    ],
)
_Session = sessionmaker(bind=_ENGINE)


@pytest.fixture()
def session():
    db = _Session()
    try:
        yield db
    finally:
        db.rollback()
        for model in (JournalLine, JournalEntry, LedgerAccount, Business):
            db.query(model).delete()
        db.commit()
        db.close()


def _business(session: Session, name: str) -> Business:
    business = Business(name=name, currency_code="EGP")
    session.add(business)
    session.flush()
    return business


def _account(session: Session, business_id: UUID, code: str = "1000") -> LedgerAccount:
    account = LedgerAccount(
        business_id=business_id,
        code=code,
        name="Cash / Bank",
        account_type="asset",
        normal_balance="debit",
        currency_policy="transaction",
    )
    session.add(account)
    session.flush()
    return account


def _entry(session: Session, business_id: UUID, **overrides) -> JournalEntry:
    values = {
        "business_id": business_id,
        "entry_number": 1,
        "entry_date": date(2026, 1, 1),
        "currency_code": "EGP",
    }
    values.update(overrides)
    entry = JournalEntry(**values)
    session.add(entry)
    session.flush()
    return entry


# --- schema shape -------------------------------------------------------


def test_tables_have_exactly_the_design_fields() -> None:
    assert [c.name for c in LedgerAccount.__table__.columns] == [
        "id", "business_id", "code", "name", "account_type",
        "normal_balance", "currency_policy", "is_active", "created_at",
    ]
    assert [c.name for c in JournalEntry.__table__.columns] == [
        "id", "business_id", "entry_number", "status", "entry_date",
        "currency_code", "source_type", "source_id", "source_event",
        "idempotency_key", "description", "created_by_subject",
        "posted_at", "reversal_of_entry_id", "created_at",
    ]
    assert [c.name for c in JournalLine.__table__.columns] == [
        "id", "business_id", "journal_entry_id", "account_id",
        "line_number", "debit_amount", "credit_amount", "currency_code",
        "source_line_id", "memo",
    ]


def test_balanced_entry_round_trip_with_decimal_amounts(session) -> None:
    business = _business(session, "Ledger A")
    cash = _account(session, business.id, "1000")
    revenue = _account(session, business.id, "4000")
    entry = _entry(session, business.id, status="posted")
    session.add_all([
        JournalLine(
            business_id=business.id, journal_entry_id=entry.id,
            account_id=cash.id, line_number=1,
            debit_amount=Decimal("100.00"), credit_amount=Decimal(0),
            currency_code="EGP",
        ),
        JournalLine(
            business_id=business.id, journal_entry_id=entry.id,
            account_id=revenue.id, line_number=2,
            debit_amount=Decimal(0), credit_amount=Decimal("100.00"),
            currency_code="EGP",
        ),
    ])
    session.flush()
    lines = session.scalars(
        select(JournalLine).where(JournalLine.journal_entry_id == entry.id)
    ).all()
    assert sum(line.debit_amount for line in lines) == Decimal("100.00")
    assert all(isinstance(line.debit_amount, Decimal) for line in lines)


# --- constraint behaviour -------------------------------------------------


def test_account_code_unique_per_business_only(session) -> None:
    a = _business(session, "Ledger A")
    b = _business(session, "Ledger B")
    _account(session, a.id, "1000")
    _account(session, b.id, "1000")  # same code, another business: fine
    session.flush()
    with pytest.raises(IntegrityError):
        _account(session, a.id, "1000")
    session.rollback()


def test_account_domains_enforced(session) -> None:
    business = _business(session, "Ledger A")
    contra = LedgerAccount(
        business_id=business.id, code="4100", name="Returns",
        account_type="contra_revenue", normal_balance="debit",
        currency_policy="transaction",
    )
    session.add(contra)
    session.flush()  # contra_revenue is a valid sixth type
    for field, value in (
        ("account_type", "contra-revenue"),
        ("normal_balance", "sideways"),
        ("currency_policy", "reporting"),
    ):
        bad = LedgerAccount(
            business_id=business.id, code="9999", name="Bad",
            account_type="asset", normal_balance="debit",
            currency_policy="transaction",
        )
        setattr(bad, field, value)
        session.add(bad)
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()


def test_entry_number_and_source_event_unique_per_business(session) -> None:
    a = _business(session, "Ledger A")
    b = _business(session, "Ledger B")
    _entry(session, a.id, entry_number=1, source_event="invoice:1",
           idempotency_key="key-1")
    _entry(session, b.id, entry_number=1, source_event="invoice:1",
           idempotency_key="key-1")  # same keys, another business: fine
    with pytest.raises(IntegrityError):
        _entry(session, a.id, entry_number=1)
    session.rollback()
    with pytest.raises(IntegrityError):
        _entry(session, a.id, entry_number=2, source_event="invoice:1")
    session.rollback()
    with pytest.raises(IntegrityError):
        _entry(session, a.id, entry_number=3, idempotency_key="key-1")
    session.rollback()


def test_entry_status_domain_enforced(session) -> None:
    business = _business(session, "Ledger A")
    for number, status in enumerate(
        ("draft", "posted", "reversed", "void"), start=1
    ):
        _entry(session, business.id, entry_number=number, status=status)
    with pytest.raises(IntegrityError):
        _entry(session, business.id, entry_number=9999, status="pending")
    session.rollback()


def test_line_must_be_exactly_one_sided_and_nonnegative(session) -> None:
    business = _business(session, "Ledger A")
    account = _account(session, business.id)
    entry = _entry(session, business.id)
    for debit, credit in (
        (Decimal(5), Decimal(5)),
        (Decimal(0), Decimal(0)),
        (Decimal(-1), Decimal(0)),
    ):
        session.add(JournalLine(
            business_id=business.id, journal_entry_id=entry.id,
            account_id=account.id, line_number=1,
            debit_amount=debit, credit_amount=credit, currency_code="EGP",
        ))
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()


def test_line_cannot_mix_businesses(session) -> None:
    a = _business(session, "Ledger A")
    b = _business(session, "Ledger B")
    account_a = _account(session, a.id)
    entry_b = _entry(session, b.id)
    session.add(JournalLine(
        business_id=b.id, journal_entry_id=entry_b.id,
        account_id=account_a.id, line_number=1,
        debit_amount=Decimal(1), credit_amount=Decimal(0),
        currency_code="EGP",
    ))
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_reversal_must_stay_in_the_same_business(session) -> None:
    a = _business(session, "Ledger A")
    b = _business(session, "Ledger B")
    original = _entry(session, a.id, entry_number=1, status="posted")
    reversal = _entry(session, a.id, entry_number=2, status="posted",
                      reversal_of_entry_id=original.id)
    assert reversal.reversal_of_entry_id == original.id
    with pytest.raises(IntegrityError):
        _entry(session, b.id, entry_number=1,
               reversal_of_entry_id=original.id)
    session.rollback()


# --- template seed --------------------------------------------------------


def test_seed_creates_exactly_the_nine_template_accounts(session) -> None:
    business = _business(session, "Ledger A")
    seeded = seed_chart_of_accounts(session, business_id=business.id)
    assert len(seeded) == 9
    by_code = {account.code: account for account in seeded}
    assert set(by_code) == {row[0] for row in CHART_OF_ACCOUNTS_TEMPLATE}
    for code, name, account_type, normal_balance in CHART_OF_ACCOUNTS_TEMPLATE:
        account = by_code[code]
        assert account.name == name
        assert account.account_type == account_type
        assert account.normal_balance == normal_balance
        assert account.currency_policy == "transaction"
        assert account.is_active is True
    # Deferred by decision: no inventory, COGS or FX accounts at all.
    assert not any(
        "مخزون" in account.name or "تكلفة البضاعة" in account.name
        for account in seeded
    )


def test_seed_is_idempotent_and_business_scoped(session) -> None:
    a = _business(session, "Ledger A")
    b = _business(session, "Ledger B")
    seed_chart_of_accounts(session, business_id=a.id)
    seed_chart_of_accounts(session, business_id=a.id)  # re-run: no duplicates
    seed_chart_of_accounts(session, business_id=b.id)
    session.commit()
    for business in (a, b):
        count = session.query(LedgerAccount).filter_by(
            business_id=business.id
        ).count()
        assert count == 9
    # A business's own edit survives a re-seed (seed never rewrites).
    account = session.scalars(
        select(LedgerAccount).where(
            LedgerAccount.business_id == a.id, LedgerAccount.code == "1000"
        )
    ).one()
    account.name = "Renamed by the business"
    original_id = account.id
    session.commit()
    seed_chart_of_accounts(session, business_id=a.id)
    session.commit()
    assert account.name == "Renamed by the business"
    assert account.id == original_id  # same row, not a re-created one


# --- migration 0028 -------------------------------------------------------
# C7 (3A-257) added migration 0030 on top of 0029; 3A-2 then moved
# the single head to 0031. The chain links below are still pinned
# (0030 on 0029, 0029 on 0028, 0028 on 0027) so the chain stays
# linear and unbranched.


def test_migration_0030_chains_on_top_of_0029() -> None:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config()
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    script = ScriptDirectory.from_config(config)
    revision = script.get_revision("0030_hr_employee_lifecycle")
    assert revision.down_revision == "0029_reorder_point_repair"
    repair = script.get_revision("0029_reorder_point_repair")
    assert repair.down_revision == "0028_ledger_schema"
    ledger = script.get_revision("0028_ledger_schema")
    assert ledger.down_revision == "0027_byok_keys"


def _offline_sql(*args: str) -> str:
    env = dict(os.environ)
    env["DATABASE_URL"] = "postgresql+psycopg://fake_user:fake_password@db.example.invalid/aiba_test"
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args, "--sql"],
        cwd=BACKEND_DIR, env=env, capture_output=True, text=True,
        timeout=120, check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_migration_0028_upgrade_and_downgrade_sql() -> None:
    upgrade_sql = _offline_sql("upgrade", "0027_byok_keys:0028_ledger_schema")
    for table in ("ledger_accounts", "journal_entries", "journal_lines"):
        assert f"CREATE TABLE {table}" in upgrade_sql
    downgrade_sql = _offline_sql("downgrade", "0028_ledger_schema:0027_byok_keys")
    for table in ("journal_lines", "journal_entries", "ledger_accounts"):
        assert f"DROP TABLE {table}" in downgrade_sql


# --- migration 0029 -------------------------------------------------------
# Live /products 500 (2026-11-30): production's schema was stuck at 0022
# and, separately, no migration ever created the products check
# constraint the model declares. Migration 0029 is the repair.
# (Its single-head assertion was superseded when 0031 landed on top;
# the chain link is still pinned here.)


def test_migration_0029_chains_on_top_of_0028() -> None:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config()
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    script = ScriptDirectory.from_config(config)
    revision = script.get_revision("0029_reorder_point_repair")
    assert revision.down_revision == "0028_ledger_schema"


# --- migration 0031 -------------------------------------------------------
# Phase 3 3A-2: the odoo_links link store. Rebased onto main 157fd882
# (#523 merged first), so 0031 chains on top of 0030, not 0029.
# (Its single-head assertion was superseded when 0032 landed on top;
# the chain link is still pinned here.)


def test_migration_0031_chains_on_top_of_0030() -> None:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config()
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    script = ScriptDirectory.from_config(config)
    revision = script.get_revision("0031_odoo_links")
    assert revision.down_revision == "0030_hr_employee_lifecycle"


def test_migration_0031_upgrade_and_downgrade_sql() -> None:
    upgrade_sql = _offline_sql("upgrade", "0030_hr_employee_lifecycle:0031_odoo_links")
    assert "CREATE TABLE odoo_links" in upgrade_sql
    downgrade_sql = _offline_sql("downgrade", "0031_odoo_links:0030_hr_employee_lifecycle")
    assert "DROP TABLE odoo_links" in downgrade_sql


# --- migration 0032 -------------------------------------------------------
# Phase 3 3C-2: the odoo_write_proposals table (B6 confirmation
# pattern). (Its single-head assertion was superseded when 0033
# landed on top; the chain link is still pinned here.)


def test_migration_0032_chains_on_top_of_0031() -> None:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config()
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    script = ScriptDirectory.from_config(config)
    revision = script.get_revision("0032_odoo_write_proposals")
    assert revision.down_revision == "0031_odoo_links"


def test_migration_0032_upgrade_and_downgrade_sql() -> None:
    upgrade_sql = _offline_sql("upgrade", "0031_odoo_links:0032_odoo_write_proposals")
    assert "CREATE TABLE odoo_write_proposals" in upgrade_sql
    downgrade_sql = _offline_sql("downgrade", "0032_odoo_write_proposals:0031_odoo_links")
    assert "DROP TABLE odoo_write_proposals" in downgrade_sql


# --- migration 0033 -------------------------------------------------------
# Wave A batch 2 BYK-022 (3A-971, manager decision #230): the
# assistant_messages.cost_basis column — which key paid for a chat
# turn. (Its single-head assertion was superseded when 0034 landed
# on top; the chain link is still pinned here. The revision id is
# 0033_assistant_cost_basis, not 0033_assistant_messages_cost_basis:
# alembic_version.version_num is VARCHAR(32) and the full name is 34
# chars — the stamp update fails with StringDataRightTruncation.)


def test_migration_0033_chains_on_top_of_0032() -> None:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config()
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    script = ScriptDirectory.from_config(config)
    revision = script.get_revision("0033_assistant_cost_basis")
    assert revision.down_revision == "0032_odoo_write_proposals"


# --- migration 0034 -------------------------------------------------------
# Wave A batch 3 DRN-017 (3A-973, manager decision #244): widen the
# two durable check constraints (same names) to admit the second
# workflow task type, audit_preparation, alongside month_end_report.
# (Its single-head assertion was superseded when 0035 landed on top;
# the chain link is still pinned here.)


def test_migration_0034_chains_on_top_of_0033() -> None:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config()
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    script = ScriptDirectory.from_config(config)
    revision = script.get_revision("0034_audit_preparation")
    assert revision.down_revision == "0033_assistant_cost_basis"


def test_migration_0034_upgrade_and_downgrade_sql() -> None:
    upgrade_sql = _offline_sql("upgrade", "0033_assistant_cost_basis:0034_audit_preparation")
    assert "ck_durable_runs_workflow" in upgrade_sql
    assert "ck_model_routing_task_type" in upgrade_sql
    assert "audit_preparation" in upgrade_sql
    downgrade_sql = _offline_sql("downgrade", "0034_audit_preparation:0033_assistant_cost_basis")
    assert "ck_durable_runs_workflow" in downgrade_sql
    assert "ck_model_routing_task_type" in downgrade_sql
    # The downgrade restores the narrow single-value lists (the
    # revision id itself still names audit_preparation in the SQL
    # header, so the absence check would be the wrong assertion).
    assert "workflow IN ('month_end_report')" in downgrade_sql
    assert "task_type IN ('month_end_report')" in downgrade_sql


def test_migration_0033_upgrade_and_downgrade_sql() -> None:
    upgrade_sql = _offline_sql("upgrade", "0032_odoo_write_proposals:0033_assistant_cost_basis")
    assert "ADD COLUMN cost_basis" in upgrade_sql
    assert "ck_assistant_messages_cost_basis" in upgrade_sql
    downgrade_sql = _offline_sql("downgrade", "0033_assistant_cost_basis:0032_odoo_write_proposals")
    assert "DROP COLUMN cost_basis" in downgrade_sql


# --- migration 0035 -------------------------------------------------------
# Wave B batch 2 LEDG-028 (manager decision #251): the period-lock
# model — ledger_period_locks (business + first day of the locked
# month, unique per business + period). Single head, on top of 0034.


def test_migration_0044_is_the_single_head_and_preserves_0043_tenant_queue_chain() -> None:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config()
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    script = ScriptDirectory.from_config(config)
    # PLAT-02 adds 0039, legacy entitlement compatibility advances to
    # 0040, WhatsApp billing extends to 0041, configurable default trial
    # plan adds 0042, tenant queue adds 0043, and isolated-demo seeding
    # advances the single linear head to 0044.
    assert script.get_heads() == ["0044_demo_default_trial_plan"]
    demo_trial = script.get_revision("0044_demo_default_trial_plan")
    assert demo_trial.down_revision == "0043_tenant_queue"
    tenant_queue = script.get_revision("0043_tenant_queue")
    assert tenant_queue.down_revision == "0042_default_trial_plan"
    default_trial = script.get_revision("0042_default_trial_plan")
    assert default_trial.down_revision == "0041_whatsapp_billing"
    whatsapp = script.get_revision("0041_whatsapp_billing")
    assert whatsapp.down_revision == "0040_legacy_core_access"
    compatibility = script.get_revision("0040_legacy_core_access")
    assert compatibility.down_revision == "0039_tenant_identity_profiles"
    identity = script.get_revision("0039_tenant_identity_profiles")
    assert identity.down_revision == "0038_platform_plan_catalog"
    # Older ledger history remains attached to the same linear chain.
    period_locks = script.get_revision("0035_period_locks")
    assert period_locks.down_revision == "0034_audit_preparation"


def test_migration_0035_upgrade_and_downgrade_sql() -> None:
    upgrade_sql = _offline_sql("upgrade", "0034_audit_preparation:0035_period_locks")
    assert "CREATE TABLE ledger_period_locks" in upgrade_sql
    assert "uq_ledger_period_locks_business_period" in upgrade_sql
    downgrade_sql = _offline_sql("downgrade", "0035_period_locks:0034_audit_preparation")
    assert "DROP TABLE ledger_period_locks" in downgrade_sql
