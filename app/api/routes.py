"""The HTTP API from openapi.yaml. Handlers only translate HTTP to service calls."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from app.api.deps import Db, Tenant, Worker, resolve_tenant
from app.domain.model import Approval, Meaning, Suggestion
from app.services import builds, joins, reading, suggestions

# Every route below sits under the tenant path and runs `resolve_tenant` first.
router = APIRouter(prefix="/v1/tenants/{tenant}", dependencies=[Depends(resolve_tenant)])

Limit = Annotated[int, Query(ge=1, le=1000)]


class BuildRequest(BaseModel):
    version: int


class JoinSideBody(BaseModel):
    dataset: str
    column: Meaning
    version: int | None = None

    def side(self) -> joins.JoinSide:
        return joins.JoinSide(self.dataset, self.column, self.version)


class JoinRequest(BaseModel):
    left: JoinSideBody
    right: JoinSideBody


# --------------------------------------------------------------------------- suggestions

@router.post("/suggestions", status_code=201)
def submit_suggestion(body: Suggestion, tenant: Tenant, db: Db) -> dict:
    return suggestions.submit(db, tenant, body)


@router.get("/suggestions/{suggestion_id}")
def get_suggestion(suggestion_id: str, tenant: Tenant, db: Db) -> dict:
    return suggestions.get(db, tenant, suggestion_id)


@router.post("/suggestions/{suggestion_id}/approve")
def approve_suggestion(suggestion_id: str, body: Approval, tenant: Tenant, db: Db) -> dict:
    return suggestions.approve(db, tenant, suggestion_id, body)


# --------------------------------------------------------------------------- versions

@router.get("/datasets/{dataset}/versions")
def list_versions(dataset: str, tenant: Tenant, db: Db) -> dict:
    return reading.list_versions(db, tenant, dataset)


@router.get("/datasets/{dataset}/versions/{version}")
def get_version(dataset: str, version: int, tenant: Tenant, db: Db) -> dict:
    return reading.get_version(db, tenant, dataset, version)


# --------------------------------------------------------------------------- builds and reading

@router.post("/datasets/{dataset}/builds", status_code=202)
def start_build(dataset: str, body: BuildRequest, tenant: Tenant, db: Db, worker: Worker) -> dict:
    return {"job_id": builds.start(db, worker.submit, tenant, dataset, body.version)}


@router.get("/jobs/{job_id}")
def get_job(job_id: str, tenant: Tenant, db: Db) -> dict:
    return builds.get_job(db, tenant, job_id)


@router.get("/datasets/{dataset}/rows")
def get_rows(dataset: str, tenant: Tenant, db: Db, version: int | None = None, limit: Limit = 100,
             cursor: str | None = None) -> dict:
    return reading.rows(db, tenant, dataset, version, limit, cursor)


@router.get("/datasets/{dataset}/rejected")
def get_rejected(dataset: str, version: int, tenant: Tenant, db: Db, limit: Limit = 100,
                 cursor: str | None = None) -> dict:
    return reading.rejected(db, tenant, dataset, version, limit, cursor)


# --------------------------------------------------------------------------- joins

@router.post("/joins/check")
def check_join(body: JoinRequest, tenant: Tenant, db: Db) -> dict:
    return joins.check(db, tenant, body.left.side(), body.right.side())
