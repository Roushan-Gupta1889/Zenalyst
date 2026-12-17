"""Keeping school groups apart (rule 17), hostile names from client data, and error shapes."""
import pytest
from conftest import GV, SR, Api, col

PROBLEM = "application/problem+json"


def test_missing_or_unknown_key_is_401(client):
    for key in ("", "not-a-key"):
        r = Api(client, GV, key=key).get("/datasets/students/versions")
        assert r.status_code == 401 and r.headers["content-type"].startswith(PROBLEM)


INVALID_REQUESTS = [
    ("POST", "/suggestions", {"json": {"columns": []}}),
    ("POST", "/suggestions", {"content": b"{not json", "headers": {"Content-Type": "application/json"}}),
    ("GET", "/datasets/students/rows?limit=9999", {}),
    ("GET", "/datasets/students/rejected", {}),  # required `version` missing
    ("POST", "/datasets/students/builds", {"json": {"version": "seven"}}),
    ("POST", "/datasets/students/versions/x/activate", {}),
]


@pytest.mark.parametrize("method, path, extra", INVALID_REQUESTS)
@pytest.mark.parametrize("key, status", [(None, 401), ("not-a-key", 401), ("sunrise", 404)])
def test_key_and_tenant_are_checked_before_the_request_is_validated(client, method, path, extra, key, status):
    headers = dict(extra.get("headers", {}))
    if key == "sunrise":
        headers["X-Api-Key"] = Api(client, SR).headers["X-Api-Key"]  # a real key, for another group
    elif key:
        headers["X-Api-Key"] = key
    kwargs = {k: v for k, v in extra.items() if k != "headers"}
    r = client.request(method, f"/v1/tenants/{GV}{path}", headers=headers, **kwargs)
    assert r.status_code == status, r.text
    assert r.headers["content-type"].startswith(PROBLEM) and "x-request-id" in r.headers


def test_another_groups_paths_are_404_for_everything(client, sr, make_dataset):
    ds = make_dataset(SR, [{"Code": "A1"}])
    res = sr.suggest(ds, [col("Code", "student_id", pid=True)])
    job = sr.build(ds, res["version"])
    gv_on_sunrise = Api(client, SR, key=Api(client, GV).headers["X-Api-Key"])
    for r in (gv_on_sunrise.get(f"/datasets/{ds}/versions"),
              gv_on_sunrise.get(f"/datasets/{ds}/rows"),
              gv_on_sunrise.get(f"/suggestions/{res['suggestion_id']}"),
              gv_on_sunrise.get(f"/jobs/{job['job_id']}"),
              gv_on_sunrise.get("/datasets/no_such_dataset/versions"),  # same answer whether it exists or not
              gv_on_sunrise.post("/suggestions", {"dataset": ds, "columns": [col("Code", "student_id")]}),
              gv_on_sunrise.post(f"/datasets/{ds}/builds", {"version": 1})):
        assert r.status_code == 404 and r.headers["content-type"].startswith(PROBLEM), r.text
        assert "A1" not in r.text


def test_another_groups_ids_through_your_own_path_are_404(gv, sr, make_dataset):
    ds = make_dataset(SR, [{"Code": "A1"}])
    res = sr.suggest(ds, [col("Code", "student_id", pid=True)])
    job = sr.build(ds, res["version"])
    assert gv.get(f"/suggestions/{res['suggestion_id']}").status_code == 404
    assert gv.get(f"/jobs/{job['job_id']}").status_code == 404
    assert gv.get(f"/datasets/{ds}/versions").status_code == 404  # sunrise's dataset doesn't exist for gv
    assert gv.post(f"/suggestions/{res['suggestion_id']}/approve", {}).status_code == 404


HOSTILE = ["marks; DROP TABLE raw_records", 'Robert"); DROP TABLE suggestions; --', "it's", "a\"b", "Ünïcödé 名前",
           "%s", "%(x)s", "a->>'b'"]


def test_hostile_column_names_do_no_harm(gv, make_dataset, db):
    rows = [{name: f"v{i}" for name in HOSTILE} | {"Code": f"S{i}"} for i in range(3)]
    ds = make_dataset(GV, rows)
    meanings = ["remarks", "house", "room", "class_teacher", "other", "subject", "exam", "section"]
    cols = [col("Code", "student_id", pid=True)] + [col(n, m) for n, m in zip(HOSTILE, meanings)]
    res = gv.suggest(ds, cols)
    assert res["decision"] == "approved", res
    gv.build(ds, res["version"])
    first = gv.all(ds, version=res["version"])[0]
    assert first["remarks"] == "v0" and first["house"] == "v0" and first["other"] == "v0"
    assert gv.get(f"/datasets/{ds}/versions/1").json()["columns"][1]["source_name"] == HOSTILE[0]
    for table in ("raw_records", "suggestions", "dataset_versions"):
        assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] > 0


@pytest.mark.parametrize("dataset", ["x; DROP TABLE raw_records", "x' OR '1'='1", "../../etc", "students%00"])
def test_hostile_dataset_names_in_paths_find_nothing(gv, db, dataset):
    for path in ("/versions", "/rows", "/rejected?version=1"):
        r = gv.get(f"/datasets/{dataset}{path}")
        assert r.status_code in (404, 422), r.text
    assert db.execute("SELECT count(*) FROM raw_records").fetchone()[0] > 0


def test_nul_characters_are_refused_not_crashed_on(gv, make_dataset):
    ds = make_dataset(GV, [{"A": "1"}])
    r = gv.post("/suggestions", {"dataset": ds, "columns": [col("A\u0000", "student_id", pid=True)]})
    assert r.status_code == 422 and "NUL" in r.json()["detail"]
    assert gv.get("/suggestions/abc%00").status_code == 404
    assert gv.get("/jobs/abc%00").status_code == 404


def test_unknown_routes_are_problems_too(client):
    r = client.get("/nope")
    assert r.status_code == 404 and r.headers["content-type"].startswith(PROBLEM)


def test_responses_carry_a_request_id(gv):
    r = gv.get("/datasets/students/versions", headers={"X-Request-ID": "trace-123"})
    assert r.headers["x-request-id"] == "trace-123"
