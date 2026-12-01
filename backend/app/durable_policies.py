"""Model-cost routing + model lifecycle policy (D2, 3A-960).

Two policies, both owned by this module:

1. **Routing** (task type -> model tier -> monthly budget): the global
   defaults live here in code; a business may override them with one
   ``model_routing_policies`` row per task type (owner-only PUT). The
   pattern is the transport settings one: code default + per-business
   override row.
2. **Lifecycle** (which tiers are allowed / deprecated): append-only
   versioned rows in ``model_lifecycle_policies``. The current version
   is MAX(version); a run records the version it executed under in its
   audit event. D2 governs *tiers* only — the tier -> provider-model
   mapping arrives with D5 (BYOK), when real provider keys exist.

**Cost accounting is an estimate, never a bill.** There is no provider
key in D2, so no real cost exists yet. Each run records an estimated
cost from the trial rate card below (cents per executed step, by tier)
in its row AND in the audit log (``durable_run.cost``). The monthly
budget is enforced against those recorded estimates: a start that
would exceed the budget is refused with 409. The rate card is
versioned; when real provider pricing arrives (D5), the card version
bumps and old estimates stay readable as v1.
"""
from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import provider_registry
from app.models import (
    DurableRun,
    ModelLifecyclePolicy,
    ModelRoutingPolicy,
    ModelTierModel,
)
from app.models.durable import MODEL_TIERS, ROUTING_TASK_TYPES

#: The trial rate card (D2). Cents per executed workflow step, by tier.
#: v1 exists only so budgets can be exercised before any provider key
#: exists (D5) — it is NOT a provider price list.
RATE_CARD_VERSION = 1
CENTS_PER_STEP = {"standard": 2, "premium": 10}

#: Steps a month-end run executes (collect + build draft + publish).
#: The approval hook wait is free — it consumes no step.
MONTH_END_STEP_COUNT = 3

#: Steps an audit-preparation run executes (collect + build draft +
#: publish) — the same shape as month-end (Wave A batch 3, DRN-017).
AUDIT_PREPARATION_STEP_COUNT = 3

#: Code defaults: one entry per task type (tier + monthly budget cents).
#: $100/month at the standard rate is ~1,250 month-end runs — generous
#: for a trial; an owner tightens it per business with a PUT.
DEFAULT_ROUTING: dict[str, dict[str, int | str]] = {
    "month_end_report": {"model_tier": "standard", "monthly_budget_cents": 10_000},
    "audit_preparation": {"model_tier": "standard", "monthly_budget_cents": 10_000},
}

#: Code defaults for the tier -> provider-model mapping (D5, 3A-961).
#: Mirrored by the ``model_tier_models`` rows seeded in migration
#: 0027 (standard <- openai/gpt-4.1-mini, premium <- openai/gpt-4.1 —
#: the manager-approved mapping). The DB row wins when present, so
#: a database built with ``create_all`` (tests) behaves the same
#: without the migration seed. Values come from the provider
#: registry (3A-967) so the openai defaults live in exactly one
#: place.
DEFAULT_TIER_MODELS: dict[str, tuple[str, str]] = {
    tier: ("openai", model)
    for tier, model in provider_registry.get_provider("openai").tier_models.items()
}


def model_for_tier(session: Session, tier: str) -> tuple[str, str]:
    """The (provider, model) a tier resolves to: the
    ``model_tier_models`` row when one exists, else the code
    default above."""
    validate_tier(tier)
    row = session.scalar(select(ModelTierModel).where(
        ModelTierModel.tier == tier,
    ))
    if row is None:
        return DEFAULT_TIER_MODELS[tier]
    return (row.provider, row.model)


def model_for_provider(
    session: Session, provider: str, tier: str
) -> tuple[str, str]:
    """The (provider, model) for one provider + tier (3A-967).

    The ``model_tier_models`` row wins ONLY when it names this
    provider — the seeded rows name openai, so an openai resolution
    is exactly ``model_for_tier``'s behavior, while a gemini
    resolution takes the registry's code default for gemini
    instead of leaking the openai model name into a gemini call.
    """
    validate_tier(tier)
    row = session.scalar(select(ModelTierModel).where(
        ModelTierModel.tier == tier,
    ))
    if row is not None and row.provider == provider:
        return (provider, row.model)
    return (provider, provider_registry.default_model(provider, tier))


class RoutingError(ValueError):
    """Unknown task type / tier, or a budget that would be exceeded."""


def validate_task_type(task_type: str) -> str:
    if task_type not in ROUTING_TASK_TYPES:
        raise RoutingError(f"unknown routing task type '{task_type}'")
    return task_type


def validate_tier(tier: str) -> str:
    if tier not in MODEL_TIERS:
        raise RoutingError(f"unknown model tier '{tier}'")
    return tier


def routing_for(
    session: Session, *, business_id: UUID, task_type: str
) -> dict[str, int | str]:
    """Effective routing for one business + task type: the override row
    when one exists, else the code default."""
    validate_task_type(task_type)
    row = session.scalar(select(ModelRoutingPolicy).where(
        ModelRoutingPolicy.business_id == business_id,
        ModelRoutingPolicy.task_type == task_type,
    ))
    if row is None:
        return dict(DEFAULT_ROUTING[task_type])
    return {
        "model_tier": row.model_tier,
        "monthly_budget_cents": row.monthly_budget_cents,
    }


def set_routing(
    session: Session, *, business_id: UUID, task_type: str,
    model_tier: str, monthly_budget_cents: int, updated_by_subject: str,
) -> ModelRoutingPolicy:
    """Create or replace one business's routing override (owner-only
    callers; the API enforces the role). Upsert by (business, task)."""
    validate_task_type(task_type)
    validate_tier(model_tier)
    if monthly_budget_cents < 0:
        raise RoutingError("monthly budget must be zero or more cents")
    row = session.scalar(select(ModelRoutingPolicy).where(
        ModelRoutingPolicy.business_id == business_id,
        ModelRoutingPolicy.task_type == task_type,
    ))
    if row is None:
        row = ModelRoutingPolicy(
            business_id=business_id, task_type=task_type,
            model_tier=model_tier, monthly_budget_cents=monthly_budget_cents,
            updated_by_subject=updated_by_subject,
        )
        session.add(row)
    else:
        row.model_tier = model_tier
        row.monthly_budget_cents = monthly_budget_cents
        row.updated_by_subject = updated_by_subject
    session.flush()
    return row


def estimate_run_cost_cents(*, model_tier: str, steps: int = MONTH_END_STEP_COUNT) -> int:
    """Trial estimate for a run of ``steps`` steps at ``model_tier``."""
    validate_tier(model_tier)
    return CENTS_PER_STEP[model_tier] * steps


def spent_this_month_cents(
    session: Session, *, business_id: UUID, now: datetime | None = None,
) -> int:
    """Recorded estimates for this business in the current calendar
    month: completed runs carry their recorded estimate; runs still
    in flight count at their maximum estimate, so a budget cannot be
    overrun by starting runs faster than they finish."""
    moment = now or datetime.now(UTC)
    month_start = moment.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    rows = session.scalars(select(DurableRun).where(
        DurableRun.business_id == business_id,
        DurableRun.created_at >= month_start,
    )).all()
    total = 0
    for row in rows:
        if row.status in ("completed", "changes_requested"):
            total += row.estimated_cost_cents
        elif row.status == "running":
            total += estimate_run_cost_cents(model_tier=row.model_tier)
        # failed / cancelled runs cost nothing: their steps never
        # published, and a failed run's partial estimate is not kept.
    return total


def check_budget(
    session: Session, *, business_id: UUID, task_type: str,
    now: datetime | None = None,
) -> dict[str, int | str]:
    """Refuse (RoutingError) when one more run would exceed the
    business's monthly budget for this task type. Returns the
    effective routing + the new run's maximum estimate."""
    routing = routing_for(session, business_id=business_id, task_type=task_type)
    tier = str(routing["model_tier"])
    budget = int(routing["monthly_budget_cents"])
    max_cost = estimate_run_cost_cents(model_tier=tier)
    spent = spent_this_month_cents(session, business_id=business_id, now=now)
    if spent + max_cost > budget:
        raise RoutingError(
            f"monthly budget for '{task_type}' would be exceeded"
            f" (spent {spent}c + {max_cost}c > budget {budget}c)"
        )
    return {**routing, "max_cost_cents": max_cost, "spent_cents": spent}


def current_lifecycle_policy(session: Session) -> ModelLifecyclePolicy | None:
    """The current lifecycle policy (highest version), or None when no
    version was ever seeded."""
    return session.scalar(select(ModelLifecyclePolicy).order_by(
        ModelLifecyclePolicy.version.desc()
    ).limit(1))


def lifecycle_version(session: Session) -> int:
    """Current policy version number (0 when nothing was seeded)."""
    policy = current_lifecycle_policy(session)
    return policy.version if policy is not None else 0
