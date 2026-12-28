from datetime import date
from pathlib import Path

import pytest

from marketstream import (
    ConflictError,
    IngestResult,
    Observation,
    PointInTimeStore,
    read_observations_csv,
)

HEADER = "series_id,period,released_at,value\n"


def write_csv(tmp_path: Path, text: str, name: str = "data.csv") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_reads_rows_in_file_order(tmp_path: Path) -> None:
    path = write_csv(
        tmp_path,
        HEADER
        + "GDP,2024-03-31,2024-04-26,101.0\n"
        + "CPI,2024-01-31,2024-02-13,310.2\n",
    )
    assert read_observations_csv(path) == [
        Observation("GDP", date(2024, 3, 31), date(2024, 4, 26), 101.0),
        Observation("CPI", date(2024, 1, 31), date(2024, 2, 13), 310.2),
    ]


def test_header_columns_in_any_order(tmp_path: Path) -> None:
    path = write_csv(
        tmp_path,
        "value,released_at,period,series_id\n"
        "101.0,2024-04-26,2024-03-31,GDP\n",
    )
    assert read_observations_csv(path) == [
        Observation("GDP", date(2024, 3, 31), date(2024, 4, 26), 101.0)
    ]


def test_strips_bom_header_spaces_crlf_and_blank_lines(tmp_path: Path) -> None:
    path = tmp_path / "data.csv"
    path.write_bytes(
        b"\xef\xbb\xbf series_id , period , released_at , value \r\n"
        b"\r\n"
        b"GDP, 2024-03-31 , 2024-04-26 , 101.0 \r\n"
        b"\r\n"
    )
    assert read_observations_csv(path) == [
        Observation("GDP", date(2024, 3, 31), date(2024, 4, 26), 101.0)
    ]


def test_quoted_series_id(tmp_path: Path) -> None:
    path = write_csv(
        tmp_path,
        HEADER + '"SYN:GDP,Q",2024-03-31,2024-04-26,101.0\n',
    )
    assert read_observations_csv(path)[0].series_id == "SYN:GDP,Q"


def test_empty_csv_with_header_only(tmp_path: Path) -> None:
    assert read_observations_csv(write_csv(tmp_path, HEADER)) == []


def test_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        read_observations_csv(tmp_path / "nope.csv")


def test_header_errors(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="missing header row"):
        read_observations_csv(write_csv(tmp_path, ""))
    with pytest.raises(ValueError, match="missing header row"):
        read_observations_csv(write_csv(tmp_path, "\n\n", "blank.csv"))
    with pytest.raises(ValueError, match="'series_id'"):
        read_observations_csv(write_csv(tmp_path, "period,released_at,value\n", "no_id.csv"))
    with pytest.raises(ValueError, match="'value'"):
        read_observations_csv(
            write_csv(tmp_path, "series_id,period,released_at\n", "no_value.csv")
        )
    with pytest.raises(ValueError, match="one 'period' column"):
        read_observations_csv(
            write_csv(
                tmp_path,
                "series_id,period,period,released_at,value\n",
                "dup.csv",
            )
        )
    with pytest.raises(ValueError, match="unexpected column 'note'"):
        read_observations_csv(
            write_csv(
                tmp_path,
                "series_id,period,released_at,value,note\n",
                "extra.csv",
            )
        )


def test_wrong_field_count_reports_line(tmp_path: Path) -> None:
    path = write_csv(
        tmp_path,
        HEADER
        + "GDP,2024-03-31,2024-04-26,101.0\n"
        + "\n"
        + "GDP,2024-06-30,2024-07-26\n",
    )
    with pytest.raises(ValueError, match="^line 4: expected 4 fields, got 3$"):
        read_observations_csv(path)


@pytest.mark.parametrize(
    "text",
    ["20240331", "2024-3-31", "31/03/2024", "2024-02-30", "", "not-a-date"],
)
def test_invalid_period_reports_line(tmp_path: Path, text: str) -> None:
    path = write_csv(
        tmp_path,
        HEADER + f"GDP,{text},2024-04-26,101.0\n",
    )
    with pytest.raises(ValueError, match="^line 2: invalid period"):
        read_observations_csv(path)


def test_invalid_released_at_names_the_field(tmp_path: Path) -> None:
    path = write_csv(tmp_path, HEADER + "GDP,2024-03-31,bad,101.0\n")
    with pytest.raises(ValueError, match="^line 2: invalid released_at"):
        read_observations_csv(path)


@pytest.mark.parametrize("text", ["", "abc", "nan", "inf", "-inf"])
def test_invalid_value_reports_line(tmp_path: Path, text: str) -> None:
    path = write_csv(tmp_path, HEADER + f"GDP,2024-03-31,2024-04-26,{text}\n")
    with pytest.raises(ValueError, match="^line 2: "):
        read_observations_csv(path)


def test_invalid_series_id_reports_line(tmp_path: Path) -> None:
    path = write_csv(
        tmp_path,
        HEADER
        + "GDP,2024-03-31,2024-04-26,101.0\n"
        + " ,2024-06-30,2024-07-26,103.4\n",
    )
    with pytest.raises(ValueError, match="^line 3: series_id must be a non-empty string$"):
        read_observations_csv(path)


def test_ingest_csv_inserts_and_dedupes(tmp_path: Path) -> None:
    path = write_csv(
        tmp_path,
        HEADER
        + "GDP,2024-03-31,2024-04-26,101.0\n"
        + "GDP,2024-03-31,2024-05-30,102.5\n"
        + "GDP,2024-03-31,2024-04-26,101.0\n",
    )
    with PointInTimeStore() as store:
        assert store.ingest_csv(path) == IngestResult(inserted=2, duplicates=1)
        assert [row.value for row in store.as_of("GDP", date(2024, 6, 1))] == [102.5]
        assert store.ingest_csv(path) == IngestResult(inserted=0, duplicates=3)


def test_ingest_csv_rolls_back_on_conflict(tmp_path: Path) -> None:
    path = write_csv(
        tmp_path,
        HEADER
        + "GDP,2024-06-30,2024-07-26,103.4\n"
        + "GDP,2024-03-31,2024-04-26,999.0\n",
    )
    with PointInTimeStore() as store:
        store.ingest(
            [Observation("GDP", date(2024, 3, 31), date(2024, 4, 26), 101.0)]
        )
        with pytest.raises(ConflictError):
            store.ingest_csv(path)
        rows = store.as_of("GDP", date(2024, 12, 31))
        assert [(row.period, row.value) for row in rows] == [
            (date(2024, 3, 31), 101.0)
        ]


def test_ingest_csv_does_not_insert_when_a_row_is_invalid(tmp_path: Path) -> None:
    path = write_csv(
        tmp_path,
        HEADER
        + "GDP,2024-03-31,2024-04-26,101.0\n"
        + "GDP,bad,2024-04-26,101.0\n",
    )
    with PointInTimeStore() as store:
        with pytest.raises(ValueError, match="^line 3: "):
            store.ingest_csv(path)
        assert store.as_of("GDP", date(2024, 12, 31)) == []


def test_demo_csv_is_valid() -> None:
    csv_path = Path(__file__).resolve().parents[1] / "examples" / "releases.csv"
    observations = read_observations_csv(csv_path)
    assert len(observations) == 4
    assert {row.series_id for row in observations} == {"SYN:GDP_Q"}
