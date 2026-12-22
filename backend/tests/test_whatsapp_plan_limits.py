"""Tenant-scoped WhatsApp allowance resolution through published plans."""
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Base, Business
from app.models.platform_plans import (
    PlatformPlan, PlatformPlanAssignment, PlatformPlanLimit, PlatformTenantLimitOverride,
)
from app.whatsapp_billing import (
    OFFER_CAPS, SERVICE_CAPS, TOP_UP_MESSAGES, TOP_UP_PRICES_MINOR, TRIAL_DAYS,
    reserve_message, resolve_plan_tier, resolve_whatsapp_limit,
)


def test_published_plan_and_tenant_override_control_whatsapp_allowances():
    engine = create_engine("sqlite+pysqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            business = Business(name="Dynamic WhatsApp tenant", currency_code="EGP")
            plan = PlatformPlan(
                plan_key="growth", version=1, name_ar="نمو", name_en="Growth",
                status="published", created_by_subject="platform-admin",
                updated_by_subject="platform-admin", published_at=datetime.now(UTC),
            )
            session.add_all([business, plan])
            session.flush()
            session.add_all([
                PlatformPlanLimit(plan_id=plan.id, limit_key="whatsapp.service.growth.monthly", limit_value=2),
                PlatformPlanLimit(plan_id=plan.id, limit_key="whatsapp.offer.growth.monthly", limit_value=1),
                PlatformPlanLimit(plan_id=plan.id, limit_key="whatsapp.trial_days", limit_value=21),
            ])
            session.add(PlatformPlanAssignment(
                business_id=business.id, plan_id=plan.id, status="active", is_current=True,
                starts_at=datetime.now(UTC), assigned_by_subject="platform-admin",
                reason="Test configured WhatsApp entitlements",
            ))
            session.commit()

            assert resolve_plan_tier(session, business_id=business.id) == "growth"
            assert resolve_whatsapp_limit(
                session, business_id=business.id, key="whatsapp.trial_days", default=14,
            ) == 21
            assert reserve_message(
                session, business_id=business.id, plan_tier="growth", category="service",
                currency_code="EGP", idempotency_key="service-1",
            ) == "included"
            assert reserve_message(
                session, business_id=business.id, plan_tier="growth", category="service",
                currency_code="EGP", idempotency_key="service-2",
            ) == "included"
            assert reserve_message(
                session, business_id=business.id, plan_tier="growth", category="service",
                currency_code="EGP", idempotency_key="service-3",
            ) is None

            session.add(PlatformTenantLimitOverride(
                business_id=business.id, limit_key="whatsapp.service.growth.monthly",
                limit_value=3, is_active=True, actor_subject="platform-admin",
                reason="Per-sold-copy allowance override",
            ))
            session.commit()
            assert resolve_whatsapp_limit(
                session, business_id=business.id,
                key="whatsapp.service.growth.monthly", default=1,
            ) == 3
    finally:
        engine.dispose()


def test_inactive_current_plan_fails_closed_for_whatsapp():
    engine = create_engine("sqlite+pysqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            business = Business(name="Paused WhatsApp tenant", currency_code="EGP")
            plan = PlatformPlan(
                plan_key="basic", version=1, name_ar="أساسي", name_en="Basic",
                status="published", created_by_subject="platform-admin",
                updated_by_subject="platform-admin", published_at=datetime.now(UTC),
            )
            session.add_all([business, plan])
            session.flush()
            session.add(PlatformPlanAssignment(
                business_id=business.id, plan_id=plan.id, status="paused", is_current=True,
                starts_at=datetime.now(UTC), assigned_by_subject="platform-admin",
                reason="Paused tenant must not send",
            ))
            session.commit()
            try:
                resolve_plan_tier(session, business_id=business.id)
            except ValueError as exc:
                assert "inactive platform plan" in str(exc)
            else:
                raise AssertionError("paused plan must not fall back to the basic allowance")
    finally:
        engine.dispose()


def test_whatsapp_defaults_match_owner_policy_and_admin_overrides_are_tenant_isolated():
    engine = create_engine("sqlite+pysqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            alpha = Business(name="Alpha WhatsApp tenant", currency_code="EGP")
            beta = Business(name="Beta WhatsApp tenant", currency_code="SAR")
            session.add_all([alpha, beta])
            session.flush()

            assert SERVICE_CAPS == {"basic": 300, "growth": 1_000, "pro": 2_000}
            assert OFFER_CAPS == {"basic": 10, "growth": 30, "pro": 60}
            assert TOP_UP_MESSAGES == 100
            assert TOP_UP_PRICES_MINOR == {"EGP": 49_000, "SAR": 3_000}
            assert TRIAL_DAYS == 14

            session.add_all([
                PlatformTenantLimitOverride(
                    business_id=alpha.id,
                    limit_key="whatsapp.service.basic.monthly",
                    limit_value=425,
                    is_active=True,
                    actor_subject="platform-admin",
                    reason="Synthetic per-copy service allowance test",
                ),
                PlatformTenantLimitOverride(
                    business_id=alpha.id,
                    limit_key="whatsapp.topup.egp_minor",
                    limit_value=50_000,
                    is_active=True,
                    actor_subject="platform-admin",
                    reason="Synthetic per-copy top-up configuration test",
                ),
            ])
            session.commit()

            assert resolve_whatsapp_limit(
                session, business_id=alpha.id,
                key="whatsapp.service.basic.monthly", default=SERVICE_CAPS["basic"],
            ) == 425
            assert resolve_whatsapp_limit(
                session, business_id=beta.id,
                key="whatsapp.service.basic.monthly", default=SERVICE_CAPS["basic"],
            ) == 300
            assert resolve_whatsapp_limit(
                session, business_id=alpha.id,
                key="whatsapp.topup.egp_minor", default=TOP_UP_PRICES_MINOR["EGP"],
            ) == 50_000
            assert resolve_whatsapp_limit(
                session, business_id=beta.id,
                key="whatsapp.topup.egp_minor", default=TOP_UP_PRICES_MINOR["EGP"],
            ) == 49_000
            assert resolve_whatsapp_limit(
                session, business_id=beta.id,
                key="whatsapp.topup.sar_minor", default=TOP_UP_PRICES_MINOR["SAR"],
            ) == 3_000
            assert resolve_whatsapp_limit(
                session, business_id=beta.id,
                key="whatsapp.topup.messages", default=TOP_UP_MESSAGES,
            ) == 100
    finally:
        engine.dispose()


def test_offer_topup_and_trial_overrides_are_dynamic_and_tenant_isolated():
    """Every configurable allowance resolves per tenant, including offers, top-ups and trial."""
    from app.whatsapp_billing import apply_verified_top_up, trial_end_at

    engine = create_engine("sqlite+pysqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            alpha = Business(name="Alpha configurable tenant", currency_code="EGP")
            beta = Business(name="Beta configurable tenant", currency_code="SAR")
            session.add_all([alpha, beta])
            session.flush()

            session.add_all([
                PlatformTenantLimitOverride(
                    business_id=alpha.id, limit_key="whatsapp.offer.basic.monthly",
                    limit_value=2, is_active=True, actor_subject="platform-admin",
                    reason="Synthetic offer allowance override",
                ),
                PlatformTenantLimitOverride(
                    business_id=alpha.id, limit_key="whatsapp.topup.messages",
                    limit_value=125, is_active=True, actor_subject="platform-admin",
                    reason="Synthetic top-up quantity override",
                ),
                PlatformTenantLimitOverride(
                    business_id=alpha.id, limit_key="whatsapp.topup.egp_minor",
                    limit_value=51_000, is_active=True, actor_subject="platform-admin",
                    reason="Synthetic EGP top-up price override",
                ),
                PlatformTenantLimitOverride(
                    business_id=alpha.id, limit_key="whatsapp.trial_days",
                    limit_value=21, is_active=True, actor_subject="platform-admin",
                    reason="Synthetic trial duration override",
                ),
            ])
            session.commit()

            # Alpha's offer allowance is two; beta retains the basic default of ten.
            for index in range(2):
                assert reserve_message(
                    session, business_id=alpha.id, plan_tier="basic", category="offer",
                    currency_code="EGP", idempotency_key=f"alpha-offer-{index}",
                ) == "included"
            assert reserve_message(
                session, business_id=alpha.id, plan_tier="basic", category="offer",
                currency_code="EGP", idempotency_key="alpha-offer-overflow",
            ) is None
            for index in range(10):
                assert reserve_message(
                    session, business_id=beta.id, plan_tier="basic", category="offer",
                    currency_code="SAR", idempotency_key=f"beta-offer-{index}",
                ) == "included"
            assert reserve_message(
                session, business_id=beta.id, plan_tier="basic", category="offer",
                currency_code="SAR", idempotency_key="beta-offer-overflow",
            ) is None

            # Top-up quantity and local-currency price are tenant-configurable.
            assert apply_verified_top_up(
                session, business_id=alpha.id, provider_event_id="alpha-dynamic-topup",
                quantity=125, amount_minor=51_000, currency_code="EGP",
                signature_verified=True,
            ) is True
            assert apply_verified_top_up(
                session, business_id=beta.id, provider_event_id="beta-default-topup",
                quantity=100, amount_minor=3_000, currency_code="SAR",
                signature_verified=True,
            ) is True

            assert resolve_whatsapp_limit(
                session, business_id=alpha.id, key="whatsapp.topup.messages", default=100,
            ) == 125
            assert resolve_whatsapp_limit(
                session, business_id=beta.id, key="whatsapp.topup.messages", default=100,
            ) == 100
            assert resolve_whatsapp_limit(
                session, business_id=alpha.id, key="whatsapp.trial_days", default=TRIAL_DAYS,
            ) == 21
            assert resolve_whatsapp_limit(
                session, business_id=beta.id, key="whatsapp.trial_days", default=TRIAL_DAYS,
            ) == 14
            start = datetime(2026, 12, 22, tzinfo=UTC)
            assert (trial_end_at(start, trial_days=resolve_whatsapp_limit(
                session, business_id=alpha.id, key="whatsapp.trial_days", default=TRIAL_DAYS,
            )) - start).days == 21
            assert (trial_end_at(start, trial_days=resolve_whatsapp_limit(
                session, business_id=beta.id, key="whatsapp.trial_days", default=TRIAL_DAYS,
            )) - start).days == 14
    finally:
        engine.dispose()
