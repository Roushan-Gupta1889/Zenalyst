"""A small in-process worker for builds: a thread pool, with job state kept in PostgreSQL.

Good enough for one service instance. In production, separate worker processes would claim
queued jobs with SELECT ... FOR UPDATE SKIP LOCKED (see docs/ADR.md).
"""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

from app.db import builds as build_jobs
from app.db.pool import Database
from app.services import builds

log = logging.getLogger(__name__)

FAILED_MESSAGE = ("The build failed unexpectedly; readers still see the previous build, if any. "
                  "Search the service logs for this job ID.")


class BuildWorker:
    def __init__(self, db: Database, workers: int, grace_seconds: int):
        self._db = db
        self._grace_seconds = grace_seconds
        self._executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="build")

    def submit(self, job_id: str) -> None:
        self._executor.submit(self._run, job_id)

    def _run(self, job_id: str) -> None:
        try:
            builds.run(self._db, job_id, self._grace_seconds)
        except Exception:
            log.exception("build failed", extra={"fields": {"job_id": job_id}})
            with self._db.transaction() as conn:
                build_jobs.mark_failed(conn, job_id, FAILED_MESSAGE)

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)
