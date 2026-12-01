"""Database models: durable assistant engine (D2, 3A-960).

Three tables, all additive:

- ``durable_runs``: one row per durable workflow run. The row is
  created by the API *before* the workflow starts (so the steps can
  find it by its own id — the Vercel run id only exists after
  ``workflow.start()`` returns and is written back right after).
  ``approval_token`` is the one-use hook claim: it never leaves the
  server; the approve endpoint looks it up by run id. ``result``
  holds the recorded draft until publish, then the published summary.
  ``estimated_cost_cents`` is the trial rate-card estimate (see
  ``durable_policies``) — never a provider bill.
- ``model_routing_policies``: per-business overrides of the routing
  defaults (task type -> model tier -> monthly budget). The global
  defaults live in code (``durable_policies.DEFAULT_ROUTING``), the
  same pattern as the transport settings: code default + per-business
  override row. One row per (business, task type).
- ``model_lifecycle_policies``: append-only policy versions. The
  current version is MAX(version); rows are never updated or deleted,
  so the policy a run executed under stays auditable. Version 1 is
  seeded by migration 0026: tiers only — the provider-model mapping
  arrives with D5 (BYOK).
"""
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

#: Task types the routing policy knows (closed list — D2 has one;
#: Wave A batch 3 / DRN-017 adds the second, audit preparation).
ROUTING_TASK_TYPES = ("month_end_report", "audit_preparation")

#: Model tiers the lifecycle policy knows (closed list — D2 has two).
MODEL_TIERS = ("standard", "premium")

#: Stored run states. The hook wait is not a stored state: a run with
#: status ``running`` and ``steps_completed == 2`` is waiting for its
#: human approval — the API view derives that label.
DURABLE_RUN_STATUSES = (
    "running",
    "completed",
    "failed",
    "cancelled",
    "changes_requested",
)


class DurableRun(Base):
    """One durable workflow run (month-end report in D2; audit
    preparation joins it in Wave A batch 3 / DRN-017)."""

    __tablename__ = "durable_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'completed', 'failed', 'cancelled', 'changes_requested')",
            name="ck_durable_runs_status",
        ),
        CheckConstraint(
            "workflow IN ('month_end_report', 'audit_preparation')",
            name="ck_durable_runs_workflow",
        ),
        CheckConstraint(
            "model_tier IN ('standard', 'premium')",
            name="ck_durable_runs_model_tier",
        ),
        CheckConstraint(
            "cost_basis IN ('platform', 'byok', 'unconfigured')",
            name="ck_durable_runs_cost_basis",
        ),
        CheckConstraint("steps_completed >= 0 AND steps_completed <= 3",
                        name="ck_durable_runs_steps_range"),
        CheckConstraint("estimated_cost_cents >= 0",
                        name="ck_durable_runs_cost_nonnegative"),
        UniqueConstraint("run_id", name="uq_durable_runs_run_id"),
        UniqueConstraint("approval_token", name="uq_durable_runs_approval_token"),
        Index("ix_durable_runs_business_created", "business_id", "created_at"),
        Index("ix_durable_runs_business_status", "business_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    business_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    workflow: Mapped[str] = mapped_column(String(40), nullable=False, default="month_end_report")
    run_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    approval_token: Mapped[str] = mapped_column(
        String(128), nullable=False, default=lambda: uuid4().hex
    )
    period: Mapped[str] = mapped_column(String(7), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="running")
    requester_subject: Mapped[str] = mapped_column(String(128), nullable=False)
    requester_role: Mapped[str] = mapped_column(String(16), nullable=False)
    model_tier: Mapped[str] = mapped_column(String(16), nullable=False, default="standard")
    # D5 (3A-961): which key paid for this run — the platform key,
    # a customer BYOK key (key_id points at the byok_keys row), or
    # no key at all. Set at start-time, re-resolved in the publish
    # step (the owner may rotate between start and publish).
    cost_basis: Mapped[str] = mapped_column(
        String(16), nullable=False, default="unconfigured"
    )
    key_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("byok_keys.id", ondelete="SET NULL"),
        nullable=True,
    )
    estimated_cost_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    steps_completed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=func.now(), onupdate=func.now(),
    )


class ModelRoutingPolicy(Base):
    """Per-business routing override for one task type (D2).

    The row stores only what the business changed: tier and monthly
    budget in cents. Absent a row, the code defaults in
    ``durable_policies`` apply.
    """

    __tablename__ = "model_routing_policies"
    __table_args__ = (
        CheckConstraint(
            "task_type IN ('month_end_report', 'audit_preparation')",
            name="ck_model_routing_task_type",
        ),
        CheckConstraint(
            "model_tier IN ('standard', 'premium')",
            name="ck_model_routing_model_tier",
        ),
        CheckConstraint("monthly_budget_cents >= 0",
                        name="ck_model_routing_budget_nonnegative"),
        UniqueConstraint("business_id", "task_type",
                         name="uq_model_routing_business_task"),
        Index("ix_model_routing_business", "business_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    business_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    task_type: Mapped[str] = mapped_column(String(40), nullable=False)
    model_tier: Mapped[str] = mapped_column(String(16), nullable=False)
    monthly_budget_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_by_subject: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=func.now(), onupdate=func.now(),
    )


class ModelLifecyclePolicy(Base):
    """One version of the model lifecycle policy (append-only).

    ``allowed_tiers`` / ``deprecated_tiers`` are tier names (D2 owns
    tiers; the tier -> provider-model mapping arrives with D5 BYOK).
    The current version is MAX(version); a run records the policy
    version it executed under in its audit event.
    """

    __tablename__ = "model_lifecycle_policies"
    __table_args__ = (
        UniqueConstraint("version", name="uq_model_lifecycle_version"),
        Index("ix_model_lifecycle_version", "version"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    allowed_tiers: Mapped[list] = mapped_column(JSON, nullable=False)
    deprecated_tiers: Mapped[list] = mapped_column(JSON, nullable=False)
    notes: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    created_by_subject: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
