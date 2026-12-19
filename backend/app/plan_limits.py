"""Per-plan rate limits (D6, Phase 2).

The mechanism, NOT the commercial model: which plan a business is on
is read from a plain BusinessSetting row (``company.plan``), and the
per-minute limit for a surface is resolved in one place so API and MCP
share it. The NUMBERS are the owner's (decision point 3, F3) — until
the owner sets them, every plan resolves to the CURRENT flat defaults,
so behaviour on existing businesses is byte-identical to before D6.

Resolution order for one (business, scope) — first hit wins:

1. Explicit Platform Admin tenant limit override.
2. Environment override ``RATE_LIMIT_<scope>_PER_MINUTE`` — the
   operator's runtime brake.
3. A current assigned plan. An active assignment uses its published
   plan limit; a paused, expired, or not-yet-effective assignment
   falls back to the caller's safe default and cannot be bypassed by
   a legacy owner setting.
4. Legacy owner-managed BusinessSetting exception only when no
   current platform plan assignment governs the tenant.
5. The legacy plan table, then the caller's flat default.

A resolved limit of 0 or less disables that surface's limiter
(the pre-D6 convention). Plans come from D2's cost tiers
(``durable_policies.CENTS_PER_STEP``: standard / premium) — the
names are reused, not invented. The premium row deliberately holds
the SAME provisional numbers as standard today: premium multipliers
are decision point 3 and are set in this table, and only here, when
the owner decides them — no code change, no redeploy of the callers.

This module only READS settings; it never writes them. Limits are
enforced by the existing in-process fixed-window counters
(``app.rate_limit``); the per-instance ceiling caveat in that
module's docstring still applies.
"""
from __future__ import annotations

import os
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import BusinessSetting
from app.platform_plan_resolution import (
    active_plan_assignment,
    assigned_plan_limit,
    current_plan_assignment,
    tenant_limit_override,
)

# Configuration key (a BusinessSetting row, per business).
COMPANY_PLAN_KEY = "company.plan"

PLANS = ("standard", "premium")
DEFAULT_PLAN = "standard"

# Per-plan per-minute limits. Every number below is the CURRENT flat
# default for that surface — the pre-D6 behaviour, preserved exactly
# until the owner sets plan numbers (decision point 3):
# - ASSISTANT_CHAT / ASSISTANT_EXECUTION: 60 (assistant_api.py).
# - CSV_IMPORT: 20 (extended_import_export_api.py).
# - MCP_TOOLS: 120 (mcp_server._DEFAULT_RATE_PER_MINUTE).
# Premium holds the same provisional numbers: its multipliers are
# the owner's decision, set here when they land.
PLAN_RATE_LIMITS: dict[str, dict[str, int]] = {
    "standard": {
        "ASSISTANT_CHAT": 60,
        "ASSISTANT_EXECUTION": 60,
        "CSV_IMPORT": 20,
        "MCP_TOOLS": 120,
    },
    "premium": {
        "ASSISTANT_CHAT": 60,
        "ASSISTANT_EXECUTION": 60,
        "CSV_IMPORT": 20,
        "MCP_TOOLS": 120,
    },
}


def rate_limit_exception_key(scope: str) -> str:
    """The BusinessSetting key carrying a per-business limit
    exception for one scope, e.g. ``rate_limit.ASSISTANT_CHAT.per_minute``."""
    return f"rate_limit.{scope}.per_minute"


def _setting(session: Session, *, business_id: UUID, key: str) -> str | None:
    return session.scalar(
        select(BusinessSetting.setting_value).where(
            BusinessSetting.business_id == business_id,
            BusinessSetting.setting_key == key,
        )
    )


def company_plan(session: Session, *, business_id: UUID) -> str:
    """The business's plan. DEFAULT ``standard``: an unset or
    unparsable stored value falls back to ``standard``, so a bad row
    can never widen a business's allowance."""
    raw = (_setting(session, business_id=business_id, key=COMPANY_PLAN_KEY) or "")
    value = raw.strip().lower()
    return value if value in PLANS else DEFAULT_PLAN


def _limit_from_env(scope: str) -> int | None:
    raw = os.getenv(f"RATE_LIMIT_{scope}_PER_MINUTE")
    if raw is None:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def resolve_rate_limit(
    session: Session | None,
    *,
    business_id: UUID | None,
    scope: str,
    default_limit: int,
) -> int:
    """Resolve the per-minute limit for one (business, scope).

    ``session``/``business_id`` may both be None (surfaces with no
    business context, e.g. business creation): then only the env
    override and the flat default apply. A limit of 0 or less means
    "disabled" — the caller checks that, like the pre-D6 limiter.
    """
    if session is not None and business_id is not None:
        platform_override = tenant_limit_override(
            session, business_id=business_id, limit_key=scope
        )
        if platform_override is not None:
            return platform_override
        env_limit = _limit_from_env(scope)
        if env_limit is not None:
            return env_limit
        assignment = current_plan_assignment(session, business_id=business_id)
        if assignment is not None:
            active = active_plan_assignment(session, business_id=business_id)
            if active is None:
                # A current but inactive/future assignment still governs
                # this tenant; never fall through to an owner-set legacy
                # exception that could disable or widen the safe limit.
                return default_limit
            planned = assigned_plan_limit(
                session, business_id=business_id, limit_key=scope
            )
            # An active assigned plan with no value for a scope uses
            # the caller's safe default, not a legacy owner exception.
            return planned if planned is not None else default_limit
        raw_exception = _setting(
            session, business_id=business_id,
            key=rate_limit_exception_key(scope),
        )
        if raw_exception is not None:
            try:
                return int(raw_exception.strip())
            except ValueError:
                pass
        plan = company_plan(session, business_id=business_id)
        planned = PLAN_RATE_LIMITS.get(plan, {}).get(scope)
        if planned is not None:
            return planned
        return default_limit
    env_limit = _limit_from_env(scope)
    if env_limit is not None:
        return env_limit
    return default_limit
