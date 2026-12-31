"""A small job queue in the application database, so that no extra service is needed."""

import datetime as dt
import uuid

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.db import now
from app.models import Dataset, Job, Report

LEASE = dt.timedelta(minutes=2)
MAX_ATTEMPTS = 2
CRASHED = "Processing was interrupted twice. The file may need more memory than this server has. Try a smaller file."


def enqueue(db: Session, workspace_id: uuid.UUID, kind: str, target_id: uuid.UUID) -> None:
    db.add(Job(workspace_id=workspace_id, kind=kind, target_id=target_id))


def claim(db: Session) -> Job | None:
    """Takes the oldest job that is waiting, or whose worker has died. Safe with several workers."""
    waiting = or_(Job.status == "queued", (Job.status == "running") & (Job.locked_until < now()))
    oldest = select(Job.id).where(waiting).order_by(Job.created_at).limit(1).with_for_update(skip_locked=True)
    job = db.scalar(
        update(Job)
        .where(Job.id == oldest.scalar_subquery(), waiting)
        .values(status="running", attempts=Job.attempts + 1, locked_until=now() + LEASE)
        .returning(Job)
    )
    db.commit()
    if job and job.attempts > MAX_ATTEMPTS:
        finish(db, job.id, CRASHED)
        return None
    return job


def extend(db: Session, job_id: uuid.UUID) -> None:
    db.execute(update(Job).where(Job.id == job_id, Job.status == "running").values(locked_until=now() + LEASE))
    db.commit()


def give_back(db: Session, job_id: uuid.UUID) -> None:
    """After a normal shutdown the next worker starts the job again at once."""
    db.execute(
        update(Job)
        .where(Job.id == job_id, Job.status == "running")
        .values(status="queued", attempts=Job.attempts - 1, locked_until=None)
    )
    db.commit()


def finish(db: Session, job_id: uuid.UUID, error: str | None = None) -> None:
    """Marks the job and, after a failure, also its dataset or report."""
    job = db.get(Job, job_id, populate_existing=True)
    if job is None or job.status in ("succeeded", "failed"):
        return
    job.status, job.error, job.finished_at = ("failed" if error else "succeeded"), error, now()
    if error:
        model = Dataset if job.kind == "ingest" else Report
        db.execute(
            update(model)
            .where(model.id == job.target_id, model.status.in_(("queued", "processing")))
            .values(status="failed", error=error)
        )
    db.commit()
