"""PostgreSQL-backed, tenant-bound queue claim/lease/recovery primitives.

Callers must commit immediately after claim_next_job() to persist the lease and
release the row lock before executing work. Step effects and record_step_result()
must share one DB transaction for database-only idempotency. External side effects
still require their own idempotency key/outbox contract.
"""
import hashlib
import json
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.models import DurableQueueJob, DurableQueueStep


class QueueLeaseLost(RuntimeError):
    pass


class QueueIdempotencyConflict(ValueError):
    pass


def _hash(value: dict) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()


def enqueue_job(
    session: Session, *, business_id: UUID, job_type: str, payload: dict,
    idempotency_key: str, max_attempts: int = 5, run_after: datetime | None = None,
) -> DurableQueueJob:
    if not job_type or len(job_type) > 80 or not idempotency_key or len(idempotency_key) > 128:
        raise ValueError("invalid job type or idempotency key")
    if max_attempts < 1:
        raise ValueError("max_attempts must be positive")
    payload_hash = _hash(payload)
    table = DurableQueueJob.__table__
    values = {
        "id": uuid4(),
        "business_id": business_id,
        "job_type": job_type,
        "payload": payload,
        "payload_hash": payload_hash,
        "idempotency_key": idempotency_key,
        "max_attempts": max_attempts,
        "run_after": run_after or datetime.now(UTC),
    }
    dialect = session.get_bind().dialect.name
    if dialect == "postgresql":
        statement = pg_insert(table).values(**values)
    elif dialect == "sqlite":
        statement = sqlite_insert(table).values(**values)
    else:
        raise RuntimeError("Durable queue idempotency requires PostgreSQL or SQLite.")
    inserted_id = session.execute(
        statement.on_conflict_do_nothing(
            index_elements=[
                table.c.business_id, table.c.job_type, table.c.idempotency_key,
            ]
        ).returning(table.c.id)
    ).scalar_one_or_none()
    if inserted_id is not None:
        return session.get(DurableQueueJob, inserted_id)

    # INSERT .. ON CONFLICT serializes concurrent first writers. Under
    # PostgreSQL READ COMMITTED, this follow-up statement sees the winner.
    existing = session.scalar(select(DurableQueueJob).where(
        DurableQueueJob.business_id == business_id,
        DurableQueueJob.job_type == job_type,
        DurableQueueJob.idempotency_key == idempotency_key,
    ).with_for_update())
    if existing is None:
        raise RuntimeError("Queue idempotency conflict row was not visible after insert.")
    if existing.payload_hash != payload_hash:
        raise QueueIdempotencyConflict("idempotency key was already used with a different payload")
    return existing


def recover_expired_jobs(
    session: Session, *, business_id: UUID, now: datetime | None = None,
) -> dict[str, int]:
    """Requeue expired leases and dead-letter exhausted attempts for one tenant."""
    current = now or datetime.now(UTC)
    exhausted = session.execute(update(DurableQueueJob).where(
        DurableQueueJob.business_id == business_id,
        DurableQueueJob.status == "leased",
        DurableQueueJob.lease_expires_at <= current,
        DurableQueueJob.attempts >= DurableQueueJob.max_attempts,
    ).values(status="failed", lease_owner=None, lease_expires_at=None, last_error_code="lease_expired_max_attempts"))
    requeued = session.execute(update(DurableQueueJob).where(
        DurableQueueJob.business_id == business_id,
        DurableQueueJob.status == "leased",
        DurableQueueJob.lease_expires_at <= current,
        DurableQueueJob.attempts < DurableQueueJob.max_attempts,
    ).values(status="queued", lease_owner=None, lease_expires_at=None, run_after=current, last_error_code="lease_expired"))
    return {"requeued": requeued.rowcount or 0, "failed": exhausted.rowcount or 0}


def claim_next_job(
    session: Session, *, business_id: UUID, worker_id: str, lease_seconds: int = 60,
    now: datetime | None = None,
) -> DurableQueueJob | None:
    """Atomically claim one job for exactly one tenant using SELECT FOR UPDATE SKIP LOCKED."""
    if not worker_id or len(worker_id) > 128 or lease_seconds < 1:
        raise ValueError("worker_id and positive lease_seconds are required")
    current = now or datetime.now(UTC)
    recover_expired_jobs(session, business_id=business_id, now=current)
    candidate = session.scalar(select(DurableQueueJob).where(
        DurableQueueJob.business_id == business_id,
        DurableQueueJob.status == "queued",
        DurableQueueJob.run_after <= current,
        DurableQueueJob.attempts < DurableQueueJob.max_attempts,
    ).order_by(DurableQueueJob.run_after, DurableQueueJob.created_at, DurableQueueJob.id)
     .with_for_update(skip_locked=True).limit(1))
    if candidate is None:
        return None
    candidate.status = "leased"
    candidate.lease_owner = worker_id
    candidate.lease_expires_at = current + timedelta(seconds=lease_seconds)
    candidate.attempts += 1
    session.flush()
    return candidate


def record_step_result(
    session: Session, *, business_id: UUID, job_id: UUID, worker_id: str,
    step_key: str, input_fingerprint: str, result: dict,
    now: datetime | None = None,
) -> dict:
    """Persist a replay-safe step result bound to the live tenant lease."""
    current = now or datetime.now(UTC)
    job = session.scalar(select(DurableQueueJob).where(
        DurableQueueJob.id == job_id,
        DurableQueueJob.business_id == business_id,
        DurableQueueJob.status == "leased",
        DurableQueueJob.lease_owner == worker_id,
        DurableQueueJob.lease_expires_at > current,
    ))
    if job is None:
        raise QueueLeaseLost("job lease is absent, expired, or belongs to another tenant/worker")
    prior = session.scalar(select(DurableQueueStep).where(
        DurableQueueStep.business_id == business_id,
        DurableQueueStep.job_id == job_id,
        DurableQueueStep.step_key == step_key,
    ))
    if prior is not None:
        if prior.input_fingerprint != input_fingerprint:
            raise QueueIdempotencyConflict("step key was replayed with different input")
        return prior.result
    session.add(DurableQueueStep(
        business_id=business_id, job_id=job_id, step_key=step_key,
        input_fingerprint=input_fingerprint, result=result,
    ))
    session.flush()
    return result



def renew_lease(
    session: Session, *, business_id: UUID, job_id: UUID, worker_id: str,
    lease_seconds: int = 60, now: datetime | None = None,
) -> datetime:
    """Extend a live lease; stale workers cannot resurrect expired ownership."""
    if lease_seconds < 1:
        raise ValueError("lease_seconds must be positive")
    current = now or datetime.now(UTC)
    expiry = current + timedelta(seconds=lease_seconds)
    changed = session.execute(update(DurableQueueJob).where(
        DurableQueueJob.id == job_id,
        DurableQueueJob.business_id == business_id,
        DurableQueueJob.status == "leased",
        DurableQueueJob.lease_owner == worker_id,
        DurableQueueJob.lease_expires_at > current,
    ).values(lease_expires_at=expiry))
    if changed.rowcount != 1:
        raise QueueLeaseLost("job lease is absent, expired, or belongs to another tenant/worker")
    return expiry


def complete_job(
    session: Session, *, business_id: UUID, job_id: UUID, worker_id: str,
    now: datetime | None = None,
) -> None:
    current = now or datetime.now(UTC)
    changed = session.execute(update(DurableQueueJob).where(
        DurableQueueJob.id == job_id,
        DurableQueueJob.business_id == business_id,
        DurableQueueJob.status == "leased",
        DurableQueueJob.lease_owner == worker_id,
        DurableQueueJob.lease_expires_at > current,
    ).values(status="completed", lease_owner=None, lease_expires_at=None, completed_at=current))
    if changed.rowcount != 1:
        raise QueueLeaseLost("job lease is absent, expired, or belongs to another tenant/worker")


def fail_job(
    session: Session, *, business_id: UUID, job_id: UUID, worker_id: str,
    error_code: str, retry_delay_seconds: int = 0, now: datetime | None = None,
) -> str:
    """Record a safe error code only; never persist exception text or secrets."""
    if not error_code or len(error_code) > 64 or retry_delay_seconds < 0:
        raise ValueError("invalid error code or retry delay")
    current = now or datetime.now(UTC)
    job = session.scalar(select(DurableQueueJob).where(
        DurableQueueJob.id == job_id,
        DurableQueueJob.business_id == business_id,
        DurableQueueJob.status == "leased",
        DurableQueueJob.lease_owner == worker_id,
        DurableQueueJob.lease_expires_at > current,
    ).with_for_update())
    if job is None:
        raise QueueLeaseLost("job lease is absent, expired, or belongs to another tenant/worker")
    job.last_error_code = error_code
    job.status = "queued" if job.attempts < job.max_attempts else "failed"
    job.run_after = current + timedelta(seconds=retry_delay_seconds)
    job.lease_owner = None
    job.lease_expires_at = None
    session.flush()
    return job.status
