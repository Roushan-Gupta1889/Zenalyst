"""Clean tables: one per build, `clean.b_<job id>`, with one column per `meaning`.

A build streams converted rows into a temporary staging table with COPY, then finishes with
set-based SQL: mark repeated IDs, fill the clean table, record rejected values.
"""
from __future__ import annotations

import re
from typing import Sequence

from psycopg import Connection, sql

from app.domain.joins import JoinStats
from app.domain.model import Column

PG_TYPES = {"text": "text", "integer": "numeric", "decimal": "numeric", "date": "date", "boolean": "boolean"}
_JOB_ID = re.compile(r"[0-9a-f]{32}")
DUPLICATE_ID_REJECTION = '[{"column": null, "value": null, "reason": "duplicate_id"}]'


def table_ident(job_id: str) -> sql.Identifier:
    if not _JOB_ID.fullmatch(job_id):  # defence in depth: job IDs are ours, but never trust a name
        raise ValueError(f"not a job id: {job_id!r}")
    return sql.Identifier("clean", f"b_{job_id}")


def _typed_columns(columns: Sequence[Column]) -> sql.Composed:
    return sql.SQL(", ").join(
        sql.SQL("{} {}").format(sql.Identifier(c.meaning.value), sql.SQL(PG_TYPES[c.type.value])) for c in columns)


def _names(columns: Sequence[Column]) -> sql.Composed:
    return sql.SQL(", ").join(sql.Identifier(c.meaning.value) for c in columns)


# --------------------------------------------------------------------------- building

def create_staging(conn: Connection, columns: Sequence[Column]) -> None:
    conn.execute(sql.SQL(
        "CREATE TEMP TABLE build_staging (raw_id bigint, source_file text, source_row integer,"
        " id_key text, rejections jsonb, {typed}) ON COMMIT DROP"
    ).format(typed=_typed_columns(columns)))


def copy_statement(columns: Sequence[Column]) -> sql.Composed:
    return sql.SQL("COPY build_staging (raw_id, source_file, source_row, id_key, rejections, {names}) FROM STDIN"
                   ).format(names=_names(columns))


def finish_build(conn: Connection, job_id: str, columns: Sequence[Column]) -> tuple[int, int, int]:
    """Turn the staging rows into the clean table and rejected values.
    Returns (rows received, rows loaded, rows rejected)."""
    # Among rows with no bad value, a repeated ID is rejected; the lowest source_file,
    # source_row keeps it.
    conn.execute(
        "UPDATE build_staging s SET rejections = %s::jsonb FROM ("
        "  SELECT raw_id, row_number() OVER (PARTITION BY id_key ORDER BY source_file, source_row, raw_id) AS n"
        "  FROM build_staging WHERE rejections IS NULL AND id_key IS NOT NULL"
        ") ranked WHERE s.raw_id = ranked.raw_id AND ranked.n > 1",
        (DUPLICATE_ID_REJECTION,),
    )
    table, names = table_ident(job_id), _names(columns)
    conn.execute(sql.SQL(
        "CREATE TABLE {table} (seq bigint NOT NULL, raw_id bigint NOT NULL, source_file text NOT NULL,"
        " source_row integer NOT NULL, {typed})"
    ).format(table=table, typed=_typed_columns(columns)))
    loaded = conn.execute(sql.SQL(
        "INSERT INTO {table} (seq, raw_id, source_file, source_row, {names})"
        " SELECT row_number() OVER (ORDER BY source_file, source_row, raw_id), raw_id, source_file, source_row, {names}"
        " FROM build_staging WHERE rejections IS NULL"
    ).format(table=table, names=names)).rowcount
    conn.execute(sql.SQL("ALTER TABLE {table} ADD PRIMARY KEY (seq)").format(table=table))
    conn.execute(
        "INSERT INTO rejected_values (job_id, seq, source_file, source_row, column_name, value, reason)"
        " SELECT %s, row_number() OVER (ORDER BY s.source_file, s.source_row, s.raw_id, e.item ->> 'column' NULLS LAST),"
        "        s.source_file, s.source_row, e.item ->> 'column', e.item ->> 'value', e.item ->> 'reason'"
        " FROM build_staging s CROSS JOIN LATERAL jsonb_array_elements(s.rejections) AS e(item)"
        " WHERE s.rejections IS NOT NULL",
        (job_id,),
    )
    counts = conn.execute(
        "SELECT count(*) AS received, count(rejections) AS rejected FROM build_staging").fetchone()
    conn.execute(sql.SQL("ANALYZE {table}").format(table=table))
    return counts["received"], loaded, counts["rejected"]


def drop(conn: Connection, job_id: str) -> None:
    conn.execute(sql.SQL("DROP TABLE IF EXISTS {table}").format(table=table_ident(job_id)))
    conn.execute("DELETE FROM rejected_values WHERE job_id = %s", (job_id,))


# --------------------------------------------------------------------------- reading

def read_rows(conn: Connection, job_id: str, after: int, limit: int) -> list[tuple[int, dict]]:
    """(seq, row) pairs after `after`. Rows are rendered by PostgreSQL as JSON, so numbers come
    out as JSON numbers, dates as YYYY-MM-DD and empty values as null."""
    rows = conn.execute(sql.SQL(
        "SELECT t.seq, to_jsonb(t) - 'seq' - 'raw_id' AS row FROM ("
        " SELECT * FROM {table} WHERE seq > %s ORDER BY seq LIMIT %s) t ORDER BY t.seq"
    ).format(table=table_ident(job_id)), (after, limit)).fetchall()
    return [(r["seq"], r["row"]) for r in rows]


def read_rejected(conn: Connection, job_id: str, after: int, limit: int) -> list[tuple[int, dict]]:
    rows = conn.execute(
        "SELECT seq, source_file, source_row, column_name, value, reason FROM rejected_values"
        " WHERE job_id = %s AND seq > %s ORDER BY seq LIMIT %s",
        (job_id, after, limit),
    ).fetchall()
    return [(r["seq"], {"source_file": r["source_file"], "source_row": r["source_row"],
                        "column": r["column_name"], "value": r["value"], "reason": r["reason"]}) for r in rows]


def join_stats(conn: Connection, left_job: str, left_column: str, right_job: str, right_column: str) -> JoinStats:
    """The numbers behind a join check, from the data only. Empty values are null, and null
    never matches."""
    row = conn.execute(sql.SQL("""
        WITH l AS (SELECT {lc} AS k FROM {lt}),
             r AS (SELECT {rc} AS k FROM {rt}),
             lk AS (SELECT k, count(*) AS n FROM l WHERE k IS NOT NULL GROUP BY k),
             rk AS (SELECT k, count(*) AS n FROM r WHERE k IS NOT NULL GROUP BY k)
        SELECT (SELECT count(*) FROM l) AS left_rows,
               (SELECT count(*) FROM r) AS right_rows,
               (SELECT coalesce(sum(n), 0) FROM lk) AS left_non_empty,
               (SELECT coalesce(sum(lk.n), 0) FROM lk JOIN rk USING (k)) AS left_matched,
               NOT EXISTS (SELECT 1 FROM lk WHERE n > 1) AS left_unique,
               NOT EXISTS (SELECT 1 FROM rk WHERE n > 1) AS right_unique,
               EXISTS (SELECT 1 FROM lk JOIN rk USING (k) WHERE rk.n > 1) AS double_counts
    """).format(lc=sql.Identifier(left_column), lt=table_ident(left_job),
                rc=sql.Identifier(right_column), rt=table_ident(right_job))).fetchone()
    return JoinStats(left_rows=row["left_rows"], right_rows=row["right_rows"],
                     left_non_empty=int(row["left_non_empty"]), left_matched=int(row["left_matched"]),
                     left_unique=row["left_unique"], right_unique=row["right_unique"],
                     double_counts=row["double_counts"])
