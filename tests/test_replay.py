import sqlite3
from datetime import date
from pathlib import Path

import pytest

from marketstream import (
    ConflictError,
    IngestResult,
    Observation,
    PointInTimeStore,
    ReplayResult,
    replay_releases,
)


def obs(
    period: date = date(2024, 3, 31),
    released_at: date = date(2024, 4, 26),
    value: float = 101.0,
    series_id: str = "GDP",
) -> Observation:
    return Observation(series_id, period, released_at, value)


def test_replay_commits_release_dates_oldest_first() -> None:
    history = [
        obs(date(2024, 6, 30), date(2024, 7, 26), 103.4),
        obs(date(2024, 3, 31), date(2024, 5, 30), 102.5),
        obs(date(2024, 3, 31), date(2024, 4, 26), 101.0),
        obs(date(2024, 6, 30), date(2024, 7, 26), 103.4),
    ]
    with PointInTimeStore() as store:
        result = replay_releases(store, history)
        assert result == ReplayResult(
            release_dates=(date(2024, 4, 26), date(2024, 5, 30), date(2024, 7, 26)),
            ingested=IngestResult(inserted=3, duplicates=1),
        )
        assert [(row.period, row.released_at, row.value) for row in store.observations("GDP")] == [
            (date(2024, 3, 31), date(2024, 4, 26), 101.0),
            (date(2024, 3, 31), date(2024, 5, 30), 102.5),
            (date(2024, 6, 30), date(2024, 7, 26), 103.4),
        ]


def test_replay_stores_the_same_rows_as_ingest() -> None:
    history = [
        obs(date(2024, 3, 31), date(2024, 4, 26), 101.0),
        obs(date(2024, 3, 31), date(2024, 5, 30), 102.5),
        obs(date(2024, 6, 30), date(2024, 7, 26), 103.4),
        obs(date(2024, 3, 31), date(2024, 4, 26), 101.0, series_id="CPI"),
    ]
    with PointInTimeStore() as direct, PointInTimeStore() as replayed:
        direct.ingest(history)
        replay_releases(replayed, (item for item in history))
        assert replayed.observations("GDP") == direct.observations("GDP")
        assert replayed.observations("CPI") == direct.observations("CPI")


def test_conflict_keeps_earlier_dates_and_replay_resumes_after_reopen(
    tmp_path: Path,
) -> None:
    path = tmp_path / "market.db"
    history = [
        obs(date(2024, 3, 31), date(2024, 4, 26), 101.0),
        obs(date(2024, 3, 31), date(2024, 5, 30), 102.5),
        obs(date(2024, 3, 31), date(2024, 6, 27), 999.0),
        obs(date(2024, 6, 30), date(2024, 7, 26), 103.4),
    ]
    with PointInTimeStore(path) as store:
        store.ingest([obs(date(2024, 3, 31), date(2024, 6, 27), 102.1)])
        with pytest.raises(ConflictError):
            replay_releases(store, history)

    with PointInTimeStore(path) as store:
        assert [(row.period, row.released_at, row.value) for row in store.observations("GDP")] == [
            (date(2024, 3, 31), date(2024, 4, 26), 101.0),
            (date(2024, 3, 31), date(2024, 5, 30), 102.5),
            (date(2024, 3, 31), date(2024, 6, 27), 102.1),
        ]
        fixed = [
            item
            if item.value != 999.0
            else obs(date(2024, 3, 31), date(2024, 6, 27), 102.1)
            for item in history
        ]
        result = replay_releases(store, fixed)
        assert result == ReplayResult(
            release_dates=(
                date(2024, 4, 26),
                date(2024, 5, 30),
                date(2024, 6, 27),
                date(2024, 7, 26),
            ),
            ingested=IngestResult(inserted=1, duplicates=3),
        )
        assert [(row.period, row.value) for row in store.as_of("GDP", date(2024, 12, 31))] == [
            (date(2024, 3, 31), 102.1),
            (date(2024, 6, 30), 103.4),
        ]


def test_empty_replay_is_a_no_op() -> None:
    with PointInTimeStore() as store:
        assert replay_releases(store, []) == ReplayResult(
            release_dates=(),
            ingested=IngestResult(inserted=0, duplicates=0),
        )


def test_rejects_non_observation_before_committing() -> None:
    with PointInTimeStore() as store:
        with pytest.raises(TypeError):
            replay_releases(store, [obs(), "GDP"])  # type: ignore[list-item]
        assert store.observations("GDP") == []


def test_uncommitted_writer_rolls_back_cleanly_on_reopen(tmp_path: Path) -> None:
    path = tmp_path / "market.db"
    with PointInTimeStore(path) as store:
        store.ingest([obs()])

    raw = sqlite3.connect(path)
    raw.execute("BEGIN IMMEDIATE")
    raw.execute(
        "INSERT INTO observations (series_id, period, released_at, value)"
        " VALUES (?, ?, ?, ?)",
        ("GDP", "2024-06-30", "2024-07-26", 103.4),
    )
    raw.close()

    with PointInTimeStore(path) as store:
        assert [(row.period, row.value) for row in store.observations("GDP")] == [
            (date(2024, 3, 31), 101.0)
        ]
        result = store.ingest([obs(date(2024, 6, 30), date(2024, 7, 26), 103.4)])
        assert result.inserted == 1
