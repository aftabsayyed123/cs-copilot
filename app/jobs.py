"""A small Redis job queue: the API enqueues, a separate worker process runs the slow AI analysis.

Why: an LLM analysis takes seconds. Doing it inside the HTTP request ties up the server and times out
under load. With a queue the API answers 202 immediately and the worker scales independently.
"""
import json
import logging
import uuid

from sqlalchemy import select

from app.db import Job
from app.service import NotFound, analyze_ticket

QUEUE = "copilot:jobs"
DEAD = "copilot:jobs:dead"
MAX_ATTEMPTS = 3
logger = logging.getLogger("copilot.jobs")


def enqueue(redis, session, tenant_id: str, ticket_id: int) -> Job:
    existing = session.scalar(select(Job).where(Job.tenant_id == tenant_id, Job.ticket_id == ticket_id,
                                                Job.status.in_(("queued", "running"))))
    if existing:
        return existing                      # idempotent: never pay twice for the same analysis
    job = Job(id=str(uuid.uuid4()), tenant_id=tenant_id, ticket_id=ticket_id)
    session.add(job)
    session.commit()
    redis.lpush(QUEUE, json.dumps({"job_id": job.id, "attempt": 1}))
    return job


def process_one(redis, sessionmaker, refund_auto_limit: float, timeout: int = 5) -> bool:
    """Takes one job off the queue and runs it. Returns False if the queue stayed empty."""
    item = redis.brpop(QUEUE, timeout=timeout)
    if item is None:
        return False
    payload = json.loads(item[1])
    with sessionmaker() as session:
        job = session.get(Job, payload["job_id"])
        if job is None:
            return True
        job.status = "running"
        session.commit()
        try:
            analyze_ticket(session, job.tenant_id, job.ticket_id, refund_auto_limit)
            job.status = "done"
        except NotFound:
            job.status, job.error = "failed", "Ticket not found"
        except Exception as error:            # a worker must survive any single bad job
            session.rollback()
            job = session.get(Job, payload["job_id"])
            if payload["attempt"] < MAX_ATTEMPTS:
                job.status = "queued"
                redis.lpush(QUEUE, json.dumps({"job_id": job.id, "attempt": payload["attempt"] + 1}))
            else:
                job.status, job.error = "failed", type(error).__name__
                redis.lpush(DEAD, json.dumps(payload))
            logger.warning("job_failed", extra={"job_id": job.id, "attempt": payload["attempt"],
                                                "error": type(error).__name__})
        session.commit()
    return True
