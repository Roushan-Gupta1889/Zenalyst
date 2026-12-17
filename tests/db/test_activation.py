"""The bonus: activate and roll back versions; readers default to the active version."""
import pytest
from conftest import GV, SR, Api, col

CODE = col("Code", "student_id", pid=True)


@pytest.fixture
def scores(gv, make_dataset):
    rows = [{"Code": f"S{i:03}", "Marks": str(i), "Bonus": str(i + 1), "House": "Red"} for i in range(1, 51)]
    return make_dataset(GV, rows)


def activate(api, ds, v, expect=200):
    r = api.post(f"/datasets/{ds}/versions/{v}/activate")
    assert r.status_code == expect, r.text
    return r.json()


def rollback(api, ds, v, expect=200):
    r = api.post(f"/datasets/{ds}/versions/{v}/rollback")
    assert r.status_code == expect, r.text
    return r.json()


def default_rows(api, ds):
    r = api.get(f"/datasets/{ds}/rows", params={"limit": 1000})
    assert r.status_code == 200, r.text
    return r.json()


def test_activate_builds_when_needed_and_readers_follow_the_active_version(gv, scores):
    v1 = gv.suggest(scores, [CODE, col("Marks", "marks", "integer")])["version"]
    v2 = gv.suggest(scores, [CODE, col("Marks", "marks", "integer"), col("House", "house", empty=True)])["version"]
    gv.build(scores, v2)  # v2 is the highest built version...
    assert activate(gv, scores, v1) == {"dataset": scores, "active_version": v1}  # ...v1 had no build: built now
    page = default_rows(gv, scores)
    assert page["version"] == v1 and len(page["rows"]) == 50 and "house" not in page["rows"][0]
    assert gv.get(f"/datasets/{scores}/rows", params={"version": v2}).json()["version"] == v2  # still readable


def test_activating_the_active_version_is_a_no_op(gv, scores):
    v1 = gv.suggest(scores, [CODE, col("Marks", "marks", "integer")])["version"]
    activate(gv, scores, v1)
    assert activate(gv, scores, v1) == {"dataset": scores, "active_version": v1}


def test_widening_integers_to_decimals_keeps_totals_and_activates(gv, scores):
    v1 = gv.suggest(scores, [CODE, col("Marks", "marks", "integer")])["version"]
    activate(gv, scores, v1)
    v2 = gv.suggest(scores, [CODE, col("Marks", "marks", "decimal")])["version"]
    assert activate(gv, scores, v2)["active_version"] == v2
    assert default_rows(gv, scores)["version"] == v2


def test_activation_is_refused_when_rows_would_be_lost(gv, make_dataset):
    rows = [{"Code": f"S{i:04}", "Marks": "x" if i == 7 else str(i)} for i in range(1, 1001)]
    ds = make_dataset(GV, rows)
    v1 = gv.suggest(ds, [CODE, col("Marks", "marks")])["version"]  # text: every row loads
    activate(gv, ds, v1)
    res = gv.suggest(ds, [CODE, col("Marks", "marks", "integer")])  # 1 in 1,000 can't convert: passes the check
    v2 = res["version"] or gv.approve(res["suggestion_id"])["version"]
    r = gv.post(f"/datasets/{ds}/versions/{v2}/activate")
    assert r.status_code == 409 and r.json()["type"].endswith("activation_refused")
    assert "1 row(s)" in r.json()["detail"]
    assert default_rows(gv, ds)["version"] == v1  # nothing switched


def test_activation_is_refused_when_a_total_would_change(gv, scores):
    v1 = gv.suggest(scores, [CODE, col("Marks", "marks", "integer")])["version"]
    activate(gv, scores, v1)
    remapped = gv.suggest(scores, [CODE, col("Bonus", "marks", "integer")])  # "marks" now read from Bonus
    assert remapped["change_type"] == "column_renamed"
    r = gv.post(f"/datasets/{scores}/versions/{remapped['version']}/activate")
    assert r.status_code == 409 and "'marks'" in r.json()["detail"]
    assert default_rows(gv, scores)["version"] == v1


def test_rollback(gv, scores):
    v1 = gv.suggest(scores, [CODE, col("Marks", "marks", "integer")])["version"]
    v2 = gv.suggest(scores, [CODE, col("Marks", "marks", "decimal")])["version"]
    r = gv.post(f"/datasets/{scores}/versions/{v1}/rollback")
    assert r.status_code == 409 and r.json()["type"].endswith("not_active")  # nothing active yet
    activate(gv, scores, v1)
    assert gv.post(f"/datasets/{scores}/versions/{v1}/rollback").json()["type"].endswith("no_previous_version")
    activate(gv, scores, v2)
    assert gv.post(f"/datasets/{scores}/versions/{v1}/rollback").json()["type"].endswith("not_active")
    assert rollback(gv, scores, v2) == {"dataset": scores, "active_version": v1}
    assert default_rows(gv, scores)["version"] == v1
    # Activate v2 again, then roll back again: the history behaves like a stack.
    activate(gv, scores, v2)
    assert rollback(gv, scores, v2)["active_version"] == v1


def test_rebuilding_the_active_version_keeps_readers_on_it(gv, scores):
    v1 = gv.suggest(scores, [CODE, col("Marks", "marks", "integer")])["version"]
    activate(gv, scores, v1)
    for _ in range(3):  # the grace period is 0 in tests: superseded tables are dropped at each build
        gv.build(scores, v1)
        page = default_rows(gv, scores)
        assert page["version"] == v1 and len(page["rows"]) == 50


def test_joins_default_to_the_active_version(gv, scores, make_dataset):
    v1 = gv.suggest(scores, [CODE, col("Marks", "marks", "integer")])["version"]
    v2 = gv.suggest(scores, [CODE, col("Marks", "marks", "decimal")])["version"]
    gv.build(scores, v2)
    activate(gv, scores, v1)
    other = make_dataset(GV, [{"Code": "S001", "Marks": "1"}])
    gv.build(other, gv.suggest(other, [CODE, col("Marks", "marks", "integer")])["version"])
    # integer join on v1 (active); v2's decimal "marks" would be a type mismatch
    r = gv.post("/joins/check", {"left": {"dataset": other, "column": "marks"}, "right": {"dataset": scores, "column": "marks"}})
    assert r.status_code == 200, r.text


def test_activation_errors(client, gv, scores):
    assert gv.post(f"/datasets/{scores}/versions/9/activate").status_code == 404
    assert gv.post("/datasets/no_such_dataset/versions/1/activate").status_code == 404
    v1 = gv.suggest(scores, [CODE, col("Marks", "marks", "integer")])["version"]
    sunrise_key_on_gv = Api(client, GV, key=Api(client, SR).headers["X-Api-Key"])
    assert sunrise_key_on_gv.post(f"/datasets/{scores}/versions/{v1}/activate").status_code == 404
    assert sunrise_key_on_gv.post(f"/datasets/{scores}/versions/{v1}/rollback").status_code == 404
