"""Checking suggestions, a person's approval, and saving versions."""
from __future__ import annotations

from dataclasses import replace

from psycopg import Connection
from pydantic import ValidationError

from app.db import raw_records, suggestions, versions
from app.db.pool import Database
from app.db.suggestions import StoredSuggestion
from app.db.versions import SavedVersion
from app.domain.checks import CheckResult, run_checks
from app.domain.decision import Decision, decide, failed_data_checks
from app.domain.model import Approval, Column, Suggestion, apply_overrides
from app.domain.versioning import ChangeType, classify_change, needs_person
from app.errors import conflict, describe_validation_errors, invalid, not_found
from app.ids import is_id, new_id
from app.services.reading import require_dataset


def _check(db: Database, tenant: str, dataset: str, columns: list[Column]) -> list[CheckResult]:
    with db.transaction() as conn:
        require_dataset(conn, tenant, dataset)
        table = raw_records.load_table(conn, tenant, dataset, [c.source_name for c in columns])
    return run_checks(columns, table)


def _next_version(latest: SavedVersion | None, change: ChangeType | None) -> tuple[int, bool]:
    """(version number, whether it's new). Rule 8: an identical design keeps the latest number."""
    if latest is not None and change is None:
        return latest.version, False
    return (latest.version + 1 if latest else 1), True


def _evaluate(conn: Connection, tenant: str, dataset: str, columns: list[Column],
              checks: list[CheckResult]) -> tuple[SavedVersion | None, ChangeType | None, Decision]:
    """Compare with the latest version and decide. Call with the dataset locked, so the latest
    version can't change before we save."""
    versions.lock_dataset(conn, tenant, dataset)
    latest = versions.latest(conn, tenant, dataset)
    previous = latest.columns if latest else None
    change = classify_change(previous, columns)
    return latest, change, decide(checks, needs_person(previous, columns, change))


def submit(db: Database, tenant: str, suggestion: Suggestion) -> dict:
    if suggestion.tenant_id is not None and suggestion.tenant_id != tenant:
        raise invalid("tenant_mismatch", f"tenant_id {suggestion.tenant_id!r} doesn't match the school group "
                                         f"in the path ({tenant!r}).")
    columns = suggestion.columns
    checks = _check(db, tenant, suggestion.dataset, columns)
    with db.transaction() as conn:  # saving a version is one transaction
        latest, change, decision = _evaluate(conn, tenant, suggestion.dataset, columns, checks)
        stored = StoredSuggestion(id=new_id(), dataset=suggestion.dataset, columns=columns,
                                  decision=decision.value, version=None,
                                  change_type=change.value if change else None,
                                  checks=[c.to_dict() for c in checks])
        if decision is Decision.APPROVED:
            number, is_new = _next_version(latest, change)
            stored = replace(stored, version=number)
            suggestions.insert(conn, tenant, stored)
            if is_new:
                versions.insert(conn, tenant, suggestion.dataset, number, columns, change.value, stored.id)
        else:
            suggestions.insert(conn, tenant, stored)
    return stored.to_result()


def _load(db: Database, tenant: str, suggestion_id: str) -> StoredSuggestion:
    stored = None
    if is_id(suggestion_id):
        with db.transaction() as conn:
            stored = suggestions.get(conn, tenant, suggestion_id)
    if stored is None:
        raise not_found("No such suggestion.")
    return stored


def get(db: Database, tenant: str, suggestion_id: str) -> dict:
    return _load(db, tenant, suggestion_id).to_result()


def _refuse_if_approved(stored: StoredSuggestion) -> None:
    if stored.decision == Decision.APPROVED:
        raise conflict("already_approved", f"This suggestion is already approved as version {stored.version}.")


def approve(db: Database, tenant: str, suggestion_id: str, approval: Approval) -> dict:
    stored = _load(db, tenant, suggestion_id)
    _refuse_if_approved(stored)

    try:
        merged = apply_overrides(stored.columns, approval.columns)
    except KeyError as missing:
        raise invalid("unknown_column", f"{missing.args[0]!r} is not a column of this suggestion.") from None
    try:
        columns = Suggestion.model_validate({"dataset": stored.dataset, "columns": merged}).columns
    except ValidationError as e:
        raise invalid("invalid_approval", describe_validation_errors(e.errors())) from None

    checks = _check(db, tenant, stored.dataset, columns)
    with db.transaction() as conn:
        current = suggestions.get(conn, tenant, suggestion_id, for_update=True)
        _refuse_if_approved(current)  # someone may have approved it while we were checking
        latest, change, decision = _evaluate(conn, tenant, stored.dataset, columns, checks)
        result = replace(stored, columns=columns, decision=decision.value,
                         change_type=change.value if change else None, checks=[c.to_dict() for c in checks])

        failing = failed_data_checks(checks)
        if failing:  # raising here rolls back: nothing is saved
            names = ", ".join(sorted({f"{c.check}({c.column})" if c.column else str(c.check) for c in failing}))
            raise conflict("checks_failed", f"These data checks still fail, so nothing was saved: {names}. "
                                            "Fix the columns and approve again.", result=result.to_result())

        number, is_new = _next_version(latest, change)
        result = replace(result, decision=Decision.APPROVED.value, version=number)
        suggestions.mark_approved(conn, tenant, result, approval.approved_by)
        if is_new:
            versions.insert(conn, tenant, stored.dataset, number, columns, change.value, result.id)
    return result.to_result()
