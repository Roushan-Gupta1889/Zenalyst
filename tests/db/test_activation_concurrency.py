"""Readers during activation and rollback: none fails, and every answer comes from one version.

Runs a real server (uvicorn in a thread) so reads and the switch genuinely overlap.
"""
import socket
import threading
import time

import httpx
import pytest
import uvicorn
from conftest import GV, KEYS, col

from app.config import Settings
from app.main import create_app


@pytest.fixture
def live_url(database_url):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    app = create_app(Settings(database_url=database_url, build_workers=1, superseded_grace_seconds=0))
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 15
    while not server.started:
        assert time.time() < deadline, "server didn't start"
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/v1/tenants/{GV}"
    server.should_exit = True
    thread.join(timeout=15)


def test_reads_never_fail_or_mix_versions_during_activate_and_rollback(live_url, make_dataset):
    rows = [{"Code": f"S{i:05}", "Marks": str(i % 100), "House": "Red"} for i in range(5000)]
    ds = make_dataset(GV, rows)
    api = httpx.Client(base_url=live_url, headers={"X-Api-Key": KEYS[GV]}, timeout=120)

    def suggest(columns):
        r = api.post("/suggestions", json={"dataset": ds, "columns": columns})
        assert r.json()["decision"] == "approved", r.text
        return r.json()["version"]

    v1 = suggest([col("Code", "student_id", pid=True), col("Marks", "marks", "integer")])
    v2 = suggest([col("Code", "student_id", pid=True), col("Marks", "marks", "integer"),
                  col("House", "house", empty=True)])  # v2 rows have "house"; v1 rows don't
    assert api.post(f"/datasets/{ds}/versions/{v1}/activate").json()["active_version"] == v1

    stop, results, lock = threading.Event(), [], threading.Lock()

    def reader():
        with httpx.Client(base_url=live_url, headers={"X-Api-Key": KEYS[GV]}, timeout=60) as c:
            while not stop.is_set():
                r = c.get(f"/datasets/{ds}/rows", params={"limit": 1000})
                if r.status_code != 200:
                    outcome = ("failed", r.status_code)
                else:
                    body = r.json()
                    has_house = {"house" in row for row in body["rows"]}
                    outcome = ("ok", body["version"], has_house == {body["version"] == v2})
                with lock:
                    results.append(outcome)

    readers = [threading.Thread(target=reader) for _ in range(4)]
    for t in readers:
        t.start()
    time.sleep(0.5)
    assert api.post(f"/datasets/{ds}/versions/{v2}/activate").json()["active_version"] == v2  # builds v2 first
    time.sleep(0.5)
    assert api.post(f"/datasets/{ds}/versions/{v2}/rollback").json()["active_version"] == v1
    time.sleep(0.5)
    stop.set()
    for t in readers:
        t.join(timeout=30)

    failed = [r for r in results if r[0] == "failed"]
    mixed = [r for r in results if r[0] == "ok" and not r[2]]
    assert not failed, failed[:5]
    assert not mixed, mixed[:5]
    assert {r[1] for r in results} == {v1, v2}  # the reads really did span the switch, both ways
    assert len(results) > 20
