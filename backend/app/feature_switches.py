"""General per-feature activation switches (C7, 3A-257; generalized in D7).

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
- Resolution (``is_feature_enabled``): operator kill switch first,
  then an explicit Platform Admin tenant override, then the active
  published plan entitlement. Legacy owner-managed BusinessSetting
  overrides remain available only to migration-grandfathered tenants
  without a current plan assignment; new tenants cannot self-enable
  paid core modules through generic settings.
- Kill switch (D7): the operator env var ``FEATURE_<KEY>_KILL``
  (e.g. ``FEATURE_HR_KILL=1``) forces a feature OFF for EVERY
  business, beating the tier default AND the per-business override.
  It is the emergency brake — a broken feature stops in a minute
  with no deploy and no row edits — and it is read at call time, so
  setting or clearing it takes effect on the next request. The
  ``killed`` bit is reported by ``feature_states`` so the UI can say
  so instead of silently showing a dead switch.

D7 convergence (2026-11-30): the four legacy switches
(``ledger`` / ``byok`` / ``durable_engine`` / ``transport``) now
resolve THROUGH this registry — their settings modules
(``ledger_settings``, ``byok_settings``, ``durable_settings``,
``transport_settings``) are thin wrappers that keep their public
function names, so no caller changes. The convergence is
behavior-preserving on every input because every tier default for
those four is OFF: the legacy "explicit true only" rule and the
registry rule agree on override true / false / garbage / absent.
The one deliberate difference is the kill switch, which now beats
a per-business ``true`` for those four too — that is the point of
a kill switch, and it is called out in the D7 PR body.

Deliberately NOT in the registry:

- ``odoo.link`` — the Odoo connector gate. It is a connection
  credential gate keyed ``odoo.link`` (not ``<feature>.enabled``),
  with its own per-capability write keys (``odoo.write.*``) as
  separate gates; folding it into the flag registry would create
  a second key for the same concept. It stays in ``odoo_settings``.
- The WhatsApp channel switch — keyed ``whatsapp.channel_enabled``
  and owned by the linking flow (``whatsapp_linking.py``); same
  reason as ``odoo.link``.

Registered features and their CURRENT defaults:

- ``hr`` — the C7 employee lifecycle (attendance / leave / shifts).
  OFF at every tier (C7 decision 7: an additional feature, activated
  per business). All HR gating goes through the resolver, and
  nothing outside this module reads an ``hr.enabled`` row directly.
- ``ledger`` — the C1 double-entry ledger. OFF at every tier (C1:
  opt-in advanced feature). Resolves through the registry since D7.
- ``byok`` — customer provider keys. OFF at every tier (D5:
  activation owner-reserved). Resolves through the registry since D7.
- ``durable_engine`` — the D2 durable assistant engine. OFF at
  every tier (activation owner-reserved). Resolves through the
  registry since D7.
- ``transport`` — the Shouna transport/delivery capability. OFF at
  every tier (3A-920: opt-in). Resolves through the registry since D7.
- ``mcp`` — the D4 MCP server (read-only tools over the Odoo
  connector). OFF at every tier; all MCP gating goes through the
  resolver, like ``hr``.

This module only READS settings; it never writes them.
"""
from __future__ import annotations

import os
from uuid import UUID

from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from app.models import Business, BusinessSetting
from app.platform_plan_resolution import (
    assigned_plan_feature,
    current_plan_assignment,
    tenant_feature_override,
)

# Configuration keys (BusinessSetting rows, per business).
COMPANY_SIZE_TIER_KEY = "company.size_tier"

# These core modules were already released before plan entitlements existed.
# Only workspaces explicitly marked by migration 0040 may continue using the
# legacy owner-managed BusinessSetting fallback.
LEGACY_CORE_FEATURE_KEYS = frozenset({"invoices", "inventory", "accounting", "catalog"})
LEGACY_CORE_SETTING_KEYS = frozenset(
    f"{key}.enabled" for key in LEGACY_CORE_FEATURE_KEYS
)


def _legacy_core_marker_column_available(session: Session) -> bool:
    cache_key = "_aiba_legacy_core_marker_column_available"
    if cache_key not in session.info:
        columns = {
            column["name"]
            for column in inspect(session.connection()).get_columns("businesses")
        }
        session.info[cache_key] = "legacy_core_access" in columns
    return bool(session.info[cache_key])


def legacy_core_access_enabled(session: Session, *, business_id: UUID) -> bool:
    """Whether this workspace was grandfathered by migration 0040.

    The release migration must install this marker before the new resolver
    is deployed. If the column is absent, fail closed rather than treating
    an unclassified tenant as grandfathered.
    """
    if not _legacy_core_marker_column_available(session):
        return False
    value = session.scalar(
        select(Business.legacy_core_access).where(Business.id == business_id)
    )
    return bool(value)


def legacy_core_settings_writable(session: Session, *, business_id: UUID) -> bool:
    """Only unassigned, migration-grandfathered workspaces may edit legacy grants."""
    return (
        legacy_core_access_enabled(session, business_id=business_id)
        and current_plan_assignment(session, business_id=business_id) is None
    )

SIZE_TIERS = ("small", "medium", "large")
DEFAULT_SIZE_TIER = "small"

# The feature registry: feature key -> {size tier: default enabled}.
# Every default below is a recorded decision, not a guess:
# - hr: C7 decision 7 (2026-11-30) — additional feature, OFF.
# - ledger: C1 (2026-11-29) — opt-in advanced feature, OFF.
# - byok: D5 (2026-11-29) — activation owner-reserved, OFF.
# - durable_engine: D2 (2026-11-29) — activation owner-reserved, OFF.
# - transport: 3A-920 (2026-11-27) — opt-in capability, OFF.
# - mcp: D4 (2026-11-30) — additional feature, OFF.
FEATURE_DEFAULTS: dict[str, dict[str, bool]] = {
    "hr": {"small": False, "medium": False, "large": False},
    "ledger": {"small": False, "medium": False, "large": False},
    "byok": {"small": False, "medium": False, "large": False},
    "durable_engine": {"small": False, "medium": False, "large": False},
    "transport": {"small": False, "medium": False, "large": False},
    "mcp": {"small": False, "medium": False, "large": False},
    # These modules are explicitly managed and remain OFF until a tenant
    # setting or a published assigned plan grants access. Existing core
    # operations that are not behind these module guards remain unchanged.
    "invoices": {"small": False, "medium": False, "large": False},
    "inventory": {"small": False, "medium": False, "large": False},
    "accounting": {"small": False, "medium": False, "large": False},
    "catalog": {"small": False, "medium": False, "large": False},
}

# Display labels for the designed refusal (``require_feature``): the
# exact wording each surface already used stays pinned — HR's
# "HR is disabled for this business." is the template's first case.
FEATURE_LABELS: dict[str, str] = {
    "hr": "HR",
    "ledger": "Ledger",
    "byok": "BYOK",
    "durable_engine": "Durable engine",
    "transport": "Transport",
    "mcp": "MCP",
    "invoices": "Invoices",
    "inventory": "Inventory",
    "accounting": "Accounting",
    "catalog": "Product catalog",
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


def _kill_env_name(feature_key: str) -> str:
    """The operator kill-switch env var for one feature, e.g.
    ``FEATURE_HR_KILL`` — the same env-override convention as the
    rate-limit brakes (``RATE_LIMIT_<scope>_PER_MINUTE``)."""
    return f"FEATURE_{feature_key.upper()}_KILL"


def is_feature_killed(feature_key: str) -> bool:
    """Whether the operator kill switch is set for one feature.

    Read at call time (no caching), so setting or clearing the env
    var takes effect on the next request. An unregistered feature
    key is a programming error and raises — same as the resolver.
    """
    if feature_key not in FEATURE_DEFAULTS:
        raise ValueError(f"Unregistered feature key: {feature_key!r}")
    raw = os.getenv(_kill_env_name(feature_key), "")
    return raw.strip().lower() in _TRUE_VALUES


def company_size_tier(session: Session, *, business_id: UUID) -> str:
    """The business's company-size tier. DEFAULT ``small``: an unset
    or unparsable stored value falls back to ``small`` (basics only),
    so a bad row can never widen a company's surface."""
    raw = (_setting(session, business_id=business_id, key=COMPANY_SIZE_TIER_KEY) or "")
    value = raw.strip().lower()
    return value if value in SIZE_TIERS else DEFAULT_SIZE_TIER


def is_feature_enabled(session: Session, *, business_id: UUID, feature_key: str) -> bool:
    """Resolve one feature for one business.

    Order: operator kill switch; explicit Platform Admin tenant
    override; active published plan entitlement; migration-marked
    legacy owner setting only for a grandfathered tenant with no current
    assignment; then registry default for the business's size tier.
    New tenants cannot self-enable core modules by writing legacy keys.
    An unregistered feature key is
    a programming error and raises — a silent default here could
    either hide a paid feature or expose an unfinished one.
    """
    if feature_key not in FEATURE_DEFAULTS:
        raise ValueError(f"Unregistered feature key: {feature_key!r}")
    if is_feature_killed(feature_key):
        return False
    # Inventory is an extension of the product catalogue, never a standalone
    # product master. A plan/override cannot expose stock operations when the
    # tenant has no catalogue entitlement.
    if feature_key == "inventory" and not is_feature_enabled(
        session, business_id=business_id, feature_key="catalog"
    ):
        return False
    # Only an explicit Platform Admin override may supersede the plan.
    platform_override = tenant_feature_override(
        session, business_id=business_id, feature_key=feature_key
    )
    if platform_override is not None:
        return platform_override
    # A current assignment (including paused/expired) governs the tenant.
    # The plan must be checked before legacy owner settings so an owner
    # cannot grant themselves a feature excluded by the assigned plan.
    assigned = assigned_plan_feature(
        session, business_id=business_id, feature_key=feature_key
    )
    if assigned is not None:
        return assigned
    # Preserve legacy owner settings for pre-rollout workspaces only.
    # New tenants receive marker=False from migration 0040 and cannot
    # self-enable these core modules through generic BusinessSettings.
    may_use_legacy_setting = (
        feature_key not in LEGACY_CORE_FEATURE_KEYS
        or legacy_core_access_enabled(session, business_id=business_id)
    )
    raw = (
        _setting(session, business_id=business_id, key=feature_override_key(feature_key))
        if may_use_legacy_setting
        else None
    )
    # Backward compatibility: before catalog became its own entitlement,
    # grandfathered tenants used inventory.enabled to unlock product CRUD.
    # Keep that grant for legacy tenants only; new tenants cannot self-grant
    # catalog through either legacy setting.
    if raw is None and feature_key == "catalog" and may_use_legacy_setting:
        raw = _setting(session, business_id=business_id, key="inventory.enabled")
    if raw is not None:
        value = raw.strip().lower()
        if value in _TRUE_VALUES:
            return True
        if value in _FALSE_VALUES:
            return False
    tier = company_size_tier(session, business_id=business_id)
    return FEATURE_DEFAULTS[feature_key][tier]


def feature_states(session: Session, *, business_id: UUID) -> dict[str, dict[str, bool]]:
    """The resolved state of every registered feature for one
    business — the single answer the UI reads (``GET .../features``)
    instead of re-implementing the resolver from raw setting rows.
    ``killed`` is reported alongside ``enabled`` so a dead switch
    can be explained, not silently shown as off."""
    return {
        key: {
            "enabled": is_feature_enabled(session, business_id=business_id, feature_key=key),
            "killed": is_feature_killed(key),
        }
        for key in FEATURE_DEFAULTS
    }


def feature_disabled_detail(feature_key: str) -> str:
    """The canonical designed-refusal detail for a disabled feature
    — one wording per feature, shared by every surface that refuses
    it, so the UI can render the «coming soon» state from the
    message instead of matching substrings."""
    if feature_key not in FEATURE_DEFAULTS:
        raise ValueError(f"Unregistered feature key: {feature_key!r}")
    return f"{FEATURE_LABELS[feature_key]} is disabled for this business."


def require_feature(session: Session, *, business_id: UUID, feature_key: str) -> None:
    """The shared activation gate for HTTP surfaces: refuse with the
    designed 422 while the feature is off for the business. Runs
    AFTER authorization — a non-member still gets the plain 403
    first, exactly like the C7 HR gate this generalizes.

    FastAPI is imported LAZILY here, never at module level: this
    module is imported inside the deterministic workflow sandbox
    (``durable_engine`` → ``services`` → ``ledger_posting`` →
    ``ledger_settings`` → here), and importing FastAPI there pulls in
    ``random.SystemRandom()`` at import time, which the sandbox
    forbids — a module-level import fails every durable run. The
    gate itself only ever runs on HTTP surfaces, never inside a
    workflow, so the lazy import is never executed in the sandbox.
    """
    if not is_feature_enabled(session, business_id=business_id, feature_key=feature_key):
        from fastapi import HTTPException

        raise HTTPException(status_code=422, detail=feature_disabled_detail(feature_key))
