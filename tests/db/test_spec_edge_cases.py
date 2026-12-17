"""Spec details that are easy to get subtly wrong, each tied to a sentence in openapi.yaml or the brief."""
from conftest import GV, col

CODE = col("Code", "student_id", pid=True)


def approve_any(api, ds, cols):
    res = api.suggest(ds, cols)
    return res["version"] or api.approve(res["suggestion_id"])["version"]


# --------------------------------------------------------------------------- bonus: the first activation

def test_first_activation_keeps_what_readers_saw_so_rollback_returns_to_it(gv, make_dataset):
    """The brief's term 2 story: v1 is built (readers see it by default), v2 widens marks."""
    ds = make_dataset(GV, [{"Code": f"S{i}", "Marks": str(i)} for i in range(1, 21)])
    v1 = gv.suggest(ds, [CODE, col("Marks", "marks", "integer")])["version"]
    gv.build(ds, v1)
    v2 = gv.suggest(ds, [CODE, col("Marks", "marks", "decimal")])["version"]
    assert gv.post(f"/datasets/{ds}/versions/{v2}/activate").json()["active_version"] == v2
    assert gv.post(f"/datasets/{ds}/versions/{v2}/rollback").json()["active_version"] == v1
    assert gv.get(f"/datasets/{ds}/rows").json()["version"] == v1


def test_a_refused_first_activation_leaves_readers_where_they_were(gv, make_dataset):
    ds = make_dataset(GV, [{"Code": f"S{i}", "Marks": str(i), "Bonus": str(i * 2)} for i in range(1, 21)])
    v1 = gv.suggest(ds, [CODE, col("Marks", "marks", "integer")])["version"]
    gv.build(ds, v1)
    v2 = gv.suggest(ds, [CODE, col("Bonus", "marks", "integer")])["version"]  # same meaning, other numbers
    r = gv.post(f"/datasets/{ds}/versions/{v2}/activate")
    assert r.status_code == 409
    # v2 now has a completed build and is the highest one, but readers must still see v1.
    assert gv.get(f"/datasets/{ds}/rows").json()["version"] == v1


# --------------------------------------------------------------------------- approve

def test_approve_without_a_body_approves_as_is(client, gv, make_dataset):
    ds = make_dataset(GV, [{"Code": "007"}, {"Code": "008"}])
    sid = gv.suggest(ds, [col("Code", "student_id", "integer", pid=True)])["suggestion_id"]  # leading zeros
    r = client.post(f"/v1/tenants/{GV}/suggestions/{sid}/approve", headers=gv.headers)
    assert r.status_code == 200 and r.json()["decision"] == "approved"


def test_approving_into_the_latest_design_returns_that_version(gv, make_dataset):
    ds = make_dataset(GV, [{"Code": "007"}])
    first = gv.approve(gv.suggest(ds, [col("Code", "student_id", "integer", pid=True)])["suggestion_id"])
    again = gv.suggest(ds, [col("Code", "student_id", "integer", pid=True)])
    assert again["decision"] == "needs_review"  # the leading zeros are still there
    done = gv.approve(again["suggestion_id"])
    assert done["version"] == first["version"] and done["change_type"] is None


# --------------------------------------------------------------------------- order: "source_file, source_row"

def test_rows_are_in_source_file_byte_order_on_any_locale(gv, make_dataset):
    ds = make_dataset(GV, [("test2.csv", 1, {"Code": "A"}), ("test.csv", 1, {"Code": "B"}),
                           ("Test.csv", 1, {"Code": "C"}), ("test.csv", 2, {"Code": "D"})])
    gv.build(ds, gv.suggest(ds, [CODE])["version"])
    assert [(r["source_file"], r["source_row"]) for r in gv.all(ds, version=1)] == [
        ("Test.csv", 1), ("test.csv", 1), ("test.csv", 2), ("test2.csv", 1)]


def test_a_repeated_id_is_kept_by_the_lowest_source_file_and_row(gv, make_dataset):
    ds = make_dataset(GV, [("b.csv", 1, {"Code": "X", "Name": "from b"})])
    v = gv.suggest(ds, [CODE, col("Name", "student_name")])["version"]
    make_dataset(GV, [("a.csv", 9, {"Code": "X", "Name": "from a"})], name=ds)  # a later file, lower name
    job = gv.build(ds, v)
    assert (job["rows_loaded"], job["rows_rejected"]) == (1, 1)
    assert gv.all(ds, version=v)[0]["student_name"] == "from a"
    assert gv.all(ds, "rejected", version=v) == [
        {"source_file": "b.csv", "source_row": 1, "column": None, "value": None, "reason": "duplicate_id"}]


def test_rejected_values_in_one_row_are_ordered_by_column(gv, make_dataset):
    ds = make_dataset(GV, [{"Code": "1", "b": "1", "C": "1"}])
    v = gv.suggest(ds, [CODE, col("b", "marks", "integer"), col("C", "max_marks", "integer")])["version"]
    make_dataset(GV, [("test.csv", 2, {"Code": "2", "b": "x", "C": "y"})], name=ds)
    job = gv.build(ds, v)
    assert job["rows_rejected"] == 1  # one row, however many bad values
    assert [i["column"] for i in gv.all(ds, "rejected", version=v)] == ["C", "b"]


# --------------------------------------------------------------------------- building and typed rows

def test_typed_values_are_trimmed_and_converted(gv, make_dataset):
    ds = make_dataset(GV, [{"Code": "S1", "N": "0078", "D": "100", "T": "  hi there  ", "B": "yes", "E": " AB "}])
    cols = [CODE, col("N", "marks", "integer"), col("D", "max_marks", "decimal"), col("T", "remarks"),
            col("B", "attendance_status", "boolean"), col("E", "house", empty=True, empty_values=["AB"])]
    v = approve_any(gv, ds, cols)
    gv.build(ds, v)
    row = gv.all(ds, version=v)[0]
    assert (row["marks"], row["max_marks"], row["remarks"], row["attendance_status"], row["house"]) == (
        78, 100, "hi there", True, None)


def test_an_empty_id_is_rejected_even_when_the_column_may_be_empty(gv, make_dataset):
    ds = make_dataset(GV, [{"Code": "S1"}])
    v = gv.suggest(ds, [col("Code", "student_id", empty=True, pid=True)])["version"]
    make_dataset(GV, [("test.csv", 2, {"Code": "  "})], name=ds)
    job = gv.build(ds, v)
    assert (job["rows_loaded"], job["rows_rejected"]) == (1, 1)
    assert gv.all(ds, "rejected", version=v)[0]["reason"] == "empty_not_allowed"


def test_a_null_value_counts_as_empty_and_the_column_still_exists(gv, make_dataset):
    ds = make_dataset(GV, [{"Code": "S1", "Note": None}, {"Code": "S2", "Note": None}])
    res = gv.suggest(ds, [CODE, col("Note", "remarks")])
    checks = {(c["check"], c["column"]): c for c in res["checks"]}
    assert checks[("column_exists", "Note")]["passed"]
    assert checks[("not_empty", "Note")]["failed"] == 2 and res["decision"] == "needs_review"


# --------------------------------------------------------------------------- joins: empty values never match

def test_join_counts_ignore_empty_values(gv, make_dataset):
    left = make_dataset(GV, [{"Row": str(i), "Code": c} for i, c in enumerate(["1", "1", "", "2", "9"], 1)])
    right = make_dataset(GV, [{"Code": "1"}, {"Code": "2"}])
    gv.build(left, gv.suggest(left, [col("Row", "other", pid=True), col("Code", "student_id", empty=True)])["version"])
    gv.build(right, gv.suggest(right, [CODE])["version"])
    body = gv.post("/joins/check", {"left": {"dataset": left, "column": "student_id"},
                                    "right": {"dataset": right, "column": "student_id"}}).json()
    assert body == {"left_rows": 5, "right_rows": 2, "left_unique": False, "right_unique": True,
                    "match_rate": 0.75, "kind": "many_to_one", "double_counts": False, "decision": "unsafe"}
