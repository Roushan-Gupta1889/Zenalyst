"""Checking an AI suggestion against the real rows (brief, "When checking a suggestion", rules 1-6).

Each check is a plain function over a `RawTable` and returns a `CheckResult` with the numbers
behind it: how many values were checked, how many failed, and up to 10 failing rows.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Mapping, Sequence

from app.domain.casting import INVALID, cast, clean, has_leading_zero, is_ambiguous_date, parse_date, SWAPPED_FORMAT
from app.domain.model import Column, ColumnType, NUMERIC_TYPES

SAMPLE_LIMIT = 10
# Rule 1: a column passes if no more than 1 in 1,000 of its non-empty values fail to convert.
MAX_CAST_FAILURES_PER_1000 = 1


class Check(StrEnum):
    COLUMN_EXISTS = "column_exists"
    TYPE_CAST = "type_cast"
    LEADING_ZEROS = "leading_zeros"
    DATE_AMBIGUOUS = "date_ambiguous"
    NOT_EMPTY = "not_empty"
    ID_PRESENT = "id_present"
    ID_NOT_EMPTY = "id_not_empty"
    ID_UNIQUE = "id_unique"


# Facts about the data: a person's approval can't make these pass.
DATA_CHECKS = frozenset({Check.COLUMN_EXISTS, Check.TYPE_CAST, Check.NOT_EMPTY,
                         Check.ID_UNIQUE, Check.ID_NOT_EMPTY, Check.ID_PRESENT})
# Judgement calls: a person's approval accepts them.
JUDGEMENT_CHECKS = frozenset({Check.LEADING_ZEROS, Check.DATE_AMBIGUOUS})


@dataclass(frozen=True)
class RowRef:
    source_file: str
    source_row: int

    def to_dict(self) -> dict:
        return {"source_file": self.source_file, "source_row": self.source_row}


@dataclass(frozen=True)
class RawTable:
    """A dataset's raw rows, column by column, in (source_file, source_row) order.

    `values[name][i]` is row i's value for source column `name` (None when the row lacks it).
    `present` holds the source columns that appear in at least one row.
    """

    rows: Sequence[RowRef]
    values: Mapping[str, Sequence[str | None]]
    present: frozenset[str] = field(default_factory=frozenset)

    def column(self, name: str) -> Sequence[str | None]:
        return self.values.get(name) or [None] * len(self.rows)


@dataclass(frozen=True)
class CheckResult:
    check: Check
    column: str | None
    passed: bool
    checked: int
    failed: int
    sample_rows: tuple[RowRef, ...] = ()

    @property
    def failure_rate(self) -> float:
        return self.failed / self.checked if self.checked else 0.0

    def to_dict(self) -> dict:
        return {
            "check": self.check.value,
            "column": self.column,
            "passed": self.passed,
            "checked": self.checked,
            "failed": self.failed,
            "failure_rate": self.failure_rate,
            "sample_rows": [r.to_dict() for r in self.sample_rows],
        }


def _result(check: Check, column: str | None, table: RawTable, failing: list[int],
            checked: int, passed: bool) -> CheckResult:
    """`failing` holds row positions in table order, so the first 10 are the lowest rows."""
    samples = tuple(table.rows[i] for i in failing[:SAMPLE_LIMIT])
    return CheckResult(check, column, passed, checked, len(failing), samples)


def _non_empty(col: Column, table: RawTable) -> list[tuple[int, str]]:
    """(row position, trimmed value) for every non-empty value of the column."""
    out = []
    for i, raw in enumerate(table.column(col.source_name)):
        value = clean(raw)
        if value and value not in col.empty_values:
            out.append((i, value))
    return out


# --------------------------------------------------------------------------- column checks

def check_column_exists(col: Column, table: RawTable) -> CheckResult:
    passed = col.source_name in table.present
    return CheckResult(Check.COLUMN_EXISTS, col.source_name, passed, checked=1, failed=0 if passed else 1)


def check_type_cast(col: Column, table: RawTable) -> CheckResult:
    """Rules 1 and 3: non-empty values that don't convert; passes at 0.1% or less."""
    values = _non_empty(col, table)
    failing = [i for i, v in values if cast(v, col.type, col.format) is INVALID]
    passed = len(failing) * 1000 <= len(values) * MAX_CAST_FAILURES_PER_1000
    return _result(Check.TYPE_CAST, col.source_name, table, failing, len(values), passed)


def check_leading_zeros(col: Column, table: RawTable) -> CheckResult:
    """Rule 2: an ID like 000123 typed as a number would lose its zeros."""
    values = _non_empty(col, table)
    failing = [i for i, v in values if has_leading_zero(v)]
    return _result(Check.LEADING_ZEROS, col.source_name, table, failing, len(values), not failing)


def check_date_ambiguous(col: Column, table: RawTable) -> CheckResult:
    """Rule 3: if every date also reads as a real date with day and month swapped, the data
    can't tell us which order is right."""
    convertible = [(i, v) for i, v in _non_empty(col, table) if parse_date(v, col.format) is not None]
    failing = [i for i, v in convertible if is_ambiguous_date(v, col.format)]
    passed = not convertible or len(failing) < len(convertible)
    return _result(Check.DATE_AMBIGUOUS, col.source_name, table, failing, len(convertible), passed)


def check_not_empty(col: Column, table: RawTable) -> CheckResult:
    """Rule 4: a column marked "can't be empty" must have no empty values."""
    non_empty = {i for i, _ in _non_empty(col, table)}
    failing = [i for i in range(len(table.rows)) if i not in non_empty]
    return _result(Check.NOT_EMPTY, col.source_name, table, failing, len(table.rows), not failing)


def column_checks(col: Column, table: RawTable) -> list[CheckResult]:
    results = [check_column_exists(col, table)]
    if col.type is not ColumnType.TEXT:
        results.append(check_type_cast(col, table))
    if col.type in NUMERIC_TYPES:
        results.append(check_leading_zeros(col, table))
    if col.type is ColumnType.DATE and col.format in SWAPPED_FORMAT:
        results.append(check_date_ambiguous(col, table))
    if not col.can_be_empty:
        results.append(check_not_empty(col, table))
    return results


# --------------------------------------------------------------------------- table (ID) checks

def check_id_present(columns: Sequence[Column]) -> CheckResult:
    passed = any(c.part_of_id for c in columns)
    return CheckResult(Check.ID_PRESENT, None, passed, checked=1, failed=0 if passed else 1)


def _id_values(columns: Sequence[Column], table: RawTable) -> list[tuple[str, ...] | None]:
    """Each row's ID (trimmed ID values in column order), or None if any ID value is empty."""
    id_cols = [c for c in columns if c.part_of_id]
    per_column = [table.column(c.source_name) for c in id_cols]
    ids: list[tuple[str, ...] | None] = []
    for i in range(len(table.rows)):
        parts = tuple(clean(values[i]) or "" for values in per_column)
        empty = any(not p or p in c.empty_values for p, c in zip(parts, id_cols))
        ids.append(None if empty else parts)
    return ids


def check_id_not_empty(ids: list[tuple[str, ...] | None], table: RawTable) -> CheckResult:
    """Rule 5: ID columns are never empty."""
    failing = [i for i, key in enumerate(ids) if key is None]
    return _result(Check.ID_NOT_EMPTY, None, table, failing, len(ids), not failing)


def check_id_unique(ids: list[tuple[str, ...] | None], table: RawTable) -> CheckResult:
    """Rule 5: ID columns are unique together. A row fails when its ID repeats an earlier row's."""
    seen: set[tuple[str, ...]] = set()
    failing, checked = [], 0
    for i, key in enumerate(ids):
        if key is None:
            continue  # counted by id_not_empty
        checked += 1
        if key in seen:
            failing.append(i)
        seen.add(key)
    return _result(Check.ID_UNIQUE, None, table, failing, checked, not failing)


def table_checks(columns: Sequence[Column], table: RawTable) -> list[CheckResult]:
    results = [check_id_present(columns)]
    if any(c.part_of_id for c in columns):
        ids = _id_values(columns, table)
        results += [check_id_not_empty(ids, table), check_id_unique(ids, table)]
    return results


def run_checks(columns: Sequence[Column], table: RawTable) -> list[CheckResult]:
    """Every check, in suggestion column order, then the table checks (rule 6: always the numbers)."""
    results: list[CheckResult] = []
    for col in columns:
        results += column_checks(col, table)
    return results + table_checks(columns, table)
