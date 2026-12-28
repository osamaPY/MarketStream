import sys
from datetime import date, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from marketstream import (
    Observation,
    PointInTimeStore,
    read_observations_csv,
    write_as_of_parquet,
)

SERIES = "SYN:GDP_Q"


def seed(store: PointInTimeStore) -> None:
    store.ingest(
        [
            Observation(SERIES, date(2024, 3, 31), date(2024, 4, 26), 101.0),
            Observation(SERIES, date(2024, 3, 31), date(2024, 5, 30), 102.5),
            Observation(SERIES, date(2024, 6, 30), date(2024, 7, 26), 103.4),
            Observation("OTHER", date(2024, 3, 31), date(2024, 4, 26), 5.0),
        ]
    )


def read_rows(path: Path) -> list[tuple]:
    table = pq.read_table(path)
    return list(
        zip(
            table.column("as_of").to_pylist(),
            table.column("period").to_pylist(),
            table.column("released_at").to_pylist(),
            table.column("value").to_pylist(),
        )
    )


def test_panel_shows_what_was_known_at_each_snapshot(tmp_path: Path) -> None:
    out = tmp_path / "panel.parquet"
    with PointInTimeStore() as store:
        seed(store)
        count = write_as_of_parquet(
            store,
            SERIES,
            [date(2024, 4, 25), date(2024, 4, 26), date(2024, 6, 1), date(2024, 7, 26)],
            out,
        )
    assert count == 4
    assert read_rows(out) == [
        (date(2024, 4, 26), date(2024, 3, 31), date(2024, 4, 26), 101.0),
        (date(2024, 6, 1), date(2024, 3, 31), date(2024, 5, 30), 102.5),
        (date(2024, 7, 26), date(2024, 3, 31), date(2024, 5, 30), 102.5),
        (date(2024, 7, 26), date(2024, 6, 30), date(2024, 7, 26), 103.4),
    ]


def test_empty_snapshot_before_first_release_adds_no_rows(tmp_path: Path) -> None:
    out = tmp_path / "panel.parquet"
    with PointInTimeStore() as store:
        seed(store)
        count = write_as_of_parquet(store, SERIES, [date(2024, 4, 25)], out)
    assert count == 0
    assert read_rows(out) == []


def test_only_requested_series_is_exported(tmp_path: Path) -> None:
    out = tmp_path / "panel.parquet"
    with PointInTimeStore() as store:
        seed(store)
        count = write_as_of_parquet(store, SERIES, [date(2024, 12, 31)], out)
    assert count == 2
    assert {row[3] for row in read_rows(out)} == {102.5, 103.4}


def test_snapshots_are_sorted_and_generator_input_works(tmp_path: Path) -> None:
    out = tmp_path / "panel.parquet"
    with PointInTimeStore() as store:
        seed(store)
        dates = (d for d in [date(2024, 7, 26), date(2024, 4, 26)])
        write_as_of_parquet(store, SERIES, dates, out)
    rows = read_rows(out)
    assert [row[0] for row in rows] == [
        date(2024, 4, 26),
        date(2024, 7, 26),
        date(2024, 7, 26),
    ]
    assert rows[0][3] == 101.0
    assert rows[1][3] == 102.5


def test_panel_column_types(tmp_path: Path) -> None:
    out = tmp_path / "panel.parquet"
    with PointInTimeStore() as store:
        seed(store)
        write_as_of_parquet(store, SERIES, [date(2024, 7, 26)], out)
    schema = pq.read_schema(out)
    assert schema.names == ["as_of", "period", "released_at", "value"]
    assert schema.field("as_of").type == pa.date32()
    assert schema.field("period").type == pa.date32()
    assert schema.field("released_at").type == pa.date32()
    assert schema.field("value").type == pa.float64()


def test_empty_export_still_has_the_schema(tmp_path: Path) -> None:
    out = tmp_path / "panel.parquet"
    with PointInTimeStore() as store:
        count = write_as_of_parquet(store, SERIES, [], out)
    assert count == 0
    schema = pq.read_schema(out)
    assert schema.names == ["as_of", "period", "released_at", "value"]
    assert schema.field("period").type == pa.date32()
    assert pq.read_table(out).num_rows == 0


def test_overwrites_existing_file_without_leaving_a_temp_file(tmp_path: Path) -> None:
    out = tmp_path / "panel.parquet"
    with PointInTimeStore() as store:
        seed(store)
        write_as_of_parquet(store, SERIES, [date(2024, 4, 26)], out)
        write_as_of_parquet(store, SERIES, [date(2024, 7, 26)], out)
    assert len(read_rows(out)) == 2
    assert [p.name for p in tmp_path.iterdir()] == ["panel.parquet"]


def test_rejects_duplicate_snapshots_before_writing(tmp_path: Path) -> None:
    out = tmp_path / "panel.parquet"
    with PointInTimeStore() as store:
        seed(store)
        with pytest.raises(ValueError, match="duplicate as_of date 2024-04-26"):
            write_as_of_parquet(
                store, SERIES, [date(2024, 4, 26), date(2024, 4, 26)], out
            )
    assert not out.exists()


def test_rejects_invalid_arguments_before_writing(tmp_path: Path) -> None:
    out = tmp_path / "panel.parquet"
    with PointInTimeStore() as store:
        seed(store)
        with pytest.raises(ValueError, match="series_id"):
            write_as_of_parquet(store, " ", [date(2024, 4, 26)], out)
        with pytest.raises(ValueError, match="as_of"):
            write_as_of_parquet(
                store,
                SERIES,
                [datetime(2024, 4, 26, 12)],
                out,
            )
        with pytest.raises(ValueError, match="as_of"):
            write_as_of_parquet(store, SERIES, ["2024-04-26"], out)
    assert not out.exists()


def test_missing_pyarrow_gives_an_install_hint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "panel.parquet"
    with PointInTimeStore() as store:
        seed(store)
        monkeypatch.setitem(sys.modules, "pyarrow", None)
        with pytest.raises(ImportError, match=r"marketstream\[parquet\]"):
            write_as_of_parquet(store, SERIES, [date(2024, 4, 26)], out)
    assert not out.exists()


def test_missing_parent_directory_raises(tmp_path: Path) -> None:
    out = tmp_path / "missing" / "panel.parquet"
    with PointInTimeStore() as store:
        seed(store)
        with pytest.raises(OSError):
            write_as_of_parquet(store, SERIES, [date(2024, 4, 26)], out)
    assert not out.parent.exists()


def test_exported_panel_matches_store_queries_after_csv_ingest(tmp_path: Path) -> None:
    csv_path = tmp_path / "releases.csv"
    csv_path.write_text(
        "series_id,period,released_at,value\n"
        "SYN:GDP_Q,2024-03-31,2024-04-26,101.0\n"
        "SYN:GDP_Q,2024-03-31,2024-05-30,102.5\n"
        "SYN:GDP_Q,2024-06-30,2024-07-26,103.4\n",
        encoding="utf-8",
    )
    snapshots = [date(2024, 5, 1), date(2024, 8, 1)]
    out = tmp_path / "panel.parquet"
    with PointInTimeStore() as store:
        store.ingest(read_observations_csv(csv_path))
        write_as_of_parquet(store, SERIES, snapshots, out)
        expected = [
            (snapshot, obs.period, obs.released_at, obs.value)
            for snapshot in snapshots
            for obs in store.as_of(SERIES, snapshot)
        ]
    assert read_rows(out) == expected
