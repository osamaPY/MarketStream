"""Read observations from a CSV file."""

from __future__ import annotations

import csv
import math
from datetime import date
from pathlib import Path

from .observations import Observation

_COLUMNS = ("series_id", "period", "released_at", "value")


def read_observations_csv(path: str | Path) -> list[Observation]:
    """Read observations from a CSV file.

    The header row must have the columns series_id, period, released_at and
    value in any order. Dates are ISO YYYY-MM-DD and the value is a finite
    number. Blank lines are skipped.
    """
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        for header in reader:
            if header:
                break
        else:
            raise ValueError("missing header row")

        columns = [name.strip() for name in header]
        for name in _COLUMNS:
            if columns.count(name) != 1:
                raise ValueError(f"expected one {name!r} column")
        unexpected = [name for name in columns if name not in _COLUMNS]
        if unexpected:
            raise ValueError(f"unexpected column {unexpected[0]!r}")
        indexes = {name: columns.index(name) for name in _COLUMNS}

        observations: list[Observation] = []
        for row in reader:
            if not row:
                continue
            line = reader.line_num
            if len(row) != len(columns):
                raise ValueError(
                    f"line {line}: expected {len(columns)} fields, got {len(row)}"
                )
            try:
                observations.append(
                    Observation(
                        series_id=row[indexes["series_id"]],
                        period=_parse_date(row[indexes["period"]], "period"),
                        released_at=_parse_date(row[indexes["released_at"]], "released_at"),
                        value=_parse_value(row[indexes["value"]]),
                    )
                )
            except ValueError as exc:
                raise ValueError(f"line {line}: {exc}") from None
        return observations


def _parse_date(text: str, field: str) -> date:
    cleaned = text.strip()
    try:
        parsed = date.fromisoformat(cleaned)
    except ValueError:
        parsed = None
    if parsed is None or parsed.isoformat() != cleaned:
        raise ValueError(f"invalid {field} {cleaned!r}, expected YYYY-MM-DD")
    return parsed


def _parse_value(text: str) -> float:
    cleaned = text.strip()
    try:
        value = float(cleaned)
    except ValueError:
        raise ValueError(f"invalid value {cleaned!r}") from None
    if not math.isfinite(value):
        raise ValueError(f"value must be finite, got {cleaned!r}")
    return value
