"""PostgreSQL contract tests for tenant-scoped WhatsApp billing.

These tests deliberately use runtime-generated tenant, provider, and
idempotency identities. They require the disposable PostgreSQL service
provided by CI and never depend on fixed personal/authentication fixtures.
"""
from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.models import Base, Business
from app.models.platform_plans import (
    PlatformPlan,
    PlatformPlanAssignment,
    PlatformTenantLimitOverride,
)
from app.whatsapp_billing import (
    OFFER_CAPS,
    SERVICE_CAPS,
    TOP_UP_MESSAGES,
    TOP_UP_PRICES_MINOR,
    WhatsAppCreditAccount,
    WhatsAppCreditEvent,
    WhatsAppMessageReservation,
    WhatsAppUsageCounter,
    apply_verified_top_up,
    current_usage,
    compensate_failed_send,
    reserve_message,
    resolve_whatsapp_limit,
    trial_end_at,
)
from app.platform_plan_resolution import resolve_trial_days
from app import whatsapp_linking


@pytest.fixture
def postgres_engine():
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL WhatsApp contracts.")
    engine = create_engine(url, pool_pre_ping=True)
    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        engine.dispose()


def _business(session: Session, currency: str = "EGP") -> Business:
    row = Business(name=f"WA contract {uuid4().hex}", currency_code=currency)
    session.add(row)
    session.commit()
    return row

def _assign_default_trial(session: Session, business: Business) -> None:
    """Provision the published test trial explicitly for outbound-send contracts."""
    plan = session.scalar(select(PlatformPlan).where(
        PlatformPlan.is_default_trial.is_(True),
        PlatformPlan.status == "published",
    ))
    assert plan is not None, "the test database must seed its published default-trial plan"
    starts_at = datetime.now(UTC)
    trial_days = resolve_trial_days(
        session, business_id=business.id, plan_id=plan.id,
    )
    session.add(PlatformPlanAssignment(
        business_id=business.id,
        plan_id=plan.id,
        status="trialing",
        is_current=True,
        starts_at=starts_at,
        trial_ends_at=trial_end_at(starts_at, trial_days=trial_days),
        assigned_by_subject="pytest-whatsapp-contract",
        reason="Explicit synthetic tenant provisioning for WhatsApp outbound contract",
    ))
    session.commit()


def test_postgres_default_caps_are_exact_and_service_offer_counters_are_separate(postgres_engine):
    fixed_now = datetime(2026, 6, 15, 12, 0, tzinfo=UTC)
    period = fixed_now.date().replace(day=1)
    with Session(postgres_engine) as session:
        businesses = {tier: _business(session) for tier in SERVICE_CAPS}
        for tier, business in businesses.items():
            assert resolve_whatsapp_limit(
                session, business_id=business.id,
                key=f"whatsapp.service.{tier}.monthly", default=SERVICE_CAPS[tier],
            ) == SERVICE_CAPS[tier]
            assert resolve_whatsapp_limit(
                session, business_id=business.id,
                key=f"whatsapp.offer.{tier}.monthly", default=OFFER_CAPS[tier],
            ) == OFFER_CAPS[tier]

            for category, cap in (
                ("service", SERVICE_CAPS[tier]),
                ("offer", OFFER_CAPS[tier]),
            ):
                session.add(WhatsAppUsageCounter(
                    business_id=business.id, period_start=period,
                    category=category, used=cap - 1,
                ))
            session.commit()

            service_key = uuid4().hex
            offer_key = uuid4().hex
            assert reserve_message(
                session, business_id=business.id, plan_tier=tier,
                category="service", currency_code="EGP",
                idempotency_key=service_key, now=fixed_now,
            ) == "included"
            assert reserve_message(
                session, business_id=business.id, plan_tier=tier,
                category="offer", currency_code="EGP",
                idempotency_key=offer_key, now=fixed_now,
            ) == "included"
            assert reserve_message(
                session, business_id=business.id, plan_tier=tier,
                category="service", currency_code="EGP",
                idempotency_key=uuid4().hex, now=fixed_now,
            ) is None
            assert reserve_message(
                session, business_id=business.id, plan_tier=tier,
                category="offer", currency_code="EGP",
                idempotency_key=uuid4().hex, now=fixed_now,
            ) is None
            usage = current_usage(session, business_id=business.id, now=fixed_now)
            assert usage == {"service": SERVICE_CAPS[tier], "offer": OFFER_CAPS[tier]}


def test_postgres_tenant_overrides_and_trial_default_are_isolated(postgres_engine):
    with Session(postgres_engine) as session:
        alpha = _business(session)
        beta = _business(session)
        session.add_all([
            PlatformTenantLimitOverride(
                business_id=alpha.id, limit_key="whatsapp.trial_days",
                limit_value=21, is_active=True, actor_subject=str(uuid4()),
                reason=f"Per-copy trial setting {uuid4().hex}",
            ),
            PlatformTenantLimitOverride(
                business_id=alpha.id, limit_key="whatsapp.service.basic.monthly",
                limit_value=425, is_active=True, actor_subject=str(uuid4()),
                reason=f"Per-copy service setting {uuid4().hex}",
            ),
        ])
        session.commit()

        assert resolve_whatsapp_limit(
            session, business_id=alpha.id, key="whatsapp.trial_days", default=14,
        ) == 21
        assert resolve_whatsapp_limit(
            session, business_id=beta.id, key="whatsapp.trial_days", default=14,
        ) == 14
        assert resolve_whatsapp_limit(
            session, business_id=alpha.id,
            key="whatsapp.service.basic.monthly", default=SERVICE_CAPS["basic"],
        ) == 425
        assert resolve_whatsapp_limit(
            session, business_id=beta.id,
            key="whatsapp.service.basic.monthly", default=SERVICE_CAPS["basic"],
        ) == SERVICE_CAPS["basic"]


def test_postgres_concurrent_reservations_never_exceed_tenant_override(postgres_engine):
    fixed_now = datetime(2026, 6, 15, 12, 0, tzinfo=UTC)
    cap = 7
    with Session(postgres_engine) as session:
        business = _business(session)
        session.add(PlatformTenantLimitOverride(
            business_id=business.id,
            limit_key="whatsapp.service.basic.monthly",
            limit_value=cap, is_active=True, actor_subject=str(uuid4()),
            reason=f"Concurrency boundary {uuid4().hex}",
        ))
        session.commit()
        business_id = business.id

    def reserve(_: int) -> str | None:
        with Session(postgres_engine) as session:
            return reserve_message(
                session, business_id=business_id, plan_tier="basic",
                category="service", currency_code="EGP",
                idempotency_key=uuid4().hex, now=fixed_now,
            )

    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(reserve, range(32)))

    assert results.count("included") == cap
    assert results.count(None) == 32 - cap
    with Session(postgres_engine) as session:
        usage = current_usage(session, business_id=business_id, now=fixed_now)
        assert usage["service"] == cap
        assert session.scalar(
            select(func.count()).select_from(WhatsAppMessageReservation).where(
                WhatsAppMessageReservation.business_id == business_id,
            )
        ) == cap


@pytest.mark.parametrize("currency,amount_minor", [
    ("EGP", TOP_UP_PRICES_MINOR["EGP"]),
    ("SAR", TOP_UP_PRICES_MINOR["SAR"]),
])
def test_postgres_top_up_is_exactly_once_for_each_currency(postgres_engine, currency, amount_minor):
    with Session(postgres_engine) as session:
        business = _business(session, currency)
        business_id = business.id
        provider_event_id = uuid4().hex
        kwargs = dict(
            business_id=business_id, provider_event_id=provider_event_id,
            quantity=TOP_UP_MESSAGES, amount_minor=amount_minor,
            currency_code=currency, signature_verified=True,
        )
        assert apply_verified_top_up(session, **kwargs) is True
        assert apply_verified_top_up(session, **kwargs) is False
        account = session.scalar(select(WhatsAppCreditAccount).where(
            WhatsAppCreditAccount.business_id == business_id,
            WhatsAppCreditAccount.currency_code == currency,
        ))
        assert account is not None and account.balance == TOP_UP_MESSAGES

        with pytest.raises(ValueError):
            apply_verified_top_up(
                session, **{**kwargs, "provider_event_id": uuid4().hex,
                           "amount_minor": amount_minor + 1},
            )


def test_postgres_inbound_wamid_replay_is_claimed_once(postgres_engine):
    with Session(postgres_engine) as session:
        business = _business(session)
        business_id = business.id
        wamid = uuid4().hex
        wa_id = uuid4().hex

        first = whatsapp_linking.claim_inbound(
            session, business_id=business_id, wamid=wamid,
            wa_id=wa_id, kind="text", body_preview="synthetic replay test",
        )
        replay = whatsapp_linking.claim_inbound(
            session, business_id=business_id, wamid=wamid,
            wa_id=wa_id, kind="text", body_preview="synthetic replay test",
        )
        assert first is not None
        assert replay is None

def test_postgres_message_processing_replay_with_same_wamid_sends_one_reply(postgres_engine, monkeypatch):
    import asyncio
    from app import whatsapp_api
    from app.whatsapp_transport import InboundMessage

    with Session(postgres_engine) as session:
        business = _business(session)
        business_id = business.id
        sent = []
        monkeypatch.setattr(
            whatsapp_api.linking, "business_id_for_phone_number_id",
            lambda _session, phone_number_id: business_id,
        )
        monkeypatch.setattr(
            whatsapp_api.linking, "channel_enabled",
            lambda _session, business_id: True,
        )
        monkeypatch.setattr(whatsapp_api, "_business_name", lambda _session, _id: "Synthetic tenant")
        monkeypatch.setattr(
            whatsapp_api.linking, "find_active_link",
            lambda _session, business_id, wa_id: None,
        )
        monkeypatch.setattr(
            whatsapp_api.linking, "intro_already_sent",
            lambda _session, business_id, wa_id: False,
        )
        monkeypatch.setattr(
            whatsapp_api, "_send_text",
            lambda *_args, **kwargs: sent.append(kwargs["idempotency_key"]),
        )
        message = InboundMessage(
            wamid=uuid4().hex, wa_id=uuid4().hex, kind="text",
            text="synthetic inbound", recipient_phone_number_id=uuid4().hex,
        )
        first = asyncio.run(whatsapp_api._process_message(session, object(), message))
        replay = asyncio.run(whatsapp_api._process_message(session, object(), message))

        assert first == "processed"
        assert replay == "duplicate"
        assert sent == [f"whatsapp:{message.wamid}:intro"]

def test_trial_duration_defaults_to_fourteen_days_and_is_tenant_configurable(postgres_engine):
    from datetime import timedelta

    started = datetime(2026, 6, 1, 9, 30, tzinfo=UTC)
    assert trial_end_at(started) == started + timedelta(days=14)
    with Session(postgres_engine) as session:
        alpha = _business(session)
        beta = _business(session)
        session.add(PlatformTenantLimitOverride(
            business_id=alpha.id, limit_key="whatsapp.trial_days",
            limit_value=28, is_active=True, actor_subject=str(uuid4()),
            reason=f"Per-copy trial duration {uuid4().hex}",
        ))
        session.commit()
        alpha_days = resolve_whatsapp_limit(
            session, business_id=alpha.id, key="whatsapp.trial_days", default=14,
        )
        beta_days = resolve_whatsapp_limit(
            session, business_id=beta.id, key="whatsapp.trial_days", default=14,
        )
        assert alpha_days == 28
        assert beta_days == 14
        assert trial_end_at(started, trial_days=alpha_days) == started + timedelta(days=28)
        assert trial_end_at(started, trial_days=beta_days) == started + timedelta(days=14)


@pytest.mark.parametrize("currency,amount_minor", [
    ("EGP", TOP_UP_PRICES_MINOR["EGP"]),
    ("SAR", TOP_UP_PRICES_MINOR["SAR"]),
])
def test_postgres_concurrent_replay_of_same_top_up_event_credits_once(
    postgres_engine, currency, amount_minor,
):
    with Session(postgres_engine) as session:
        business = _business(session, currency)
        business_id = business.id
        event_id = uuid4().hex

    def apply(_: int) -> bool:
        with Session(postgres_engine) as session:
            return apply_verified_top_up(
                session, business_id=business_id, provider_event_id=event_id,
                quantity=TOP_UP_MESSAGES, amount_minor=amount_minor,
                currency_code=currency, signature_verified=True,
            )

    with ThreadPoolExecutor(max_workers=16) as pool:
        outcomes = list(pool.map(apply, range(32)))

    assert outcomes.count(True) == 1
    assert outcomes.count(False) == 31
    with Session(postgres_engine) as session:
        account = session.scalar(select(WhatsAppCreditAccount).where(
            WhatsAppCreditAccount.business_id == business_id,
            WhatsAppCreditAccount.currency_code == currency,
        ))
        assert account is not None and account.balance == TOP_UP_MESSAGES
        events = session.scalars(select(WhatsAppCreditEvent).where(
            WhatsAppCreditEvent.business_id == business_id,
            WhatsAppCreditEvent.provider_event_id == event_id,
        )).all()
        assert len(events) == 1


def test_postgres_http_webhook_signature_and_same_wamid_replay(postgres_engine, monkeypatch):
    import hashlib
    import hmac
    import json

    from fastapi.testclient import TestClient
    from sqlalchemy.orm import sessionmaker
    from app.dependencies import get_session
    from app.main import app
    from app.whatsapp_api import webhook_router
    from app.whatsapp_transport import FakeWhatsAppProvider

    with Session(postgres_engine) as session:
        business = _business(session)
        _assign_default_trial(session, business)
        business_id = business.id

    secret = uuid4().hex
    provider = FakeWhatsAppProvider(secret=secret)
    phone_number_id = uuid4().hex
    wamid = uuid4().hex
    wa_id = uuid4().hex
    payload = {
        "entry": [{
            "changes": [{
                "value": {
                    "metadata": {"phone_number_id": phone_number_id},
                    "messages": [{
                        "id": wamid,
                        "from": wa_id,
                        "type": "text",
                        "text": {"body": "synthetic webhook replay"},
                    }],
                },
            }],
        }],
    }
    raw_body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    signature = "sha256=" + hmac.new(
        secret.encode("utf-8"), raw_body, hashlib.sha256,
    ).hexdigest()

    from app import whatsapp_api
    monkeypatch.setattr(whatsapp_api, "create_provider", lambda: provider)
    monkeypatch.setattr(
        whatsapp_api.linking, "business_id_for_phone_number_id",
        lambda _session, phone_number_id: business_id,
    )
    monkeypatch.setattr(
        whatsapp_api.linking, "channel_enabled",
        lambda _session, business_id: True,
    )
    monkeypatch.setattr(
        whatsapp_api.linking, "find_active_link",
        lambda _session, business_id, wa_id: None,
    )
    monkeypatch.setattr(
        whatsapp_api.linking, "intro_already_sent",
        lambda _session, business_id, wa_id: False,
    )
    monkeypatch.setattr(whatsapp_api, "_business_name", lambda _session, _id: "Synthetic tenant")
    monkeypatch.setattr(
        app.state, "session_factory",
        __import__("sqlalchemy.orm", fromlist=["sessionmaker"]).sessionmaker(
            bind=postgres_engine, expire_on_commit=False,
        ),
        raising=False,
    )
    assert webhook_router is not None
    client = TestClient(app)

    rejected = client.post(
        "/api/v1/assistant/whatsapp/webhook",
        content=raw_body,
        headers={"content-type": "application/json", "x-hub-signature-256": "sha256=" + uuid4().hex},
    )
    assert rejected.status_code == 403
    assert provider.outbox == []

    accepted = client.post(
        "/api/v1/assistant/whatsapp/webhook",
        content=raw_body,
        headers={"content-type": "application/json", "x-hub-signature-256": signature},
    )
    replay = client.post(
        "/api/v1/assistant/whatsapp/webhook",
        content=raw_body,
        headers={"content-type": "application/json", "x-hub-signature-256": signature},
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["processed"] == 1
    assert replay.status_code == 200, replay.text
    assert replay.json()["duplicate"] == 1
    assert len(provider.outbox) == 1

    with Session(postgres_engine) as session:
        rows = session.scalars(select(WhatsAppMessageReservation).where(
            WhatsAppMessageReservation.business_id == business_id,
            WhatsAppMessageReservation.idempotency_key == f"whatsapp:{wamid}:intro",
        )).all()
        assert len(rows) == 1



def test_postgres_compensates_explicitly_rejected_included_send_once(postgres_engine):
    fixed_now = datetime(2026, 6, 15, 12, 0, tzinfo=UTC)
    with Session(postgres_engine) as session:
        business = _business(session)
        session.add(PlatformTenantLimitOverride(
            business_id=business.id,
            limit_key="whatsapp.service.basic.monthly",
            limit_value=1, is_active=True, actor_subject=str(uuid4()),
            reason=f"Compensation boundary {uuid4().hex}",
        ))
        session.commit()
        business_id = business.id

    reservation_key = uuid4().hex
    with Session(postgres_engine) as session:
        assert reserve_message(
            session, business_id=business_id, plan_tier="basic",
            category="service", currency_code="EGP",
            idempotency_key=reservation_key, now=fixed_now,
        ) == "included"

    with Session(postgres_engine) as session:
        assert compensate_failed_send(
            session, business_id=business_id, idempotency_key=reservation_key,
        ) is True
    with Session(postgres_engine) as session:
        assert compensate_failed_send(
            session, business_id=business_id, idempotency_key=reservation_key,
        ) is False
        assert current_usage(session, business_id=business_id, now=fixed_now)["service"] == 0


@pytest.mark.parametrize("currency,amount_minor", [
    ("EGP", TOP_UP_PRICES_MINOR["EGP"]),
    ("SAR", TOP_UP_PRICES_MINOR["SAR"]),
])
def test_postgres_compensates_prepaid_offer_credit_once(postgres_engine, currency, amount_minor):
    fixed_now = datetime(2026, 6, 15, 12, 0, tzinfo=UTC)
    with Session(postgres_engine) as session:
        business = _business(session, currency)
        business_id = business.id
        session.add(PlatformTenantLimitOverride(
            business_id=business_id,
            limit_key="whatsapp.offer.basic.monthly",
            limit_value=1, is_active=True, actor_subject=str(uuid4()),
            reason=f"Prepaid compensation boundary {uuid4().hex}",
        ))
        session.commit()
        assert apply_verified_top_up(
            session, business_id=business_id, provider_event_id=uuid4().hex,
            quantity=TOP_UP_MESSAGES, amount_minor=amount_minor,
            currency_code=currency, signature_verified=True,
        ) is True

    with Session(postgres_engine) as session:
        assert reserve_message(
            session, business_id=business_id, plan_tier="basic",
            category="offer", currency_code=currency,
            idempotency_key=uuid4().hex, now=fixed_now,
        ) == "included"
    credit_key = uuid4().hex
    with Session(postgres_engine) as session:
        assert reserve_message(
            session, business_id=business_id, plan_tier="basic",
            category="offer", currency_code=currency,
            idempotency_key=credit_key, now=fixed_now,
        ) == "credit"

    with Session(postgres_engine) as session:
        assert compensate_failed_send(
            session, business_id=business_id, idempotency_key=credit_key,
        ) is True
    with Session(postgres_engine) as session:
        assert compensate_failed_send(
            session, business_id=business_id, idempotency_key=credit_key,
        ) is False
        account = session.scalar(select(WhatsAppCreditAccount).where(
            WhatsAppCreditAccount.business_id == business_id,
            WhatsAppCreditAccount.currency_code == currency,
        ))
        assert account is not None and account.balance == TOP_UP_MESSAGES
        refunds = session.scalars(select(WhatsAppCreditEvent).where(
            WhatsAppCreditEvent.business_id == business_id,
            WhatsAppCreditEvent.event_type == "refund",
        )).all()
        assert len(refunds) == 1



def test_postgres_concurrent_http_webhook_replay_same_wamid_processes_once(
    postgres_engine, monkeypatch,
):
    """Concurrent provider retries for one wamid claim and reply exactly once."""
    import asyncio
    import hashlib
    import hmac
    import json

    import httpx
    from sqlalchemy.orm import sessionmaker
    from app.main import app
    from app.whatsapp_transport import FakeWhatsAppProvider

    with Session(postgres_engine) as session:
        business = _business(session)
        _assign_default_trial(session, business)
        business_id = business.id

    secret = uuid4().hex
    provider = FakeWhatsAppProvider(secret=secret)
    phone_number_id = uuid4().hex
    wamid = uuid4().hex
    wa_id = uuid4().hex
    payload = {
        "entry": [{
            "changes": [{
                "value": {
                    "metadata": {"phone_number_id": phone_number_id},
                    "messages": [{
                        "id": wamid,
                        "from": wa_id,
                        "type": "text",
                        "text": {"body": "synthetic concurrent webhook replay"},
                    }],
                },
            }],
        }],
    }
    raw_body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    signature = "sha256=" + hmac.new(
        secret.encode("utf-8"), raw_body, hashlib.sha256,
    ).hexdigest()

    from app import whatsapp_api
    monkeypatch.setattr(whatsapp_api, "create_provider", lambda: provider)
    monkeypatch.setattr(
        whatsapp_api.linking, "business_id_for_phone_number_id",
        lambda _session, phone_number_id: business_id,
    )
    monkeypatch.setattr(
        whatsapp_api.linking, "channel_enabled",
        lambda _session, business_id: True,
    )
    monkeypatch.setattr(
        whatsapp_api.linking, "find_active_link",
        lambda _session, business_id, wa_id: None,
    )
    monkeypatch.setattr(
        whatsapp_api, "_business_name",
        lambda _session, _id: "Synthetic tenant",
    )
    monkeypatch.setattr(
        app.state, "session_factory",
        sessionmaker(bind=postgres_engine, expire_on_commit=False),
        raising=False,
    )

    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    request_count = 16
    start_together = Barrier(request_count)

    def post_once():
        # Each request runs on a separate thread/event loop. The webhook route
        # performs synchronous SQLAlchemy work, so asyncio.gather on one loop
        # would serialize the critical section and would not exercise the
        # PostgreSQL unique-key race.
        start_together.wait(timeout=15)

        async def send():
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://test",
            ) as client:
                return await client.post(
                    "/api/v1/assistant/whatsapp/webhook",
                    content=raw_body,
                    headers={
                        "content-type": "application/json",
                        "x-hub-signature-256": signature,
                    },
                )

        return asyncio.run(send())

    with ThreadPoolExecutor(max_workers=request_count) as executor:
        responses = list(executor.map(lambda _index: post_once(), range(request_count)))
    assert all(response.status_code == 200 for response in responses), [
        response.text for response in responses if response.status_code != 200
    ]
    bodies = [response.json() for response in responses]
    assert sum(body["processed"] for body in bodies) == 1
    assert sum(body["duplicate"] for body in bodies) == 15
    assert sum(body["ignored"] for body in bodies) == 0
    assert len(provider.outbox) == 1

    with Session(postgres_engine) as session:
        reservations = session.scalars(select(WhatsAppMessageReservation).where(
            WhatsAppMessageReservation.business_id == business_id,
            WhatsAppMessageReservation.idempotency_key == f"whatsapp:{wamid}:intro",
        )).all()
        assert len(reservations) == 1



def test_postgres_provider_rejection_compensates_included_service_quota(
    postgres_engine, monkeypatch,
):
    from app import whatsapp_api
    from app.whatsapp_transport import WhatsAppDeliveryRejected

    fixed_now = datetime.now(UTC)
    with Session(postgres_engine) as session:
        business = _business(session)
        business_id = business.id
        session.add(PlatformTenantLimitOverride(
            business_id=business_id,
            limit_key="whatsapp.service.basic.monthly",
            limit_value=1, is_active=True, actor_subject=str(uuid4()),
            reason=f"Provider rejection service quota {uuid4().hex}",
        ))
        session.commit()

    class RejectingProvider:
        def send_text(self, **_kwargs):
            raise WhatsAppDeliveryRejected("synthetic provider rejection")

    with Session(postgres_engine) as session:
        whatsapp_api._send_text(
            session, RejectingProvider(), business_id=business_id,
            to_wa_id=uuid4().hex, body="synthetic rejected service message",
            idempotency_key=uuid4().hex,
        )

    with Session(postgres_engine) as session:
        assert current_usage(
            session, business_id=business_id, now=fixed_now,
        )["service"] == 0


def test_postgres_provider_rejection_refunds_prepaid_offer_credit(
    postgres_engine,
):
    from app import whatsapp_api
    from app.whatsapp_transport import WhatsAppDeliveryRejected

    fixed_now = datetime.now(UTC)
    with Session(postgres_engine) as session:
        business = _business(session, "EGP")
        _assign_default_trial(session, business)
        business_id = business.id
        session.add(PlatformTenantLimitOverride(
            business_id=business_id,
            limit_key="whatsapp.offer.basic.monthly",
            limit_value=1, is_active=True, actor_subject=str(uuid4()),
            reason=f"Provider rejection offer credit {uuid4().hex}",
        ))
        session.commit()
        assert apply_verified_top_up(
            session, business_id=business_id, provider_event_id=uuid4().hex,
            quantity=TOP_UP_MESSAGES, amount_minor=TOP_UP_PRICES_MINOR["EGP"],
            currency_code="EGP", signature_verified=True,
        ) is True
        assert reserve_message(
            session, business_id=business_id, plan_tier="basic",
            category="offer", currency_code="EGP",
            idempotency_key=uuid4().hex, now=fixed_now,
        ) == "included"

    class RejectingProvider:
        def send_text(self, **_kwargs):
            raise WhatsAppDeliveryRejected("synthetic provider rejection")

    rejected_key = uuid4().hex
    with Session(postgres_engine) as session:
        whatsapp_api._send_text(
            session, RejectingProvider(), business_id=business_id,
            to_wa_id=uuid4().hex, body="synthetic rejected prepaid offer",
            category="offer", idempotency_key=rejected_key,
        )

    with Session(postgres_engine) as session:
        account = session.scalar(select(WhatsAppCreditAccount).where(
            WhatsAppCreditAccount.business_id == business_id,
            WhatsAppCreditAccount.currency_code == "EGP",
        ))
        assert account is not None and account.balance == TOP_UP_MESSAGES
        refunds = session.scalars(select(WhatsAppCreditEvent).where(
            WhatsAppCreditEvent.business_id == business_id,
            WhatsAppCreditEvent.event_type == "refund",
        )).all()
        assert len(refunds) == 1
        assert current_usage(
            session, business_id=business_id, now=fixed_now,
        )["offer"] == 1



def test_postgres_concurrent_quota_reservations_are_isolated_between_tenants(
    postgres_engine,
):
    """Concurrent usage in one copy must not consume another copy's quota."""
    from threading import Barrier

    fixed_now = datetime.now(UTC)
    caps = {"alpha": 3, "beta": 5}
    with Session(postgres_engine) as session:
        tenants = {name: _business(session) for name in caps}
        tenant_ids = {name: row.id for name, row in tenants.items()}
        for name, cap in caps.items():
            session.add(PlatformTenantLimitOverride(
                business_id=tenant_ids[name],
                limit_key="whatsapp.service.basic.monthly",
                limit_value=cap, is_active=True, actor_subject=str(uuid4()),
                reason=f"Concurrent tenant isolation {uuid4().hex}",
            ))
        session.commit()

    total = 24
    barrier = Barrier(total)

    def reserve(item: tuple[str, int]) -> tuple[str, str | None]:
        tenant, index = item
        barrier.wait(timeout=20)
        with Session(postgres_engine) as session:
            result = reserve_message(
                session, business_id=tenant_ids[tenant], plan_tier="basic",
                category="service", currency_code="EGP",
                idempotency_key=f"{tenant}-{uuid4().hex}-{index}",
                now=fixed_now,
            )
            return tenant, result

    workload = [
        (tenant, index)
        for tenant in caps
        for index in range(total // len(caps))
    ]
    with ThreadPoolExecutor(max_workers=total) as pool:
        results = list(pool.map(reserve, workload))

    for tenant, cap in caps.items():
        tenant_results = [result for name, result in results if name == tenant]
        assert tenant_results.count("included") == cap
        assert tenant_results.count(None) == total // len(caps) - cap
        with Session(postgres_engine) as session:
            usage = current_usage(
                session, business_id=tenant_ids[tenant], now=fixed_now,
            )
            assert usage["service"] == cap
            reservations = session.scalar(
                select(func.count()).select_from(WhatsAppMessageReservation).where(
                    WhatsAppMessageReservation.business_id == tenant_ids[tenant],
                )
            )
            assert reservations == cap



def test_postgres_concurrent_customer_order_conversion_creates_one_invoice(
    postgres_engine, monkeypatch,
):
    """Competing ERP conversion requests must serialize and issue one invoice."""
    import asyncio
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    import httpx
    from sqlalchemy.orm import sessionmaker

    from app.main import app
    from app.models import (
        BusinessMembership, BusinessSetting, CustomerOrder, Invoice, MembershipRole,
    )
    from app.security import AuthenticatedPrincipal

    owner = f"erp-concurrency-owner-{uuid4().hex}"
    with Session(postgres_engine) as session:
        business = _business(session)
        business_id = business.id
        # Exercise the documented legacy-core settings path: new tenants
        # correctly cannot self-enable invoices through generic settings.
        business.legacy_core_access = True
        session.add(BusinessMembership(
            business_id=business_id, user_subject=owner, role=MembershipRole.OWNER,
        ))
        session.add(BusinessSetting(
            business_id=business_id, setting_key="invoices.enabled", setting_value="true",
        ))
        session.commit()

    previous_factory = getattr(app.state, "session_factory", None)
    previous_resolver = getattr(app.state, "principal_resolver", None)
    app.state.session_factory = sessionmaker(bind=postgres_engine, expire_on_commit=False)
    app.state.principal_resolver = lambda request: AuthenticatedPrincipal(owner)

    def request(method: str, path: str, body: dict) -> tuple[int, dict]:
        async def send():
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://test",
            ) as client:
                response = await client.request(method, path, json=body)
                return response.status_code, response.json()
        return asyncio.run(send())

    try:
        created_status, created = request(
            "POST",
            f"/api/v1/businesses/{business_id}/orders",
            {
                "order_number": f"ERP-RACE-{uuid4().hex[:10]}",
                "currency_code": "EGP",
                "lines": [{
                    "description": "Synthetic delivery item",
                    "quantity": "1",
                    "unit_price": "25.00",
                }],
            },
        )
        assert created_status == 201, created
        order_id = created["id"]

        request_count = 2
        barrier = Barrier(request_count)

        def convert_once(_index: int) -> tuple[int, dict]:
            barrier.wait(timeout=15)
            return request(
                "POST", f"/api/v1/businesses/{business_id}/orders/{order_id}/convert", {},
            )

        with ThreadPoolExecutor(max_workers=request_count) as pool:
            results = list(pool.map(convert_once, range(request_count)))

        assert sorted(status for status, _ in results) == [200, 409], results
        successful = [body for status, body in results if status == 200]
        assert len(successful) == 1
        with Session(postgres_engine) as session:
            order = session.get(CustomerOrder, order_id)
            assert order is not None and order.status == "fulfilled"
            assert order.converted_invoice_id is not None
            assert session.scalar(
                select(func.count()).select_from(Invoice).where(
                    Invoice.business_id == business_id,
                )
            ) == 1
    finally:
        if previous_factory is None:
            if hasattr(app.state, "session_factory"):
                delattr(app.state, "session_factory")
        else:
            app.state.session_factory = previous_factory
        if previous_resolver is None:
            if hasattr(app.state, "principal_resolver"):
                delattr(app.state, "principal_resolver")
        else:
            app.state.principal_resolver = previous_resolver
