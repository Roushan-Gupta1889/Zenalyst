"""Activating a version and rolling back, without readers ever seeing a mix (brief section 06)."""
from __future__ import annotations

from app.db import activations, builds, clean_tables, versions
from app.db.pool import Database
from app.domain.activation import refusal_reasons, shared_numeric_meanings, view_name
from app.errors import conflict
from app.services.builds import build_now
from app.services.reading import published_job, require_version


def _result(dataset: str, version: int) -> dict:
    return {"dataset": dataset, "active_version": version}


def _pin_what_readers_see(conn, tenant: str, dataset: str) -> activations.Active | None:
    """Before the first activation, readers get the highest built version. Make that version
    the active one, so building the new version can't move readers, a refused activation leaves
    them where they were, and a rollback has somewhere to go back to."""
    current = builds.latest_built_version(conn, tenant, dataset)
    if current is None:
        return None
    job_id = published_job(conn, tenant, dataset, current)
    name = view_name(tenant, dataset)
    clean_tables.point_view(conn, name, job_id, current)
    activations.set_active(conn, tenant, dataset, current, job_id, name)
    activations.record(conn, tenant, dataset, "activate", current, None, job_id)
    return activations.Active(current, job_id, name)


def activate(db: Database, tenant: str, dataset: str, version: int, grace_seconds: int) -> dict:
    with db.transaction() as conn:
        require_version(conn, tenant, dataset, version)
        activations.lock(conn, tenant, dataset)
        active = activations.get(conn, tenant, dataset, for_update=True) or _pin_what_readers_see(conn, tenant, dataset)
        built = builds.published_job(conn, tenant, dataset, version)
    if active is not None and active.version == version:
        return _result(dataset, version)  # already what readers see: nothing to do
    if built is None:
        build_now(db, tenant, dataset, version, grace_seconds)  # readers stay on the active version

    with db.transaction() as conn:  # check and switch in one transaction
        activations.lock(conn, tenant, dataset)
        active = activations.get(conn, tenant, dataset, for_update=True)
        if active is not None and active.version == version:
            return _result(dataset, version)
        new_job = published_job(conn, tenant, dataset, version)

        if active is not None:
            old_columns = versions.get(conn, tenant, dataset, active.version).columns
            new_columns = versions.get(conn, tenant, dataset, version).columns
            meanings = shared_numeric_meanings(old_columns, new_columns)
            reasons = refusal_reasons(clean_tables.lost_rows(conn, active.job_id, new_job),
                                      clean_tables.totals(conn, active.job_id, new_job, meanings))
            if reasons:
                raise conflict("activation_refused", f"Version {version} was not activated, and readers still see "
                                                     f"version {active.version}: " + "; ".join(reasons) + ".")

        name = active.view_name if active else view_name(tenant, dataset)
        clean_tables.point_view(conn, name, new_job, version)
        activations.set_active(conn, tenant, dataset, version, new_job, name)
        activations.record(conn, tenant, dataset, "activate", version, active.version if active else None, new_job)
    return _result(dataset, version)


def rollback(db: Database, tenant: str, dataset: str, version: int) -> dict:
    with db.transaction() as conn:
        require_version(conn, tenant, dataset, version)
        activations.lock(conn, tenant, dataset)
        active = activations.get(conn, tenant, dataset, for_update=True)
        if active is None or active.version != version:
            now = f"version {active.version} is" if active else "no version is"
            raise conflict("not_active", f"Version {version} of {dataset!r} isn't the active version ({now}), "
                                         "so there is nothing to roll back.")
        stack = activations.stack(conn, tenant, dataset)
        if len(stack) < 2:
            raise conflict("no_previous_version", f"Version {version} was the first version activated for "
                                                  f"{dataset!r}; there is no earlier version to go back to.")
        current, previous = stack
        target_job = published_job(conn, tenant, dataset, previous.version)
        clean_tables.point_view(conn, active.view_name, target_job, previous.version)
        activations.undo(conn, current.id)
        activations.set_active(conn, tenant, dataset, previous.version, target_job, active.view_name)
        activations.record(conn, tenant, dataset, "rollback", previous.version, version, target_job)
    return _result(dataset, previous.version)
