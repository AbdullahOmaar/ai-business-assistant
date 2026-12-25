"""Atomic, tenant-scoped WhatsApp service and offer allowance accounting.

The monthly included allowances are fixed product defaults. Offer allowance
is independent from service allowance; prepaid top-up credits are separate
and never turn either allowance into an unlimited plan. Payment-provider
verification stays at the adapter boundary: only a verified provider event
may be passed to apply_verified_top_up().
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    delete,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.models.base import Base

SERVICE_CAPS = {"basic": 300, "growth": 1_000, "pro": 2_000}
OFFER_CAPS = {"basic": 10, "growth": 30, "pro": 60}
TOP_UP_MESSAGES = 100
TOP_UP_PRICES_MINOR = {"EGP": 49_000, "SAR": 3_000}
TRIAL_DAYS = 14
CATEGORIES = frozenset({"service", "offer"})


class WhatsAppUsageCounter(Base):
    __tablename__ = "whatsapp_usage_counters"
    __table_args__ = (
        UniqueConstraint("business_id", "period_start", "category", name="uq_wa_usage_period_category"),
        CheckConstraint("category IN ('service', 'offer')", name="ck_wa_usage_category"),
        CheckConstraint("used >= 0", name="ck_wa_usage_nonnegative"),
        Index("ix_wa_usage_business_period", "business_id", "period_start"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    business_id: Mapped[UUID] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False)
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    category: Mapped[str] = mapped_column(String(12), nullable=False)
    used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class WhatsAppMessageReservation(Base):
    __tablename__ = "whatsapp_message_reservations"
    __table_args__ = (
        UniqueConstraint("business_id", "idempotency_key", name="uq_wa_message_reservation_key"),
        CheckConstraint("category IN ('service', 'offer')", name="ck_wa_reservation_category"),
        Index("ix_wa_reservations_business_period", "business_id", "period_start"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    business_id: Mapped[UUID] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    category: Mapped[str] = mapped_column(String(12), nullable=False)
    period_start: Mapped[date] = mapped_column(Date, nullable=False)


class WhatsAppCreditAccount(Base):
    __tablename__ = "whatsapp_credit_accounts"
    __table_args__ = (
        UniqueConstraint("business_id", "currency_code", name="uq_wa_credit_account_currency"),
        CheckConstraint("balance >= 0", name="ck_wa_credit_balance_nonnegative"),
        CheckConstraint("currency_code IN ('EGP', 'SAR')", name="ck_wa_credit_currency"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    business_id: Mapped[UUID] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False)
    currency_code: Mapped[str] = mapped_column(String(3), nullable=False)
    balance: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class WhatsAppCreditEvent(Base):
    __tablename__ = "whatsapp_credit_events"
    __table_args__ = (
        UniqueConstraint("business_id", "idempotency_key", name="uq_wa_credit_event_idempotency"),
        CheckConstraint("event_type IN ('top_up', 'spend', 'refund')", name="ck_wa_credit_event_type"),
        CheckConstraint("quantity > 0", name="ck_wa_credit_event_quantity_positive"),
        Index("ix_wa_credit_events_business_created", "business_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    business_id: Mapped[UUID] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    event_type: Mapped[str] = mapped_column(String(12), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    currency_code: Mapped[str] = mapped_column(String(3), nullable=False)
    provider_event_id: Mapped[str | None] = mapped_column(String(160), nullable=True, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


def resolve_whatsapp_limit(session: Session, *, business_id: UUID, key: str, default: int) -> int:
    """Resolve an audited tenant override, then published plan value, then product default."""
    from app.platform_plan_resolution import assigned_plan_limit, require_platform_plan_schema, tenant_limit_override

    require_platform_plan_schema(session)
    override = tenant_limit_override(session, business_id=business_id, limit_key=key)
    configured = override if override is not None else assigned_plan_limit(
        session, business_id=business_id, limit_key=key
    )
    value = default if configured is None else int(configured)
    if value < 1:
        raise ValueError("Invalid platform WhatsApp limit: " + key)
    return value


def resolve_plan_tier(session: Session, *, business_id: UUID) -> str:
    from app.models.platform_plans import PlatformPlan
    from app.platform_plan_resolution import (
        active_plan_assignment, current_plan_assignment, require_platform_plan_schema,
    )

    require_platform_plan_schema(session)
    current = current_plan_assignment(session, business_id=business_id)
    assignment = active_plan_assignment(session, business_id=business_id)
    if current is not None and assignment is None:
        raise ValueError("WhatsApp sending is disabled for an inactive platform plan assignment.")
    if assignment is None:
        # Preserve the existing legacy no-assignment policy while the schema is
        # present; that separate product decision remains Owner-reserved.
        return "basic"
    plan = session.get(PlatformPlan, assignment.plan_id)
    if plan is None:
        raise ValueError("WhatsApp sending is disabled because the assigned plan is missing.")
    # A published default-trial plan is an explicit product designation,
    # not a commercial tier name. Resolve it to the Basic allowance while
    # preserving fail-closed handling for arbitrary unknown plan keys.
    if bool(getattr(plan, "is_default_trial", False)):
        return "basic"
    key = (plan.plan_key or "").strip().lower()
    tier = {
        "starter": "basic", "standard": "basic", "basic": "basic",
        "aiba-demo-trial": "basic",
        "growth": "growth", "pro": "pro", "premium": "pro",
    }.get(key)
    if tier is None:
        raise ValueError("WhatsApp sending is disabled for an unsupported platform plan tier.")
    return tier


def trial_end_at(starts_at: datetime, *, trial_days: int = TRIAL_DAYS) -> datetime:
    if trial_days < 1:
        raise ValueError("Trial duration must be positive.")
    if trial_days == 10:
        raise ValueError("A 10-day trial is prohibited.")
    return starts_at + timedelta(days=trial_days)


def _period_start(now: datetime | None = None) -> date:
    current = now or datetime.now(timezone.utc)
    return date(current.year, current.month, 1)


def _atomic_counter_insert(session: Session, *, business_id: UUID, period_start: date, category: str, cap: int) -> bool:
    table = WhatsAppUsageCounter.__table__
    values = {"id": uuid4(), "business_id": business_id, "period_start": period_start, "category": category, "used": 1}
    dialect = session.get_bind().dialect.name
    if dialect == "postgresql":
        statement = pg_insert(table).values(**values)
    elif dialect == "sqlite":
        statement = sqlite_insert(table).values(**values)
    else:
        raise RuntimeError("WhatsApp atomic allowance counters require PostgreSQL or SQLite.")
    statement = statement.on_conflict_do_update(
        index_elements=[table.c.business_id, table.c.period_start, table.c.category],
        set_={"used": table.c.used + 1},
        where=table.c.used < cap,
    ).returning(table.c.id)
    return session.execute(statement).scalar_one_or_none() is not None


def _credit_event(session: Session, *, business_id: UUID, idempotency_key: str, event_type: str, quantity: int, currency_code: str, provider_event_id: str | None = None) -> bool:
    table = WhatsAppCreditEvent.__table__
    values = {
        "id": uuid4(),
        "business_id": business_id,
        "idempotency_key": idempotency_key,
        "event_type": event_type,
        "quantity": quantity,
        "currency_code": currency_code,
        "provider_event_id": provider_event_id,
    }
    dialect = session.get_bind().dialect.name
    if dialect == "postgresql":
        statement = pg_insert(table).values(**values)
    elif dialect == "sqlite":
        statement = sqlite_insert(table).values(**values)
    else:
        raise RuntimeError("WhatsApp credit events require PostgreSQL or SQLite.")
    inserted = session.execute(
        statement.on_conflict_do_nothing().returning(table.c.id)
    ).scalar_one_or_none()
    return inserted is not None


def apply_verified_top_up(
    session: Session,
    *,
    business_id: UUID,
    provider_event_id: str,
    quantity: int,
    amount_minor: int,
    currency_code: str,
    signature_verified: bool,
) -> bool:
    """Apply one verified 100-message purchase exactly once.

    Returns False for a replay. It deliberately does not verify a payment
    signature itself; the selected payment provider adapter must do so first.
    """
    if not signature_verified:
        raise ValueError("Unverified payment webhook is not accepted.")
    expected_quantity = resolve_whatsapp_limit(
        session, business_id=business_id, key="whatsapp.topup.messages", default=TOP_UP_MESSAGES
    )
    expected_price = resolve_whatsapp_limit(
        session, business_id=business_id, key="whatsapp.topup." + currency_code.lower() + "_minor",
        default=TOP_UP_PRICES_MINOR.get(currency_code, 0),
    ) if currency_code in TOP_UP_PRICES_MINOR else 0
    if quantity != expected_quantity or currency_code not in TOP_UP_PRICES_MINOR:
        raise ValueError("Unsupported WhatsApp top-up package.")
    if amount_minor != expected_price:
        raise ValueError("WhatsApp top-up amount does not match the fixed package price.")
    if not _credit_event(
        session, business_id=business_id, idempotency_key=f"provider:{provider_event_id}",
        event_type="top_up", quantity=quantity, currency_code=currency_code,
        provider_event_id=provider_event_id,
    ):
        return False
    table = WhatsAppCreditAccount.__table__
    dialect = session.get_bind().dialect.name
    values = {"id": uuid4(), "business_id": business_id, "currency_code": currency_code, "balance": quantity}
    if dialect == "postgresql":
        statement = pg_insert(table).values(**values)
    elif dialect == "sqlite":
        statement = sqlite_insert(table).values(**values)
    else:
        raise RuntimeError("WhatsApp credit accounts require PostgreSQL or SQLite.")
    statement = statement.on_conflict_do_update(
        index_elements=[table.c.business_id, table.c.currency_code],
        set_={"balance": table.c.balance + quantity},
    )
    session.execute(statement)
    session.commit()
    return True


def reserve_message(
    session: Session,
    *,
    business_id: UUID,
    plan_tier: str,
    category: str,
    currency_code: str,
    idempotency_key: str,
    now: datetime | None = None,
) -> str | None:
    """Atomically reserve an included message or one prepaid offer credit.

    Returns 'included', 'credit', or None when the tenant has no allowance.
    The caller must use a unique idempotency key per attempted outbound send.
    """
    tier = plan_tier.strip().lower()
    if category not in CATEGORIES or tier not in SERVICE_CAPS:
        raise ValueError("Unknown WhatsApp plan tier or message category.")
    period = _period_start(now)
    reservation_table = WhatsAppMessageReservation.__table__
    dialect = session.get_bind().dialect.name
    reservation_values = {
        "id": uuid4(), "business_id": business_id, "idempotency_key": idempotency_key,
        "category": category, "period_start": period,
    }
    if dialect == "postgresql":
        reservation_insert = pg_insert(reservation_table).values(**reservation_values)
    elif dialect == "sqlite":
        reservation_insert = sqlite_insert(reservation_table).values(**reservation_values)
    else:
        raise RuntimeError("WhatsApp idempotency reservations require PostgreSQL or SQLite.")
    reserved = session.execute(
        reservation_insert.on_conflict_do_nothing(
            index_elements=[reservation_table.c.business_id, reservation_table.c.idempotency_key]
        ).returning(reservation_table.c.id)
    ).scalar_one_or_none()
    if reserved is None:
        session.rollback()
        return "duplicate"

    default_cap = SERVICE_CAPS[tier] if category == "service" else OFFER_CAPS[tier]
    limit_key = "whatsapp." + category + "." + tier + ".monthly"
    cap = resolve_whatsapp_limit(session, business_id=business_id, key=limit_key, default=default_cap)
    if _atomic_counter_insert(session, business_id=business_id, period_start=period, category=category, cap=cap):
        session.commit()
        return "included"
    if category != "offer" or currency_code not in TOP_UP_PRICES_MINOR:
        session.rollback()
        return None

    if not _credit_event(
        session, business_id=business_id, idempotency_key=f"spend:{idempotency_key}",
        event_type="spend", quantity=1, currency_code=currency_code,
    ):
        session.rollback()
        return None
    account = session.execute(
        update(WhatsAppCreditAccount)
        .where(
            WhatsAppCreditAccount.business_id == business_id,
            WhatsAppCreditAccount.currency_code == currency_code,
            WhatsAppCreditAccount.balance >= 1,
        )
        .values(balance=WhatsAppCreditAccount.balance - 1)
        .returning(WhatsAppCreditAccount.id)
    ).scalar_one_or_none()
    if account is None:
        session.rollback()
        return None
    session.commit()
    return "credit"



def compensate_failed_send(
    session: Session,
    *,
    business_id: UUID,
    idempotency_key: str,
) -> bool:
    """Release a reservation only after a provider explicitly rejects delivery.

    The reservation row is the once-only compensation claim. Included
    allowance is decremented; prepaid credit is refunded through a unique
    ledger event. Ambiguous transport failures must not call this function.
    """
    reservation_table = WhatsAppMessageReservation.__table__
    reservation = session.execute(
        delete(reservation_table).where(
            reservation_table.c.business_id == business_id,
            reservation_table.c.idempotency_key == idempotency_key,
        ).returning(
            reservation_table.c.period_start,
            reservation_table.c.category,
        )
    ).first()
    if reservation is None:
        session.rollback()
        return False

    spend = session.scalar(select(WhatsAppCreditEvent).where(
        WhatsAppCreditEvent.business_id == business_id,
        WhatsAppCreditEvent.idempotency_key == f"spend:{idempotency_key}",
        WhatsAppCreditEvent.event_type == "spend",
    ))
    if spend is not None:
        session.add(WhatsAppCreditEvent(
            business_id=business_id,
            idempotency_key=f"refund:{idempotency_key}",
            event_type="refund",
            quantity=spend.quantity,
            currency_code=spend.currency_code,
        ))
        account = session.execute(
            update(WhatsAppCreditAccount)
            .where(
                WhatsAppCreditAccount.business_id == business_id,
                WhatsAppCreditAccount.currency_code == spend.currency_code,
            )
            .values(balance=WhatsAppCreditAccount.balance + spend.quantity)
            .returning(WhatsAppCreditAccount.id)
        ).scalar_one_or_none()
        if account is None:
            session.rollback()
            raise RuntimeError("WhatsApp prepaid credit account missing during compensation.")
    else:
        counter = session.execute(
            update(WhatsAppUsageCounter)
            .where(
                WhatsAppUsageCounter.business_id == business_id,
                WhatsAppUsageCounter.period_start == reservation.period_start,
                WhatsAppUsageCounter.category == reservation.category,
                WhatsAppUsageCounter.used > 0,
            )
            .values(used=WhatsAppUsageCounter.used - 1)
            .returning(WhatsAppUsageCounter.id)
        ).scalar_one_or_none()
        if counter is None:
            session.rollback()
            raise RuntimeError("WhatsApp allowance counter missing during compensation.")

    session.commit()
    return True


def current_usage(session: Session, *, business_id: UUID, now: datetime | None = None) -> dict[str, int]:
    period = _period_start(now)
    rows = session.execute(
        select(WhatsAppUsageCounter.category, WhatsAppUsageCounter.used).where(
            WhatsAppUsageCounter.business_id == business_id,
            WhatsAppUsageCounter.period_start == period,
        )
    ).all()
    usage = {"service": 0, "offer": 0}
    usage.update({category: used for category, used in rows})
    return usage
