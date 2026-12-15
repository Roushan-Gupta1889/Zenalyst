"""Checking whether two clean tables can be joined safely."""
from __future__ import annotations

from dataclasses import dataclass

from psycopg import Connection

from app.db import clean_tables
from app.db.pool import Database
from app.domain.joins import assess_join
from app.domain.model import Column, Meaning
from app.errors import invalid
from app.services.reading import published_job, resolve_version


@dataclass(frozen=True)
class JoinSide:
    dataset: str
    column: Meaning
    version: int | None = None


def _resolve(conn: Connection, tenant: str, side: JoinSide) -> tuple[Column, str]:
    saved = resolve_version(conn, tenant, side.dataset, side.version)
    column = next((c for c in saved.columns if c.meaning == side.column), None)
    if column is None:
        raise invalid("unknown_column", f"Version {saved.version} of {side.dataset!r} has no column with "
                                        f"meaning {side.column.value!r}.")
    return column, published_job(conn, tenant, side.dataset, saved.version)


def check(db: Database, tenant: str, left: JoinSide, right: JoinSide) -> dict:
    with db.transaction() as conn:
        left_col, left_job = _resolve(conn, tenant, left)
        right_col, right_job = _resolve(conn, tenant, right)
        if left_col.type != right_col.type:
            raise invalid("type_mismatch", f"Can't join a {left_col.type.value} column to a "
                                           f"{right_col.type.value} column.")
        stats = clean_tables.join_stats(conn, left_job, left.column.value, right_job, right.column.value)
    return assess_join(stats)
