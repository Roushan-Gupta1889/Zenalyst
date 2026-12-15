"""Suggestions and their latest check results."""
from __future__ import annotations

from dataclasses import dataclass

from psycopg import Connection
from psycopg.types.json import Jsonb

from app.domain.model import Column


@dataclass(frozen=True)
class StoredSuggestion:
    id: str
    dataset: str
    columns: list[Column]
    decision: str
    version: int | None
    change_type: str | None
    checks: list[dict]

    def to_result(self) -> dict:
        """The `SuggestionResult` shape from openapi.yaml."""
        return {"suggestion_id": self.id, "dataset": self.dataset, "decision": self.decision,
                "version": self.version, "change_type": self.change_type, "checks": self.checks}


def _from_row(row: dict) -> StoredSuggestion:
    return StoredSuggestion(row["id"], row["dataset"], [Column.model_validate(c) for c in row["columns"]],
                            row["decision"], row["version"], row["change_type"], row["checks"])


def insert(conn: Connection, tenant: str, s: StoredSuggestion) -> None:
    conn.execute(
        "INSERT INTO suggestions (id, tenant_id, dataset, columns, decision, version, change_type, checks)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        (s.id, tenant, s.dataset, Jsonb([c.model_dump(mode="json") for c in s.columns]),
         s.decision, s.version, s.change_type, Jsonb(s.checks)),
    )


def get(conn: Connection, tenant: str, suggestion_id: str, *, for_update: bool = False) -> StoredSuggestion | None:
    query = "SELECT * FROM suggestions WHERE tenant_id = %s AND id = %s" + (" FOR UPDATE" if for_update else "")
    row = conn.execute(query, (tenant, suggestion_id)).fetchone()
    return _from_row(row) if row else None


def mark_approved(conn: Connection, tenant: str, s: StoredSuggestion, approved_by: str | None) -> None:
    conn.execute(
        "UPDATE suggestions SET columns = %s, decision = %s, version = %s, change_type = %s, checks = %s,"
        " approved_by = %s, updated_at = now() WHERE tenant_id = %s AND id = %s",
        (Jsonb([c.model_dump(mode="json") for c in s.columns]), s.decision, s.version, s.change_type,
         Jsonb(s.checks), approved_by, tenant, s.id),
    )
