"""Build jobs, and which build of each version readers see (`published_builds`)."""
from __future__ import annotations

from dataclasses import dataclass

from psycopg import Connection

from app.ids import new_id


@dataclass(frozen=True)
class Job:
    id: str
    tenant_id: str
    dataset: str
    version: int
    status: str
    rows_received: int | None
    rows_loaded: int | None
    rows_rejected: int | None
    error: str | None

    def to_dict(self) -> dict:
        """The `Job` shape from openapi.yaml."""
        return {"job_id": self.id, "dataset": self.dataset, "version": self.version, "status": self.status,
                "rows_received": self.rows_received, "rows_loaded": self.rows_loaded,
                "rows_rejected": self.rows_rejected, "error": self.error}


_COLUMNS = "id, tenant_id, dataset, version, status, rows_received, rows_loaded, rows_rejected, error"


def _from_row(row: dict | None) -> Job | None:
    return Job(**{k: row[k] for k in Job.__dataclass_fields__}) if row else None


def create(conn: Connection, tenant: str, dataset: str, version: int) -> Job:
    job_id = new_id()
    row = conn.execute(
        f"INSERT INTO build_jobs (id, tenant_id, dataset, version, status) VALUES (%s, %s, %s, %s, 'queued')"
        f" RETURNING {_COLUMNS}",
        (job_id, tenant, dataset, version),
    ).fetchone()
    return _from_row(row)


def get(conn: Connection, tenant: str, job_id: str) -> Job | None:
    return _from_row(conn.execute(f"SELECT {_COLUMNS} FROM build_jobs WHERE tenant_id = %s AND id = %s",
                                  (tenant, job_id)).fetchone())


def claim(conn: Connection, job_id: str) -> Job | None:
    """Move a queued job to running. None if it isn't queued (already taken, or failed)."""
    return _from_row(conn.execute(
        f"UPDATE build_jobs SET status = 'running', started_at = now()"
        f" WHERE id = %s AND status = 'queued' RETURNING {_COLUMNS}",
        (job_id,),
    ).fetchone())


def mark_failed(conn: Connection, job_id: str, error: str) -> None:
    conn.execute("UPDATE build_jobs SET status = 'failed', error = %s, finished_at = now() WHERE id = %s",
                 (error, job_id))


def publish(conn: Connection, job: Job, received: int, loaded: int, rejected: int) -> None:
    """Point readers of the version at this build and record its counts. Runs in the same
    transaction that filled the clean table, so readers switch only when everything is there."""
    # Two builds of one version can finish together. Without this lock both could see no published
    # build yet, and the first one's table would never be marked superseded (it would leak).
    conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s), hashtext(%s))",
                 (job.tenant_id, f"{job.dataset}#{job.version}"))
    previous = conn.execute(
        "SELECT job_id FROM published_builds WHERE tenant_id = %s AND dataset = %s AND version = %s FOR UPDATE",
        (job.tenant_id, job.dataset, job.version),
    ).fetchone()
    conn.execute(
        "INSERT INTO published_builds (tenant_id, dataset, version, job_id) VALUES (%s, %s, %s, %s)"
        " ON CONFLICT (tenant_id, dataset, version) DO UPDATE SET job_id = EXCLUDED.job_id, published_at = now()",
        (job.tenant_id, job.dataset, job.version, job.id),
    )
    if previous:
        conn.execute("UPDATE build_jobs SET superseded_at = now() WHERE id = %s", (previous["job_id"],))
    conn.execute(
        "UPDATE build_jobs SET status = 'succeeded', rows_received = %s, rows_loaded = %s, rows_rejected = %s,"
        " finished_at = now() WHERE id = %s",
        (received, loaded, rejected, job.id),
    )


def published_job(conn: Connection, tenant: str, dataset: str, version: int) -> str | None:
    row = conn.execute(
        "SELECT job_id FROM published_builds WHERE tenant_id = %s AND dataset = %s AND version = %s",
        (tenant, dataset, version),
    ).fetchone()
    return row["job_id"] if row else None


def latest_built_version(conn: Connection, tenant: str, dataset: str) -> int | None:
    row = conn.execute(
        "SELECT max(version) AS version FROM published_builds WHERE tenant_id = %s AND dataset = %s",
        (tenant, dataset),
    ).fetchone()
    return row["version"]


def fail_interrupted(conn: Connection) -> int:
    """At startup: jobs left queued or running by a previous process will never finish."""
    cur = conn.execute(
        "UPDATE build_jobs SET status = 'failed', finished_at = now(),"
        " error = 'The service restarted before this build finished. Start the build again.'"
        " WHERE status IN ('queued', 'running')"
    )
    return cur.rowcount


def take_expired_superseded(conn: Connection, grace_seconds: int) -> list[str]:
    """Builds replaced more than `grace_seconds` ago whose tables can now be dropped (never one
    an active-version view still reads)."""
    rows = conn.execute(
        "UPDATE build_jobs SET table_dropped_at = now() WHERE id IN ("
        " SELECT id FROM build_jobs WHERE table_dropped_at IS NULL"
        " AND superseded_at < now() - make_interval(secs => %s)"
        " AND id NOT IN (SELECT job_id FROM active_versions) FOR UPDATE SKIP LOCKED) RETURNING id",
        (grace_seconds,),
    ).fetchall()
    return [r["id"] for r in rows]
