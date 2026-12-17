"""Saved versions of a dataset's design. Rows are only ever inserted (a trigger forbids changes)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from psycopg import Connection
from psycopg.types.json import Jsonb

from app.domain.model import Column


@dataclass(frozen=True)
class SavedVersion:
    version: int
    change_type: str
    columns: list[Column]
    created_at: datetime

    def to_detail(self, dataset: str) -> dict:
        """The `VersionDetail` shape from openapi.yaml."""
        return {"dataset": dataset, "version": self.version, "change_type": self.change_type,
                "columns": [c.design() for c in self.columns], "created_at": self.created_at.isoformat()}


def _from_row(row: dict) -> SavedVersion:
    return SavedVersion(row["version"], row["change_type"],
                        [Column.model_validate(c) for c in row["columns"]], row["created_at"])


def lock_dataset(conn: Connection, tenant: str, dataset: str) -> None:
    """Serialise version saves for one dataset until the transaction ends, so two requests
    can't both save "version 3"."""
    conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s), hashtext(%s))", (tenant, dataset))


def latest(conn: Connection, tenant: str, dataset: str) -> SavedVersion | None:
    row = conn.execute(
        "SELECT * FROM dataset_versions WHERE tenant_id = %s AND dataset = %s ORDER BY version DESC LIMIT 1",
        (tenant, dataset),
    ).fetchone()
    return _from_row(row) if row else None


def get(conn: Connection, tenant: str, dataset: str, version: int) -> SavedVersion | None:
    row = conn.execute(
        "SELECT * FROM dataset_versions WHERE tenant_id = %s AND dataset = %s AND version = %s",
        (tenant, dataset, version),
    ).fetchone()
    return _from_row(row) if row else None


def list_all(conn: Connection, tenant: str, dataset: str) -> list[dict]:
    rows = conn.execute(
        "SELECT version, change_type, created_at FROM dataset_versions"
        " WHERE tenant_id = %s AND dataset = %s ORDER BY version",
        (tenant, dataset),
    ).fetchall()
    return [{"version": r["version"], "change_type": r["change_type"], "created_at": r["created_at"].isoformat()}
            for r in rows]


def insert(conn: Connection, tenant: str, dataset: str, version: int, columns: list[Column],
           change_type: str, suggestion_id: str) -> None:
    conn.execute(
        "INSERT INTO dataset_versions (tenant_id, dataset, version, columns, change_type, suggestion_id)"
        " VALUES (%s, %s, %s, %s, %s, %s)",
        (tenant, dataset, version, Jsonb([c.design() for c in columns]), change_type, suggestion_id),
    )
