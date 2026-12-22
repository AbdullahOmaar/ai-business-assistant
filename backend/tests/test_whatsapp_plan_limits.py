"""Tenant-scoped WhatsApp allowance resolution through published plans."""
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Base, Business
from app.models.platform_plans import (
    PlatformPlan, PlatformPlanAssignment, PlatformPlanLimit, PlatformTenantLimitOverride,
)
from app.whatsapp_billing import reserve_message, resolve_plan_tier, resolve_whatsapp_limit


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
