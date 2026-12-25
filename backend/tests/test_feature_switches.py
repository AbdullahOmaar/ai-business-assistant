"""General feature switches (the owner's size-tier decision,
2026-11-30; built with C7, 3A-257): registry + resolver tests.

Covered: the size tier defaults to small and falls back to small on
an unparsable value; registered features default OFF at every tier;
legacy core-module settings are honored only for migration-grandfathered
tenants, while new tenants cannot self-enable invoices/inventory/accounting/catalog;
an unregistered feature key is a programming error (ValueError).
"""
from __future__ import annotations

import uuid

import pytest

pytestmark = pytest.mark.new_tenant
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.byok_settings import byok_enabled
from app.durable_settings import durable_engine_enabled
from app.feature_switches import (
    FEATURE_DEFAULTS,
    company_size_tier,
    feature_disabled_detail,
    feature_override_key,
    feature_states,
    is_feature_enabled,
    is_feature_killed,
    require_feature,
)
from app.ledger_settings import ledger_enabled
from app.models import Base, Business, BusinessSetting
from app.transport_settings import transport_enabled


@pytest.fixture()
def session():
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        yield db


def _business(session) -> uuid.UUID:
    business = Business(name="Switch Test", currency_code="EGP")
    session.add(business)
    session.commit()
    return business.id


def _set(session, business_id: uuid.UUID, key: str, value: str) -> None:
    existing = session.scalar(
        select(BusinessSetting).where(
            BusinessSetting.business_id == business_id,
            BusinessSetting.setting_key == key,
        )
    )
    if existing is None:
        session.add(BusinessSetting(
            business_id=business_id, setting_key=key, setting_value=value
        ))
    else:
        existing.setting_value = value
    session.commit()


def test_size_tier_defaults_to_small(session):
    business_id = _business(session)
    assert company_size_tier(session, business_id=business_id) == "small"


def test_size_tier_reads_the_setting_and_falls_back_on_garbage(session):
    business_id = _business(session)
    _set(session, business_id, "company.size_tier", "medium")
    assert company_size_tier(session, business_id=business_id) == "medium"
    other_id = _business(session)
    _set(session, other_id, "company.size_tier", "enormous")
    assert company_size_tier(session, business_id=other_id) == "small"


def test_hr_is_off_at_every_tier_by_default(session):
    for tier in ("small", "medium", "large"):
        business_id = _business(session)
        if tier != "small":
            _set(session, business_id, "company.size_tier", tier)
        assert is_feature_enabled(
            session, business_id=business_id, feature_key="hr"
        ) is False


def test_registered_existing_features_keep_their_current_defaults(session):
    # Documentation-completeness registration only (D7 continues
    # here): ledger / byok / durable_engine stay OFF at every tier,
    # exactly as their own settings modules resolve today. D4 added
    # "mcp" (OFF at every tier, gated through the resolver). D7
    # registers "transport" the same way (OFF at every tier, 3A-920).
    assert set(FEATURE_DEFAULTS) == {
        "hr", "ledger", "byok", "durable_engine", "mcp", "transport", "invoices", "inventory", "accounting", "catalog",
    }
    for feature_key in ("ledger", "byok", "durable_engine", "mcp", "transport", "invoices", "inventory", "accounting", "catalog"):
        business_id = _business(session)
        _set(session, business_id, "company.size_tier", "large")
        assert is_feature_enabled(
            session, business_id=business_id, feature_key=feature_key
        ) is False


def test_invoices_default_closed_and_tenant_override_is_isolated(session):
    from fastapi import HTTPException

    enabled_business = _business(session)
    disabled_business = _business(session)

    assert is_feature_enabled(
        session, business_id=enabled_business, feature_key="invoices"
    ) is False
    with pytest.raises(HTTPException) as disabled:
        require_feature(session, business_id=disabled_business, feature_key="invoices")
    assert disabled.value.status_code == 422
    assert disabled.value.detail == "Invoices is disabled for this business."

    _set(session, enabled_business, "invoices.enabled", "true")
    # A new tenant cannot self-grant through a raw legacy setting.
    assert is_feature_enabled(session, business_id=enabled_business, feature_key="invoices") is False
    session.get(Business, enabled_business).legacy_core_access = True
    session.commit()
    assert is_feature_enabled(session, business_id=enabled_business, feature_key="invoices") is True
    require_feature(session, business_id=enabled_business, feature_key="invoices")
    with pytest.raises(HTTPException) as other_tenant:
        require_feature(session, business_id=disabled_business, feature_key="invoices")
    assert other_tenant.value.status_code == 422
    assert other_tenant.value.detail == "Invoices is disabled for this business."


def test_inventory_is_default_closed_and_tenant_override_is_isolated(session):
    from fastapi import HTTPException

    enabled_business = _business(session)
    disabled_business = _business(session)

    assert is_feature_enabled(
        session, business_id=enabled_business, feature_key="inventory"
    ) is False
    with pytest.raises(HTTPException) as disabled:
        require_feature(session, business_id=disabled_business, feature_key="inventory")
    assert disabled.value.status_code == 422
    assert disabled.value.detail == "Inventory is disabled for this business."

    _set(session, enabled_business, "inventory.enabled", "true")
    assert is_feature_enabled(session, business_id=enabled_business, feature_key="inventory") is False
    session.get(Business, enabled_business).legacy_core_access = True
    session.commit()
    assert is_feature_enabled(session, business_id=enabled_business, feature_key="inventory") is True
    require_feature(session, business_id=enabled_business, feature_key="inventory")
    with pytest.raises(HTTPException) as other_tenant:
        require_feature(session, business_id=disabled_business, feature_key="inventory")
    assert other_tenant.value.status_code == 422
    assert other_tenant.value.detail == "Inventory is disabled for this business."


def test_inventory_requires_catalog_entitlement(session):
    from fastapi import HTTPException

    business_id = _business(session)
    session.get(Business, business_id).legacy_core_access = True
    session.commit()
    _set(session, business_id, "inventory.enabled", "true")
    _set(session, business_id, "catalog.enabled", "false")

    assert is_feature_enabled(session, business_id=business_id, feature_key="inventory") is False
    with pytest.raises(HTTPException) as disabled:
        require_feature(session, business_id=business_id, feature_key="inventory")
    assert disabled.value.status_code == 422
    assert disabled.value.detail == "Inventory is disabled for this business."

    _set(session, business_id, "catalog.enabled", "true")
    assert is_feature_enabled(session, business_id=business_id, feature_key="inventory") is True
    require_feature(session, business_id=business_id, feature_key="inventory")


def test_catalog_is_default_closed_independent_from_inventory_and_tenant_isolated(session):
    from fastapi import HTTPException

    new_tenant = _business(session)
    other_tenant = _business(session)
    _set(session, new_tenant, "catalog.enabled", "true")
    _set(session, new_tenant, "inventory.enabled", "true")

    # Neither legacy self-grant can unlock a new tenant's catalogue.
    assert is_feature_enabled(session, business_id=new_tenant, feature_key="catalog") is False
    with pytest.raises(HTTPException) as disabled:
        require_feature(session, business_id=new_tenant, feature_key="catalog")
    assert disabled.value.status_code == 422
    assert disabled.value.detail == "Product catalog is disabled for this business."

    # A migration-grandfathered workspace keeps its historical product
    # catalogue grant through inventory.enabled until Platform Admin
    # explicitly manages the new catalog key.
    legacy_tenant = _business(session)
    session.get(Business, legacy_tenant).legacy_core_access = True
    session.commit()
    _set(session, legacy_tenant, "inventory.enabled", "true")
    assert is_feature_enabled(session, business_id=legacy_tenant, feature_key="catalog") is True
    require_feature(session, business_id=legacy_tenant, feature_key="catalog")

    with pytest.raises(HTTPException) as isolated:
        require_feature(session, business_id=other_tenant, feature_key="catalog")
    assert isolated.value.status_code == 422
    assert isolated.value.detail == "Product catalog is disabled for this business."


def test_accounting_is_default_closed_and_tenant_override_is_isolated(session):
    from fastapi import HTTPException

    enabled_business = _business(session)
    disabled_business = _business(session)
    assert is_feature_enabled(
        session, business_id=enabled_business, feature_key="accounting"
    ) is False
    with pytest.raises(HTTPException) as disabled:
        require_feature(session, business_id=disabled_business, feature_key="accounting")
    assert disabled.value.status_code == 422
    assert disabled.value.detail == "Accounting is disabled for this business."

    _set(session, enabled_business, "accounting.enabled", "true")
    assert is_feature_enabled(session, business_id=enabled_business, feature_key="accounting") is False
    session.get(Business, enabled_business).legacy_core_access = True
    session.commit()
    assert is_feature_enabled(session, business_id=enabled_business, feature_key="accounting") is True
    require_feature(session, business_id=enabled_business, feature_key="accounting")
    with pytest.raises(HTTPException) as other_tenant:
        require_feature(session, business_id=disabled_business, feature_key="accounting")
    assert other_tenant.value.status_code == 422
    assert other_tenant.value.detail == "Accounting is disabled for this business."


def test_catalog_kill_switch_beats_platform_legacy_override(session, monkeypatch):
    from fastapi import HTTPException

    business_id = _business(session)
    session.get(Business, business_id).legacy_core_access = True
    session.commit()
    _set(session, business_id, "catalog.enabled", "true")
    monkeypatch.setenv("FEATURE_CATALOG_KILL", "1")

    assert is_feature_killed("catalog") is True
    with pytest.raises(HTTPException) as disabled:
        require_feature(session, business_id=business_id, feature_key="catalog")
    assert disabled.value.status_code == 422
    assert disabled.value.detail == "Product catalog is disabled for this business."


def test_accounting_kill_switch_beats_tenant_override(session, monkeypatch):
    from fastapi import HTTPException

    business_id = _business(session)
    session.get(Business, business_id).legacy_core_access = True
    session.commit()
    _set(session, business_id, "accounting.enabled", "true")
    monkeypatch.setenv("FEATURE_ACCOUNTING_KILL", "1")
    with pytest.raises(HTTPException) as disabled:
        require_feature(session, business_id=business_id, feature_key="accounting")
    assert disabled.value.status_code == 422
    assert disabled.value.detail == "Accounting is disabled for this business."


def test_inventory_kill_switch_beats_tenant_override(session, monkeypatch):
    from fastapi import HTTPException

    business_id = _business(session)
    session.get(Business, business_id).legacy_core_access = True
    session.commit()
    _set(session, business_id, "inventory.enabled", "true")
    assert is_feature_enabled(
        session, business_id=business_id, feature_key="inventory"
    ) is True
    monkeypatch.setenv("FEATURE_INVENTORY_KILL", "1")
    assert is_feature_killed("inventory") is True
    with pytest.raises(HTTPException) as disabled:
        require_feature(session, business_id=business_id, feature_key="inventory")
    assert disabled.value.status_code == 422
    assert disabled.value.detail == "Inventory is disabled for this business."


def test_override_turns_hr_on_and_off(session):
    business_id = _business(session)
    assert feature_override_key("hr") == "hr.enabled"
    _set(session, business_id, "hr.enabled", "true")
    assert is_feature_enabled(
        session, business_id=business_id, feature_key="hr"
    ) is True
    # A second row for the same key cannot exist (unique constraint);
    # update the value in place to prove the off direction too.
    row = session.query(BusinessSetting).filter_by(
        business_id=business_id, setting_key="hr.enabled"
    ).one()
    row.setting_value = "false"
    session.commit()
    assert is_feature_enabled(
        session, business_id=business_id, feature_key="hr"
    ) is False


def test_unparsable_override_falls_back_to_the_tier_default(session):
    business_id = _business(session)
    _set(session, business_id, "hr.enabled", "maybe")
    assert is_feature_enabled(
        session, business_id=business_id, feature_key="hr"
    ) is False


def test_unregistered_feature_key_raises(session):
    business_id = _business(session)
    with pytest.raises(ValueError, match="Unregistered feature key"):
        is_feature_enabled(
            session, business_id=business_id, feature_key="teleportation"
        )


# --- D7: kill switch, feature states, the shared gate, convergence ---

def test_kill_switch_beats_the_per_business_override(session, monkeypatch):
    # D7: the operator brake — FEATURE_<KEY>_KILL forces a feature
    # OFF even with an explicit per-business "true".
    business_id = _business(session)
    _set(session, business_id, "hr.enabled", "true")
    assert is_feature_enabled(
        session, business_id=business_id, feature_key="hr"
    ) is True
    monkeypatch.setenv("FEATURE_HR_KILL", "1")
    assert is_feature_killed("hr") is True
    assert is_feature_enabled(
        session, business_id=business_id, feature_key="hr"
    ) is False
    # Clearing it restores the override on the next call (read at
    # call time, no caching).
    monkeypatch.delenv("FEATURE_HR_KILL")
    assert is_feature_enabled(
        session, business_id=business_id, feature_key="hr"
    ) is True


def test_kill_switch_ignores_garbage_and_unknown_keys_raise(session, monkeypatch):
    business_id = _business(session)
    monkeypatch.setenv("FEATURE_HR_KILL", "maybe")
    assert is_feature_killed("hr") is False
    assert is_feature_enabled(
        session, business_id=business_id, feature_key="hr"
    ) is False
    with pytest.raises(ValueError, match="Unregistered feature key"):
        is_feature_killed("teleportation")


def test_feature_states_reports_every_registered_feature(session, monkeypatch):
    business_id = _business(session)
    _set(session, business_id, "hr.enabled", "true")
    monkeypatch.setenv("FEATURE_MCP_KILL", "1")
    states = feature_states(session, business_id=business_id)
    assert set(states) == set(FEATURE_DEFAULTS)
    for state in states.values():
        assert set(state) == {"enabled", "killed"}
        assert isinstance(state["enabled"], bool)
        assert isinstance(state["killed"], bool)
    assert states["hr"] == {"enabled": True, "killed": False}
    assert states["mcp"] == {"enabled": False, "killed": True}
    assert states["ledger"] == {"enabled": False, "killed": False}


def test_require_feature_refuses_with_the_canonical_detail(session):
    from fastapi import HTTPException

    business_id = _business(session)
    # HR's wording is pinned: the shared gate must answer exactly
    # what _require_hr answered before D7 (no behaviour change).
    assert feature_disabled_detail("hr") == "HR is disabled for this business."
    with pytest.raises(HTTPException) as excinfo:
        require_feature(session, business_id=business_id, feature_key="hr")
    assert excinfo.value.status_code == 422
    assert excinfo.value.detail == "HR is disabled for this business."
    _set(session, business_id, "hr.enabled", "true")
    require_feature(session, business_id=business_id, feature_key="hr")
    with pytest.raises(ValueError, match="Unregistered feature key"):
        feature_disabled_detail("teleportation")


@pytest.mark.parametrize(
    "wrapper,feature_key",
    [
        (ledger_enabled, "ledger"),
        (byok_enabled, "byok"),
        (durable_engine_enabled, "durable_engine"),
        (transport_enabled, "transport"),
    ],
)
def test_legacy_switches_converge_onto_the_registry(session, wrapper, feature_key):
    # D7 convergence: the four legacy resolvers delegate to the
    # registry. Every tier default is OFF, so the old "explicit
    # true only" rule and the registry rule agree on every input —
    # override true / false / garbage / absent, at every tier.
    for tier in ("small", "medium", "large"):
        business_id = _business(session)
        if tier != "small":
            _set(session, business_id, "company.size_tier", tier)
        assert wrapper(session, business_id=business_id) is False
        assert wrapper(session, business_id=business_id) is is_feature_enabled(
            session, business_id=business_id, feature_key=feature_key
        )
        _set(session, business_id, f"{feature_key}.enabled", "true")
        assert wrapper(session, business_id=business_id) is True
        row = session.query(BusinessSetting).filter_by(
            business_id=business_id, setting_key=f"{feature_key}.enabled"
        ).one()
        row.setting_value = "maybe"
        session.commit()
        assert wrapper(session, business_id=business_id) is False
        row.setting_value = "false"
        session.commit()
        assert wrapper(session, business_id=business_id) is False
