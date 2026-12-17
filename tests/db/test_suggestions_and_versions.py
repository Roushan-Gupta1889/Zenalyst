import psycopg
import pytest
from conftest import col

PROBLEM = "application/problem+json"


def check(result, name, column=None):
    return next((c for c in result["checks"] if c["check"] == name and c["column"] == column), None)


@pytest.fixture
def students(make_dataset, gv):
    # Like Green Valley: zero-padded roll numbers, and one roll number used in two sections.
    return make_dataset(gv.tenant, [
        {"Roll_No": "000123", "Section": "A", "Name": "Asha"},
        {"Roll_No": "000124", "Section": "A", "Name": "Ravi"},
        {"Roll_No": "000124", "Section": "B", "Name": "Ravi K"},
    ])


WRONG = [col("Roll_No", "student_id", "integer", pid=True), col("Section", "section"), col("Name", "student_name")]


def test_wrong_suggestion_needs_a_person_with_the_numbers(gv, students):
    res = gv.suggest(students, WRONG)
    assert res["decision"] == "needs_review" and res["version"] is None
    assert check(res, "leading_zeros", "Roll_No")["failed"] == 3
    dup = check(res, "id_unique")
    assert dup["failed"] == 1 and dup["sample_rows"] == [{"source_file": "test.csv", "source_row": 3}]
    assert gv.get(f"/datasets/{students}/versions").json()["versions"] == []


def test_approval_must_fix_data_checks_and_saves_nothing_otherwise(gv, students):
    sid = gv.suggest(students, WRONG)["suggestion_id"]
    r = gv.post(f"/suggestions/{sid}/approve", {"columns": [{"source_name": "Roll_No", "type": "text"}]})
    assert r.status_code == 409 and r.headers["content-type"].startswith(PROBLEM)
    body = r.json()
    assert body["type"].endswith("checks_failed") and "id_unique" in body["detail"]
    assert body["result"]["decision"] == "needs_review" and not check(body["result"], "id_unique")["passed"]
    assert gv.get(f"/datasets/{students}/versions").json()["versions"] == []


def test_approval_with_fixes_saves_version_one(gv, students):
    sid = gv.suggest(students, WRONG)["suggestion_id"]
    done = gv.approve(sid, [{"source_name": "Roll_No", "type": "text"}, {"source_name": "Section", "part_of_id": True}])
    assert done["decision"] == "approved" and done["version"] == 1 and done["change_type"] == "first_version"
    assert gv.get(f"/suggestions/{sid}").json()["decision"] == "approved"
    detail = gv.get(f"/datasets/{students}/versions/1").json()
    assert {c["source_name"] for c in detail["columns"] if c["part_of_id"]} == {"Roll_No", "Section"}
    assert all("confidence" not in c for c in detail["columns"])
    again = gv.post(f"/suggestions/{sid}/approve", {})
    assert again.status_code == 409 and again.json()["type"].endswith("already_approved")


def test_judgement_checks_are_accepted_by_approval(gv, make_dataset):
    ds = make_dataset(gv.tenant, [{"Code": "007", "D": "05/07/2026"}, {"Code": "008", "D": "06/07/2026"}])
    res = gv.suggest(ds, [col("Code", "student_id", "integer", pid=True), col("D", "date", "date", format="DD/MM/YYYY")])
    assert res["decision"] == "needs_review"
    assert {(c["check"], c["column"]) for c in res["checks"] if not c["passed"]} == {
        ("leading_zeros", "Code"), ("date_ambiguous", "D")}
    assert gv.approve(res["suggestion_id"])["decision"] == "approved"


def test_column_missing_from_every_row_is_rejected(gv, make_dataset):
    ds = make_dataset(gv.tenant, [{"A": "1"}])
    res = gv.suggest(ds, [col("A", "student_id", pid=True), col("Nope", "house", empty=True)])
    assert res["decision"] == "rejected" and not check(res, "column_exists", "Nope")["passed"]


def test_same_design_twice_is_one_version_whatever_the_confidence(gv, make_dataset):
    ds = make_dataset(gv.tenant, [{"A": "1"}])
    first = gv.suggest(ds, [col("A", "student_id", pid=True, confidence=0.5)])
    second = gv.suggest(ds, [col("A", "student_id", pid=True, confidence=0.9)])
    assert first["version"] == second["version"] == 1
    assert second["change_type"] is None
    assert len(gv.get(f"/datasets/{ds}/versions").json()["versions"]) == 1


def test_change_types_and_changes_that_need_a_person(gv, make_dataset):
    ds = make_dataset(gv.tenant, [{"Code": f"S{i}", "Marks": str(i), "DOB": "15/06/2010", "House": "Red"}
                                  for i in range(1, 6)])
    base = [col("Code", "student_id", pid=True), col("Marks", "marks", "integer")]
    dob = col("DOB", "date_of_birth", "date", format="DD/MM/YYYY")
    assert gv.suggest(ds, base + [dob])["change_type"] == "first_version"
    removed = gv.suggest(ds, base)  # DOB can't be empty, so removing it needs a person
    assert removed["decision"] == "needs_review" and removed["change_type"] == "column_removed"
    done = gv.approve(removed["suggestion_id"])
    assert done["version"] == 2 and done["change_type"] == "column_removed"
    renamed = gv.suggest(ds, [col("Code", "student_id", pid=True), col("House", "marks", "text")])
    assert renamed["decision"] == "needs_review" and renamed["change_type"] == "other"
    widened = gv.suggest(ds, [col("Code", "student_id", pid=True), col("Marks", "marks", "decimal")])
    assert widened["decision"] == "approved" and widened["change_type"] == "type_widened"
    assert [v["change_type"] for v in gv.get(f"/datasets/{ds}/versions").json()["versions"]] == [
        "first_version", "column_removed", "type_widened"]


def test_rename_that_loosens_a_constraint_needs_a_person(gv, make_dataset):
    ds = make_dataset(gv.tenant, [{"Code": "S1", "Score": "5", "Marks": "5"}])
    gv.suggest(ds, [col("Code", "student_id", pid=True), col("Marks", "marks", "integer")])
    clean_rename = gv.suggest(ds, [col("Code", "student_id", pid=True), col("Score", "marks", "integer")])
    assert clean_rename["decision"] == "approved" and clean_rename["change_type"] == "column_renamed"
    loosened = gv.suggest(ds, [col("Code", "student_id", pid=True), col("Marks", "marks", "integer", empty=True)])
    assert loosened["decision"] == "needs_review" and loosened["change_type"] == "other"


def test_versions_can_never_be_changed(gv, make_dataset, db):
    ds = make_dataset(gv.tenant, [{"A": "1"}])
    gv.suggest(ds, [col("A", "student_id", pid=True)])
    with pytest.raises(psycopg.errors.RaiseException, match="immutable"):
        db.execute("UPDATE dataset_versions SET change_type = 'other' WHERE dataset = %s", (ds,))
    with pytest.raises(psycopg.errors.RaiseException, match="immutable"):
        db.execute("DELETE FROM dataset_versions WHERE dataset = %s", (ds,))


def test_unknown_version_and_dataset_are_404(gv, make_dataset):
    ds = make_dataset(gv.tenant, [{"A": "1"}])
    assert gv.get(f"/datasets/{ds}/versions/7").status_code == 404
    assert gv.get("/datasets/no_such_dataset/versions").status_code == 404
    assert gv.get("/suggestions/nope").status_code == 404


@pytest.mark.parametrize("body, code", [
    ({"tenant_id": "sunrise", "dataset": "x", "columns": [col("A", "other")]}, "tenant_mismatch"),
    ({"dataset": "x", "columns": [col("A", "date", "date")]}, "invalid_request"),
    ({"dataset": "x", "columns": [col("A", "other"), col("A", "house")]}, "invalid_request"),
    ({"dataset": "x", "columns": []}, "invalid_request"),
    ({"dataset": "Bad-Name", "columns": [col("A", "other")]}, "invalid_request"),
])
def test_invalid_suggestions_are_422_problems(gv, body, code):
    r = gv.post("/suggestions", body)
    assert r.status_code == 422 and r.headers["content-type"].startswith(PROBLEM)
    problem = r.json()
    assert problem["type"].endswith(code) and problem["status"] == 422 and problem["detail"]


def test_approval_override_must_name_a_real_column(gv, students):
    sid = gv.suggest(students, WRONG)["suggestion_id"]
    r = gv.post(f"/suggestions/{sid}/approve", {"columns": [{"source_name": "Nope", "type": "text"}]})
    assert r.status_code == 422 and r.json()["type"].endswith("unknown_column")
    r = gv.post(f"/suggestions/{sid}/approve", {"columns": [{"source_name": "Name", "type": "date"}]})
    assert r.status_code == 422 and "format" in r.json()["detail"]
