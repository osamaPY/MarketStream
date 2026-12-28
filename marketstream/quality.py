"""Data-quality checks for stored series."""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING

from .observations import Observation, validate_series_id

if TYPE_CHECKING:
    from .store import PointInTimeStore

_FREQUENCIES = ("daily", "weekly", "monthly", "quarterly", "annual")


@dataclass(frozen=True)
class QualityReport:
    """Result of data-quality checks for one series.

    missing_periods are expected periods between the first and last stored
    period that have no observation. early_releases are observations whose
    released_at is before their period.
    """

    series_id: str
    observation_count: int
    period_count: int
    missing_periods: tuple[date, ...]
    early_releases: tuple[Observation, ...]

    @property
    def ok(self) -> bool:
        return not self.missing_periods and not self.early_releases


def check_series(
    store: PointInTimeStore,
    series_id: str,
    frequency: str = "quarterly",
) -> QualityReport:
    """Check one series for missing periods and releases before their period.

    Expected periods step forward from the earliest stored period at the given
    frequency (daily, weekly, monthly, quarterly or annual) up to the latest.
    Monthly, quarterly and annual steps keep the calendar day of the earliest
    period, clamped to month end; if the earliest period is the last day of its
    month, later expected periods are also month ends. An empty series has no
    missing periods and no early releases.
    """
    validate_series_id(series_id)
    if not isinstance(frequency, str) or frequency not in _FREQUENCIES:
        raise ValueError(f"frequency must be one of {', '.join(_FREQUENCIES)}")
    observations = store.observations(series_id)
    periods = tuple(sorted({obs.period for obs in observations}))
    early = tuple(obs for obs in observations if obs.released_at < obs.period)
    return QualityReport(
        series_id=series_id,
        observation_count=len(observations),
        period_count=len(periods),
        missing_periods=_missing_periods(periods, frequency),
        early_releases=early,
    )


def _missing_periods(periods: tuple[date, ...], frequency: str) -> tuple[date, ...]:
    if not periods:
        return ()
    present = set(periods)
    first, last = periods[0], periods[-1]
    missing: list[date] = []
    step = 0
    while True:
        expected = _period_at(first, step, frequency)
        if expected > last:
            break
        if expected not in present:
            missing.append(expected)
        step += 1
    return tuple(missing)


def _period_at(start: date, step: int, frequency: str) -> date:
    if frequency == "daily":
        return start + timedelta(days=step)
    if frequency == "weekly":
        return start + timedelta(weeks=step)
    months = {"monthly": 1, "quarterly": 3, "annual": 12}[frequency] * step
    month_end = start.day == calendar.monthrange(start.year, start.month)[1]
    total = start.year * 12 + (start.month - 1) + months
    year, month_index = divmod(total, 12)
    month = month_index + 1
    last_day = calendar.monthrange(year, month)[1]
    day = last_day if month_end else min(start.day, last_day)
    return date(year, month, day)
