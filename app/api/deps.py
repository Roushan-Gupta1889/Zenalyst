"""Request dependencies for handlers."""
from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from app.config import Settings
from app.db.pool import Database
from app.worker import BuildWorker


def current_tenant(request: Request) -> str:
    """Set by the tenancy middleware (app/api/tenancy.py) before any handler runs."""
    return request.state.tenant


def get_db(request: Request) -> Database:
    return request.app.state.db


def get_worker(request: Request) -> BuildWorker:
    return request.app.state.worker


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


Tenant = Annotated[str, Depends(current_tenant)]
Db = Annotated[Database, Depends(get_db)]
Worker = Annotated[BuildWorker, Depends(get_worker)]
AppSettings = Annotated[Settings, Depends(get_settings)]
