"""Can two tables be joined safely? (brief, "When checking joins", rules 15-16)

The numbers come from the data (see `db.clean_tables.join_stats`); this module only decides.
"""
from __future__ import annotations

from dataclasses import dataclass

SAFE_MATCH_RATE = 0.95

_KIND = {
    (True, True): "one_to_one",
    (False, True): "many_to_one",
    (True, False): "one_to_many",
    (False, False): "many_to_many",
}


@dataclass(frozen=True)
class JoinStats:
    left_rows: int
    right_rows: int
    left_non_empty: int  # left rows with a non-empty join value
    left_matched: int  # of those, rows that find at least one right row
    left_unique: bool  # no non-empty value repeats on the left
    right_unique: bool
    double_counts: bool  # some left row matches more than one right row


def assess_join(stats: JoinStats) -> dict:
    match_rate = stats.left_matched / stats.left_non_empty if stats.left_non_empty else 0.0
    # Rule 16: a join that would count rows twice is never safe, however well it matches.
    safe = not stats.double_counts and match_rate >= SAFE_MATCH_RATE
    return {
        "left_rows": stats.left_rows,
        "right_rows": stats.right_rows,
        "left_unique": stats.left_unique,
        "right_unique": stats.right_unique,
        "match_rate": match_rate,
        "kind": _KIND[(stats.left_unique, stats.right_unique)],
        "double_counts": stats.double_counts,
        "decision": "safe" if safe else "unsafe",
    }
