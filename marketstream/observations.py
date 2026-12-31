"""Observation record and its validation."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime


def validate_series_id(series_id: object) -> str:
    if not isinstance(series_id, str) or not series_id.strip():
        raise ValueError("series_id must be a non-empty string")
    if series_id != series_id.strip():
        raise ValueError("series_id must not have leading or trailing whitespace")
    return series_id


def validate_date(value: object, field: str) -> date:
    if isinstance(value, datetime) or not isinstance(value, date):
        raise ValueError(f"{field} must be a date, got {type(value).__name__}")
    return value


def parse_iso_date(value: object, field: str) -> date:
    cleaned = value.strip() if isinstance(value, str) else None
    parsed = None
    if cleaned is not None:
        try:
            parsed = date.fromisoformat(cleaned)
        except ValueError:
            parsed = None
    if parsed is None or parsed.isoformat() != cleaned:
        raise ValueError(f"invalid {field} {value!r}, expected YYYY-MM-DD")
    return parsed


@dataclass(frozen=True)
class Observation:
    """One released value for a series and observation period.

    period is the date the value describes. released_at is the date it became
    known. A revision of the same period keeps the same period and has a later
    released_at.
    """

    series_id: str
    period: date
    released_at: date
    value: float

    def __post_init__(self) -> None:
        validate_series_id(self.series_id)
        validate_date(self.period, "period")
        validate_date(self.released_at, "released_at")
        if isinstance(self.value, bool) or not isinstance(self.value, (int, float)):
            raise ValueError("value must be a finite number")
        try:
            value = float(self.value)
        except OverflowError:
            raise ValueError("value must be a finite number") from None
        if not math.isfinite(value):
            raise ValueError("value must be a finite number")
        object.__setattr__(self, "value", value)
