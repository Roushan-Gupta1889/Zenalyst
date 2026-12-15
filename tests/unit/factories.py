"""Small builders for unit tests: columns and raw tables without a database."""
from __future__ import annotations

from app.domain.checks import RawTable, RowRef
from app.domain.model import Column


def col(source: str, meaning: str = "other", typ: str = "text", *, empty: bool = False, pid: bool = False,
        **extra) -> Column:
    return Column(source_name=source, meaning=meaning, type=typ, can_be_empty=empty, part_of_id=pid, **extra)


def table(rows: list[dict], source_file: str = "test.csv") -> RawTable:
    """Raw rows as received (dicts of strings), numbered from 1 in one file."""
    names = {k for r in rows for k in r}
    return RawTable(
        rows=[RowRef(source_file, i) for i in range(1, len(rows) + 1)],
        values={n: [r.get(n) for r in rows] for n in names},
        present=frozenset(names),
    )
