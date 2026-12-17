"""The FastAPI application. Run with: uvicorn app.main:create_app --factory"""
from __future__ import annotations

import json
import logging
import re
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request

from app.api.routes import router
from app.api.tenancy import install_tenancy
from app.config import Settings, get_settings
from app.db.pool import Database
from app.errors import install_error_handlers, problem_response
from app.logging_setup import request_id_var, setup_logging
from app.services.builds import fail_interrupted
from app.worker import BuildWorker

log = logging.getLogger("schoolsync")
_SAFE_REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")


def load_api_keys(path: Path) -> dict[str, str]:
    """API key -> school group, from seed/tenants.json (or TENANTS_FILE)."""
    return json.loads(path.read_text())


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    setup_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = Database(settings.database_url, settings.db_pool_size)
        db.open(settings.db_connect_timeout_seconds)
        fail_interrupted(db)
        app.state.db = db
        app.state.settings = settings
        app.state.worker = BuildWorker(db, settings.build_workers, settings.superseded_grace_seconds)
        app.state.api_keys = load_api_keys(settings.tenants_file)
        log.info("service started")
        yield
        app.state.worker.shutdown()
        db.close()

    app = FastAPI(title="SchoolSync schema registry and clean-table service", version="1.0.0", lifespan=lifespan)
    install_error_handlers(app)
    install_tenancy(app)  # added first, so it runs inside request_context (which gives it a request ID)

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        incoming = request.headers.get("x-request-id", "")
        request_id = incoming if _SAFE_REQUEST_ID.fullmatch(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:  # anything the handlers didn't turn into a problem response
            log.exception("unhandled error")
            response = problem_response(500, "internal_error", "Internal error",
                                        "Something went wrong on our side. Quote the X-Request-ID header when reporting it.")
        response.headers["X-Request-ID"] = request_id
        log.info("request", extra={"fields": {
            "method": request.method, "path": request.url.path, "status": response.status_code,
            "ms": round((time.perf_counter() - started) * 1000, 1),
            "tenant": getattr(request.state, "tenant", None)}})
        request_id_var.reset(token)
        return response

    @app.get("/healthz", include_in_schema=False)
    def health() -> dict:
        with app.state.db.transaction() as conn:
            conn.execute("SELECT 1")
        return {"status": "ok"}

    app.include_router(router)
    return app
