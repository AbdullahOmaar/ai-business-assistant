from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.durable_queue import (
    QueueIdempotencyConflict, QueueLeaseLost, claim_next_job, complete_job,
    enqueue_job, recover_expired_jobs, record_step_result,
)
from app.models import Base, Business, DurableQueueJob, DurableQueueStep


@pytest.fixture
def queue_db():
    engine = create_engine("sqlite+pysqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        tenant_a = Business(name="A", currency_code="EGP")
        tenant_b = Business(name="B", currency_code="EGP")
        session.add_all([tenant_a, tenant_b])
        session.commit()
        ids = (tenant_a.id, tenant_b.id)
    try:
        yield engine, ids
    finally:
        engine.dispose()


def test_enqueue_is_idempotent_and_payload_conflicts_are_rejected(queue_db):
    engine, (tenant_a, _) = queue_db
    with Session(engine) as session:
        first = enqueue_job(session, business_id=tenant_a, job_type="notify", payload={"message": "hi"}, idempotency_key="key-123456789012345")
        same = enqueue_job(session, business_id=tenant_a, job_type="notify", payload={"message": "hi"}, idempotency_key="key-123456789012345")
        assert first.id == same.id
        with pytest.raises(QueueIdempotencyConflict):
            enqueue_job(session, business_id=tenant_a, job_type="notify", payload={"message": "changed"}, idempotency_key="key-123456789012345")
        session.commit()


def test_claim_is_tenant_scoped_and_step_replay_is_idempotent(queue_db):
    engine, (tenant_a, tenant_b) = queue_db
    now = datetime.now(UTC)
    with Session(engine) as session:
        job = enqueue_job(session, business_id=tenant_a, job_type="report", payload={"x": 1}, idempotency_key="job-key-1234567890")
        other = enqueue_job(session, business_id=tenant_b, job_type="report", payload={"x": 2}, idempotency_key="job-key-1234567891")
        session.commit()
        claimed = claim_next_job(session, business_id=tenant_a, worker_id="worker-a", lease_seconds=30, now=now)
        assert claimed.id == job.id and claimed.business_id == tenant_a
        result = record_step_result(session, business_id=tenant_a, job_id=job.id, worker_id="worker-a", step_key="step-1", input_fingerprint="a" * 64, result={"done": True}, now=now)
        replay = record_step_result(session, business_id=tenant_a, job_id=job.id, worker_id="worker-a", step_key="step-1", input_fingerprint="a" * 64, result={"done": False}, now=now)
        assert result == replay == {"done": True}
        with pytest.raises(QueueLeaseLost):
            record_step_result(session, business_id=tenant_b, job_id=job.id, worker_id="worker-a", step_key="step-x", input_fingerprint="b" * 64, result={}, now=now)
        complete_job(session, business_id=tenant_a, job_id=job.id, worker_id="worker-a", now=now)
        session.commit()
        assert session.get(DurableQueueJob, other.id).status == "queued"
        assert session.scalar(__import__("sqlalchemy").select(DurableQueueStep)).business_id == tenant_a


def test_expired_lease_is_redelivered_and_exhausted_job_is_failed(queue_db):
    engine, (tenant_a, _) = queue_db
    now = datetime.now(UTC)
    with Session(engine) as session:
        job = enqueue_job(session, business_id=tenant_a, job_type="sync", payload={}, idempotency_key="job-key-2234567890", max_attempts=2)
        session.commit()
        first = claim_next_job(session, business_id=tenant_a, worker_id="worker-1", lease_seconds=5, now=now)
        session.commit()
        second = claim_next_job(session, business_id=tenant_a, worker_id="worker-2", lease_seconds=5, now=now + timedelta(seconds=6))
        assert second.id == job.id and second.attempts == 2
        session.commit()
        stats = recover_expired_jobs(session, business_id=tenant_a, now=now + timedelta(seconds=12))
        session.commit()
        assert stats["failed"] == 1
        assert session.get(DurableQueueJob, job.id).status == "failed"
        with pytest.raises(QueueLeaseLost):
            complete_job(session, business_id=tenant_a, job_id=job.id, worker_id="worker-2", now=now + timedelta(seconds=13))
