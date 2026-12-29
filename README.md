# MarketStream

Point-in-time store for economic and market data. It keeps every release of a
value, not just the latest one, so a research query at a given date only sees
numbers that were actually published by then.

## What it does

`PointInTimeStore(path)` stores `Observation` records in one SQLite table:
`series_id`, `period` (the date the value describes), `released_at` (the date
it became known) and a finite float `value`.

- `ingest(observations)` writes a batch in one transaction. Exact duplicates
  (same series, period, released_at and value) are skipped and counted. Two
  different values for the same series, period and released_at raise
  `ConflictError` and roll back the whole batch.
- `ingest_csv(path)` reads a CSV file with columns `series_id, period,
  released_at, value` (any order) and ingests it in one transaction, so a bad
  row leaves the store unchanged.
- `ingest_jsonl(path, batch_size=1000)` streams a JSON Lines feed and commits
  one transaction per batch, so a growing file can be ingested again without
  loading it all at once.
- `ingest_stream(observations, batch_size=1000)` does the same for any
  iterable of observations.
- `replay_releases(store, observations)` ingests a history one release date
  at a time, oldest first, and returns a `ReplayResult` with the committed
  release dates and insert/duplicate totals.
- `as_of(series_id, as_of)` returns one observation per period: the latest
  value released on or before `as_of`. Periods with no release by that date
  are left out.
- `history(series_id, period)` returns every vintage for one period, oldest
  release first.
- `observations(series_id)` returns every released row for one series, oldest
  period first.
- `check_series(store, series_id, frequency="quarterly")` returns a
  `QualityReport`: expected periods missing between the first and last stored
  period, and observations released before their period.
- `write_as_of_parquet(store, series_id, as_of_dates, path)` writes an as-of
  panel (columns `as_of`, `period`, `released_at`, `value`) to Parquet for
  pandas, Polars or DuckDB. It needs the optional `parquet` extra.
- `close()` (or a `with` block) closes the SQLite connection.

## Storage schema

One table:

| column | type | meaning |
|---|---|---|
| `series_id` | TEXT | series name |
| `period` | TEXT | ISO date (`YYYY-MM-DD`) the value describes |
| `released_at` | TEXT | ISO date the value was published |
| `value` | REAL | finite number |

Primary key: `(series_id, period, released_at)`.

## CSV input

`ingest_csv` expects a header row with the columns `series_id`, `period`,
`released_at` and `value` in any order. Dates are `YYYY-MM-DD`, the value is a
finite number, and blank lines are ignored. A bad header, date or value raises
`ValueError`; row errors include the file line number. A UTF-8 BOM is accepted.
Values in the `series_id` column are not trimmed.

```csv
series_id,period,released_at,value
SYN:GDP_Q,2024-03-31,2024-04-26,101.0
SYN:GDP_Q,2024-03-31,2024-05-30,102.5
```

## JSON Lines feed

`ingest_jsonl(path, batch_size=1000)` reads a feed with one JSON object per
line, in any key order:

```json
{"series_id": "SYN:GDP_Q", "period": "2024-03-31", "released_at": "2024-04-26", "value": 101.0}
```

Dates are `YYYY-MM-DD`, the value is a finite JSON number, and blank lines are
ignored. Each line must have exactly the four fields; a bad line, missing
field or unexpected field raises `ValueError` with the file line number.
`iter_observations_jsonl(path)` yields the same records one by one.

`ingest_stream` and `ingest_jsonl` commit every `batch_size` rows in their own
transaction. An error in a later batch leaves earlier batches stored, and
rows already in the store count as duplicates, so running the ingest again
after fixing the feed resumes where it failed. A conflict still rolls back
only the batch it happens in.

## Replay and recovery

`replay_releases(store, observations)` groups observations by `released_at`
and calls `ingest` once per release date in ascending order. Each release date
is one transaction. If a release date conflicts, earlier dates are already
stored, the failing date is rolled back and later dates are not attempted.
Running the same history again skips stored rows, so a replay resumes after an
error or a restart.

```python
from datetime import date
from marketstream import Observation, PointInTimeStore, replay_releases

history = [
    Observation("SYN:GDP_Q", date(2024, 3, 31), date(2024, 5, 30), 102.5),
    Observation("SYN:GDP_Q", date(2024, 3, 31), date(2024, 4, 26), 101.0),
]
with PointInTimeStore("market.db") as store:
    result = replay_releases(store, history)
    print(result.release_dates, result.ingested.inserted)
```

Output:

```text
(datetime.date(2024, 4, 26), datetime.date(2024, 5, 30)) 2
```

The store uses SQLite's default rollback journal, so an uncommitted write from
a stopped process is discarded on the next open. A failed batch leaves the
store usable.

## Parquet export

`write_as_of_parquet(store, series_id, as_of_dates, path)` writes an as-of
panel for one series to a Parquet file. For each snapshot date it has one row
per period with a release on or before that date, using the value known then.
Snapshot dates must be unique and are written in ascending order. It returns
the row count.

| column | type | meaning |
|---|---|---|
| `as_of` | date32 | snapshot date |
| `period` | date32 | period the value describes |
| `released_at` | date32 | date that value was released |
| `value` | float64 | value known on `as_of` |

Snapshot dates with no released periods produce no rows. The file is written
through a temporary file in the same directory, so an existing export is only
replaced once the new file is complete. It needs `pyarrow`
(`pip install "marketstream[parquet]"`).

```python
from datetime import date
from marketstream import Observation, PointInTimeStore, write_as_of_parquet

with PointInTimeStore("market.db") as store:
    store.ingest([
        Observation("SYN:GDP_Q", date(2024, 3, 31), date(2024, 4, 26), 101.0),
        Observation("SYN:GDP_Q", date(2024, 3, 31), date(2024, 5, 30), 102.5),
    ])
    rows = write_as_of_parquet(
        store,
        "SYN:GDP_Q",
        [date(2024, 4, 26), date(2024, 5, 30)],
        "gdp_panel.parquet",
    )
    print(rows)
```

Output:

```text
2
```

DuckDB reads the file directly, for example
`SELECT * FROM read_parquet('gdp_panel.parquet')`.

## Example

Synthetic GDP revisions:

```python
from datetime import date
from marketstream import Observation, PointInTimeStore

with PointInTimeStore("market.db") as store:
    store.ingest([
        Observation("SYN:GDP_Q", date(2024, 3, 31), date(2024, 4, 26), 101.0),
        Observation("SYN:GDP_Q", date(2024, 3, 31), date(2024, 5, 30), 102.5),
        Observation("SYN:GDP_Q", date(2024, 6, 30), date(2024, 7, 26), 103.4),
    ])
    rows = store.as_of("SYN:GDP_Q", date(2024, 5, 1))
    print([(r.period, r.value) for r in rows])
```

Output:

```text
[(datetime.date(2024, 3, 31), 101.0)]
```

## Data quality

`check_series(store, series_id, frequency="quarterly")` checks one series at
`daily`, `weekly`, `monthly`, `quarterly` or `annual` cadence. It lists periods
expected between the first and last stored period that are missing, and
observations whose `released_at` is before their `period`. `report.ok` is true
only when both lists are empty.

Monthly, quarterly and annual steps keep the calendar day of the first stored
period, clamped to month end. If the first period is the last day of its
month, later expected periods are also month ends (so quarter ends like
2024-06-30, 2024-09-30, 2024-12-31 line up). An empty series has no missing
periods and no early releases.

```python
from datetime import date
from marketstream import Observation, PointInTimeStore, check_series

with PointInTimeStore("market.db") as store:
    store.ingest([
        Observation("SYN:GDP_Q", date(2024, 3, 31), date(2024, 4, 26), 101.0),
        Observation("SYN:GDP_Q", date(2024, 9, 30), date(2024, 10, 25), 104.0),
    ])
    report = check_series(store, "SYN:GDP_Q", "quarterly")
    print(report.missing_periods, report.ok)
```

Output:

```text
(datetime.date(2024, 6, 30),) False
```

The same data is in `examples/releases.csv` and `examples/releases.jsonl`;
`store.ingest_csv(path)` and `store.ingest_jsonl(path)` load it.
`python examples/demo.py` runs a longer revision, replay, conflict and Parquet
export example on that file. It needs pyarrow from the `dev` or `parquet`
extra. Run it with `PYTHONPATH=.` if the package is not installed.

## Install

Requires Python 3.10+ and has no runtime dependencies. Parquet export needs
the optional `parquet` extra (pyarrow).

Install the tagged release from GitHub:

```powershell
pip install "marketstream @ git+https://github.com/osamaPY/MarketStream.git@v0.6.0"
```

With Parquet export:

```powershell
pip install "marketstream[parquet] @ git+https://github.com/osamaPY/MarketStream.git@v0.6.0"
```

For development:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
python examples/demo.py
```

## Tests

```powershell
pytest
```

The tests cover observation validation, revisions, as-of boundaries, exact
duplicates, conflicts and batch rollback, chronological replay and partial
resume, recovery after an uncommitted writer, series isolation, CSV parsing
and error lines, JSON Lines streaming and batch commits, Parquet panel export,
data-quality checks, reopening a file database, and closing the connection.

## Limits

- Dates only (`date` objects). Intraday timestamps and time zones are not
  modelled yet.
- One process, one SQLite file. No network feed: a feed that appends JSON lines
  to a file is ingested by polling `ingest_jsonl`. `replay_releases` still
  loads the whole history to group it by release date.
- Parquet export writes an as-of panel for one series at a list of snapshot
  dates. DuckDB can read the file directly.
- CSV input is read into memory before its single transaction; JSON Lines
  input is read one batch at a time.
- `released_at` is a date, not a timestamp, so two different updates on the
  same day for the same period are rejected.
