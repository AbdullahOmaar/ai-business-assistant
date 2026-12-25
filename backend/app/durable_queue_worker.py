"""Opt-in synchronous worker lifecycle for the tenant-bound PostgreSQL queue.

This worker is not started by FastAPI and does not replace Vercel Workflow SDK.
Operators must explicitly host it with an allowlisted tenant set and handlers.
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Callable
from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from app.durable_queue import (
    QueueLeaseLost, claim_next_job, complete_job, fail_job, renew_lease,
    recover_expired_jobs,
)
from app.models import DurableQueueJob

logger = logging.getLogger(__name__)
JobHandler = Callable[[Session, DurableQueueJob], None]


@dataclass(frozen=True)
class WorkerConfig:
    worker_id: str
    business_ids: tuple[UUID, ...]
    lease_seconds: int = 120
    poll_interval_seconds: float = 1.0
    retry_delay_seconds: int = 5

    def __post_init__(self) -> None:
        if not self.worker_id or len(self.worker_id) > 128:
            raise ValueError("worker_id is required and must be <=128 characters")
        if not self.business_ids:
            raise ValueError("worker requires an explicit non-empty tenant allowlist")
        if self.lease_seconds < 1 or self.poll_interval_seconds <= 0 or self.retry_delay_seconds < 0:
            raise ValueError("invalid worker timing configuration")
        if len(set(self.business_ids)) != len(self.business_ids):
            raise ValueError("tenant allowlist must not contain duplicates")


def run_one_job(
    session_factory: sessionmaker,
    *,
    config: WorkerConfig,
    handlers: dict[str, JobHandler],
) -> bool:
    """Claim and execute one job with a separate lease-heartbeat session."""
    if not handlers:
        raise ValueError("at least one explicit job handler must be registered")
    claimed: tuple[UUID, UUID, str] | None = None
    for business_id in config.business_ids:
        with session_factory() as session:
            job = claim_next_job(
                session, business_id=business_id, worker_id=config.worker_id,
                lease_seconds=config.lease_seconds,
            )
            if job is None:
                session.rollback()
                continue
            claimed = (business_id, job.id, job.job_type)
            session.commit()  # Persist lease before any handler work.
        break
    if claimed is None:
        return False

    business_id, job_id, job_type = claimed
    handler = handlers.get(job_type)
    if handler is None:
        with session_factory() as session:
            fail_job(
                session, business_id=business_id, job_id=job_id,
                worker_id=config.worker_id, error_code="handler_not_registered",
                retry_delay_seconds=config.retry_delay_seconds,
            )
            session.commit()
        return True

    heartbeat_stop = threading.Event()
    lease_lost = threading.Event()
    heartbeat_interval = max(0.25, config.lease_seconds / 3)

    def heartbeat() -> None:
        while not heartbeat_stop.wait(heartbeat_interval):
            try:
                with session_factory() as heartbeat_session:
                    renew_lease(
                        heartbeat_session, business_id=business_id, job_id=job_id,
                        worker_id=config.worker_id, lease_seconds=config.lease_seconds,
                    )
                    heartbeat_session.commit()
            except Exception:
                # Fail closed: do not commit handler DB effects after ownership
                # can no longer be proven. Handlers must still make external
                # effects idempotent because an already-issued external call
                # cannot be rolled back by lease loss.
                lease_lost.set()
                logger.exception("Queue heartbeat failed for job %s", job_id)
                return

    heartbeat_thread = threading.Thread(
        target=heartbeat, name=f"aiba-queue-heartbeat-{job_id}", daemon=True
    )
    heartbeat_thread.start()
    try:
        with session_factory() as session:
            job = session.get(DurableQueueJob, job_id)
            if job is None or job.business_id != business_id:
                raise QueueLeaseLost("claimed job disappeared or tenant binding changed")
            handler(session, job)
            heartbeat_stop.set()
            heartbeat_thread.join()
            if lease_lost.is_set():
                raise QueueLeaseLost("worker lost the job lease while the handler was running")
            complete_job(
                session, business_id=business_id, job_id=job_id,
                worker_id=config.worker_id,
            )
            session.commit()
    except QueueLeaseLost:
        heartbeat_stop.set()
        heartbeat_thread.join()
        logger.warning("Queue worker lost lease for job %s", job_id)
    except Exception:
        heartbeat_stop.set()
        heartbeat_thread.join()
        logger.exception("Queue handler failed for job %s", job_id)
        try:
            with session_factory() as session:
                fail_job(
                    session, business_id=business_id, job_id=job_id,
                    worker_id=config.worker_id, error_code="handler_failed",
                    retry_delay_seconds=config.retry_delay_seconds,
                )
                session.commit()
        except QueueLeaseLost:
            logger.warning("Queue lease expired before failure could be recorded for job %s", job_id)
    finally:
        heartbeat_stop.set()
        heartbeat_thread.join()
    return True

def run_worker_forever(
    session_factory: sessionmaker,
    *,
    config: WorkerConfig,
    handlers: dict[str, JobHandler],
    stop_event: threading.Event,
) -> None:
    """Poll until graceful stop; no claims are started after stop is requested."""
    if not handlers:
        raise ValueError("at least one explicit job handler must be registered")
    while not stop_event.is_set():
        did_work = False
        for business_id in config.business_ids:
            if stop_event.is_set():
                break
            with session_factory() as session:
                recovered = recover_expired_jobs(session, business_id=business_id)
                session.commit()
                did_work = did_work or bool(recovered["requeued"] or recovered["failed"])
        if not stop_event.is_set():
            did_work = run_one_job(session_factory, config=config, handlers=handlers) or did_work
        if not did_work:
            stop_event.wait(config.poll_interval_seconds)
