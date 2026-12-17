import pytest
from conftest import col


COLS = [col("Roll", "student_id", pid=True), col("Subject", "subject", pid=True),
        col("Marks", "marks", "decimal", empty=True, empty_values=["AB"]),
        col("Date", "date", "date", format="DD/MM/YYYY"), col("Present", "attendance_status", "boolean")]

GOOD = [
    ("test.csv", 1, {"Roll": "001", "Subject": "Maths", "Marks": "78.5", "Date": "15/06/2026", "Present": "Y"}),
    ("test.csv", 2, {"Roll": "001", "Subject": "Hindi", "Marks": "AB", "Date": "15/06/2026", "Present": "N"}),
    ("test.csv", 6, {"Roll": "003", "Subject": "Maths", "Marks": "0091", "Date": "17/06/2026", "Present": "y"}),
]
BAD = [
    ("test.csv", 3, {"Roll": "002", "Subject": "Maths", "Marks": "seventy", "Date": "2026-06-15", "Present": "Y"}),
    ("test.csv", 4, {"Roll": "", "Subject": "Maths", "Marks": "50", "Date": "16/06/2026", "Present": "Y"}),
    ("test.csv", 5, {"Roll": "001", "Subject": "Maths", "Marks": "60", "Date": "16/06/2026", "Present": "Y"}),
]


def approved_version(api, ds, cols) -> int:
    res = api.suggest(ds, cols)
    if res["decision"] != "approved":
        res = api.approve(res["suggestion_id"])
    return res["version"]


@pytest.fixture
def marks(make_dataset, gv):
    """A design approved on good rows; then more rows arrive, some bad, before the build."""
    ds = make_dataset(gv.tenant, GOOD)
    version = approved_version(gv, ds, COLS)  # "0091" has a leading zero: a person accepts it
    make_dataset(gv.tenant, BAD, name=ds)
    return ds, version


def test_every_row_is_counted_and_every_bad_value_listed(gv, marks):
    marks, v = marks
    job = gv.build(marks, v)
    assert (job["rows_received"], job["rows_loaded"], job["rows_rejected"]) == (6, 3, 3)
    items = gv.all(marks, "rejected", version=v)
    assert [(i["source_row"], i["column"], i["value"], i["reason"]) for i in items] == [
        (3, "Date", "2026-06-15", "cannot_convert"),
        (3, "Marks", "seventy", "cannot_convert"),
        (4, "Roll", "", "empty_not_allowed"),
        (5, None, None, "duplicate_id"),
    ]


def test_clean_rows_are_typed(gv, marks):
    marks, v = marks
    gv.build(marks, v)
    rows = gv.all(marks, version=v)
    assert rows == [
        {"source_file": "test.csv", "source_row": 1, "student_id": "001", "subject": "Maths", "marks": 78.5,
         "date": "2026-06-15", "attendance_status": True},
        {"source_file": "test.csv", "source_row": 2, "student_id": "001", "subject": "Hindi", "marks": None,
         "date": "2026-06-15", "attendance_status": False},
        {"source_file": "test.csv", "source_row": 6, "student_id": "003", "subject": "Maths", "marks": 91,
         "date": "2026-06-17", "attendance_status": True},
    ]


def test_building_twice_replaces_rather_than_duplicates(gv, marks):
    marks, v = marks
    first, second = gv.build(marks, v), gv.build(marks, v)
    assert first["job_id"] != second["job_id"]
    assert (second["rows_loaded"], second["rows_rejected"]) == (3, 3)
    assert len(gv.all(marks, version=v)) == 3
    assert len(gv.all(marks, "rejected", version=v)) == 4


def test_versions_are_readable_side_by_side(gv, make_dataset):
    ds = make_dataset(gv.tenant, [{"Code": f"S{i}", "Marks": str(i), "House": "Red"} for i in range(1, 6)])
    v1 = gv.suggest(ds, [col("Code", "student_id", pid=True), col("Marks", "marks", "integer")])["version"]
    v2 = gv.suggest(ds, [col("Code", "student_id", pid=True), col("Marks", "marks", "integer"),
                         col("House", "house", empty=True)])["version"]
    gv.build(ds, v1), gv.build(ds, v2)
    assert "house" not in gv.all(ds, version=v1)[0] and gv.all(ds, version=v2)[0]["house"] == "Red"
    default = gv.get(f"/datasets/{ds}/rows").json()
    assert default["version"] == v2  # without a version: the highest built one


def test_rows_page_with_an_opaque_cursor(gv, make_dataset):
    ds = make_dataset(gv.tenant, [{"Code": f"S{i:03}"} for i in range(1, 8)])
    v = gv.suggest(ds, [col("Code", "student_id", pid=True)])["version"]
    gv.build(ds, v)
    page = gv.get(f"/datasets/{ds}/rows", params={"version": v, "limit": 3}).json()
    assert [r["source_row"] for r in page["rows"]] == [1, 2, 3] and page["next_cursor"]
    last = gv.get(f"/datasets/{ds}/rows", params={"version": v, "limit": 4, "cursor": page["next_cursor"]}).json()
    assert [r["source_row"] for r in last["rows"]] == [4, 5, 6, 7] and last["next_cursor"] is None
    bad = gv.get(f"/datasets/{ds}/rows", params={"version": v, "cursor": "not-a-cursor"})
    assert bad.status_code == 422 and bad.json()["type"].endswith("invalid_cursor")
    assert gv.get(f"/datasets/{ds}/rows", params={"version": v, "limit": 1001}).status_code == 422


def test_reading_before_a_build_is_409_not_built(gv, make_dataset):
    ds = make_dataset(gv.tenant, [{"Code": "A"}])
    v = gv.suggest(ds, [col("Code", "student_id", pid=True)])["version"]
    for path in (f"/datasets/{ds}/rows", f"/datasets/{ds}/rejected?version={v}"):
        r = gv.get(path)
        assert r.status_code == 409 and r.json()["type"].endswith("not_built")
    assert gv.post(f"/datasets/{ds}/builds", {"version": 9}).status_code == 404


def test_a_version_whose_columns_are_in_no_row_still_builds(gv, make_dataset):
    ds = make_dataset(gv.tenant, [{"Code": "A"}, {"Code": "B"}])
    res = gv.suggest(ds, [col("Code", "student_id", pid=True), col("Ghost", "remarks", empty=True)])
    assert res["decision"] == "rejected"
    v = gv.suggest(ds, [col("Code", "student_id", pid=True)])["version"]
    assert gv.build(ds, v)["rows_loaded"] == 2


# --------------------------------------------------------------------------- joins

@pytest.fixture
def join_tables(gv, make_dataset):
    marks = make_dataset(gv.tenant, [{"Roll": r, "Subject": s} for r in ("1", "2", "3") for s in ("Maths", "Hindi")])
    unique = make_dataset(gv.tenant, [{"Roll": r} for r in ("1", "2", "3")])
    repeated = make_dataset(gv.tenant, [{"Roll": "1", "Sec": "A"}, {"Roll": "1", "Sec": "B"}, {"Roll": "2", "Sec": "A"},
                                        {"Roll": "3", "Sec": "A"}])
    for ds, cols in ((marks, [col("Roll", "student_id", pid=True), col("Subject", "subject", pid=True)]),
                     (unique, [col("Roll", "student_id", pid=True)]),
                     (repeated, [col("Roll", "student_id", pid=True), col("Sec", "section", pid=True)])):
        gv.build(ds, gv.suggest(ds, cols)["version"])
    return marks, unique, repeated


def join(api, left, right, lcol="student_id", rcol="student_id"):
    return api.post("/joins/check", {"left": {"dataset": left, "column": lcol},
                                     "right": {"dataset": right, "column": rcol}})


def test_many_to_one_join_is_safe(gv, join_tables):
    marks, unique, _ = join_tables
    body = join(gv, marks, unique).json()
    assert body == {"left_rows": 6, "right_rows": 3, "left_unique": False, "right_unique": True, "match_rate": 1.0,
                    "kind": "many_to_one", "double_counts": False, "decision": "safe"}


def test_join_to_a_side_with_repeats_double_counts_and_is_unsafe(gv, join_tables):
    marks, _, repeated = join_tables
    body = join(gv, marks, repeated).json()
    assert body["right_unique"] is False and body["double_counts"] is True and body["decision"] == "unsafe"
    assert body["kind"] == "many_to_many"


def test_join_errors(gv, join_tables, make_dataset):
    marks, unique, _ = join_tables
    assert join(gv, marks, unique, rcol="house").status_code == 422  # not in that version
    assert join(gv, marks, unique, lcol="subject").status_code == 200  # names don't matter, the data does
    unbuilt = make_dataset(gv.tenant, [{"Roll": "1"}])
    gv.suggest(unbuilt, [col("Roll", "student_id", pid=True)])
    assert join(gv, marks, unbuilt).status_code == 409
    typed = make_dataset(gv.tenant, [{"Roll": "1"}])
    gv.build(typed, gv.suggest(typed, [col("Roll", "student_id", "integer", pid=True)])["version"])
    r = join(gv, marks, typed)
    assert r.status_code == 422 and r.json()["type"].endswith("type_mismatch")
