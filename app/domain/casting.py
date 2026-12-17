"""How raw text becomes typed values.

The suggestion checks and the clean-table builds both use these functions, so a value that
passes a check is exactly a value that loads. Rules follow the casting section of openapi.yaml.
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Collection

WHITESPACE = " \t\n\r\v\f"

_INTEGER = re.compile(r"[+-]?[0-9]+")
_DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)")
_LEADING_ZERO = re.compile(r"[+-]?0[0-9]")

TRUE_WORDS = frozenset({"y", "yes", "true", "t", "1"})
FALSE_WORDS = frozenset({"n", "no", "false", "f", "0"})

_MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), start=1)}

# format -> (pattern, what each captured group is: d = day, m = month number, M = month name, y = year)
_DATE_PATTERNS: dict[str, tuple[re.Pattern[str], str]] = {
    "DD/MM/YYYY": (re.compile(r"([0-9]{2})/([0-9]{2})/([0-9]{4})"), "dmy"),
    "MM/DD/YYYY": (re.compile(r"([0-9]{2})/([0-9]{2})/([0-9]{4})"), "mdy"),
    "DD-MM-YYYY": (re.compile(r"([0-9]{2})-([0-9]{2})-([0-9]{4})"), "dmy"),
    "MM-DD-YYYY": (re.compile(r"([0-9]{2})-([0-9]{2})-([0-9]{4})"), "mdy"),
    "YYYY-MM-DD": (re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})"), "ymd"),
    "DD-Mon-YYYY": (re.compile(r"([0-9]{2})-([A-Za-z]{3})-([0-9]{4})"), "dMy"),
}
DATE_FORMATS = tuple(_DATE_PATTERNS)

# Formats where day and month could be swapped without the value looking wrong.
SWAPPED_FORMAT = {
    "DD/MM/YYYY": "MM/DD/YYYY",
    "MM/DD/YYYY": "DD/MM/YYYY",
    "DD-MM-YYYY": "MM-DD-YYYY",
    "MM-DD-YYYY": "DD-MM-YYYY",
}


class _Invalid:
    def __repr__(self) -> str:
        return "INVALID"


INVALID = _Invalid()
"""Returned by `cast` when a value can't be converted to the type."""


def clean(raw: str | None) -> str | None:
    """Values are trimmed of surrounding whitespace before anything else."""
    return None if raw is None else raw.strip(WHITESPACE)


def non_empty(raw: str | None, empty_values: Collection[str] = ()) -> str | None:
    """The trimmed value, or None when it counts as empty: missing, only whitespace, or (after
    trimming) one of the column's empty_values. The one definition of "empty", used by the
    checks and the builds alike."""
    value = clean(raw)
    return value if value and value not in empty_values else None


def is_empty(raw: str | None, empty_values: Collection[str] = ()) -> bool:
    return non_empty(raw, empty_values) is None


def parse_date(value: str, fmt: str) -> date | None:
    """The date `value` spells in `fmt`, or None if it doesn't match exactly or isn't a real date."""
    pattern, groups = _DATE_PATTERNS[fmt]
    match = pattern.fullmatch(value)
    if not match:
        return None
    parts = dict(zip(groups, match.groups()))
    month = _MONTHS.get(parts["M"].lower()) if "M" in parts else int(parts["m"])
    try:
        return date(int(parts["y"]), month, int(parts["d"]))
    except (TypeError, ValueError):  # unknown month name, month 13, 31 February, year 0000...
        return None


def cast(value: str, type_name: str, fmt: str | None = None) -> object:
    """Convert a trimmed, non-empty value to `type_name`; INVALID if it can't be converted."""
    if type_name == "text":
        return value
    if type_name == "integer":
        if not _INTEGER.fullmatch(value):
            return INVALID
        try:
            return int(value)
        except ValueError:  # more digits than Python will parse
            return INVALID
    if type_name == "decimal":
        return Decimal(value) if _DECIMAL.fullmatch(value) else INVALID
    if type_name == "boolean":
        word = value.lower()
        return True if word in TRUE_WORDS else False if word in FALSE_WORDS else INVALID
    if type_name == "date":
        parsed = parse_date(value, fmt) if fmt in _DATE_PATTERNS else None
        return INVALID if parsed is None else parsed
    raise ValueError(f"unknown column type {type_name!r}")


def has_leading_zero(value: str) -> bool:
    """A zero followed by another digit at the front: 000123 and 07.5 do; 0 and 0.5 don't."""
    return _LEADING_ZERO.match(value) is not None


def is_ambiguous_date(value: str, fmt: str) -> bool:
    """True when `value` is also a real date with day and month swapped (05/07/2026)."""
    swapped = SWAPPED_FORMAT.get(fmt)
    return swapped is not None and parse_date(value, swapped) is not None
