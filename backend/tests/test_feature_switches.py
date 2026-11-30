"""General feature switches (the owner's size-tier decision,
2026-11-30; built with C7, 3A-257): registry + resolver tests.

Covered: the size tier defaults to small and falls back to small on
an unparsable value; HR (and the other registered features) default
OFF at every tier; a per-business ``<feature>.enabled`` override
beats the tier default in both directions; an unregistered feature
key is a programming error (ValueError), never a silent answer.
"""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.feature_switches import (
    FEATURE_DEFAULTS,
    company_size_tier,
    feature_override_key,
    is_feature_enabled,
)
from app.models import Base, Business, BusinessSetting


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
    session.add(BusinessSetting(
        business_id=business_id, setting_key=key, setting_value=value
    ))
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
    # "mcp" (OFF at every tier, gated through the resolver).
    assert set(FEATURE_DEFAULTS) == {
        "hr", "ledger", "byok", "durable_engine", "mcp",
    }
    for feature_key in ("ledger", "byok", "durable_engine", "mcp"):
        business_id = _business(session)
        _set(session, business_id, "company.size_tier", "large")
        assert is_feature_enabled(
            session, business_id=business_id, feature_key=feature_key
        ) is False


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
