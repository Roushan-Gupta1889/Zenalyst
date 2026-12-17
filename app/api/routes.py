"""The HTTP API from openapi.yaml. Handlers only translate HTTP to service calls."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.api.deps import AppSettings, Db, Tenant, Worker
from app.domain.model import Approval, Meaning, Suggestion
from app.services import activation, builds, joins, reading, suggestions

# Every route sits under the tenant path; the tenancy middleware has already checked the key.
router = APIRouter(prefix="/v1/tenants/{tenant}")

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
def approve_suggestion(suggestion_id: str, tenant: Tenant, db: Db, body: Approval | None = None) -> dict:
    # No body means "approve as it is" (same as {}).
    return suggestions.approve(db, tenant, suggestion_id, body or Approval())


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


# --------------------------------------------------------------------------- active version (bonus)

@router.post("/datasets/{dataset}/versions/{version}/activate")
def activate_version(dataset: str, version: int, tenant: Tenant, db: Db, settings: AppSettings) -> dict:
    return activation.activate(db, tenant, dataset, version, settings.superseded_grace_seconds)


@router.post("/datasets/{dataset}/versions/{version}/rollback")
def rollback_version(dataset: str, version: int, tenant: Tenant, db: Db) -> dict:
    return activation.rollback(db, tenant, dataset, version)


# --------------------------------------------------------------------------- joins

@router.post("/joins/check")
def check_join(body: JoinRequest, tenant: Tenant, db: Db) -> dict:
    return joins.check(db, tenant, body.left.side(), body.right.side())
