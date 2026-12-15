"""IDs for suggestions and build jobs: 32 lowercase hex characters (a random UUID).

A job ID also names its clean table, so anything that isn't this shape is refused early.
"""
import re
import uuid

_ID = re.compile(r"[0-9a-f]{32}")


def new_id() -> str:
    return uuid.uuid4().hex


def is_id(value: str) -> bool:
    return _ID.fullmatch(value) is not None
