from dataclasses import FrozenInstanceError
from datetime import date, datetime

import pytest

from marketstream import Observation


def test_int_value_is_stored_as_float() -> None:
    row = Observation("GDP", date(2024, 3, 31), date(2024, 4, 26), 3)
    assert row.value == 3.0
    assert isinstance(row.value, float)


@pytest.mark.parametrize("series_id", ["", "   ", " GDP", "GDP ", 7, None])
def test_rejects_bad_series_id(series_id: object) -> None:
    with pytest.raises(ValueError):
        Observation(series_id, date(2024, 3, 31), date(2024, 4, 26), 1.0)


@pytest.mark.parametrize(
    "period",
    [datetime(2024, 3, 31, 12, 0), "2024-03-31", 20240331, None],
)
def test_rejects_bad_period(period: object) -> None:
    with pytest.raises(ValueError):
        Observation("GDP", period, date(2024, 4, 26), 1.0)


@pytest.mark.parametrize(
    "released_at",
    [datetime(2024, 4, 26, 8, 0), "2024-04-26", 20240426, None],
)
def test_rejects_bad_released_at(released_at: object) -> None:
    with pytest.raises(ValueError):
        Observation("GDP", date(2024, 3, 31), released_at, 1.0)


@pytest.mark.parametrize(
    "value",
    [True, False, "1.0", None, float("nan"), float("inf"), float("-inf"), 10**400],
)
def test_rejects_bad_value(value: object) -> None:
    with pytest.raises(ValueError):
        Observation("GDP", date(2024, 3, 31), date(2024, 4, 26), value)


def test_observation_is_frozen() -> None:
    row = Observation("GDP", date(2024, 3, 31), date(2024, 4, 26), 1.0)
    with pytest.raises(FrozenInstanceError):
        row.value = 2.0
