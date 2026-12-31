"""The work itself. Runs in a separate process, see worker.py."""

import logging
import uuid

from sqlalchemy import delete, update

from app import storage
from app.config import get_settings
from app.datasets.ingest import Limits, ingest
from app.db import now, session_factory
from app.errors import AppError, place_of
from app.jobs import queue
from app.models import Dataset, DatasetColumn, Job, Report

log = logging.getLogger("insightforge.jobs")
UNEXPECTED = "Something went wrong on the server while processing. Try again; if it fails again, check the file."


def run_job(job_id: uuid.UUID) -> None:
    with session_factory()() as db:
        job = db.get(Job, job_id)
        if job is None or job.status != "running":
            return
        kind, target = job.kind, job.target_id
    error = None
    try:
        {"ingest": process_dataset, "report": process_report}[kind](target)
    except AppError as problem:
        error = problem.message
    except Exception as problem:
        log.error("job %s (%s) failed: %s in %s", job_id, kind, type(problem).__name__, place_of(problem))
        error = UNEXPECTED
    with session_factory()() as db:
        queue.finish(db, job_id, error)


def process_dataset(dataset_id: uuid.UUID) -> None:
    settings = get_settings()
    with session_factory()() as db:
        dataset = db.get(Dataset, dataset_id)
        if dataset is None:
            return
        dataset.status, dataset.error = "processing", None
        db.commit()
    target = storage.temp_dir() / f"{uuid.uuid4().hex}.parquet"
    try:
        source = storage.local_path(dataset.source_key)
        limits = Limits(settings.max_rows, settings.max_columns, settings.max_upload_bytes * 12)
        result = ingest(source, dataset.file_kind, target, dataset.options, limits)
        data_key = storage.new_key(dataset.workspace_id, dataset.id, "parquet")
        storage.save(target, data_key)
    except FileNotFoundError:
        raise AppError("The uploaded file is no longer on the server. Upload it again.") from None
    finally:
        target.unlink(missing_ok=True)

    old_key = dataset.data_key
    with session_factory()() as db:
        db.execute(delete(DatasetColumn).where(DatasetColumn.dataset_id == dataset_id))
        found = db.execute(
            update(Dataset)
            .where(Dataset.id == dataset_id)
            .values(
                status="ready", error=None, data_key=data_key, row_count=result.rows,
                column_count=len(result.columns), duplicate_rows=result.duplicate_rows,
                missing_cells=result.missing_cells, source_info=result.info, warnings=result.warnings,
                processed_at=now(),
            )
        )  # fmt: skip
        if found.rowcount:  # type: ignore[attr-defined]
            db.add_all(DatasetColumn(dataset_id=dataset_id, **column) for column in result.columns)
            db.commit()
        else:
            old_key = data_key  # deleted in the meantime
    storage.delete_files(old_key)


def process_report(report_id: uuid.UUID) -> None:
    from app.reports.build import build_report

    with session_factory()() as db:
        report = db.get(Report, report_id)
        if report is None:
            return
        report.status = "processing"
        db.commit()
    content = build_report(report)
    with session_factory()() as db:
        db.execute(
            update(Report)
            .where(Report.id == report_id)
            .values(status="ready", error=None, content=content, finished_at=now())
        )
        db.commit()
