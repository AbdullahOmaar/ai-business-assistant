"""General per-feature activation switches (C7, 3A-257).

Owner decision 2026-11-30 ~02:36 EET (mid-C7-build, binding): the
whole product is tiered by company size — a small company sees the
basics only, and every additional feature carries its OWN activation
switch. This module is that general mechanism, built for C7 decision
7 (HR as a per-business switch, default OFF) as its first consumer —
not as a bespoke hr-only module.

The mechanism:

- A feature REGISTRY (below) names each feature and its default for
  every company-size tier. Registering a feature here is a reviewed
  code change; inventing defaults for a feature is a product
  decision, never a runtime toggle.
- The company-size tier is itself a per-business BusinessSetting
  (``company.size_tier``: small | medium | large), DEFAULT ``small``;
  an unset or unparsable stored value falls back to ``small``.
- Resolution (``is_feature_enabled``): the per-business override —
  the BusinessSetting ``<feature>.enabled``, written through the
  existing generic owner-only PUT /settings/{key} endpoint, exactly
  like the older switches — WINS when present; otherwise the
  registry default for the business's size tier applies.

Registered features and their CURRENT defaults:

- ``hr`` — the C7 employee lifecycle (attendance / leave / shifts).
  OFF at every tier (C7 decision 7: an additional feature, activated
  per business). This is the registry's first consumer: all HR
  gating goes through the resolver, and nothing outside this module
  reads an ``hr.enabled`` row directly.
- ``ledger`` / ``byok`` / ``durable_engine`` — registered with their
  current defaults (OFF at every tier) for documentation
  completeness ONLY. Their existing settings modules
  (``ledger_settings``, ``byok_settings``, ``durable_settings``)
  remain the live resolvers for those features and are deliberately
  NOT refactored onto this module (zero regression risk); converging
  them is the D7 continuation point.
- ``mcp`` — the D4 MCP server (read-only tools over the Odoo
  connector). OFF at every tier; all MCP gating goes through the
  resolver, like ``hr``.

This module only READS settings; it never writes them.
"""
from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import BusinessSetting

# Configuration keys (BusinessSetting rows, per business).
COMPANY_SIZE_TIER_KEY = "company.size_tier"

SIZE_TIERS = ("small", "medium", "large")
DEFAULT_SIZE_TIER = "small"

# The feature registry: feature key -> {size tier: default enabled}.
# Every default below is a recorded decision, not a guess:
# - hr: C7 decision 7 (2026-11-30) — additional feature, OFF.
# - ledger: C1 (2026-11-29) — opt-in advanced feature, OFF.
# - byok: D5 (2026-11-29) — activation owner-reserved, OFF.
# - durable_engine: D2 (2026-11-29) — activation owner-reserved, OFF.
# - mcp: D4 (2026-11-30) — additional feature, OFF.
FEATURE_DEFAULTS: dict[str, dict[str, bool]] = {
    "hr": {"small": False, "medium": False, "large": False},
    "ledger": {"small": False, "medium": False, "large": False},
    "byok": {"small": False, "medium": False, "large": False},
    "durable_engine": {"small": False, "medium": False, "large": False},
    "mcp": {"small": False, "medium": False, "large": False},
}

_TRUE_VALUES = ("true", "1", "yes", "on")
_FALSE_VALUES = ("false", "0", "no", "off")


def _setting(session: Session, *, business_id: UUID, key: str) -> str | None:
    return session.scalar(
        select(BusinessSetting.setting_value).where(
            BusinessSetting.business_id == business_id,
            BusinessSetting.setting_key == key,
        )
    )


def feature_override_key(feature_key: str) -> str:
    """The BusinessSetting key carrying a feature's per-business
    override — the same ``<feature>.enabled`` shape the older
    switches (ledger/byok/durable_engine/transport) already use."""
    return f"{feature_key}.enabled"


def company_size_tier(session: Session, *, business_id: UUID) -> str:
    """The business's company-size tier. DEFAULT ``small``: an unset
    or unparsable stored value falls back to ``small`` (basics only),
    so a bad row can never widen a company's surface."""
    raw = (_setting(session, business_id=business_id, key=COMPANY_SIZE_TIER_KEY) or "")
    value = raw.strip().lower()
    return value if value in SIZE_TIERS else DEFAULT_SIZE_TIER


def is_feature_enabled(session: Session, *, business_id: UUID, feature_key: str) -> bool:
    """Resolve one feature for one business.

    The per-business override (``<feature>.enabled``) wins when it
    holds a parseable boolean; otherwise the registry default for
    the business's size tier applies. An unregistered feature key is
    a programming error and raises — a silent default here could
    either hide a paid feature or expose an unfinished one.
    """
    if feature_key not in FEATURE_DEFAULTS:
        raise ValueError(f"Unregistered feature key: {feature_key!r}")
    raw = _setting(session, business_id=business_id, key=feature_override_key(feature_key))
    if raw is not None:
        value = raw.strip().lower()
        if value in _TRUE_VALUES:
            return True
        if value in _FALSE_VALUES:
            return False
    tier = company_size_tier(session, business_id=business_id)
    return FEATURE_DEFAULTS[feature_key][tier]
