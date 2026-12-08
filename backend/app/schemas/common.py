"""
app/schemas/common.py
Shared Pydantic v2 type helpers (consistent UTC ISO timestamp serialization).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated

from pydantic import AfterValidator, PlainSerializer


def ensure_utc_datetime(dt: datetime) -> datetime:
    """Coerce naive datetimes (e.g. from SQLite) to UTC-aware datetimes."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def serialize_utc_datetime(dt: datetime) -> str:
    """Serialize any datetime consistently as a UTC ISO 8601 string with trailing Z."""
    return ensure_utc_datetime(dt).isoformat().replace("+00:00", "Z")


UTCDatetime = Annotated[
    datetime,
    AfterValidator(ensure_utc_datetime),
    PlainSerializer(serialize_utc_datetime, return_type=str, when_used="json"),
]
