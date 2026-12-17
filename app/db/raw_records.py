"""Reading raw rows (the given `raw_records` table)."""
from __future__ import annotations

from typing import Iterator, Sequence

from psycopg import Connection, sql
from psycopg.rows import tuple_row

from app.domain.checks import RawTable, RowRef


def _values(names: Sequence[str]) -> sql.Composed:
    # One `row_data ->> %s` per column: the source name is a bound parameter, never SQL text.
    return sql.SQL(", ").join(sql.SQL("row_data ->> %s::text") for _ in names)


def dataset_exists(conn: Connection, tenant: str, dataset: str) -> bool:
    """A dataset exists for a tenant when it has at least one raw row."""
    row = conn.execute(
        "SELECT EXISTS (SELECT 1 FROM raw_records WHERE tenant_id = %s AND dataset = %s) AS found",
        (tenant, dataset),
    ).fetchone()
    return bool(row["found"])


def load_table(conn: Connection, tenant: str, dataset: str, names: Sequence[str]) -> RawTable:
    """The dataset's values for `names`, column by column, in (source_file, source_row) order."""
    query = sql.SQL(
        "SELECT source_file, source_row, {values} FROM raw_records"
        " WHERE tenant_id = %s AND dataset = %s ORDER BY source_file COLLATE \"C\", source_row, id"
    ).format(values=_values(names))
    with conn.cursor(row_factory=tuple_row) as cur:
        records = cur.execute(query, [*names, tenant, dataset]).fetchall()
        present = cur.execute(
            "SELECT k FROM unnest(%s::text[]) AS k WHERE EXISTS ("
            " SELECT 1 FROM raw_records WHERE tenant_id = %s AND dataset = %s AND row_data ? k)",
            (list(names), tenant, dataset),
        ).fetchall()
    return RawTable(
        rows=[RowRef(r[0], r[1]) for r in records],
        values={name: [r[2 + i] for r in records] for i, name in enumerate(names)},
        present=frozenset(k for (k,) in present),
    )


def stream_rows(conn: Connection, tenant: str, dataset: str, names: Sequence[str]) -> Iterator[tuple]:
    """(id, source_file, source_row, value per name) for every raw row, through a server-side
    cursor so a large dataset is never held in memory at once. Needs an open transaction."""
    query = sql.SQL(
        "SELECT id, source_file, source_row, {values} FROM raw_records WHERE tenant_id = %s AND dataset = %s"
    ).format(values=_values(names))
    with conn.cursor(name="raw_rows", row_factory=tuple_row) as cur:
        cur.itersize = 10_000
        cur.execute(query, [*names, tenant, dataset])
        yield from cur
