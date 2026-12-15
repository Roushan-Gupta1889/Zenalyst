"""Building clean tables (brief, "When building clean tables", rules 11-14)."""
from __future__ import annotations

import logging
import time

from psycopg.types.json import Jsonb

from app.db import activations, builds, clean_tables, raw_records
from app.db.builds import Job
from app.db.pool import Database
from app.domain.rows import convert_row, id_key
from app.errors import conflict, not_found
from app.ids import is_id
from app.logging_setup import tenant_var
from app.services.reading import require_version

log = logging.getLogger(__name__)

BUILD_FAILED = ("The build failed unexpectedly; readers still see the previous build, if any. "
                "Search the service logs for this job ID.")


def start(db: Database, submit, tenant: str, dataset: str, version: int) -> str:
    """Queue a build and hand it to the worker (`submit`). Returns the job ID at once."""
    with db.transaction() as conn:
        require_version(conn, tenant, dataset, version)
        job = builds.create(conn, tenant, dataset, version)
    submit(job.id)
    return job.id


def build_now(db: Database, tenant: str, dataset: str, version: int, grace_seconds: int) -> str:
    """Build in the caller's thread (activation needs the result before it can switch).
    Readers are untouched: the build goes to its own table like any other."""
    with db.transaction() as conn:
        job = builds.create(conn, tenant, dataset, version)
    try:
        run(db, job.id, grace_seconds)
    except Exception:
        log.exception("build failed", extra={"fields": {"job_id": job.id}})
        with db.transaction() as conn:
            builds.mark_failed(conn, job.id, BUILD_FAILED)
        raise conflict("build_failed", f"Building version {version} failed (job {job.id}), so nothing was "
                                       "switched; readers still see the active version.") from None
    return job.id


def get_job(db: Database, tenant: str, job_id: str) -> dict:
    if not is_id(job_id):
        raise not_found("No such job.")
    with db.transaction() as conn:
        job = builds.get(conn, tenant, job_id)
    if job is None:
        raise not_found("No such job.")
    return job.to_dict()


def run(db: Database, job_id: str, grace_seconds: int) -> None:
    """Run one queued build. Everything happens in one transaction: the clean table, its
    rejected values and the switch of readers to it all become visible together, or not at all."""
    with db.transaction() as conn:
        job = builds.claim(conn, job_id)
    if job is None:
        return
    tenant_var.set(job.tenant_id)
    drop_expired_tables(db, grace_seconds)

    started = time.perf_counter()
    received, loaded, rejected = _build(db, job)
    log.info("build succeeded", extra={"fields": {
        "job_id": job.id, "dataset": job.dataset, "version": job.version, "rows_received": received,
        "rows_loaded": loaded, "rows_rejected": rejected, "seconds": round(time.perf_counter() - started, 2)}})


def _build(db: Database, job: Job) -> tuple[int, int, int]:
    with db.transaction() as read_conn, db.transaction() as conn:
        columns = require_version(conn, job.tenant_id, job.dataset, job.version).columns
        names = [c.source_name for c in columns]
        empty_row = [None] * len(columns)

        clean_tables.create_staging(conn, columns)
        with conn.cursor() as cur, cur.copy(clean_tables.copy_statement(columns)) as copy:
            for raw_id, source_file, source_row, *values in raw_records.stream_rows(
                    read_conn, job.tenant_id, job.dataset, names):
                typed, rejections = convert_row(columns, values)
                if rejections:
                    copy.write_row((raw_id, source_file, source_row, None,
                                    Jsonb([r.to_dict() for r in rejections]), *empty_row))
                else:
                    copy.write_row((raw_id, source_file, source_row, id_key(columns, values), None, *typed))

        received, loaded, rejected = clean_tables.finish_build(conn, job.id, columns)
        if received != loaded + rejected:  # rule 11; raising rolls the whole build back
            raise RuntimeError(f"row counts don't add up: {received} received, {loaded} loaded, {rejected} rejected")
        builds.publish(conn, job, received, loaded, rejected)
        _follow_if_active(conn, job)
    return received, loaded, rejected


def _follow_if_active(conn, job: Job) -> None:
    """If this version is the active one, point the dataset's read view at the new build in the
    same transaction, so the view never refers to a table that cleanup will drop."""
    active = activations.get(conn, job.tenant_id, job.dataset, for_update=True)
    if active is not None and active.version == job.version:
        clean_tables.point_view(conn, active.view_name, job.id, job.version)
        activations.follow_job(conn, job.tenant_id, job.dataset, job.id)


def drop_expired_tables(db: Database, grace_seconds: int) -> None:
    """Drop clean tables that were replaced by a newer build of the same version more than
    `grace_seconds` ago (readers that looked them up just before the switch have finished)."""
    with db.transaction() as conn:
        for job_id in builds.take_expired_superseded(conn, grace_seconds):
            clean_tables.drop(conn, job_id)


def fail_interrupted(db: Database) -> None:
    with db.transaction() as conn:
        count = builds.fail_interrupted(conn)
    if count:
        log.warning("marked interrupted builds as failed", extra={"fields": {"jobs": count}})
