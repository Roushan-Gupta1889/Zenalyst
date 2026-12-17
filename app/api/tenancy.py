"""Which school group a request belongs to. Decided here, once, before routing and validation.

Running as middleware means a request without a valid key, or for another group's path, gets
401/404 before FastAPI reads its body or query: a bad request can't reveal anything with a 422.
"""
from __future__ import annotations

import re

from fastapi import FastAPI, Request

from app.errors import Problem, not_found, problem_response
from app.logging_setup import tenant_var

_TENANT_PATH = re.compile(r"^/v1/tenants/([^/]+)(?:/|$)")


def authorize(path: str, api_key: str | None, api_keys: dict[str, str]) -> str | None:
    """The school group a request acts for, or None for paths outside /v1/tenants/{tenant}.

    A missing or unknown key is 401. A key used on another group's path is 404, never 403, so
    the answer doesn't reveal whether that group or its data exists.
    """
    match = _TENANT_PATH.match(path)
    if match is None:
        return None
    if not api_key:
        raise Problem(401, "missing_api_key", "Unauthorized", "Send your school group's API key in the X-Api-Key header.")
    caller = api_keys.get(api_key)
    if caller is None:
        raise Problem(401, "invalid_api_key", "Unauthorized", "The X-Api-Key header doesn't match any school group.")
    if caller != match.group(1):
        raise not_found()
    return caller


def install_tenancy(app: FastAPI) -> None:
    @app.middleware("http")
    async def tenant_guard(request: Request, call_next):
        try:
            # scope["path"] is percent-decoded, exactly as the router sees it.
            tenant = authorize(request.scope["path"], request.headers.get("x-api-key"), request.app.state.api_keys)
        except Problem as p:
            return problem_response(p.status, p.code, p.title, p.detail)
        if tenant is not None:
            request.state.tenant = tenant
            tenant_var.set(tenant)
        return await call_next(request)
