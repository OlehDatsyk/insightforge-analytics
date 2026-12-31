"""Runs jobs one after another, each in its own process with a time and a memory limit.

A damaged or enormous file can therefore only stop its own job, never the web server.
Runs inside the web server (WORKER_MODE=embedded) or alone: python -m app.jobs.worker
"""

import logging
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from datetime import timedelta
from pathlib import Path

import psutil
from sqlalchemy import delete, select
from sqlalchemy.exc import SQLAlchemyError

from app import storage
from app.config import get_settings
from app.db import get_engine, now, session_factory
from app.errors import place_of
from app.jobs import queue
from app.models import Dataset, Job, UserSession, WorkerHeartbeat, Workspace

log = logging.getLogger("insightforge.worker")
TOO_LONG = "Processing took too long and was stopped. Try a smaller file."
TOO_BIG = "Processing needed more memory than allowed and was stopped. Try a smaller file."
_BACKEND = Path(__file__).resolve().parents[2]


class Worker(threading.Thread):
    def __init__(self) -> None:
        super().__init__(name="insightforge-worker", daemon=True)
        self.stopping = threading.Event()
        self.wake = threading.Event()
        self.label = f"{socket.gethostname()}:{os.getpid()}"[:100]
        self._last_beat = self._last_cleanup = 0.0

    def stop(self) -> None:
        self.stopping.set()
        self.wake.set()

    def run(self) -> None:
        log.info("worker started")
        while not self.stopping.is_set():
            try:
                self._beat()
                self._clean()
                with session_factory()() as db:
                    job = queue.claim(db)
                if job:
                    self._execute(job)
                    continue
            except SQLAlchemyError as error:
                log.warning("database not reachable: %s", type(error).__name__)
            except Exception as error:
                # The worker must survive anything, or imports would stop until the next restart.
                log.error("unexpected %s in the worker at %s", type(error).__name__, place_of(error))
            self.wake.wait(2)
            self.wake.clear()
        log.info("worker stopped")

    def _beat(self, job: Job | None = None) -> None:
        if time.monotonic() - self._last_beat < 15:
            return
        self._last_beat = time.monotonic()
        with session_factory()() as db:
            db.merge(WorkerHeartbeat(name=self.label, seen_at=now()))
            db.commit()
            if job:
                queue.extend(db, job.id)

    def _clean(self) -> None:
        """Once an hour: leftovers of interrupted uploads, expired sessions, old jobs."""
        if self._last_cleanup and time.monotonic() - self._last_cleanup < 3600:
            return
        self._last_cleanup = time.monotonic()
        for path in storage.temp_dir().iterdir():
            if path.is_file() and time.time() - path.stat().st_mtime > 6 * 3600:
                path.unlink(missing_ok=True)
        with session_factory()() as db:
            used = {key for row in db.execute(select(Dataset.source_key, Dataset.data_key)) for key in row if key}
            workspaces = {str(workspace_id) for workspace_id in db.scalars(select(Workspace.id))}
        storage.remove_orphans(used, workspaces, timedelta(hours=6))
        with session_factory()() as db:
            db.execute(delete(UserSession).where(UserSession.expires_at < now()))
            db.execute(delete(Job).where(Job.finished_at < now() - timedelta(days=30)))
            db.execute(delete(WorkerHeartbeat).where(WorkerHeartbeat.seen_at < now() - timedelta(days=1)))
            db.commit()

    def _execute(self, job: Job) -> None:
        settings = get_settings()
        started = time.monotonic()
        child = subprocess.Popen([sys.executable, "-m", "app.jobs.run", str(job.id)], cwd=_BACKEND)  # noqa: S603 - fixed command, the id is a UUID
        problem = None
        try:
            while child.poll() is None:
                if self.stopping.is_set():
                    return
                if time.monotonic() - started > settings.job_timeout_seconds:
                    problem = TOO_LONG
                elif _memory_mb(child.pid) > settings.job_memory_mb:
                    problem = TOO_BIG
                if problem:
                    return
                try:
                    self._beat(job)
                except SQLAlchemyError as error:  # a short interruption must not end the job
                    log.warning("database not reachable: %s", type(error).__name__)
                self.stopping.wait(0.3)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(10)
            log.info("job %s (%s) took %.1f s", job.id, job.kind, time.monotonic() - started)
            with session_factory()() as db:
                if self.stopping.is_set():
                    queue.give_back(db, job.id)
                elif problem or child.returncode:
                    queue.finish(db, job.id, problem or queue.CRASHED)


def _memory_mb(pid: int) -> float:
    try:
        return float(psutil.Process(pid).memory_info().rss) / 1_048_576
    except psutil.Error:
        return 0


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    worker = Worker()
    for name in (signal.SIGINT, signal.SIGTERM):
        signal.signal(name, lambda *_: worker.stop())
    worker.start()
    while worker.is_alive():
        worker.join(0.5)
    get_engine().dispose()


if __name__ == "__main__":
    main()
