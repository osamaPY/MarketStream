from datetime import date

import pytest

from marketstream import (
    Observation,
    PointInTimeStore,
    QualityReport,
    check_series,
)

SERIES = "SYN:GDP_Q"


def obs(period: date, released_at: date | None = None, value: float = 100.0) -> Observation:
    return Observation(SERIES, period, released_at or period, value)


def test_clean_quarterly_series_is_ok() -> None:
    with PointInTimeStore() as store:
        store.ingest(
            [
                Observation(SERIES, date(2024, 3, 31), date(2024, 4, 26), 101.0),
                Observation(SERIES, date(2024, 6, 30), date(2024, 7, 26), 103.4),
                Observation(SERIES, date(2024, 9, 30), date(2024, 10, 25), 104.0),
                Observation(SERIES, date(2024, 12, 31), date(2025, 1, 30), 105.2),
            ]
        )
        report = check_series(store, SERIES)
    assert report == QualityReport(
        series_id=SERIES,
        observation_count=4,
        period_count=4,
        missing_periods=(),
        early_releases=(),
    )
    assert report.ok is True


def test_missing_quarter_is_reported_and_ok_is_false() -> None:
    with PointInTimeStore() as store:
        store.ingest([obs(date(2024, 3, 31)), obs(date(2024, 9, 30))])
        report = check_series(store, SERIES)
    assert report.missing_periods == (date(2024, 6, 30),)
    assert report.ok is False


def test_quarter_end_series_starting_mid_year() -> None:
    with PointInTimeStore() as store:
        store.ingest(
            [
                obs(date(2024, 6, 30)),
                obs(date(2024, 9, 30)),
                obs(date(2024, 12, 31)),
                obs(date(2025, 3, 31)),
            ]
        )
        report = check_series(store, SERIES)
    assert report.missing_periods == ()
    assert report.ok is True


def test_monthly_fixed_day_keeps_the_day_of_month() -> None:
    with PointInTimeStore() as store:
        store.ingest([obs(date(2024, 1, 15)), obs(date(2024, 4, 15))])
        report = check_series(store, SERIES, "monthly")
    assert report.missing_periods == (date(2024, 2, 15), date(2024, 3, 15))


def test_monthly_month_end_series_clamps_and_keeps_month_ends() -> None:
    with PointInTimeStore() as store:
        store.ingest([obs(date(2024, 1, 31)), obs(date(2024, 4, 30))])
        report = check_series(store, SERIES, "monthly")
    assert report.missing_periods == (date(2024, 2, 29), date(2024, 3, 31))


def test_annual_missing_year() -> None:
    with PointInTimeStore() as store:
        store.ingest([obs(date(2022, 12, 31)), obs(date(2024, 12, 31))])
        report = check_series(store, SERIES, "annual")
    assert report.missing_periods == (date(2023, 12, 31),)


def test_weekly_and_daily_gaps() -> None:
    with PointInTimeStore() as store:
        store.ingest(
            [
                Observation("WEEKLY", date(2024, 1, 5), date(2024, 1, 6), 1.0),
                Observation("WEEKLY", date(2024, 1, 19), date(2024, 1, 20), 2.0),
                Observation("DAILY", date(2024, 1, 1), date(2024, 1, 2), 1.0),
                Observation("DAILY", date(2024, 1, 4), date(2024, 1, 5), 2.0),
            ]
        )
        weekly = check_series(store, "WEEKLY", "weekly")
        daily = check_series(store, "DAILY", "daily")
    assert weekly.missing_periods == (date(2024, 1, 12),)
    assert daily.missing_periods == (date(2024, 1, 2), date(2024, 1, 3))


def test_revisions_share_one_period() -> None:
    with PointInTimeStore() as store:
        store.ingest(
            [
                Observation(SERIES, date(2024, 3, 31), date(2024, 4, 26), 101.0),
                Observation(SERIES, date(2024, 3, 31), date(2024, 5, 30), 102.5),
                Observation(SERIES, date(2024, 6, 30), date(2024, 7, 26), 103.4),
            ]
        )
        report = check_series(store, SERIES)
    assert report.observation_count == 3
    assert report.period_count == 2
    assert report.missing_periods == ()
    assert report.ok is True


def test_early_releases_are_listed() -> None:
    early_row = Observation(SERIES, date(2024, 6, 30), date(2024, 6, 29), 99.0)
    with PointInTimeStore() as store:
        store.ingest(
            [
                Observation(SERIES, date(2024, 3, 31), date(2024, 4, 26), 101.0),
                early_row,
            ]
        )
        report = check_series(store, SERIES)
    assert report.early_releases == (early_row,)
    assert report.ok is False


def test_empty_and_single_period_series_are_ok() -> None:
    with PointInTimeStore() as store:
        empty = check_series(store, "MISSING")
        store.ingest([obs(date(2024, 3, 31), date(2024, 4, 26))])
        single = check_series(store, SERIES)
    assert empty == QualityReport("MISSING", 0, 0, (), ())
    assert empty.ok is True
    assert single.period_count == 1
    assert single.ok is True


def test_only_requested_series_is_checked() -> None:
    with PointInTimeStore() as store:
        store.ingest(
            [
                obs(date(2024, 3, 31)),
                Observation("OTHER", date(2024, 3, 31), date(2024, 2, 1), 5.0),
            ]
        )
        report = check_series(store, SERIES)
    assert report.ok is True
    assert report.observation_count == 1


@pytest.mark.parametrize("frequency", ["hourly", "", "Quarterly", 3, None])
def test_invalid_frequency_is_rejected(frequency) -> None:
    with PointInTimeStore() as store, pytest.raises(ValueError, match="frequency must be one of"):
        check_series(store, SERIES, frequency)


def test_invalid_series_id_is_rejected() -> None:
    with PointInTimeStore() as store:
        for bad in ("", " GDP", 3):
            with pytest.raises(ValueError):
                check_series(store, bad)  # type: ignore[arg-type]


def test_store_observations_returns_all_rows_in_order() -> None:
    with PointInTimeStore() as store:
        store.ingest(
            [
                Observation(SERIES, date(2024, 6, 30), date(2024, 7, 26), 103.4),
                Observation(SERIES, date(2024, 3, 31), date(2024, 5, 30), 102.5),
                Observation(SERIES, date(2024, 3, 31), date(2024, 4, 26), 101.0),
                Observation("OTHER", date(2024, 3, 31), date(2024, 4, 26), 5.0),
            ]
        )
        rows = store.observations(SERIES)
        assert store.observations("UNKNOWN") == []
        with pytest.raises(ValueError):
            store.observations(" ")
    assert [(row.period, row.released_at, row.value) for row in rows] == [
        (date(2024, 3, 31), date(2024, 4, 26), 101.0),
        (date(2024, 3, 31), date(2024, 5, 30), 102.5),
        (date(2024, 6, 30), date(2024, 7, 26), 103.4),
    ]
