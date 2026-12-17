"""Tests against a real PostgreSQL (TEST_DATABASE_URL), through the app in-process.

The test database is wiped and migrated from empty at the start of each session, which also
proves `make migrate` works on an empty database.
"""
from __future__ import annotations

import json
import os
import socket
import threading
import time
import uuid

import httpx
import psycopg
import pytest
import uvicorn
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from app.config import ROOT, Settings
from app.main import create_app

KEYS = {tenant: key for key, tenant in json.loads((ROOT / "seed" / "tenants.json").read_text()).items()}
GV, SR = "green_valley", "sunrise"


@pytest.fixture(scope="session")
def database_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.fail("Set TEST_DATABASE_URL to an empty database the tests may wipe.", pytrace=False)
    if url == os.environ.get("DATABASE_URL"):
        pytest.fail("TEST_DATABASE_URL must not be the service's DATABASE_URL: the tests wipe it.", pytrace=False)
    with psycopg.connect(url, autocommit=True) as conn:  # drop only what our migrations create
        conn.execute("DROP SCHEMA IF EXISTS clean CASCADE")
        conn.execute("DROP TABLE IF EXISTS activation_history, active_versions, rejected_values, published_builds,"
                     " build_jobs, dataset_versions, suggestions, raw_records, alembic_version CASCADE")
        conn.execute("DROP FUNCTION IF EXISTS forbid_version_changes() CASCADE")
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    return url


@pytest.fixture(scope="session")
def client(database_url):
    app = create_app(Settings(database_url=database_url, build_workers=2, superseded_grace_seconds=0))
    with TestClient(app) as c:
        yield c


@pytest.fixture
def live_url(database_url):
    """The service on a real port (uvicorn in a thread), for tests where requests must overlap."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    app = create_app(Settings(database_url=database_url, build_workers=2, superseded_grace_seconds=0))
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 15
    while not server.started:
        assert time.time() < deadline, "server didn't start"
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=15)


def live_api(live_url: str, tenant: str) -> httpx.Client:
    return httpx.Client(base_url=f"{live_url}/v1/tenants/{tenant}", headers={"X-Api-Key": KEYS[tenant]}, timeout=120)


def wait_for_job(api: httpx.Client, job_id: str) -> dict:
    deadline = time.time() + 60
    while time.time() < deadline:
        job = api.get(f"/jobs/{job_id}").json()
        if job["status"] in ("succeeded", "failed"):
            return job
        time.sleep(0.05)
    raise AssertionError("job did not finish")


@pytest.fixture
def db(database_url):
    with psycopg.connect(database_url, autocommit=True) as conn:
        yield conn


class Api:
    """One school group's view of the API: paths are relative to /v1/tenants/{tenant}."""

    def __init__(self, client: TestClient, tenant: str, key: str | None = None):
        self.client, self.tenant = client, tenant
        self.headers = {"X-Api-Key": KEYS[tenant] if key is None else key}

    def get(self, path, headers=None, **kw):
        return self.client.get(f"/v1/tenants/{self.tenant}{path}", headers={**self.headers, **(headers or {})}, **kw)

    def post(self, path, json=None, headers=None, **kw):
        return self.client.post(f"/v1/tenants/{self.tenant}{path}", json=json,
                                headers={**self.headers, **(headers or {})}, **kw)

    def suggest(self, dataset: str, columns: list[dict], expect: int = 201) -> dict:
        r = self.post("/suggestions", {"dataset": dataset, "columns": columns})
        assert r.status_code == expect, r.text
        return r.json()

    def approve(self, sid: str, columns: list[dict] | None = None, expect: int = 200) -> dict:
        r = self.post(f"/suggestions/{sid}/approve", {"approved_by": "tests", "columns": columns or []})
        assert r.status_code == expect, r.text
        return r.json()

    def build(self, dataset: str, version: int, expect_status: str = "succeeded") -> dict:
        r = self.post(f"/datasets/{dataset}/builds", {"version": version})
        assert r.status_code == 202, r.text
        job_id = r.json()["job_id"]
        deadline = time.time() + 60
        while time.time() < deadline:
            job = self.get(f"/jobs/{job_id}").json()
            if job["status"] in ("succeeded", "failed"):
                assert job["status"] == expect_status, job
                return job
            time.sleep(0.05)
        raise AssertionError("build did not finish")

    def all(self, dataset: str, kind: str = "rows", **params) -> list[dict]:
        out, cursor, key = [], None, "rows" if kind == "rows" else "items"
        while True:
            r = self.get(f"/datasets/{dataset}/{kind}", params={**params, **({"cursor": cursor} if cursor else {})})
            assert r.status_code == 200, r.text
            out += r.json()[key]
            cursor = r.json()["next_cursor"]
            if not cursor:
                return out


@pytest.fixture
def gv(client):
    return Api(client, GV)


@pytest.fixture
def sr(client):
    return Api(client, SR)


@pytest.fixture
def make_dataset(database_url):
    """Insert raw rows for a new dataset and return its name. Rows are dicts (file 'test.csv',
    numbered from 1) or (source_file, source_row, dict) tuples."""

    def make(tenant: str, rows: list, name: str | None = None) -> str:
        name = name or f"t_{uuid.uuid4().hex[:12]}"
        data = []
        for i, r in enumerate(rows, 1):
            f, n, d = r if isinstance(r, tuple) else ("test.csv", i, r)
            data.append((tenant, name, f, n, Jsonb(d)))
        with psycopg.connect(database_url, autocommit=True) as conn, conn.cursor() as cur:
            cur.executemany("INSERT INTO raw_records (tenant_id, dataset, source_file, source_row, row_data)"
                            " VALUES (%s, %s, %s, %s, %s)", data)
        return name

    return make


def col(source: str, meaning: str, typ: str = "text", empty: bool = False, pid: bool = False, **extra) -> dict:
    return {"source_name": source, "meaning": meaning, "type": typ, "can_be_empty": empty, "part_of_id": pid, **extra}
