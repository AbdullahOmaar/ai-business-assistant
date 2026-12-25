"""Seed one published 14-day default trial plan for isolated Demo Preview only.

Revision ID: 0044_demo_default_trial_plan
Revises: 0043_tenant_queue

Production and generic Preview deployments deliberately do not seed a plan.
The isolated Demo Preview build must pass the same exact Neon database
allowlist used by apply_migrations.py before this migration writes anything.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from uuid import NAMESPACE_URL, uuid5

import sqlalchemy as sa
from alembic import op
from sqlalchemy.engine import make_url

revision = "0044_demo_default_trial_plan"
down_revision = "0043_tenant_queue"
branch_labels = None
depends_on = None

_PLAN_ID = uuid5(NAMESPACE_URL, "aiba:isolated-demo:default-trial:v1")
_PLAN_KEY = "aiba-demo-trial"
_TRIAL_DAYS = 14

_FEATURE_KEYS = (
    "hr", "ledger", "byok", "durable_engine", "transport", "mcp",
    "invoices", "inventory", "accounting", "catalog",
)
_LIMITS = {
    "ASSISTANT_CHAT": 60,
    "ASSISTANT_EXECUTION": 60,
    "CSV_IMPORT": 20,
    "MCP_TOOLS": 120,
    "whatsapp.trial_days": 14,
    "whatsapp.service.basic.monthly": 300,
    "whatsapp.service.growth.monthly": 1_000,
    "whatsapp.service.pro.monthly": 2_000,
    "whatsapp.offer.basic.monthly": 10,
    "whatsapp.offer.growth.monthly": 30,
    "whatsapp.offer.pro.monthly": 60,
    "whatsapp.topup.messages": 100,
    "whatsapp.topup.egp_minor": 49_000,
    "whatsapp.topup.sar_minor": 3_000,
}


def _is_exact_isolated_demo_preview(env: dict[str, str]) -> bool:
    if (
        env.get("VERCEL_ENV") != "preview"
        or env.get("AIBA_DEPLOYMENT_MODE", "").strip().lower() != "demo"
        or env.get("AIBA_DEMO_MIGRATIONS_ENABLED", "").strip().lower() != "true"
    ):
        return False

    raw_url = env.get("DATABASE_URL", "").strip()
    expected_host = env.get("AIBA_DEMO_DATABASE_HOST", "").strip().lower().rstrip(".")
    expected_name = env.get("AIBA_DEMO_DATABASE_NAME", "").strip()
    if not raw_url or not expected_host or not expected_name:
        return False
    try:
        url = make_url(raw_url)
    except Exception:
        return False
    host = (url.host or "").lower().rstrip(".")
    return (
        url.get_backend_name() == "postgresql"
        and url.get_driver_name() in {"psycopg", "psycopg2"}
        and host.endswith(".neon.tech")
        and host == expected_host
        and (url.database or "").lstrip("/") == expected_name
        and expected_name.lower() not in {"postgres", "template0", "template1"}
    )


def _uuid_for_bind(bind, value):
    """Match reflected UUID columns on PostgreSQL and SQLite test databases."""
    if bind.dialect.name == "sqlite":
        return value.hex
    return value


def _seed_default_trial_plan(bind) -> None:
    plan_id = _uuid_for_bind(bind, _PLAN_ID)
    plans = sa.Table("platform_plans", sa.MetaData(), autoload_with=bind)
    features = sa.Table("platform_plan_features", sa.MetaData(), autoload_with=bind)
    limits = sa.Table("platform_plan_limits", sa.MetaData(), autoload_with=bind)

    existing_default = bind.execute(
        sa.select(plans.c.id, plans.c.status).where(plans.c.is_default_trial.is_(True))
    ).first()
    if existing_default is not None:
        if existing_default.status != "published":
            raise RuntimeError(
                "Demo Preview has a default trial plan selected, but it is not published; refusing to replace it."
            )
        return

    existing_seed = bind.execute(
        sa.select(plans.c.id, plans.c.status).where(
            plans.c.plan_key == _PLAN_KEY, plans.c.version == 1
        )
    ).first()
    if existing_seed is not None:
        if existing_seed.id != plan_id or existing_seed.status != "published":
            raise RuntimeError(
                "Reserved Demo Preview trial plan key already exists with unexpected contents."
            )
        bind.execute(
            plans.update().where(plans.c.id == plan_id).values(is_default_trial=True)
        )
        return

    now = datetime.now(timezone.utc)
    bind.execute(plans.insert().values(
        id=plan_id,
        plan_key=_PLAN_KEY,
        version=1,
        name_ar="الخطة التجريبية الافتراضية",
        name_en="Default Demo Trial",
        status="published",
        is_default_trial=True,
        price_amount=None,
        currency_code=None,
        created_by_subject="system:isolated-demo-seed",
        updated_by_subject="system:isolated-demo-seed",
        published_at=now,
        created_at=now,
        updated_at=now,
    ))
    bind.execute(features.insert(), [
        {
            "id": _uuid_for_bind(bind, uuid5(NAMESPACE_URL, f"aiba:isolated-demo:default-trial:feature:{key}")),
            "plan_id": plan_id,
            "feature_key": key,
            "enabled": False,
        }
        for key in _FEATURE_KEYS
    ])
    bind.execute(limits.insert(), [
        {
            "id": _uuid_for_bind(bind, uuid5(NAMESPACE_URL, f"aiba:isolated-demo:default-trial:limit:{key}")),
            "plan_id": plan_id,
            "limit_key": key,
            "limit_value": value,
        }
        for key, value in _LIMITS.items()
    ])


def upgrade() -> None:
    env = dict(os.environ)
    if not _is_exact_isolated_demo_preview(env):
        return
    _seed_default_trial_plan(op.get_bind())


def downgrade() -> None:
    # Never delete a published/default plan or tenant assignment automatically.
    pass
