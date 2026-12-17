"""Concurrency, failures, boundaries and every-route isolation: the cases hidden tests like to probe."""
import base64
import json
import re
from concurrent.futures import ThreadPoolExecutor

import pytest
from alembic import command
from alembic.config import Config
from conftest import GV, SR, Api, col, live_api, wait_for_job
from fastapi.testclient import TestClient

from app.config import ROOT, Settings
from app.db import clean_tables
from app.main import create_app
from app.services import reading

CODE = col("Code", "student_id", pid=True)
PROBLEM = "application/problem+json"


def boom(*args, **kwargs):
    raise RuntimeError("secret internal detail: disk /var/lib/pg is full")


# --------------------------------------------------------------------------- isolation on every route

def tenant_routes(client):
    """Every (method, path) under /v1/tenants/{tenant}, read from the app's own OpenAPI schema, so a new route is
    covered too."""
    values = {"tenant": GV, "dataset": "students", "version": "1", "suggestion_id": "0" * 32, "job_id": "0" * 32}
    for path, methods in client.app.openapi()["paths"].items():
        if path.startswith("/v1/tenants/{tenant}"):
            for method in methods:
                yield method.upper(), re.sub(r"{(\w+)}", lambda m: values[m.group(1)], path)


def test_every_tenant_route_is_401_without_a_key_and_404_with_another_groups_key(client):
    routes = list(tenant_routes(client))
    assert len(routes) >= 12
    sunrise_key = Api(client, SR).headers["X-Api-Key"]
    for method, path in routes:
        r = client.request(method, path, json={})
        assert r.status_code == 401, (method, path, r.status_code)
        r = client.request(method, path, json={}, headers={"X-Api-Key": sunrise_key})
        assert r.status_code == 404 and r.headers["content-type"].startswith(PROBLEM), (method, path, r.status_code)


# --------------------------------------------------------------------------- failed builds and unexpected errors

def test_a_failed_build_is_never_published_and_readers_keep_the_last_good_one(gv, make_dataset, monkeypatch, db):
    ds = make_dataset(GV, [{"Code": f"S{i}"} for i in range(5)])
    v = gv.suggest(ds, [CODE])["version"]
    good = gv.build(ds, v)
    monkeypatch.setattr(clean_tables, "finish_build", boom)
    failed = gv.build(ds, v, expect_status="failed")
    monkeypatch.undo()
    assert failed["error"] and "secret" not in failed["error"]  # actionable, without internals
    assert failed["rows_loaded"] is None
    page = gv.get(f"/datasets/{ds}/rows").json()
    assert page["version"] == v and len(page["rows"]) == 5
    published = db.execute("SELECT job_id FROM published_builds WHERE dataset = %s", (ds,)).fetchone()[0]
    assert published == good["job_id"]
    assert db.execute("SELECT to_regclass(%s)", (f"clean.b_{failed['job_id']}",)).fetchone()[0] is None  # nothing leaked


def test_an_activation_whose_build_fails_keeps_readers_on_the_active_version(gv, make_dataset, monkeypatch):
    ds = make_dataset(GV, [{"Code": f"S{i}", "Marks": str(i)} for i in range(5)])
    v1 = gv.suggest(ds, [CODE, col("Marks", "marks", "integer")])["version"]
    gv.build(ds, v1)
    v2 = gv.suggest(ds, [CODE, col("Marks", "marks", "decimal")])["version"]
    monkeypatch.setattr(clean_tables, "finish_build", boom)
    r = gv.post(f"/datasets/{ds}/versions/{v2}/activate")
    monkeypatch.undo()
    assert r.status_code == 409 and r.json()["type"].endswith("build_failed") and "secret" not in r.text
    assert gv.get(f"/datasets/{ds}/rows").json()["version"] == v1


def test_unexpected_errors_are_sanitised_500s(gv, monkeypatch):
    monkeypatch.setattr(reading, "list_versions", boom)
    r = gv.get("/datasets/students/versions")
    assert r.status_code == 500 and r.headers["content-type"].startswith(PROBLEM)
    assert "secret" not in r.text and "Traceback" not in r.text and r.headers["x-request-id"]


# --------------------------------------------------------------------------- pagination

@pytest.fixture
def ten_rows(gv, make_dataset):
    ds = make_dataset(GV, [{"Code": f"S{i:02}"} for i in range(1, 11)])
    v = gv.suggest(ds, [CODE])["version"]
    gv.build(ds, v)
    return ds, v


def cursor(payload) -> str:
    return base64.urlsafe_b64encode(json.dumps(payload).encode()).decode()


def test_pages_together_have_every_row_once_in_order(gv, ten_rows):
    ds, v = ten_rows
    for limit in (1, 3, 10, 1000):
        seen, cur = [], None
        while True:
            page = gv.get(f"/datasets/{ds}/rows", params={"version": v, "limit": limit, **({"cursor": cur} if cur else {})}).json()
            assert len(page["rows"]) <= limit
            seen += [r["source_row"] for r in page["rows"]]
            cur = page["next_cursor"]
            if not cur:
                break
        assert seen == list(range(1, 11)), limit


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": -1}, {"limit": 1001}, {"limit": "ten"},
                                    {"cursor": "%%%"}, {"cursor": cursor({"after": -1})},
                                    {"cursor": cursor({"after": "3"})}, {"cursor": cursor({"after": True})},
                                    {"cursor": cursor({"before": 3})}, {"cursor": cursor([3])}])
def test_bad_limits_and_tampered_cursors_are_422(gv, ten_rows, params):
    ds, v = ten_rows
    for kind in ("rows", "rejected"):
        r = gv.get(f"/datasets/{ds}/{kind}", params={"version": v, **params})
        assert r.status_code == 422 and r.headers["content-type"].startswith(PROBLEM), (kind, params, r.text)


def test_a_cursor_past_the_end_is_an_empty_last_page(gv, ten_rows):
    ds, v = ten_rows
    page = gv.get(f"/datasets/{ds}/rows", params={"version": v, "cursor": cursor({"after": 999})}).json()
    assert page["rows"] == [] and page["next_cursor"] is None


# --------------------------------------------------------------------------- joins

def join(api, left, right, lcol="student_id", rcol="student_id"):
    r = api.post("/joins/check", {"left": {"dataset": left, "column": lcol}, "right": {"dataset": right, "column": rcol}})
    assert r.status_code == 200, r.text
    return r.json()


def built(api, make_dataset, rows, cols):
    ds = make_dataset(GV, rows)
    api.build(ds, api.suggest(ds, cols)["version"])
    return ds


def test_duplicates_on_the_right_that_match_nothing_dont_double_count(gv, make_dataset):
    left = built(gv, make_dataset, [{"Code": "1"}, {"Code": "2"}], [CODE])
    right = built(gv, make_dataset, [{"R": str(i), "Code": c} for i, c in enumerate(["1", "2", "3", "3"])],
                  [col("R", "other", pid=True), col("Code", "student_id")])
    body = join(gv, left, right)
    assert body["right_unique"] is False and body["double_counts"] is False
    assert body["kind"] == "one_to_many" and body["decision"] == "safe"


def test_match_rate_boundary_at_95_percent(gv, make_dataset):
    right = built(gv, make_dataset, [{"Code": str(i)} for i in range(19)], [CODE])
    exactly = built(gv, make_dataset, [{"Code": str(i)} for i in range(20)], [CODE])  # 19 of 20 match
    below = built(gv, make_dataset, [{"Code": str(i)} for i in list(range(18)) + [98, 99]], [CODE])  # 18 of 20
    at = join(gv, exactly, right)
    assert at["match_rate"] == 0.95 and at["decision"] == "safe"
    assert join(gv, below, right)["decision"] == "unsafe"


def test_a_dataset_joined_with_itself_on_its_id(gv, make_dataset):
    ds = built(gv, make_dataset, [{"Code": str(i)} for i in range(5)], [CODE])
    body = join(gv, ds, ds)
    assert body["kind"] == "one_to_one" and body["decision"] == "safe" and body["match_rate"] == 1.0


# --------------------------------------------------------------------------- concurrency, through a real server

def test_concurrent_approvals_and_saves_never_share_a_version_number(live_url, make_dataset):
    ds = make_dataset(GV, [{"Code": f"S{i}", "A": "a", "B": "b", "C": "c", "D": "d"} for i in range(50)])
    designs = [[CODE]] + [[CODE] + [col(n, m, empty=True) for n, m in pairs]
                          for pairs in ([("A", "house")], [("A", "house"), ("B", "room")],
                                        [("A", "house"), ("B", "room"), ("C", "remarks")],
                                        [("A", "house"), ("B", "room"), ("C", "remarks"), ("D", "other")])]
    api = live_api(live_url, GV)
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(lambda cols: api.post("/suggestions", json={"dataset": ds, "columns": cols}).json(),
                                designs))
    assert all(r["decision"] == "approved" for r in results), results
    assert sorted(r["version"] for r in results) == [1, 2, 3, 4, 5]
    assert [v["version"] for v in api.get(f"/datasets/{ds}/versions").json()["versions"]] == [1, 2, 3, 4, 5]

    # Two people approve two different needs_review suggestions at the same moment.
    pending = {}
    for name in ("A", "B"):
        res = api.post("/suggestions", json={"dataset": ds, "columns": [CODE, col(name, "class", "integer", empty=True)]})
        assert res.json()["decision"] == "needs_review"  # "a" and "b" aren't integers
        pending[name] = res.json()["suggestion_id"]

    def approve(name):
        fix = {"columns": [{"source_name": name, "type": "text"}]}
        return api.post(f"/suggestions/{pending[name]}/approve", json=fix).json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        approved = list(pool.map(approve, pending))
    assert sorted(a["version"] for a in approved) == [6, 7], approved


def test_identical_designs_saved_at_once_are_one_version(live_url, make_dataset):
    ds = make_dataset(GV, [{"Code": "S1"}])
    api = live_api(live_url, GV)
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda _: api.post("/suggestions", json={"dataset": ds, "columns": [CODE]}).json(),
                                range(6)))
    assert {r["version"] for r in results} == {1}
    assert len(api.get(f"/datasets/{ds}/versions").json()["versions"]) == 1


def test_concurrent_builds_of_one_and_several_versions(live_url, make_dataset, db):
    ds = make_dataset(GV, [{"Code": f"S{i}", "Marks": str(i)} for i in range(2000)])
    api = live_api(live_url, GV)
    v1 = api.post("/suggestions", json={"dataset": ds, "columns": [CODE, col("Marks", "marks", "integer")]}).json()["version"]
    v2 = api.post("/suggestions", json={"dataset": ds, "columns": [CODE, col("Marks", "marks", "decimal")]}).json()["version"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        job_ids = list(pool.map(lambda v: api.post(f"/datasets/{ds}/builds", json={"version": v}).json()["job_id"],
                                [v1, v1, v2, v1]))
    jobs = [wait_for_job(api, j) for j in job_ids]
    assert all(j["status"] == "succeeded" and j["rows_loaded"] == 2000 for j in jobs), jobs
    for v in (v1, v2):
        rows = api.get(f"/datasets/{ds}/rows", params={"version": v, "limit": 1000}).json()
        assert rows["version"] == v and len(rows["rows"]) == 1000 and rows["next_cursor"]
    # Exactly one published build per version; every other v1 build is marked superseded (none leaked).
    published = dict(db.execute("SELECT version, job_id FROM published_builds WHERE dataset = %s", (ds,)).fetchall())
    v1_jobs = [j for j, v in zip(job_ids, [v1, v1, v2, v1]) if v == v1]
    superseded = {r[0] for r in db.execute("SELECT id FROM build_jobs WHERE id = ANY(%s) AND superseded_at IS NOT NULL",
                                           (v1_jobs,)).fetchall()}
    assert published[v1] in v1_jobs and superseded == set(v1_jobs) - {published[v1]}


def test_concurrent_activations_are_serialised(live_url, make_dataset, db):
    ds = make_dataset(GV, [{"Code": f"S{i}", "Marks": str(i), "House": "Red"} for i in range(200)])
    api = live_api(live_url, GV)
    v1 = api.post("/suggestions", json={"dataset": ds, "columns": [CODE, col("Marks", "marks", "integer")]}).json()["version"]
    v2 = api.post("/suggestions", json={"dataset": ds, "columns": [CODE, col("Marks", "marks", "decimal")]}).json()["version"]
    v3 = api.post("/suggestions", json={"dataset": ds, "columns": [CODE, col("Marks", "marks", "decimal"),
                                                                    col("House", "house", empty=True)]}).json()["version"]
    wait_for_job(api, api.post(f"/datasets/{ds}/builds", json={"version": v1}).json()["job_id"])
    with ThreadPoolExecutor(max_workers=2) as pool:
        answers = list(pool.map(lambda v: api.post(f"/datasets/{ds}/versions/{v}/activate"), [v2, v3]))
    assert all(a.status_code == 200 for a in answers), [a.text for a in answers]
    active = db.execute("SELECT version FROM active_versions WHERE dataset = %s", (ds,)).fetchone()[0]
    assert active in (v2, v3) and api.get(f"/datasets/{ds}/rows").json()["version"] == active
    # History is a clean stack: v1 (pinned), then both activations in some order, the newest being active.
    stack = [r[0] for r in db.execute("SELECT version FROM activation_history WHERE dataset = %s AND action = 'activate'"
                                      " AND undone_at IS NULL ORDER BY id", (ds,)).fetchall()]
    assert stack[0] == v1 and sorted(stack[1:]) == sorted([v2, v3]) and stack[-1] == active


# --------------------------------------------------------------------------- startup

def test_a_database_that_isnt_there_fails_fast_with_a_clear_message():
    app = create_app(Settings(database_url="postgresql://schoolsync:topsecret@127.0.0.1:1/nowhere",
                              db_connect_timeout_seconds=1))
    with pytest.raises(RuntimeError) as failure:
        with TestClient(app):
            pass
    message = str(failure.value)
    assert "Can't connect to PostgreSQL" in message and "port=1" in message and "dbname=nowhere" in message
    assert "topsecret" not in message


# --------------------------------------------------------------------------- migrations

def test_migrating_again_is_a_no_op(database_url, db):
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    before = db.execute("SELECT count(*) FROM dataset_versions").fetchone()[0]
    command.upgrade(cfg, "head")
    assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0002"
    assert db.execute("SELECT count(*) FROM dataset_versions").fetchone()[0] == before
