from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models import Base, Business
from app.whatsapp_billing import (
    OFFER_CAPS, SERVICE_CAPS, TOP_UP_MESSAGES, TOP_UP_PRICES_MINOR, TRIAL_DAYS,
    WhatsAppCreditAccount, WhatsAppCreditEvent, WhatsAppMessageReservation, current_usage, trial_end_at,
    apply_verified_top_up, reserve_message,
)


@pytest.fixture()
def db():
    engine = create_engine("sqlite+pysqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        business = Business(name="Billing tenant", currency_code="EGP")
        session.add(business)
        session.commit()
        yield session, business.id
    engine.dispose()


def test_fixed_whatsapp_allowance_contract():
    assert SERVICE_CAPS == {"basic": 300, "growth": 1_000, "pro": 2_000}
    assert OFFER_CAPS == {"basic": 10, "growth": 30, "pro": 60}
    assert TOP_UP_MESSAGES == 100
    assert TOP_UP_PRICES_MINOR == {"EGP": 49_000, "SAR": 3_000}
    assert TRIAL_DAYS == 14


@pytest.mark.parametrize(("tier", "cap"), [("basic", 300), ("growth", 1_000), ("pro", 2_000)])
def test_service_counter_enforces_exact_monthly_cap(db, tier, cap):
    session, business_id = db
    now = datetime(2026, 12, 22, tzinfo=UTC)
    for index in range(cap):
        assert reserve_message(session, business_id=business_id, plan_tier=tier, category="service",
                               currency_code="EGP", idempotency_key=f"service-{tier}-{index}", now=now) == "included"
    assert reserve_message(session, business_id=business_id, plan_tier=tier, category="service",
                           currency_code="EGP", idempotency_key=f"service-{tier}-overflow", now=now) is None
    assert current_usage(session, business_id=business_id, now=now)["service"] == cap


@pytest.mark.parametrize(("tier", "cap"), [("basic", 10), ("growth", 30), ("pro", 60)])
def test_offer_counter_is_separate_from_service_counter(db, tier, cap):
    session, business_id = db
    now = datetime(2026, 12, 22, tzinfo=UTC)
    for index in range(cap):
        assert reserve_message(session, business_id=business_id, plan_tier=tier, category="offer",
                               currency_code="EGP", idempotency_key=f"offer-{tier}-{index}", now=now) == "included"
    assert reserve_message(session, business_id=business_id, plan_tier=tier, category="offer",
                           currency_code="EGP", idempotency_key=f"offer-{tier}-overflow", now=now) is None
    assert current_usage(session, business_id=business_id, now=now)["offer"] == cap
    assert current_usage(session, business_id=business_id, now=now)["service"] == 0


def test_verified_topup_is_fixed_price_and_idempotent(db):
    session, business_id = db
    args = dict(business_id=business_id, provider_event_id="evt_100", quantity=TOP_UP_MESSAGES,
                amount_minor=TOP_UP_PRICES_MINOR["EGP"], currency_code="EGP", signature_verified=True)
    assert apply_verified_top_up(session, **args) is True
    assert apply_verified_top_up(session, **args) is False
    account = session.scalar(select(WhatsAppCreditAccount).where(WhatsAppCreditAccount.business_id == business_id))
    assert account.balance == 100
    assert session.query(WhatsAppCreditEvent).count() == 1


def test_topup_rejects_unverified_or_wrong_amount(db):
    session, business_id = db
    with pytest.raises(ValueError):
        apply_verified_top_up(session, business_id=business_id, provider_event_id="bad", quantity=100,
                              amount_minor=49_000, currency_code="EGP", signature_verified=False)
    with pytest.raises(ValueError):
        apply_verified_top_up(session, business_id=business_id, provider_event_id="wrong", quantity=100,
                              amount_minor=1, currency_code="EGP", signature_verified=True)


def test_offer_uses_prepaid_credit_after_included_allowance(db):
    session, business_id = db
    apply_verified_top_up(session, business_id=business_id, provider_event_id="evt_sar",
                          quantity=100, amount_minor=3_000, currency_code="SAR", signature_verified=True)
    now = datetime(2026, 12, 22, tzinfo=UTC)
    for index in range(OFFER_CAPS["basic"]):
        reserve_message(session, business_id=business_id, plan_tier="basic", category="offer",
                        currency_code="SAR", idempotency_key=f"free-{index}", now=now)
    assert reserve_message(session, business_id=business_id, plan_tier="basic", category="offer",
                           currency_code="SAR", idempotency_key="paid-1", now=now) == "credit"
    account = session.scalar(select(WhatsAppCreditAccount).where(WhatsAppCreditAccount.business_id == business_id))
    assert account.balance == 99


def test_message_reservation_is_idempotent_and_does_not_consume_twice(db):
    session, business_id = db
    now = datetime(2026, 12, 22, tzinfo=UTC)
    assert reserve_message(session, business_id=business_id, plan_tier="basic", category="service",
                           currency_code="EGP", idempotency_key="same-send", now=now) == "included"
    assert reserve_message(session, business_id=business_id, plan_tier="basic", category="service",
                           currency_code="EGP", idempotency_key="same-send", now=now) == "duplicate"
    assert current_usage(session, business_id=business_id, now=now)["service"] == 1
    assert session.query(WhatsAppMessageReservation).count() == 1


def test_fourteen_day_trial_window_is_default():
    start = datetime(2026, 12, 22, tzinfo=UTC)
    assert (trial_end_at(start) - start).days == 14


def test_resolve_plan_tier_fails_closed_without_assignment(db):
    from app.whatsapp_billing import resolve_plan_tier
    session, business_id = db
    with pytest.raises(ValueError, match="no active platform plan assignment"):
        resolve_plan_tier(session, business_id=business_id)


def test_whatsapp_billing_fails_closed_when_platform_plan_schema_is_unavailable(db):
    from sqlalchemy import text
    from app.whatsapp_billing import resolve_plan_tier, resolve_whatsapp_limit
    session, business_id = db
    session.execute(text("DROP TABLE platform_tenant_feature_overrides"))
    session.commit()
    with pytest.raises(RuntimeError, match="Platform plan schema is unavailable"):
        resolve_plan_tier(session, business_id=business_id)
    with pytest.raises(RuntimeError, match="Platform plan schema is unavailable"):
        resolve_whatsapp_limit(session, business_id=business_id, key="whatsapp.service.basic.monthly", default=300)


def test_resolve_plan_tier_rejects_unknown_plan_key(db, monkeypatch):
    from types import SimpleNamespace
    from app.whatsapp_billing import resolve_plan_tier
    import app.platform_plan_resolution as plan_resolution
    session, business_id = db
    assignment = SimpleNamespace(plan_id=uuid4())
    monkeypatch.setattr(plan_resolution, "current_plan_assignment", lambda *_args, **_kwargs: assignment)
    monkeypatch.setattr(plan_resolution, "active_plan_assignment", lambda *_args, **_kwargs: assignment)
    monkeypatch.setattr(session, "get", lambda *_args, **_kwargs: SimpleNamespace(plan_key="enterprise"))
    with pytest.raises(ValueError, match="unsupported platform plan tier"):
        resolve_plan_tier(session, business_id=business_id)

def test_resolve_plan_tier_maps_any_explicit_default_trial_to_basic(db, monkeypatch):
    from types import SimpleNamespace
    from app.whatsapp_billing import resolve_plan_tier
    import app.platform_plan_resolution as plan_resolution
    session, business_id = db
    assignment = SimpleNamespace(plan_id=uuid4())
    monkeypatch.setattr(plan_resolution, "current_plan_assignment", lambda *_args, **_kwargs: assignment)
    monkeypatch.setattr(plan_resolution, "active_plan_assignment", lambda *_args, **_kwargs: assignment)
    monkeypatch.setattr(
        session, "get",
        lambda *_args, **_kwargs: SimpleNamespace(
            plan_key="pytest-default-trial", is_default_trial=True,
        ),
    )
    assert resolve_plan_tier(session, business_id=business_id) == "basic"


def test_whatsapp_billing_records_are_isolated_between_tenants(db):
    """Reservations, usage counters and prepaid credits never cross tenant IDs."""
    session, alpha_id = db
    beta = Business(name="Second billing tenant", currency_code="EGP")
    session.add(beta)
    session.commit()
    beta_id = beta.id
    now = datetime(2026, 12, 22, tzinfo=UTC)

    # The same idempotency key is valid independently for each tenant.
    assert reserve_message(
        session, business_id=alpha_id, plan_tier="basic", category="service",
        currency_code="EGP", idempotency_key="tenant-local-send", now=now,
    ) == "included"
    assert reserve_message(
        session, business_id=beta_id, plan_tier="basic", category="offer",
        currency_code="EGP", idempotency_key="tenant-local-send", now=now,
    ) == "included"

    assert current_usage(session, business_id=alpha_id, now=now) == {"service": 1, "offer": 0}
    assert current_usage(session, business_id=beta_id, now=now) == {"service": 0, "offer": 1}

    assert apply_verified_top_up(
        session, business_id=alpha_id, provider_event_id="alpha-topup",
        quantity=TOP_UP_MESSAGES, amount_minor=TOP_UP_PRICES_MINOR["EGP"],
        currency_code="EGP", signature_verified=True,
    ) is True
    alpha_account = session.scalar(select(WhatsAppCreditAccount).where(
        WhatsAppCreditAccount.business_id == alpha_id,
        WhatsAppCreditAccount.currency_code == "EGP",
    ))
    beta_account = session.scalar(select(WhatsAppCreditAccount).where(
        WhatsAppCreditAccount.business_id == beta_id,
        WhatsAppCreditAccount.currency_code == "EGP",
    ))
    assert alpha_account is not None and alpha_account.balance == TOP_UP_MESSAGES
    assert beta_account is None
    assert session.scalar(select(WhatsAppCreditEvent).where(
        WhatsAppCreditEvent.business_id == alpha_id,
    )) is not None
    assert session.scalar(select(WhatsAppCreditEvent).where(
        WhatsAppCreditEvent.business_id == beta_id,
    )) is None



def test_ten_day_trial_window_is_prohibited():
    start = datetime(2026, 12, 22, tzinfo=UTC)
    with pytest.raises(ValueError, match="10-day trial is prohibited"):
        trial_end_at(start, trial_days=10)
