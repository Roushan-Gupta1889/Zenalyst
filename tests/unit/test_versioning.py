import pytest
from factories import col

from app.domain.versioning import ChangeType, classify_change, needs_person, same_design

BASE = [col("Code", "student_id", pid=True), col("Marks", "marks", "integer")]


def change(old, new):
    kind = classify_change(old, new)
    return kind, needs_person(old, new, kind)


def test_first_version():
    assert change(None, BASE) == (ChangeType.FIRST_VERSION, False)


def test_identical_design_is_no_change_whatever_the_confidence_or_order():
    again = [col("Marks", "marks", "integer", confidence=0.1), col("Code", "student_id", pid=True, confidence=0.99)]
    assert same_design(BASE, again)
    assert change(BASE, again) == (None, False)


def test_column_added():
    assert change(BASE, BASE + [col("House", "house", empty=True)]) == (ChangeType.COLUMN_ADDED, False)


def test_column_removed_that_can_be_empty_is_automatic():
    old = BASE + [col("House", "house", empty=True)]
    assert change(old, BASE) == (ChangeType.COLUMN_REMOVED, False)


def test_removing_a_column_that_cant_be_empty_needs_a_person():
    old = BASE + [col("DOB", "date_of_birth", "date", format="DD-MM-YYYY")]
    assert change(old, BASE) == (ChangeType.COLUMN_REMOVED, True)


def test_type_widened():
    new = [col("Code", "student_id", pid=True), col("Marks", "marks", "decimal")]
    assert change(BASE, new) == (ChangeType.TYPE_WIDENED, False)


def test_narrowing_is_other():
    old = [col("Code", "student_id", pid=True), col("Marks", "marks", "decimal")]
    assert change(old, BASE) == (ChangeType.OTHER, True)


def test_widening_plus_another_field_is_other():
    new = [col("Code", "student_id", pid=True), col("Marks", "marks", "decimal", empty_values=["AB"])]
    assert change(BASE, new) == (ChangeType.OTHER, True)


def test_column_renamed():
    new = [col("Code", "student_id", pid=True), col("Score", "marks", "integer")]
    assert change(BASE, new) == (ChangeType.COLUMN_RENAMED, False)


def test_renaming_an_id_column_keeps_the_id():
    new = [col("Admission", "student_id", pid=True), col("Marks", "marks", "integer")]
    assert change(BASE, new) == (ChangeType.COLUMN_RENAMED, False)


def test_rename_with_a_different_type_is_other():
    new = [col("Code", "student_id", pid=True), col("Score", "marks", "decimal")]
    assert change(BASE, new) == (ChangeType.OTHER, True)


@pytest.mark.parametrize("renamed", [
    col("When", "date", "date", format="MM/DD/YYYY"),  # format changed
    col("When", "date", "date", format="DD/MM/YYYY", empty=True),  # can_be_empty changed
    col("When", "date", "date", format="DD/MM/YYYY", empty_values=["NA"]),  # empty_values changed
    col("When", "date", "date", format="DD/MM/YYYY", pid=True),  # became part of the ID
])
def test_rename_that_also_changes_a_constraint_is_other(renamed):
    old = [col("Code", "student_id", pid=True), col("Date", "date", "date", format="DD/MM/YYYY")]
    assert change(old, [old[0], renamed]) == (ChangeType.OTHER, True)


def test_rename_identical_apart_from_the_name_is_a_rename():
    old = [col("Code", "student_id", pid=True), col("Date", "date", "date", format="DD/MM/YYYY")]
    new = [old[0], col("When", "date", "date", format="DD/MM/YYYY")]
    assert change(old, new) == (ChangeType.COLUMN_RENAMED, False)


def test_added_and_removed_together_is_other():
    new = [col("Code", "student_id", pid=True), col("A", "house"), col("B", "room")]
    assert change(BASE, new) == (ChangeType.OTHER, True)


def test_changing_the_id_needs_a_person():
    new = [col("Code", "student_id", pid=True), col("Marks", "marks", "integer", pid=True)]
    assert change(BASE, new) == (ChangeType.OTHER, True)


def test_adding_an_id_column_needs_a_person():
    assert change(BASE, BASE + [col("Exam", "exam", pid=True)]) == (ChangeType.COLUMN_ADDED, True)


def test_removing_an_id_column_needs_a_person():
    old = BASE + [col("Exam", "exam", empty=True, pid=True)]
    assert change(old, BASE) == (ChangeType.COLUMN_REMOVED, True)


def test_date_format_change_is_other():
    old = [col("D", "date", "date", format="DD/MM/YYYY", pid=True)]
    new = [col("D", "date", "date", format="MM/DD/YYYY", pid=True)]
    assert change(old, new) == (ChangeType.OTHER, True)
