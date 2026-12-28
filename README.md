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
- `as_of(series_id, as_of)` returns one observation per period: the latest
  value released on or before `as_of`. Periods with no release by that date
  are left out.
- `history(series_id, period)` returns every vintage for one period, oldest
  release first.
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

`python examples/demo.py` runs a longer revision, replay and conflict example.
Run it with `PYTHONPATH=.` if the package is not installed.

## Install

Requires Python 3.10+ and has no runtime dependencies.

Install the tagged release from GitHub:

```powershell
pip install "marketstream @ git+https://github.com/osamaPY/MarketStream.git@v0.1.0"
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
duplicates, conflicts and batch rollback, series isolation, reopening a file
database, and closing the connection.

## Limits

- Dates only (`date` objects). Intraday timestamps and time zones are not
  modelled yet.
- One process, one SQLite file. No live feed, streaming ingest or Parquet/DuckDB
  export yet.
- `released_at` is a date, not a timestamp, so two different updates on the
  same day for the same period are rejected.
