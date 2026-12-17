from datetime import date
from decimal import Decimal

import pytest
from factories import col, table
from pydantic import ValidationError

from app.domain.checks import Check, CheckResult, run_checks
from app.domain.decision import Decision, decide, failed_data_checks
from app.domain.joins import JoinStats, assess_join
from app.domain.model import Approval, Suggestion, apply_overrides
from app.domain.rows import convert_row, id_key


def ok(check, column=None):
    return CheckResult(check, column, True, 1, 0)


def bad(check, column=None):
    return CheckResult(check, column, False, 1, 1)


# --------------------------------------------------------------------------- decisions

def test_decisions():
    assert decide([ok(Check.COLUMN_EXISTS, "A"), ok(Check.ID_PRESENT)], False) is Decision.APPROVED
    assert decide([ok(Check.COLUMN_EXISTS, "A"), bad(Check.LEADING_ZEROS, "A")], False) is Decision.NEEDS_REVIEW
    assert decide([ok(Check.COLUMN_EXISTS, "A")], True) is Decision.NEEDS_REVIEW
    assert decide([bad(Check.COLUMN_EXISTS, "A"), bad(Check.TYPE_CAST, "A")], False) is Decision.REJECTED


def test_approval_accepts_judgement_checks_but_not_data_checks():
    checks = [bad(Check.LEADING_ZEROS, "A"), bad(Check.DATE_AMBIGUOUS, "B"), bad(Check.ID_UNIQUE)]
    assert [c.check for c in failed_data_checks(checks)] == [Check.ID_UNIQUE]


# --------------------------------------------------------------------------- suggestion validation (422s)

def suggestion(**over):
    body = {"dataset": "students", "columns": [{"source_name": "A", "meaning": "student_id", "type": "text",
                                                "can_be_empty": False, "part_of_id": True}]}
    body.update(over)
    return body


@pytest.mark.parametrize("change", [
    {"dataset": "Students"},
    {"dataset": "1abc"},
    {"columns": []},
    {"columns": [{"source_name": "A", "meaning": "student_id", "type": "number", "can_be_empty": False,
                  "part_of_id": True}]},
    {"columns": [{"source_name": "A", "meaning": "favourite_colour", "type": "text", "can_be_empty": False,
                  "part_of_id": True}]},
    {"columns": [{"source_name": "A", "meaning": "date", "type": "date", "can_be_empty": False, "part_of_id": True}]},
    {"columns": [{"source_name": "A", "meaning": "date", "type": "date", "format": "DD.MM.YYYY",
                  "can_be_empty": False, "part_of_id": True}]},
    {"columns": [{"source_name": "A", "meaning": "student_id", "type": "text", "can_be_empty": "no",
                  "part_of_id": True}]},
    {"columns": [{"source_name": "A", "meaning": "student_id", "type": "text", "part_of_id": True}]},
    {"columns": [{"source_name": "A", "meaning": "student_id", "type": "text", "can_be_empty": False, "part_of_id": True},
                 {"source_name": "A", "meaning": "subject", "type": "text", "can_be_empty": False, "part_of_id": False}]},
    {"columns": [{"source_name": "A", "meaning": "student_id", "type": "text", "can_be_empty": False, "part_of_id": True},
                 {"source_name": "B", "meaning": "student_id", "type": "text", "can_be_empty": False, "part_of_id": False}]},
])
def test_invalid_suggestions_are_refused(change):
    with pytest.raises(ValidationError):
        Suggestion.model_validate(suggestion(**change))


def test_approval_overrides_merge_by_source_name():
    cols = [col("Roll_No", "student_id", "integer", pid=True), col("Marks", "marks", "integer", empty=True)]
    approval = Approval.model_validate({"columns": [{"source_name": "Roll_No", "type": "text"},
                                                    {"source_name": "Marks", "empty_values": ["AB"]}]})
    merged = apply_overrides(cols, approval.columns)
    assert merged[0]["type"] == "text" and merged[0]["part_of_id"] is True
    assert merged[1]["empty_values"] == ["AB"] and merged[1]["type"] == "integer"


def test_approval_override_of_an_unknown_column_is_refused():
    with pytest.raises(KeyError):
        apply_overrides([col("A")], Approval.model_validate({"columns": [{"source_name": "Z", "type": "text"}]}).columns)


# --------------------------------------------------------------------------- converting one row for a build

COLS = [col("Roll", "student_id", pid=True), col("Marks", "marks", "decimal", empty=True, empty_values=["AB"]),
        col("Date", "date", "date", format="DD/MM/YYYY"), col("Present", "attendance_status", "boolean")]


def test_a_good_row_is_typed():
    typed, rejected = convert_row(COLS, [" 000123 ", "78.5", "15/06/2026", "Y"])
    assert typed == ["000123", Decimal("78.5"), date(2026, 6, 15), True] and rejected == []


def test_empty_values_become_null_when_allowed():
    typed, rejected = convert_row(COLS, ["1", "AB", "15/06/2026", "N"])
    assert typed[1] is None and rejected == []


def test_every_bad_value_in_a_row_is_recorded_as_received():
    _, rejected = convert_row(COLS, ["", "seventy", "2026-06-15", "Y"])
    assert [(r.column, r.value, r.reason) for r in rejected] == [
        ("Roll", "", "empty_not_allowed"), ("Marks", "seventy", "cannot_convert"), ("Date", "2026-06-15", "cannot_convert")]


def test_missing_value_in_a_required_column_is_rejected():
    _, rejected = convert_row(COLS, ["1", None, None, "Y"])
    assert [(r.column, r.value, r.reason) for r in rejected] == [("Date", None, "empty_not_allowed")]


def test_the_check_and_the_build_agree_on_what_is_empty():
    values = [None, "", "   ", "AB", " AB ", "ab", "0", "x"]
    column = col("S", "remarks", empty=False, empty_values=["AB"])
    not_empty = next(r for r in run_checks([column], table([{"S": v} if v is not None else {} for v in values]))
                     if r.check is Check.NOT_EMPTY)
    flagged_by_check = [r.source_row for r in not_empty.sample_rows]
    rejected_by_build = [i for i, v in enumerate(values, 1) if convert_row([column], [v])[1]]
    assert flagged_by_check == rejected_by_build == [1, 2, 3, 4, 5]


def test_id_key_uses_trimmed_id_values_only():
    assert id_key(COLS, [" 7 ", "1", "x", "y"]) == '["7"]'
    assert id_key([col("A")], ["1"]) is None


# --------------------------------------------------------------------------- joins

def stats(**over):
    base = dict(left_rows=100, right_rows=10, left_non_empty=100, left_matched=100,
                left_unique=False, right_unique=True, double_counts=False)
    return JoinStats(**{**base, **over})


def test_many_to_one_full_match_is_safe():
    out = assess_join(stats())
    assert out["kind"] == "many_to_one" and out["match_rate"] == 1.0 and out["decision"] == "safe"


def test_double_counting_is_never_safe():
    out = assess_join(stats(right_unique=False, double_counts=True))
    assert out["kind"] == "many_to_many" and out["decision"] == "unsafe"


def test_low_match_rate_is_unsafe():
    assert assess_join(stats(left_matched=94))["decision"] == "unsafe"
    assert assess_join(stats(left_matched=95))["decision"] == "safe"


def test_kinds():
    assert assess_join(stats(left_unique=True, right_unique=True))["kind"] == "one_to_one"
    assert assess_join(stats(left_unique=True, right_unique=False))["kind"] == "one_to_many"


def test_no_left_values_means_no_match():
    assert assess_join(stats(left_non_empty=0, left_matched=0))["match_rate"] == 0.0
