"""Which version of each dataset is active, and the history of activations and rollbacks."""
from __future__ import annotations

from dataclasses import dataclass

from psycopg import Connection


@dataclass(frozen=True)
class Active:
    version: int
    job_id: str
    view_name: str


@dataclass(frozen=True)
class Activation:
    id: int
    version: int


def lock(conn: Connection, tenant: str, dataset: str) -> None:
    """Serialise activations and rollbacks of one dataset until the transaction ends."""
    conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s), hashtext(%s))", (tenant, f"{dataset}#active"))


def get(conn: Connection, tenant: str, dataset: str, *, for_update: bool = False) -> Active | None:
    query = ("SELECT version, job_id, view_name FROM active_versions WHERE tenant_id = %s AND dataset = %s"
             + (" FOR UPDATE" if for_update else ""))
    row = conn.execute(query, (tenant, dataset)).fetchone()
    return Active(row["version"], row["job_id"], row["view_name"]) if row else None


def set_active(conn: Connection, tenant: str, dataset: str, version: int, job_id: str, view_name: str) -> None:
    conn.execute(
        "INSERT INTO active_versions (tenant_id, dataset, version, job_id, view_name) VALUES (%s, %s, %s, %s, %s)"
        " ON CONFLICT (tenant_id, dataset) DO UPDATE"
        " SET version = EXCLUDED.version, job_id = EXCLUDED.job_id, activated_at = now()",
        (tenant, dataset, version, job_id, view_name),
    )


def follow_job(conn: Connection, tenant: str, dataset: str, job_id: str) -> None:
    conn.execute("UPDATE active_versions SET job_id = %s WHERE tenant_id = %s AND dataset = %s",
                 (job_id, tenant, dataset))


def record(conn: Connection, tenant: str, dataset: str, action: str, version: int,
           previous_version: int | None, job_id: str) -> None:
    conn.execute(
        "INSERT INTO activation_history (tenant_id, dataset, action, version, previous_version, job_id)"
        " VALUES (%s, %s, %s, %s, %s, %s)",
        (tenant, dataset, action, version, previous_version, job_id),
    )


def stack(conn: Connection, tenant: str, dataset: str) -> list[Activation]:
    """The two newest activations not rolled back, newest first: [active, the one before it]."""
    rows = conn.execute(
        "SELECT id, version FROM activation_history WHERE tenant_id = %s AND dataset = %s"
        " AND action = 'activate' AND undone_at IS NULL ORDER BY id DESC LIMIT 2",
        (tenant, dataset),
    ).fetchall()
    return [Activation(r["id"], r["version"]) for r in rows]


def undo(conn: Connection, activation_id: int) -> None:
    conn.execute("UPDATE activation_history SET undone_at = now() WHERE id = %s", (activation_id,))
