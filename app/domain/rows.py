"""Converting one raw row with a saved version (brief, "When building clean tables").

The build streams every raw row through `convert_row`; the database then removes repeated IDs
and stores the results. Keeping this a plain function means the build's rules are unit-tested.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Sequence

from app.domain.casting import INVALID, cast, clean, non_empty
from app.domain.model import Column

CANNOT_CONVERT = "cannot_convert"
EMPTY_NOT_ALLOWED = "empty_not_allowed"
DUPLICATE_ID = "duplicate_id"


@dataclass(frozen=True)
class Rejection:
    column: str | None
    value: str | None
    reason: str

    def to_dict(self) -> dict:
        return {"column": self.column, "value": self.value, "reason": self.reason}


def convert_row(columns: Sequence[Column], raw_values: Sequence[str | None]) -> tuple[list[object], list[Rejection]]:
    """Typed values for one row (None for empty), and every value that stops it loading.

    A value is rejected when it can't convert, or when it's empty in a column that can't be
    empty or is part of the ID. The rejection keeps the value exactly as received.
    """
    typed: list[object] = []
    rejections: list[Rejection] = []
    for col, raw in zip(columns, raw_values):
        value = non_empty(raw, col.empty_values)
        if value is None:
            if not col.can_be_empty or col.part_of_id:
                rejections.append(Rejection(col.source_name, raw, EMPTY_NOT_ALLOWED))
            typed.append(None)
            continue
        converted = cast(value, col.type, col.format)
        if converted is INVALID:
            rejections.append(Rejection(col.source_name, raw, CANNOT_CONVERT))
            typed.append(None)
        else:
            typed.append(converted)
    return typed, rejections


def id_key(columns: Sequence[Column], raw_values: Sequence[str | None]) -> str | None:
    """The row's ID as one comparable string (a JSON list of trimmed ID values), or None when
    the version has no ID columns."""
    parts = [clean(raw) for col, raw in zip(columns, raw_values) if col.part_of_id]
    return json.dumps(parts) if parts else None
