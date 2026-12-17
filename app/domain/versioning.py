"""What changed between two table designs (brief, "When saving versions", rules 7-10).

Columns are matched by source_name. The model's confidence is not part of a design, so the
same design suggested again with different confidence is still the same design.
"""
from __future__ import annotations

from enum import StrEnum
from typing import Any, Sequence

from app.domain.model import Column


class ChangeType(StrEnum):
    FIRST_VERSION = "first_version"
    COLUMN_ADDED = "column_added"
    COLUMN_REMOVED = "column_removed"
    COLUMN_RENAMED = "column_renamed"
    TYPE_WIDENED = "type_widened"
    OTHER = "other"


def _by_name(columns: Sequence[Column]) -> dict[str, dict[str, Any]]:
    return {c.source_name: c.design() for c in columns}


def same_design(a: Sequence[Column], b: Sequence[Column]) -> bool:
    """Rule 8: column order and confidence don't make a different design."""
    return _by_name(a) == _by_name(b)


def _is_widening(old: dict[str, Any], new: dict[str, Any]) -> bool:
    return old["type"] == "integer" and new["type"] == "decimal" and {**old, "type": "decimal"} == new


def _renamed(old: dict[str, dict], new: dict[str, dict]) -> dict[str, str] | None:
    """{old name: new name} when exactly one column was removed and one added that is identical
    apart from its name; otherwise None.

    The spec requires the same meaning and type. We also require the same format, emptiness
    rules and ID role: a rename that quietly changes a constraint is `other`, so a person sees it.
    """
    removed, added = old.keys() - new.keys(), new.keys() - old.keys()
    if len(removed) != 1 or len(added) != 1:
        return None
    (was,), (now,) = removed, added
    return {was: now} if _without_name(old[was]) == _without_name(new[now]) else None


def _without_name(design: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in design.items() if k != "source_name"}


def classify_change(previous: Sequence[Column] | None, current: Sequence[Column]) -> ChangeType | None:
    """Rule 9. None means nothing changed: the design is identical to `previous`."""
    if previous is None:
        return ChangeType.FIRST_VERSION
    old, new = _by_name(previous), _by_name(current)
    if old == new:
        return None
    added, removed = new.keys() - old.keys(), old.keys() - new.keys()
    changed = [name for name in old.keys() & new.keys() if old[name] != new[name]]
    if changed:
        if not added and not removed and all(_is_widening(old[n], new[n]) for n in changed):
            return ChangeType.TYPE_WIDENED
        return ChangeType.OTHER
    if added and not removed:
        return ChangeType.COLUMN_ADDED
    if removed and not added:
        return ChangeType.COLUMN_REMOVED
    if _renamed(old, new):
        return ChangeType.COLUMN_RENAMED
    return ChangeType.OTHER


def needs_person(previous: Sequence[Column] | None, current: Sequence[Column],
                 change: ChangeType | None) -> bool:
    """Rule 10: `other` changes, removing a column that can't be empty, or changing the ID
    (renaming an ID column keeps the ID the same) always need a person."""
    if change is None or change is ChangeType.FIRST_VERSION or previous is None:
        return False
    if change is ChangeType.OTHER:
        return True
    old, new = _by_name(previous), _by_name(current)
    renames = _renamed(old, new) if change is ChangeType.COLUMN_RENAMED else None
    renames = renames or {}
    removed_required = any(not old[name]["can_be_empty"]
                           for name in old.keys() - new.keys() if name not in renames)
    old_id = {renames.get(name, name) for name, c in old.items() if c["part_of_id"]}
    new_id = {name for name, c in new.items() if c["part_of_id"]}
    return removed_required or old_id != new_id
