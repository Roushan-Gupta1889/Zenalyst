"""Request dependencies. Which school group a request belongs to is decided here, and only here."""
from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header, Request

from app.db.pool import Database
from app.errors import Problem, not_found
from app.logging_setup import tenant_var
from app.worker import BuildWorker


async def resolve_tenant(request: Request, tenant: str,
                         x_api_key: Annotated[str | None, Header()] = None) -> str:
    """The X-Api-Key decides the school group. A key used on another group's path gets 404,
    never 403, so the answer doesn't reveal whether that group or its data exists."""
    if not x_api_key:
        raise Problem(401, "missing_api_key", "Unauthorized",
                      "Send your school group's API key in the X-Api-Key header.")
    caller = request.app.state.api_keys.get(x_api_key)
    if caller is None:
        raise Problem(401, "invalid_api_key", "Unauthorized", "The X-Api-Key header doesn't match any school group.")
    if caller != tenant:
        raise not_found()
    tenant_var.set(caller)
    request.state.tenant = caller
    return caller


def get_db(request: Request) -> Database:
    return request.app.state.db


def get_worker(request: Request) -> BuildWorker:
    return request.app.state.worker


Tenant = Annotated[str, Depends(resolve_tenant)]
Db = Annotated[Database, Depends(get_db)]
Worker = Annotated[BuildWorker, Depends(get_worker)]
