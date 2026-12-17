"""Run tests/public against the service on BASE_URL, starting it first if nothing answers there.

Used by `make test-public`. The service and the tests both use DATABASE_URL, which must be
migrated and seeded (make migrate seed).
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx

ROOT = Path(__file__).resolve().parents[1]
BASE_URL = os.environ.get("BASE_URL", "http://localhost:8000").rstrip("/")


def service_is_up() -> bool:
    try:
        return httpx.get(f"{BASE_URL}/healthz", timeout=2).status_code == 200
    except httpx.HTTPError:
        return False


def main() -> int:
    server = None
    if not service_is_up():
        port = str(urlparse(BASE_URL).port or 8000)
        log_file = open(ROOT / "public-tests-server.log", "w")
        print(f"No service on {BASE_URL}; starting one (logs in public-tests-server.log)", flush=True)
        server = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:create_app", "--factory", "--port", port, "--no-access-log"],
            cwd=ROOT, stdout=log_file, stderr=subprocess.STDOUT)
        deadline = time.time() + 30
        while not service_is_up():
            if server.poll() is not None or time.time() > deadline:
                print("The service didn't start; see public-tests-server.log")
                return 1
            time.sleep(0.5)
    try:
        return subprocess.call([sys.executable, "-m", "pytest", "tests/public", "-q", "-p", "no:cacheprovider"],
                               cwd=ROOT, env={**os.environ, "BASE_URL": BASE_URL})
    finally:
        if server:
            server.terminate()
            server.wait(timeout=15)


if __name__ == "__main__":
    sys.exit(main())
