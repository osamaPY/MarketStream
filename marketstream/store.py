"""SQLite-backed point-in-time store."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .csv_io import read_observations_csv
from .jsonl_io import iter_observations_jsonl
from .observations import Observation, validate_date, validate_series_id

_SCHEMA = """
CREATE TABLE IF NOT EXISTS observations (
    series_id TEXT NOT NULL,
    period TEXT NOT NULL,
    released_at TEXT NOT NULL,
    value REAL NOT NULL,
    PRIMARY KEY (series_id, period, released_at)
) WITHOUT ROWID
"""


class ConflictError(Exception):
    """Raised when one series, period and release date has two different values."""


@dataclass(frozen=True)
class IngestResult:
    inserted: int
    duplicates: int


class PointInTimeStore:
    """Append-only store of released observations with as-of queries."""

    def __init__(self, path: str | Path = ":memory:") -> None:
        self._conn = sqlite3.connect(str(path))
        try:
            self._conn.execute(_SCHEMA)
            self._conn.commit()
        except sqlite3.Error:
            self._conn.close()
            raise

    def ingest(self, observations: Iterable[Observation]) -> IngestResult:
        batch = list(observations)
        for item in batch:
            if not isinstance(item, Observation):
                raise TypeError("observations must contain Observation records")

        inserted = 0
        duplicates = 0
        seen: dict[tuple[str, str, str], float] = {}
        with self._conn:
            for obs in batch:
                key = (
                    obs.series_id,
                    obs.period.isoformat(),
                    obs.released_at.isoformat(),
                )
                if key in seen:
                    if seen[key] == obs.value:
                        duplicates += 1
                        continue
                    raise ConflictError(_conflict_message(obs))
                seen[key] = obs.value

                row = self._conn.execute(
                    "SELECT value FROM observations"
                    " WHERE series_id = ? AND period = ? AND released_at = ?",
                    key,
                ).fetchone()
                if row is not None:
                    if row[0] == obs.value:
                        duplicates += 1
                        continue
                    raise ConflictError(_conflict_message(obs))

                self._conn.execute(
                    "INSERT INTO observations"
                    " (series_id, period, released_at, value)"
                    " VALUES (?, ?, ?, ?)",
                    (*key, obs.value),
                )
                inserted += 1
        return IngestResult(inserted=inserted, duplicates=duplicates)

    def ingest_csv(self, path: str | Path) -> IngestResult:
        """Read observations from a CSV file and ingest them in one transaction."""
        return self.ingest(read_observations_csv(path))

    def ingest_stream(
        self,
        observations: Iterable[Observation],
        batch_size: int = 1000,
    ) -> IngestResult:
        """Ingest observations in batches, one transaction per batch.

        An error in a later batch leaves earlier batches committed. Rows
        already stored are counted as duplicates, so retrying is safe.
        """
        if (
            isinstance(batch_size, bool)
            or not isinstance(batch_size, int)
            or batch_size < 1
        ):
            raise ValueError("batch_size must be a positive integer")
        inserted = 0
        duplicates = 0
        batch: list[Observation] = []
        for item in observations:
            if not isinstance(item, Observation):
                raise TypeError("observations must contain Observation records")
            batch.append(item)
            if len(batch) == batch_size:
                result = self.ingest(batch)
                inserted += result.inserted
                duplicates += result.duplicates
                batch = []
        if batch:
            result = self.ingest(batch)
            inserted += result.inserted
            duplicates += result.duplicates
        return IngestResult(inserted=inserted, duplicates=duplicates)

    def ingest_jsonl(self, path: str | Path, batch_size: int = 1000) -> IngestResult:
        """Read observations from a JSON Lines file and ingest them in batches."""
        return self.ingest_stream(iter_observations_jsonl(path), batch_size)

    def as_of(self, series_id: str, as_of: date) -> list[Observation]:
        """Return each period's latest value released on or before as_of."""
        validate_series_id(series_id)
        as_of = validate_date(as_of, "as_of")
        rows = self._conn.execute(
            """
            SELECT period, released_at, value
            FROM (
                SELECT period, released_at, value,
                       ROW_NUMBER() OVER (
                           PARTITION BY period ORDER BY released_at DESC
                       ) AS rank
                FROM observations
                WHERE series_id = ? AND released_at <= ?
            )
            WHERE rank = 1
            ORDER BY period
            """,
            (series_id, as_of.isoformat()),
        ).fetchall()
        return [
            Observation(
                series_id=series_id,
                period=date.fromisoformat(period),
                released_at=date.fromisoformat(released_at),
                value=value,
            )
            for period, released_at, value in rows
        ]

    def history(self, series_id: str, period: date) -> list[Observation]:
        """Return every vintage of one series and period, oldest first."""
        validate_series_id(series_id)
        period = validate_date(period, "period")
        rows = self._conn.execute(
            "SELECT released_at, value FROM observations"
            " WHERE series_id = ? AND period = ?"
            " ORDER BY released_at",
            (series_id, period.isoformat()),
        ).fetchall()
        return [
            Observation(
                series_id=series_id,
                period=period,
                released_at=date.fromisoformat(released_at),
                value=value,
            )
            for released_at, value in rows
        ]

    def observations(self, series_id: str) -> list[Observation]:
        """Return every released observation for one series, oldest period first."""
        validate_series_id(series_id)
        rows = self._conn.execute(
            "SELECT period, released_at, value FROM observations"
            " WHERE series_id = ?"
            " ORDER BY period, released_at",
            (series_id,),
        ).fetchall()
        return [
            Observation(
                series_id=series_id,
                period=date.fromisoformat(period),
                released_at=date.fromisoformat(released_at),
                value=value,
            )
            for period, released_at, value in rows
        ]

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> PointInTimeStore:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


def _conflict_message(obs: Observation) -> str:
    return (
        f"conflicting values for {obs.series_id}"
        f" period {obs.period.isoformat()}"
        f" released {obs.released_at.isoformat()}"
    )
