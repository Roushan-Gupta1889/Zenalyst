"""Switching which version readers see (brief section 06, the bonus)."""
from __future__ import annotations

import hashlib
from typing import Sequence

from app.domain.model import NUMERIC_TYPES, Column


def view_name(tenant: str, dataset: str) -> str:
    """The dataset's stable read view: `a_` + a hash of tenant and dataset. Client text never
    becomes an identifier, and two long names can't be truncated (at 63 bytes) into one."""
    return "a_" + hashlib.sha256(f"{tenant}/{dataset}".encode()).hexdigest()[:40]


def shared_numeric_meanings(old: Sequence[Column], new: Sequence[Column]) -> list[str]:
    """Meanings that are integer or decimal in both versions: their totals must not change."""
    old_numeric = {c.meaning for c in old if c.type in NUMERIC_TYPES}
    return [c.meaning.value for c in new if c.type in NUMERIC_TYPES and c.meaning in old_numeric]


def refusal_reasons(lost_rows: int, totals: dict[str, tuple[object, object]]) -> list[str]:
    """Why switching to the new version would change what readers see; empty if it's safe.

    `lost_rows`: rows loaded by the active version that the new version doesn't load.
    `totals`: per shared numeric meaning, (sum in the active version, sum in the new version),
    both over the rows the two versions load in common.
    """
    reasons = []
    if lost_rows:
        reasons.append(f"{lost_rows} row(s) loaded by the active version would be missing or rejected")
    for meaning, (before, after) in totals.items():
        if before != after:
            reasons.append(f"the total of {meaning!r} would change from {before} to {after}")
    return reasons
