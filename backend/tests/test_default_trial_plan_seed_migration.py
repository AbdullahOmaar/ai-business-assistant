"""Tests for the guarded, idempotent isolated-demo trial-plan seed."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import sqlalchemy as sa

MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "versions"
    / "0044_demo_default_trial_plan.py"
)


def _module():
    spec = importlib.util.spec_from_file_location("aiba_0044_demo_default_trial_plan", MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _database():
    engine = sa.create_engine("sqlite+pysqlite://")
    metadata = sa.MetaData()
    sa.Table(
        "platform_plans", metadata,
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("plan_key", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("name_ar", sa.String(120), nullable=False),
        sa.Column("name_en", sa.String(120), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("is_default_trial", sa.Boolean(), nullable=False),
        sa.Column("price_amount", sa.Numeric(12, 2)),
        sa.Column("currency_code", sa.String(3)),
        sa.Column("created_by_subject", sa.String(128), nullable=False),
        sa.Column("updated_by_subject", sa.String(128), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("plan_key", "version"),
    )
    sa.Table(
        "platform_plan_features", metadata,
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column("feature_key", sa.String(80), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("plan_id", "feature_key"),
    )
    sa.Table(
        "platform_plan_limits", metadata,
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column("limit_key", sa.String(80), nullable=False),
        sa.Column("limit_value", sa.Integer(), nullable=False),
        sa.UniqueConstraint("plan_id", "limit_key"),
    )
    metadata.create_all(engine)
    return engine


def _demo_env(**overrides):
    env = {
        "VERCEL_ENV": "preview",
        "AIBA_DEPLOYMENT_MODE": "demo",
        "AIBA_DEMO_MIGRATIONS_ENABLED": "true",
        "DATABASE_URL": "postgresql+psycopg://fake_demo:fake_password@demo-db.example.invalid.neon.tech/aiba_demo",
        "AIBA_DEMO_DATABASE_HOST": "demo-db.example.invalid.neon.tech",
        "AIBA_DEMO_DATABASE_NAME": "aiba_demo",
    }
    env.update(overrides)
    return env


def test_demo_seed_requires_exact_isolated_neon_preview_target():
    module = _module()
    assert module._is_exact_isolated_demo_preview(_demo_env()) is True
    assert module._is_exact_isolated_demo_preview(_demo_env(VERCEL_ENV="production")) is False
    assert module._is_exact_isolated_demo_preview(_demo_env(AIBA_DEPLOYMENT_MODE="production")) is False
    assert module._is_exact_isolated_demo_preview(_demo_env(AIBA_DEMO_MIGRATIONS_ENABLED="false")) is False
    assert module._is_exact_isolated_demo_preview(_demo_env(
        DATABASE_URL="postgresql+psycopg://fake_demo:fake_password@production-db.example.invalid.neon.tech/aiba_demo"
    )) is False
    assert module._is_exact_isolated_demo_preview(_demo_env(
        DATABASE_URL="postgresql+psycopg://fake_demo:fake_password@demo-db.example.invalid/production"
    )) is False
    assert module._is_exact_isolated_demo_preview(_demo_env(
        DATABASE_URL="postgresql+psycopg://fake_demo:fake_password@db.example.invalid/aiba_demo"
    )) is False


def test_seed_publishes_one_dynamic_14_day_default_plan_idempotently():
    module = _module()
    engine = _database()
    try:
        with engine.begin() as connection:
            module._seed_default_trial_plan(connection)
        with engine.begin() as connection:
            module._seed_default_trial_plan(connection)

        with engine.connect() as connection:
            plans = sa.Table("platform_plans", sa.MetaData(), autoload_with=connection)
            features = sa.Table("platform_plan_features", sa.MetaData(), autoload_with=connection)
            limits = sa.Table("platform_plan_limits", sa.MetaData(), autoload_with=connection)
            rows = connection.execute(sa.select(plans)).mappings().all()
            assert len(rows) == 1
            plan = rows[0]
            assert plan["status"] == "published"
            assert plan["is_default_trial"] is True
            plan_id = plan["id"]
            assert connection.scalar(sa.select(limits.c.limit_value).where(
                limits.c.plan_id == plan_id,
                limits.c.limit_key == "whatsapp.trial_days",
            )) == 14
            assert connection.scalar(sa.select(limits.c.limit_value).where(
                limits.c.plan_id == plan_id,
                limits.c.limit_key == "whatsapp.service.basic.monthly",
            )) == 300
            assert connection.scalar(sa.select(limits.c.limit_value).where(
                limits.c.plan_id == plan_id,
                limits.c.limit_key == "whatsapp.offer.pro.monthly",
            )) == 60
            assert connection.scalar(sa.select(sa.func.count()).select_from(features).where(
                features.c.plan_id == plan_id
            )) == len(module._FEATURE_KEYS)
    finally:
        engine.dispose()


def test_existing_published_default_plan_is_preserved():
    module = _module()
    engine = _database()
    try:
        with engine.begin() as connection:
            plans = sa.Table("platform_plans", sa.MetaData(), autoload_with=connection)
            from datetime import datetime, timezone
            from uuid import uuid4
            now = datetime.now(timezone.utc)
            connection.execute(plans.insert().values(
                id=uuid4(), plan_key="owner-selected", version=1,
                name_ar="خطة مختارة", name_en="Owner Selected",
                status="published", is_default_trial=True,
                price_amount=None, currency_code=None,
                created_by_subject="owner", updated_by_subject="owner",
                published_at=now, created_at=now, updated_at=now,
            ))
            module._seed_default_trial_plan(connection)
            assert connection.scalar(sa.select(sa.func.count()).select_from(plans)) == 1
    finally:
        engine.dispose()
