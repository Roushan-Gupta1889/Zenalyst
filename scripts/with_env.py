"""Run a command with .env loaded underneath the environment: variables already set win.

    python scripts/with_env.py alembic upgrade head

Used by the Makefile, so `DATABASE_URL=... make test` uses that URL even when .env exists.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import load_env_file  # noqa: E402

if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    load_env_file(ROOT / ".env")
    os.execvp(sys.argv[1], sys.argv[1:])
