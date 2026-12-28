"""Write point-in-time panels to Parquet."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

from .observations import validate_date, validate_series_id

if TYPE_CHECKING:
    from .store import PointInTimeStore


def write_as_of_parquet(
    store: PointInTimeStore,
    series_id: str,
    as_of_dates: Iterable[date],
    path: str | Path,
) -> int:
    """Write an as-of panel for one series to a Parquet file.

    For each snapshot date, the panel has one row per period that had a
    release on or before that date, with the value known then. Columns are
    as_of, period, released_at and value, ordered by as_of then period.
    Snapshot dates must be unique. Returns the number of rows written.
    """
    validate_series_id(series_id)
    snapshots: list[date] = []
    seen: set[date] = set()
    for value in as_of_dates:
        snapshot = validate_date(value, "as_of")
        if snapshot in seen:
            raise ValueError(f"duplicate as_of date {snapshot.isoformat()}")
        seen.add(snapshot)
        snapshots.append(snapshot)
    snapshots.sort()

    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError:
        raise ImportError(
            "parquet export needs pyarrow; install with"
            " pip install marketstream[parquet]"
        ) from None

    rows = [
        (snapshot, obs.period, obs.released_at, obs.value)
        for snapshot in snapshots
        for obs in store.as_of(series_id, snapshot)
    ]
    schema = pa.schema(
        [
            pa.field("as_of", pa.date32()),
            pa.field("period", pa.date32()),
            pa.field("released_at", pa.date32()),
            pa.field("value", pa.float64()),
        ]
    )
    table = pa.table(
        {
            "as_of": [row[0] for row in rows],
            "period": [row[1] for row in rows],
            "released_at": [row[2] for row in rows],
            "value": [row[3] for row in rows],
        },
        schema=schema,
    )

    target = Path(path)
    tmp = target.with_name(target.name + ".tmp")
    try:
        pq.write_table(table, tmp)
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)
    return len(rows)
