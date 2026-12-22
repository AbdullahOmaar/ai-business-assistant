from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.durable_queue import (
    QueueIdempotencyConflict, QueueLeaseLost, claim_next_job, complete_job,
    enqueue_job, recover_expired_jobs, record_step_result,
)
from app.models import Base, Business, DurableQueueJob, DurableQueueStep


@pytest.fixture
def queue_db(isolated_test_engine):
    engine = isolated_test_engine
    with Session(engine) as session:
        tenant_a = Business(name="A", currency_code="EGP")
        tenant_b = Business(name="B", currency_code="EGP")
        session.add_all([tenant_a, tenant_b])
        session.commit()
        ids = (tenant_a.id, tenant_b.id)
    yield engine, ids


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
        job = enqueue_job(session, business_id=tenant_a, job_type="report", payload={"x": 1}, idempotency_key="job-key-1234567890", run_after=now)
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
        job = enqueue_job(session, business_id=tenant_a, job_type="sync", payload={}, idempotency_key="job-key-2234567890", max_attempts=2, run_after=now)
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



def test_postgres_concurrent_enqueue_retries_return_one_idempotent_job(queue_db):
    engine, (tenant_a, _) = queue_db
    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL is required to exercise concurrent queue insert conflicts.")

    key = "postgres-concurrent-enqueue-key"
    worker_count = 12
    barrier = Barrier(worker_count)

    def enqueue_once(_index):
        barrier.wait(timeout=15)
        with Session(engine) as session:
            job = enqueue_job(
                session,
                business_id=tenant_a,
                job_type="concurrent-notify",
                payload={"message": "same request"},
                idempotency_key=key,
            )
            job_id = job.id
            session.commit()
            return job_id

    with ThreadPoolExecutor(max_workers=worker_count) as pool:
        job_ids = list(pool.map(enqueue_once, range(worker_count)))

    assert len(set(job_ids)) == 1
    with Session(engine) as session:
        rows = session.scalars(select(DurableQueueJob).where(
            DurableQueueJob.business_id == tenant_a,
            DurableQueueJob.job_type == "concurrent-notify",
            DurableQueueJob.idempotency_key == key,
        )).all()
        assert len(rows) == 1
        assert rows[0].id == job_ids[0]
        with pytest.raises(QueueIdempotencyConflict):
            enqueue_job(
                session,
                business_id=tenant_a,
                job_type="concurrent-notify",
                payload={"message": "different request"},
                idempotency_key=key,
            )


def test_queue_claim_and_lease_mutations_are_tenant_isolated(queue_db):
    engine, (tenant_a, tenant_b) = queue_db
    now = datetime.now(UTC)
    with Session(engine) as session:
        job = enqueue_job(
            session, business_id=tenant_a, job_type="tenant-private",
            payload={"value": "synthetic"}, idempotency_key="tenant-private-job-0001",
            run_after=now,
        )
        session.commit()

        # A different tenant cannot claim a job even when it is the only
        # eligible queue row.
        assert claim_next_job(
            session, business_id=tenant_b, worker_id="tenant-b-worker",
            lease_seconds=30, now=now,
        ) is None
        session.commit()

        claimed = claim_next_job(
            session, business_id=tenant_a, worker_id="tenant-a-worker",
            lease_seconds=30, now=now,
        )
        assert claimed is not None and claimed.id == job.id
        session.commit()

        with pytest.raises(QueueLeaseLost):
            complete_job(
                session, business_id=tenant_b, job_id=job.id,
                worker_id="tenant-a-worker", now=now,
            )
        with pytest.raises(QueueLeaseLost):
            record_step_result(
                session, business_id=tenant_b, job_id=job.id,
                worker_id="tenant-a-worker", step_key="cross-tenant-step",
                input_fingerprint="c" * 64, result={"should_not_write": True},
                now=now,
            )
        session.rollback()

        stored = session.get(DurableQueueJob, job.id)
        assert stored.business_id == tenant_a
        assert stored.status == "leased"
        assert stored.lease_owner == "tenant-a-worker"
        assert session.query(DurableQueueStep).count() == 0


def test_postgres_concurrent_claim_returns_one_lease_for_one_job(queue_db):
    engine, (tenant_a, _) = queue_db
    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL is required to verify concurrent SKIP LOCKED claims.")

    now = datetime.now(UTC)
    with Session(engine) as session:
        job = enqueue_job(
            session, business_id=tenant_a, job_type="single-claim",
            payload={"value": "synthetic"}, idempotency_key="single-claim-job-key-0001",
            run_after=now,
        )
        job_id = job.id
        session.commit()

    worker_count = 8
    barrier = Barrier(worker_count)

    def claim_once(index):
        barrier.wait(timeout=15)
        with Session(engine) as session:
            claimed = claim_next_job(
                session, business_id=tenant_a, worker_id=f"claim-worker-{index}",
                lease_seconds=30, now=now,
            )
            claimed_id = claimed.id if claimed is not None else None
            session.commit()
            return claimed_id

    with ThreadPoolExecutor(max_workers=worker_count) as pool:
        claimed_ids = list(pool.map(claim_once, range(worker_count)))

    assert claimed_ids.count(job_id) == 1
    assert claimed_ids.count(None) == worker_count - 1
    with Session(engine) as session:
        stored = session.get(DurableQueueJob, job_id)
        assert stored.status == "leased"
        assert stored.attempts == 1
        assert stored.lease_owner in {f"claim-worker-{index}" for index in range(worker_count)}


def test_postgres_concurrent_expired_lease_recovery_requeues_once(queue_db):
    engine, (tenant_a, _) = queue_db
    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL is required to verify concurrent expired-lease recovery.")

    now = datetime.now(UTC)
    with Session(engine) as session:
        job = enqueue_job(
            session, business_id=tenant_a, job_type="recover-once",
            payload={"value": "synthetic"}, idempotency_key="recover-once-job-key-0001",
            run_after=now, max_attempts=3,
        )
        job_id = job.id
        session.commit()
        claimed = claim_next_job(
            session, business_id=tenant_a, worker_id="expired-worker",
            lease_seconds=5, now=now,
        )
        assert claimed is not None and claimed.id == job_id
        session.commit()

    worker_count = 8
    barrier = Barrier(worker_count)
    expired_at = now + timedelta(seconds=6)

    def recover_once(_index):
        barrier.wait(timeout=15)
        with Session(engine) as session:
            stats = recover_expired_jobs(session, business_id=tenant_a, now=expired_at)
            session.commit()
            return stats

    with ThreadPoolExecutor(max_workers=worker_count) as pool:
        results = list(pool.map(recover_once, range(worker_count)))

    assert sum(item["requeued"] for item in results) == 1
    assert sum(item["failed"] for item in results) == 0
    with Session(engine) as session:
        stored = session.get(DurableQueueJob, job_id)
        assert stored.status == "queued"
        assert stored.lease_owner is None
        assert stored.lease_expires_at is None
        assert stored.attempts == 1
