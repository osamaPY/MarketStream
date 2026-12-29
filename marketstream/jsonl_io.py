"""Read observations from a JSON Lines feed."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

from .observations import Observation, parse_iso_date

_FIELDS = ("series_id", "period", "released_at", "value")


def iter_observations_jsonl(path: str | Path) -> Iterator[Observation]:
    """Yield observations from a JSON Lines file, one per non-empty line.

    Each line is a JSON object with the keys series_id, period, released_at
    and value. Dates are ISO YYYY-MM-DD and the value is a finite number.
    Errors include the file line number.
    """
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                yield _parse_line(line)
            except ValueError as exc:
                raise ValueError(f"line {line_number}: {exc}") from None


def _parse_line(line: str) -> Observation:
    try:
        record = json.loads(line)
    except json.JSONDecodeError:
        raise ValueError("invalid JSON") from None
    if not isinstance(record, dict):
        raise ValueError("expected a JSON object")
    for name in _FIELDS:
        if name not in record:
            raise ValueError(f"missing field {name!r}")
    unexpected = [name for name in record if name not in _FIELDS]
    if unexpected:
        raise ValueError(f"unexpected field {unexpected[0]!r}")
    return Observation(
        series_id=record["series_id"],
        period=parse_iso_date(record["period"], "period"),
        released_at=parse_iso_date(record["released_at"], "released_at"),
        value=record["value"],
    )
