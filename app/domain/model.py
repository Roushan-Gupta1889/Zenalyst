"""The table-design vocabulary: meanings, types, columns and suggestions (openapi `components.schemas`).

Validation here produces the 422 cases listed for `Suggestion` in openapi.yaml.
"""
from __future__ import annotations

import re
from enum import StrEnum
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictBool, StrictStr, field_validator, model_validator

from app.domain.casting import DATE_FORMATS, WHITESPACE


def _no_nul(value: str) -> str:
    # PostgreSQL text can't hold NUL; refuse it here as a 422 rather than fail in the database.
    if "\x00" in value:
        raise ValueError("must not contain a NUL character")
    return value


Text = Annotated[StrictStr, AfterValidator(_no_nul)]


class Meaning(StrEnum):
    STUDENT_ID = "student_id"
    STUDENT_NAME = "student_name"
    CLASS = "class"
    SECTION = "section"
    DATE_OF_BIRTH = "date_of_birth"
    ADMISSION_DATE = "admission_date"
    HOUSE = "house"
    CLASS_TEACHER = "class_teacher"
    ROOM = "room"
    CLASS_STRENGTH = "class_strength"
    DATE = "date"
    ATTENDANCE_STATUS = "attendance_status"
    SUBJECT = "subject"
    EXAM = "exam"
    EXAM_DATE = "exam_date"
    MARKS = "marks"
    MAX_MARKS = "max_marks"
    REMARKS = "remarks"
    OTHER = "other"


class ColumnType(StrEnum):
    TEXT = "text"
    INTEGER = "integer"
    DECIMAL = "decimal"
    DATE = "date"
    BOOLEAN = "boolean"


NUMERIC_TYPES = frozenset({ColumnType.INTEGER, ColumnType.DECIMAL})

DATASET_PATTERN = r"^[a-z][a-z0-9_]{0,62}$"


def is_dataset_name(name: str) -> bool:
    """Only names matching the pattern can ever have suggestions or versions."""
    return re.fullmatch(DATASET_PATTERN, name) is not None


class Column(BaseModel):
    model_config = ConfigDict(frozen=True)

    source_name: Annotated[Text, Field(min_length=1, max_length=200)]
    meaning: Meaning
    type: ColumnType
    format: Text | None = None
    can_be_empty: StrictBool
    part_of_id: StrictBool
    empty_values: tuple[Text, ...] = ()
    confidence: Annotated[float, Field(ge=0, le=1)] | None = None

    @field_validator("empty_values")
    @classmethod
    def _normalise_empty_values(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        # Values are compared after trimming, so store them trimmed, once each, in a stable order.
        return tuple(sorted({v.strip(WHITESPACE) for v in values}))

    @model_validator(mode="after")
    def _date_needs_a_format(self) -> Column:
        if self.type is ColumnType.DATE and self.format not in DATE_FORMATS:
            raise ValueError(f"column {self.source_name!r} is a date, so it needs a format: one of "
                             + ", ".join(DATE_FORMATS))
        return self

    def design(self) -> dict[str, Any]:
        """What a saved version keeps: everything that changes how the data loads, without the
        model's confidence. `format` only matters for dates."""
        out: dict[str, Any] = {
            "source_name": self.source_name,
            "meaning": self.meaning.value,
            "type": self.type.value,
            "can_be_empty": self.can_be_empty,
            "part_of_id": self.part_of_id,
            "empty_values": list(self.empty_values),
        }
        if self.type is ColumnType.DATE:
            out["format"] = self.format
        return out


class Suggestion(BaseModel):
    tenant_id: Text | None = None
    dataset: Annotated[StrictStr, Field(pattern=DATASET_PATTERN)]
    columns: Annotated[list[Column], Field(min_length=1)]

    @model_validator(mode="after")
    def _names_and_meanings_are_unique(self) -> Suggestion:
        for field in ("source_name", "meaning"):
            seen: set[str] = set()
            for col in self.columns:
                value = str(getattr(col, field))
                if value in seen:
                    raise ValueError(f"two columns share the {field} {value!r}; each must be unique")
                seen.add(value)
        return self


class ColumnOverride(BaseModel):
    """A person's change to one column on approval. Only the fields given are changed."""

    source_name: Text
    meaning: Meaning | None = None
    type: ColumnType | None = None
    format: Text | None = None
    can_be_empty: StrictBool | None = None
    part_of_id: StrictBool | None = None
    empty_values: list[Text] | None = None


class Approval(BaseModel):
    approved_by: Text | None = None
    columns: list[ColumnOverride] = []


def apply_overrides(columns: list[Column], overrides: list[ColumnOverride]) -> list[dict[str, Any]]:
    """Merge overrides into the columns by source_name. Returns raw dicts so the caller re-validates
    the result as a whole Suggestion (a type changed to date must now have a format, and so on)."""
    merged = {c.source_name: c.model_dump(mode="json") for c in columns}
    for override in overrides:
        if override.source_name not in merged:
            raise KeyError(override.source_name)
        merged[override.source_name].update(override.model_dump(mode="json", exclude_unset=True))
    return list(merged.values())
