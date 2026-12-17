"""The checking rules, including the ways real AI suggestions go wrong (brief section 03)."""
from factories import col, table

from app.domain.checks import Check, RowRef, run_checks


def find(results, check, column=None):
    return next(r for r in results if r.check is check and r.column == column)


# --------------------------------------------------------------------------- the four wrong suggestions

def test_id_with_leading_zeros_typed_as_a_number_is_flagged():
    t = table([{"Roll_No": "000123"}, {"Roll_No": "000124"}])
    res = run_checks([col("Roll_No", "student_id", "integer", pid=True)], t)
    zeros = find(res, Check.LEADING_ZEROS, "Roll_No")
    assert not zeros.passed and zeros.failed == 2 and zeros.checked == 2
    assert find(res, Check.TYPE_CAST, "Roll_No").passed  # it *converts*; it just loses the zeros


def test_date_format_that_fits_most_rows_passes_up_to_one_in_a_thousand():
    rows = [{"D": "15/06/2026"}] * 999 + [{"D": "2026-06-15"}]
    res = find(run_checks([col("D", "date", "date", format="DD/MM/YYYY")], table(rows)), Check.TYPE_CAST, "D")
    assert res.passed and res.failed == 1 and res.checked == 1000
    assert res.sample_rows == (RowRef("test.csv", 1000),)


def test_date_format_failing_more_than_one_in_a_thousand_fails():
    rows = [{"D": "15/06/2026"}] * 998 + [{"D": "2026-06-15"}] * 2
    res = find(run_checks([col("D", "date", "date", format="DD/MM/YYYY")], table(rows)), Check.TYPE_CAST, "D")
    assert not res.passed and res.failed == 2 and res.failure_rate == 0.002


def test_an_id_that_repeats_is_flagged_with_the_repeating_rows():
    t = table([{"Roll": "1", "Subject": "Maths"}, {"Roll": "1", "Subject": "Hindi"}, {"Roll": "2", "Subject": "Maths"}])
    res = run_checks([col("Roll", "student_id", pid=True), col("Subject", "subject")], t)
    dup = find(res, Check.ID_UNIQUE)
    assert not dup.passed and dup.failed == 1 and dup.checked == 3
    assert dup.sample_rows == (RowRef("test.csv", 2),)


def test_a_type_too_many_values_cant_convert_to_fails():
    rows = [{"Marks": "AB"}] * 8 + [{"Marks": "78"}] * 992  # 0.8%, like Green Valley's marks
    res = find(run_checks([col("Marks", "marks", "integer", empty=True)], table(rows)), Check.TYPE_CAST, "Marks")
    assert not res.passed and res.failed == 8 and res.failure_rate == 0.008


def test_values_marked_empty_are_not_cast():
    rows = [{"Marks": "AB"}] * 8 + [{"Marks": "78"}] * 992
    res = find(run_checks([col("Marks", "marks", "integer", empty=True, empty_values=["AB"])], table(rows)),
               Check.TYPE_CAST, "Marks")
    assert res.passed and res.failed == 0 and res.checked == 992


# --------------------------------------------------------------------------- each check, pass and fail

def test_column_exists():
    t = table([{"A": "1"}])
    assert find(run_checks([col("A")], t), Check.COLUMN_EXISTS, "A").passed
    missing = find(run_checks([col("B", empty=True)], t), Check.COLUMN_EXISTS, "B")
    assert not missing.passed and (missing.checked, missing.failed) == (1, 1)


def test_ambiguous_dates_fail_only_when_every_date_is_ambiguous():
    c = col("D", "date", "date", format="DD/MM/YYYY")
    all_ambiguous = table([{"D": "05/07/2026"}, {"D": "01/02/2026"}])
    res = find(run_checks([c], all_ambiguous), Check.DATE_AMBIGUOUS, "D")
    assert not res.passed and res.failed == 2 and res.checked == 2

    one_certain = table([{"D": "05/07/2026"}, {"D": "25/02/2026"}])
    res = find(run_checks([c], one_certain), Check.DATE_AMBIGUOUS, "D")
    assert res.passed and res.failed == 1 and res.checked == 2


def test_ambiguous_dates_ignore_values_that_dont_convert():
    c = col("D", "date", "date", format="DD/MM/YYYY")
    res = find(run_checks([c], table([{"D": "05/07/2026"}, {"D": "nonsense"}])), Check.DATE_AMBIGUOUS, "D")
    assert res.checked == 1 and not res.passed


def test_year_first_dates_are_never_ambiguous():
    c = col("D", "date", "date", format="YYYY-MM-DD")
    assert all(r.check is not Check.DATE_AMBIGUOUS for r in run_checks([c], table([{"D": "2026-07-05"}])))


def test_not_empty_counts_missing_blank_and_empty_values():
    t = table([{"S": "1"}, {"S": " "}, {}, {"S": "AB"}])
    res = find(run_checks([col("S", empty=False, empty_values=["AB"])], t), Check.NOT_EMPTY, "S")
    assert not res.passed and res.failed == 3 and res.checked == 4
    assert [r.source_row for r in res.sample_rows] == [2, 3, 4]


def test_columns_that_can_be_empty_have_no_not_empty_check():
    assert all(r.check is not Check.NOT_EMPTY for r in run_checks([col("S", empty=True)], table([{"S": ""}])))


def test_id_present():
    t = table([{"A": "1"}])
    assert not find(run_checks([col("A")], t), Check.ID_PRESENT).passed
    assert find(run_checks([col("A", pid=True)], t), Check.ID_PRESENT).passed


def test_id_checks_are_reported_only_with_an_id():
    checks = {r.check for r in run_checks([col("A")], table([{"A": "1"}]))}
    assert Check.ID_NOT_EMPTY not in checks and Check.ID_UNIQUE not in checks


def test_empty_ids_are_counted_by_id_not_empty_and_left_out_of_id_unique():
    t = table([{"A": "1"}, {"A": ""}, {"A": ""}, {"A": " 1 "}])
    res = run_checks([col("A", pid=True)], t)
    assert find(res, Check.ID_NOT_EMPTY).failed == 2
    unique = find(res, Check.ID_UNIQUE)
    assert unique.checked == 2 and unique.failed == 1  # " 1 " trims to "1"


def test_multi_column_id_is_unique_together():
    t = table([{"R": "1", "S": "A"}, {"R": "1", "S": "B"}])
    assert find(run_checks([col("R", pid=True), col("S", pid=True)], t), Check.ID_UNIQUE).passed


def test_sample_rows_are_the_ten_lowest():
    t = table([{"N": "x"}] * 25)
    res = find(run_checks([col("N", typ="integer")], t), Check.TYPE_CAST, "N")
    assert res.failed == 25 and [r.source_row for r in res.sample_rows] == list(range(1, 11))


def test_failure_rate_is_zero_when_nothing_was_checked():
    res = find(run_checks([col("N", typ="integer", empty=True)], table([{"N": ""}])), Check.TYPE_CAST, "N")
    assert res.checked == 0 and res.failure_rate == 0.0 and res.passed


def test_checks_are_in_column_order_then_table_checks():
    cols = [col("B", typ="integer", pid=True), col("A", "date", "date", format="DD/MM/YYYY", empty=True)]
    order = [(r.check.value, r.column) for r in run_checks(cols, table([{"A": "15/06/2026", "B": "1"}]))]
    assert order == [
        ("column_exists", "B"), ("type_cast", "B"), ("leading_zeros", "B"), ("not_empty", "B"),
        ("column_exists", "A"), ("type_cast", "A"), ("date_ambiguous", "A"),
        ("id_present", None), ("id_not_empty", None), ("id_unique", None),
    ]


def test_result_shape_matches_the_api():
    res = run_checks([col("A", pid=True)], table([{"A": "1"}]))[0].to_dict()
    assert res == {"check": "column_exists", "column": "A", "passed": True, "checked": 1, "failed": 0,
                   "failure_rate": 0.0, "sample_rows": []}
