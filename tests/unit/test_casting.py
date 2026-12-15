from datetime import date
from decimal import Decimal

import pytest

from app.domain.casting import INVALID, cast, clean, has_leading_zero, is_ambiguous_date, is_empty, parse_date


@pytest.mark.parametrize("raw, empty_values, expected", [
    (None, (), True),
    ("", (), True),
    ("   \t", (), True),
    ("AB", ("AB",), True),
    ("  AB ", ("AB",), True),
    ("ab", ("AB",), False),  # empty_values match exactly, after trimming
    ("0", (), False),
    ("x", (), False),
])
def test_is_empty(raw, empty_values, expected):
    assert is_empty(raw, empty_values) is expected


def test_clean_trims_surrounding_whitespace_only():
    assert clean("  a b \n") == "a b"
    assert clean(None) is None


@pytest.mark.parametrize("value, expected", [
    ("78", 78), ("-12", -12), ("+5", 5), ("0078", 78), ("0", 0),
    ("7.5", INVALID), ("1,000", INVALID), ("AB", INVALID), ("1e3", INVALID), ("١٢", INVALID), ("1_000", INVALID),
])
def test_integer(value, expected):
    result = cast(value, "integer")
    assert result is INVALID if expected is INVALID else result == expected


@pytest.mark.parametrize("value, expected", [
    ("78.5", Decimal("78.5")), (".5", Decimal("0.5")), ("100", Decimal(100)), ("-0.25", Decimal("-0.25")),
    ("78.", INVALID), ("1.2.3", INVALID), ("NaN", INVALID), ("1e5", INVALID), ("", INVALID),
])
def test_decimal(value, expected):
    result = cast(value, "decimal")
    assert result is INVALID if expected is INVALID else result == expected


@pytest.mark.parametrize("value, expected", [
    ("Y", True), ("yes", True), ("TRUE", True), ("t", True), ("1", True),
    ("N", False), ("no", False), ("False", False), ("f", False), ("0", False),
    ("P", INVALID), ("2", INVALID),
])
def test_boolean(value, expected):
    assert cast(value, "boolean") is expected


@pytest.mark.parametrize("value, fmt, expected", [
    ("15/06/2026", "DD/MM/YYYY", date(2026, 6, 15)),
    ("06/15/2026", "MM/DD/YYYY", date(2026, 6, 15)),
    ("15-06-2026", "DD-MM-YYYY", date(2026, 6, 15)),
    ("06-15-2026", "MM-DD-YYYY", date(2026, 6, 15)),
    ("2026-06-15", "YYYY-MM-DD", date(2026, 6, 15)),
    ("05-Jul-2026", "DD-Mon-YYYY", date(2026, 7, 5)),
    ("29/02/2024", "DD/MM/YYYY", date(2024, 2, 29)),
    ("29/02/2026", "DD/MM/YYYY", None),  # not a leap year
    ("31/04/2026", "DD/MM/YYYY", None),  # April has 30 days
    ("15/13/2026", "DD/MM/YYYY", None),
    ("5/6/2026", "DD/MM/YYYY", None),  # must match the format exactly
    ("2026-06-15", "DD/MM/YYYY", None),
    ("15-06-2026", "DD/MM/YYYY", None),
    ("00/06/2026", "DD/MM/YYYY", None),
    ("15/06/0000", "DD/MM/YYYY", None),
    ("05-Jly-2026", "DD-Mon-YYYY", None),
])
def test_parse_date(value, fmt, expected):
    assert parse_date(value, fmt) == expected
    assert (cast(value, "date", fmt) is INVALID) == (expected is None)


def test_text_always_converts():
    assert cast("anything at all", "text") == "anything at all"


@pytest.mark.parametrize("value, expected", [
    ("000123", True), ("07.5", True), ("-012", True), ("0", False), ("0.5", False), ("123", False), ("100", False),
])
def test_leading_zero(value, expected):
    assert has_leading_zero(value) is expected


@pytest.mark.parametrize("value, fmt, expected", [
    ("05/07/2026", "DD/MM/YYYY", True),  # 5 July or 7 May
    ("15/07/2026", "DD/MM/YYYY", False),  # month 15 doesn't exist, so day-first is certain
    ("07/07/2026", "DD/MM/YYYY", True),
    ("05-07-2026", "MM-DD-YYYY", True),
    ("2026-07-05", "YYYY-MM-DD", False),  # year-first is never swapped
])
def test_ambiguous_date(value, fmt, expected):
    assert is_ambiguous_date(value, fmt) is expected
