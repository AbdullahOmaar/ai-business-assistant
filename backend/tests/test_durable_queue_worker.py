from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.durable_queue import QueueLeaseLost, enqueue_job, renew_lease
from app.durable_queue_worker import WorkerConfig, run_one_job
from app.models import Base, Business, DurableQueueJob


@pytest.fixture
def worker_db():
    engine = create_engine("sqlite+pysqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with Session(engine) as session:
        tenant = Business(name="Worker tenant", currency_code="EGP")
        session.add(tenant)
        session.commit()
        tenant_id = tenant.id
    try:
        yield engine, factory, tenant_id
    finally:
        engine.dispose()


def test_worker_claims_executes_and_completes_registered_job(worker_db):
    engine, factory, tenant_id = worker_db
    with Session(engine) as session:
        job = enqueue_job(session, business_id=tenant_id, job_type="noop", payload={"value": 1}, idempotency_key="worker-test-key-123456")
        job_id = job.id
        session.commit()
    seen = []
    config = WorkerConfig(worker_id="worker-test", business_ids=(tenant_id,), lease_seconds=30)
    assert run_one_job(factory, config=config, handlers={"noop": lambda session, job: seen.append(job.payload["value"])})
    assert seen == [1]
    with Session(engine) as session:
        completed = session.get(DurableQueueJob, job_id)
        assert completed.status == "completed"
        assert completed.lease_owner is None and completed.lease_expires_at is None


def test_worker_records_failure_without_leaking_exception_text(worker_db):
    engine, factory, tenant_id = worker_db
    with Session(engine) as session:
        job = enqueue_job(session, business_id=tenant_id, job_type="broken", payload={}, idempotency_key="worker-fail-key-123456")
        job_id = job.id
        session.commit()
    def fail(session, job):
        raise RuntimeError("sensitive-token-should-not-be-persisted")
    config = WorkerConfig(worker_id="worker-test", business_ids=(tenant_id,), lease_seconds=30, retry_delay_seconds=0)
    assert run_one_job(factory, config=config, handlers={"broken": fail})
    with Session(engine) as session:
        stored = session.get(DurableQueueJob, job_id)
        assert stored.status == "queued"
        assert stored.last_error_code == "handler_failed"
        assert "sensitive-token" not in (stored.last_error_code or "")


def test_lease_renewal_rejects_wrong_tenant_and_stale_worker(worker_db):
    engine, factory, tenant_id = worker_db
    other_tenant = uuid4()
    now = datetime.now(UTC)
    with Session(engine) as session:
        job = enqueue_job(session, business_id=tenant_id, job_type="long", payload={}, idempotency_key="worker-renew-key-123456")
        session.commit()
        from app.durable_queue import claim_next_job
        claimed = claim_next_job(session, business_id=tenant_id, worker_id="worker-a", lease_seconds=5, now=now)
        session.commit()
        expiry = renew_lease(session, business_id=tenant_id, job_id=job.id, worker_id="worker-a", lease_seconds=20, now=now + timedelta(seconds=1))
        assert expiry == now + timedelta(seconds=21)
        with pytest.raises(QueueLeaseLost):
            renew_lease(session, business_id=other_tenant, job_id=job.id, worker_id="worker-a", now=now + timedelta(seconds=2))
        with pytest.raises(QueueLeaseLost):
            renew_lease(session, business_id=tenant_id, job_id=job.id, worker_id="worker-b", now=now + timedelta(seconds=2))
        session.rollback()



def test_worker_heartbeat_can_renew_during_transactional_step_replay(worker_db):
    import time
    from app.durable_queue import record_step_result

    engine, factory, tenant_id = worker_db
    with Session(engine) as session:
        job = enqueue_job(
            session, business_id=tenant_id, job_type="long-step", payload={"x": 1},
            idempotency_key="worker-heartbeat-step-123456",
        )
        job_id = job.id
        session.commit()

    def handler(session, job):
        result = record_step_result(
            session, business_id=tenant_id, job_id=job.id, worker_id="heartbeat-worker",
            step_key="persisted-step", input_fingerprint="fingerprint-v1", result={"ok": True},
        )
        assert result == {"ok": True}
        # Exceed the one-second lease; the independent heartbeat must renew it
        # while the handler's DB transaction remains open.
        time.sleep(1.25)

    config = WorkerConfig(
        worker_id="heartbeat-worker", business_ids=(tenant_id,),
        lease_seconds=1, poll_interval_seconds=0.01,
    )
    assert run_one_job(factory, config=config, handlers={"long-step": handler})
    with Session(engine) as session:
        completed = session.get(DurableQueueJob, job_id)
        assert completed.status == "completed"
