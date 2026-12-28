import sqlite3
from datetime import date, datetime

import pytest

from marketstream import ConflictError, IngestResult, Observation, PointInTimeStore


def obs(
    period: date = date(2024, 3, 31),
    released_at: date = date(2024, 4, 26),
    value: float = 100.0,
    series_id: str = "GDP",
) -> Observation:
    return Observation(series_id, period, released_at, value)


def test_ingest_returns_counts() -> None:
    with PointInTimeStore() as store:
        result = store.ingest([obs(), obs()])
        assert result == IngestResult(inserted=1, duplicates=1)


def test_empty_batch_is_a_no_op() -> None:
    with PointInTimeStore() as store:
        assert store.ingest([]) == IngestResult(inserted=0, duplicates=0)
        assert store.as_of("GDP", date(2024, 12, 31)) == []


def test_ingest_accepts_a_generator() -> None:
    with PointInTimeStore() as store:
        rows = (obs(released_at=date(2024, 4, 26 + i), value=float(i)) for i in range(3))
        result = store.ingest(rows)
        assert result.inserted == 3


def test_ingest_rejects_non_observation() -> None:
    with PointInTimeStore() as store:
        with pytest.raises(TypeError):
            store.ingest([obs(), "GDP"])  # type: ignore[list-item]
        assert store.as_of("GDP", date(2024, 12, 31)) == []


def test_exact_duplicate_replay_is_skipped() -> None:
    with PointInTimeStore() as store:
        store.ingest([obs(value=1.0)])
        result = store.ingest([obs(value=1.0)])
        assert result == IngestResult(inserted=0, duplicates=1)
        assert len(store.as_of("GDP", date(2024, 12, 31))) == 1


def test_same_release_date_with_different_value_conflicts() -> None:
    with PointInTimeStore() as store:
        store.ingest([obs(value=1.0)])
        with pytest.raises(ConflictError, match="GDP period 2024-03-31 released 2024-04-26"):
            store.ingest([obs(value=2.0)])
        assert store.as_of("GDP", date(2024, 12, 31))[0].value == 1.0


def test_conflict_inside_a_batch_rolls_back_the_batch() -> None:
    with PointInTimeStore() as store:
        with pytest.raises(ConflictError):
            store.ingest(
                [
                    obs(period=date(2024, 6, 30), released_at=date(2024, 7, 26)),
                    obs(period=date(2024, 3, 31), released_at=date(2024, 4, 26), value=1.0),
                    obs(period=date(2024, 3, 31), released_at=date(2024, 4, 26), value=2.0),
                ]
            )
        assert store.as_of("GDP", date(2024, 12, 31)) == []


def test_failed_batch_leaves_store_usable() -> None:
    with PointInTimeStore() as store:
        store.ingest([obs(value=1.0)])
        with pytest.raises(ConflictError):
            store.ingest(
                [
                    obs(period=date(2024, 6, 30), released_at=date(2024, 7, 26)),
                    obs(value=2.0),
                ]
            )
        result = store.ingest([obs(period=date(2024, 6, 30), released_at=date(2024, 7, 26))])
        assert result.inserted == 1
        assert [row.period for row in store.as_of("GDP", date(2024, 12, 31))] == [
            date(2024, 3, 31),
            date(2024, 6, 30),
        ]


def test_revisions_keep_one_value_per_release_date() -> None:
    with PointInTimeStore() as store:
        store.ingest(
            [
                obs(released_at=date(2024, 4, 26), value=101.0),
                obs(released_at=date(2024, 5, 30), value=102.5),
                obs(released_at=date(2024, 6, 27), value=102.1),
            ]
        )
        assert [row.value for row in store.as_of("GDP", date(2024, 4, 26))] == [101.0]
        assert [row.value for row in store.as_of("GDP", date(2024, 5, 29))] == [101.0]
        assert [row.value for row in store.as_of("GDP", date(2024, 5, 30))] == [102.5]
        assert [row.value for row in store.as_of("GDP", date(2024, 6, 27))] == [102.1]
        assert [row.value for row in store.as_of("GDP", date(2030, 1, 1))] == [102.1]


def test_as_of_never_shows_future_periods_or_releases() -> None:
    with PointInTimeStore() as store:
        store.ingest(
            [
                obs(period=date(2024, 3, 31), released_at=date(2024, 4, 26), value=101.0),
                obs(period=date(2024, 6, 30), released_at=date(2024, 7, 26), value=103.4),
            ]
        )
        assert store.as_of("GDP", date(2024, 1, 1)) == []
        assert store.as_of("GDP", date(2024, 4, 25)) == []
        snapshot = store.as_of("GDP", date(2024, 4, 26))
        assert [(row.period, row.value, row.released_at) for row in snapshot] == [
            (date(2024, 3, 31), 101.0, date(2024, 4, 26))
        ]
        assert store.as_of("GDP", date(2024, 7, 25)) == snapshot


def test_as_of_selects_periods_independently() -> None:
    with PointInTimeStore() as store:
        store.ingest(
            [
                obs(period=date(2024, 3, 31), released_at=date(2024, 4, 26), value=101.0),
                obs(period=date(2024, 6, 30), released_at=date(2024, 7, 26), value=103.4),
                obs(period=date(2024, 3, 31), released_at=date(2024, 8, 29), value=102.0),
            ]
        )
        rows = store.as_of("GDP", date(2024, 8, 1))
        assert [(row.period, row.value) for row in rows] == [
            (date(2024, 3, 31), 101.0),
            (date(2024, 6, 30), 103.4),
        ]
        rows = store.as_of("GDP", date(2024, 8, 29))
        assert [(row.period, row.value) for row in rows] == [
            (date(2024, 3, 31), 102.0),
            (date(2024, 6, 30), 103.4),
        ]


def test_series_are_isolated() -> None:
    with PointInTimeStore() as store:
        store.ingest([obs(value=1.0), obs(series_id="CPI", value=2.0)])
        assert [row.value for row in store.as_of("GDP", date(2024, 12, 31))] == [1.0]
        assert [row.value for row in store.as_of("CPI", date(2024, 12, 31))] == [2.0]
        assert store.as_of("UNKNOWN", date(2024, 12, 31)) == []


def test_history_lists_vintages_oldest_first() -> None:
    with PointInTimeStore() as store:
        store.ingest(
            [
                obs(released_at=date(2024, 6, 27), value=102.1),
                obs(released_at=date(2024, 4, 26), value=101.0),
                obs(released_at=date(2024, 5, 30), value=102.5),
            ]
        )
        rows = store.history("GDP", date(2024, 3, 31))
        assert [(row.released_at, row.value) for row in rows] == [
            (date(2024, 4, 26), 101.0),
            (date(2024, 5, 30), 102.5),
            (date(2024, 6, 27), 102.1),
        ]
        assert store.history("GDP", date(2024, 6, 30)) == []
        assert store.history("OTHER", date(2024, 3, 31)) == []


def test_query_validation() -> None:
    with PointInTimeStore() as store:
        for bad in ("", " GDP", 3):
            with pytest.raises(ValueError):
                store.as_of(bad, date(2024, 12, 31))  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                store.history(bad, date(2024, 3, 31))  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            store.as_of("GDP", datetime(2024, 12, 31, 9, 0))  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            store.history("GDP", "2024-03-31")  # type: ignore[arg-type]


def test_data_survives_reopen(tmp_path) -> None:
    path = tmp_path / "market.db"
    with PointInTimeStore(path) as store:
        store.ingest(
            [
                obs(released_at=date(2024, 4, 26), value=101.0),
                obs(released_at=date(2024, 5, 30), value=102.5),
            ]
        )
    with PointInTimeStore(path) as store:
        rows = store.as_of("GDP", date(2024, 5, 30))
        assert [(row.value, row.released_at) for row in rows] == [(102.5, date(2024, 5, 30))]
        assert store.ingest([obs(released_at=date(2024, 4, 26), value=101.0)]).duplicates == 1


def test_close_releases_the_connection(tmp_path) -> None:
    store = PointInTimeStore(tmp_path / "market.db")
    store.close()
    with pytest.raises(sqlite3.ProgrammingError):
        store.as_of("GDP", date(2024, 12, 31))
