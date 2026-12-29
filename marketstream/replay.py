"""Replay a release history into a store in chronological order."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from .observations import Observation
from .store import IngestResult, PointInTimeStore


@dataclass(frozen=True)
class ReplayResult:
    """Totals from replaying a release history.

    release_dates are the distinct release dates in the order they were
    committed.
    """

    release_dates: tuple[date, ...]
    ingested: IngestResult


def replay_releases(
    store: PointInTimeStore,
    observations: Iterable[Observation],
) -> ReplayResult:
    """Ingest observations one release date at a time, oldest first.

    Each release date is one transaction. A conflict in a later date leaves
    earlier dates committed and the failing date untouched, so replaying the
    same history again resumes where it stopped and skips stored rows.
    """
    by_date: dict[date, list[Observation]] = {}
    for obs in observations:
        if not isinstance(obs, Observation):
            raise TypeError("observations must contain Observation records")
        by_date.setdefault(obs.released_at, []).append(obs)

    inserted = 0
    duplicates = 0
    release_dates = tuple(sorted(by_date))
    for release_date in release_dates:
        result = store.ingest(by_date[release_date])
        inserted += result.inserted
        duplicates += result.duplicates
    return ReplayResult(
        release_dates=release_dates,
        ingested=IngestResult(inserted=inserted, duplicates=duplicates),
    )
