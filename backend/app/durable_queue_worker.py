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
    """Claim and execute at most one job; returns False when no job is available."""
    if not handlers:
        raise ValueError("at least one explicit job handler must be registered")
    claimed: tuple[UUID, UUID] | None = None
    for business_id in config.business_ids:
        with session_factory() as session:
            job = claim_next_job(
                session, business_id=business_id, worker_id=config.worker_id,
                lease_seconds=config.lease_seconds,
            )
            if job is None:
                session.rollback()
                continue
            job_id = job.id
            job_type = job.job_type
            session.commit()  # Persist lease before any handler work.
            claimed = (business_id, job_id)
        break
    if claimed is None:
        return False

    business_id, job_id = claimed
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

    try:
        with session_factory() as session:
            job = session.get(DurableQueueJob, job_id)
            if job is None or job.business_id != business_id:
                raise QueueLeaseLost("claimed job disappeared or tenant binding changed")
            handler(session, job)
            complete_job(
                session, business_id=business_id, job_id=job_id,
                worker_id=config.worker_id,
            )
            session.commit()
    except QueueLeaseLost:
        # A newer worker owns an expired/reclaimed lease. Never mutate its job.
        logger.warning("Queue worker lost lease for job %s", job_id)
    except Exception:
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
