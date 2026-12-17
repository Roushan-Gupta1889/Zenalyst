"""Turning check results into a decision (openapi `POST /suggestions` and `.../approve`)."""
from __future__ import annotations

from enum import StrEnum
from typing import Sequence

from app.domain.checks import DATA_CHECKS, Check, CheckResult


class Decision(StrEnum):
    APPROVED = "approved"
    NEEDS_REVIEW = "needs_review"
    REJECTED = "rejected"


def decide(checks: Sequence[CheckResult], change_needs_person: bool) -> Decision:
    """rejected: a suggested column is in none of the rows. needs_review: any other check fails,
    or the change from the latest version needs a person. approved: otherwise."""
    if any(c.check is Check.COLUMN_EXISTS and not c.passed for c in checks):
        return Decision.REJECTED
    if change_needs_person or any(not c.passed for c in checks):
        return Decision.NEEDS_REVIEW
    return Decision.APPROVED


def failed_data_checks(checks: Sequence[CheckResult]) -> list[CheckResult]:
    """On approval these must all pass; judgement checks (leading zeros, ambiguous dates) and
    changes that need a person are what the approval accepts."""
    return [c for c in checks if c.check in DATA_CHECKS and not c.passed]
