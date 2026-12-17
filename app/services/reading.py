"""Reading versions, clean rows and rejected values."""
from __future__ import annotations

import base64
import binascii
import json

from psycopg import Connection

from app.db import activations, builds, clean_tables, raw_records, versions
from app.db.pool import Database
from app.db.versions import SavedVersion
from app.domain.model import is_dataset_name
from app.errors import conflict, invalid, not_found


def require_dataset(conn: Connection, tenant: str, dataset: str) -> None:
    if not is_dataset_name(dataset) or not raw_records.dataset_exists(conn, tenant, dataset):
        raise not_found(f"There are no raw rows for dataset {dataset!r}.")


def require_version(conn: Connection, tenant: str, dataset: str, version: int) -> SavedVersion:
    require_dataset(conn, tenant, dataset)
    saved = versions.get(conn, tenant, dataset, version)
    if saved is None:
        raise not_found(f"Dataset {dataset!r} has no version {version}.")
    return saved


def resolve_version(conn: Connection, tenant: str, dataset: str, version: int | None) -> SavedVersion:
    """The version asked for; by default the active version if one was activated, otherwise the
    highest version with a completed build."""
    if version is not None:
        return require_version(conn, tenant, dataset, version)
    require_dataset(conn, tenant, dataset)
    active = activations.get(conn, tenant, dataset)
    if active is not None:
        return versions.get(conn, tenant, dataset, active.version)
    built = builds.latest_built_version(conn, tenant, dataset)
    if built is None:
        raise conflict("not_built", f"No version of dataset {dataset!r} has a completed build yet. "
                                    "Start one with POST .../builds.")
    return versions.get(conn, tenant, dataset, built)


def published_job(conn: Connection, tenant: str, dataset: str, version: int) -> str:
    job_id = builds.published_job(conn, tenant, dataset, version)
    if job_id is None:
        raise conflict("not_built", f"Version {version} of dataset {dataset!r} has no completed build yet. "
                                    "Start one with POST .../builds and wait for the job to succeed.")
    return job_id


# --------------------------------------------------------------------------- cursors

def encode_cursor(after: int) -> str:
    return base64.urlsafe_b64encode(json.dumps({"after": after}).encode()).decode()


def decode_cursor(cursor: str | None) -> int:
    if not cursor:
        return 0
    try:
        after = json.loads(base64.urlsafe_b64decode(cursor.encode()))["after"]
    except (binascii.Error, ValueError, KeyError, TypeError, UnicodeDecodeError):
        after = None
    if not isinstance(after, int) or isinstance(after, bool) or after < 0:
        raise invalid("invalid_cursor", "This cursor wasn't returned by this API. Start again without a cursor.")
    return after


def _page(items: list[tuple[int, dict]], limit: int) -> tuple[list[dict], str | None]:
    """We fetch limit + 1 items: if the extra one is there, there is a next page."""
    more = len(items) > limit
    items = items[:limit]
    return [item for _, item in items], (encode_cursor(items[-1][0]) if more else None)


# --------------------------------------------------------------------------- use cases

def list_versions(db: Database, tenant: str, dataset: str) -> dict:
    with db.transaction() as conn:
        require_dataset(conn, tenant, dataset)
        return {"dataset": dataset, "versions": versions.list_all(conn, tenant, dataset)}


def get_version(db: Database, tenant: str, dataset: str, version: int) -> dict:
    with db.transaction() as conn:
        return require_version(conn, tenant, dataset, version).to_detail(dataset)


def rows(db: Database, tenant: str, dataset: str, version: int | None, limit: int, cursor: str | None) -> dict:
    after = decode_cursor(cursor)
    with db.transaction() as conn:
        if version is None:
            require_dataset(conn, tenant, dataset)
            active = activations.get(conn, tenant, dataset)
            if active is not None:  # read through the stable view: one statement, one version
                items = clean_tables.read_view(conn, active.view_name, after, limit + 1)
                read_version = items[0][1] if items else active.version
                page, next_cursor = _page([(seq, row) for seq, _, row in items], limit)
                return {"dataset": dataset, "version": read_version, "rows": page, "next_cursor": next_cursor}
        saved = resolve_version(conn, tenant, dataset, version)
        job_id = published_job(conn, tenant, dataset, saved.version)
        page, next_cursor = _page(clean_tables.read_rows(conn, job_id, after, limit + 1), limit)
    return {"dataset": dataset, "version": saved.version, "rows": page, "next_cursor": next_cursor}


def rejected(db: Database, tenant: str, dataset: str, version: int, limit: int, cursor: str | None) -> dict:
    after = decode_cursor(cursor)
    with db.transaction() as conn:
        require_version(conn, tenant, dataset, version)
        job_id = published_job(conn, tenant, dataset, version)
        page, next_cursor = _page(clean_tables.read_rejected(conn, job_id, after, limit + 1), limit)
    return {"dataset": dataset, "version": version, "items": page, "next_cursor": next_cursor}
