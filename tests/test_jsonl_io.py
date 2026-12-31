import json
from datetime import date
from pathlib import Path

import pytest

from marketstream import (
    ConflictError,
    IngestResult,
    Observation,
    PointInTimeStore,
    iter_observations_jsonl,
    read_observations_csv,
)


def write_jsonl(tmp_path: Path, lines: list[str], name: str = "feed.jsonl") -> Path:
    path = tmp_path / name
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def line(
    period: object = "2024-03-31",
    released_at: object = "2024-04-26",
    value: object = 101.0,
    series_id: object = "GDP",
    **extra: object,
) -> str:
    record = {
        "series_id": series_id,
        "period": period,
        "released_at": released_at,
        "value": value,
        **extra,
    }
    return json.dumps(record)


def obs(
    period: date = date(2024, 3, 31),
    released_at: date = date(2024, 4, 26),
    value: float = 101.0,
    series_id: str = "GDP",
) -> Observation:
    return Observation(series_id, period, released_at, value)


def test_reads_rows_in_file_order(tmp_path: Path) -> None:
    path = write_jsonl(
        tmp_path,
        [
            line(),
            line("2024-01-31", "2024-02-13", 310, "CPI"),
        ],
    )
    assert list(iter_observations_jsonl(path)) == [
        Observation("GDP", date(2024, 3, 31), date(2024, 4, 26), 101.0),
        Observation("CPI", date(2024, 1, 31), date(2024, 2, 13), 310.0),
    ]


def test_skips_blank_lines_and_accepts_bom_and_crlf(tmp_path: Path) -> None:
    path = tmp_path / "feed.jsonl"
    path.write_bytes(
        b"\xef\xbb\xbf" + line().encode() + b"\r\n\r\n" + line().encode() + b"\r\n"
    )
    assert len(list(iter_observations_jsonl(path))) == 2


def test_empty_file_yields_nothing(tmp_path: Path) -> None:
    assert list(iter_observations_jsonl(write_jsonl(tmp_path, []))) == []
    assert list(iter_observations_jsonl(write_jsonl(tmp_path, [""], "blank.jsonl"))) == []


def test_missing_file_raises_when_iterated(tmp_path: Path) -> None:
    rows = iter_observations_jsonl(tmp_path / "nope.jsonl")
    with pytest.raises(FileNotFoundError):
        next(rows)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("not json", "invalid JSON"),
        ("[1, 2]", "expected a JSON object"),
        (
            json.dumps({"series_id": "GDP", "period": "2024-03-31"}),
            "missing field 'released_at'",
        ),
        (line(note="x"), "unexpected field 'note'"),
    ],
)
def test_bad_record_reports_line(tmp_path: Path, text: str, message: str) -> None:
    path = write_jsonl(tmp_path, [line(), text])
    with pytest.raises(ValueError) as info:
        list(iter_observations_jsonl(path))
    assert str(info.value) == f"line 2: {message}"


@pytest.mark.parametrize(
    "text",
    [
        line(period=20240331),
        line(period="20240331"),
        line(period="2024-02-30"),
        line(released_at="bad"),
        line(value="101.0"),
        line(value=True),
        line(series_id=""),
        line(series_id=" GDP"),
        line(series_id=7),
        line(value=float("nan")),
        line(value=float("inf")),
        line(value=10**400),
    ],
)
def test_invalid_field_reports_line(tmp_path: Path, text: str) -> None:
    path = write_jsonl(tmp_path, [text])
    with pytest.raises(ValueError, match="^line 1: "):
        list(iter_observations_jsonl(path))


def test_demo_jsonl_matches_demo_csv() -> None:
    examples = Path(__file__).resolve().parents[1] / "examples"
    rows = list(iter_observations_jsonl(examples / "releases.jsonl"))
    assert rows == read_observations_csv(examples / "releases.csv")


def test_ingest_jsonl_inserts_and_dedupes(tmp_path: Path) -> None:
    path = write_jsonl(tmp_path, [line(), line(), line(value=102.5, released_at="2024-05-30")])
    with PointInTimeStore() as store:
        assert store.ingest_jsonl(path) == IngestResult(inserted=2, duplicates=1)
        assert [row.value for row in store.as_of("GDP", date(2024, 12, 31))] == [102.5]
        assert store.ingest_jsonl(path) == IngestResult(inserted=0, duplicates=3)


def test_ingest_jsonl_batches_commit_separately(tmp_path: Path) -> None:
    path = write_jsonl(
        tmp_path,
        [
            line(period="2024-03-31", value=101.0),
            line(period="2024-06-30", released_at="2024-07-26", value=103.4),
            line(period="2024-09-30", released_at="2024-10-25", value="oops"),
            line(period="2024-12-31", released_at="2025-01-31", value=105.0),
        ],
    )
    with PointInTimeStore() as store:
        with pytest.raises(ValueError, match="^line 3: "):
            store.ingest_jsonl(path, batch_size=2)
        assert [(row.period, row.value) for row in store.observations("GDP")] == [
            (date(2024, 3, 31), 101.0),
            (date(2024, 6, 30), 103.4),
        ]

        write_jsonl(
            tmp_path,
            [
                line(period="2024-03-31", value=101.0),
                line(period="2024-06-30", released_at="2024-07-26", value=103.4),
                line(period="2024-09-30", released_at="2024-10-25", value=104.0),
                line(period="2024-12-31", released_at="2025-01-31", value=105.0),
            ],
        )
        assert store.ingest_jsonl(path, batch_size=2) == IngestResult(
            inserted=2, duplicates=2
        )


def test_ingest_jsonl_conflict_keeps_earlier_batches(tmp_path: Path) -> None:
    path = write_jsonl(
        tmp_path,
        [
            line(),
            line(period="2024-06-30", released_at="2024-07-26", value=103.4),
            line(period="2024-09-30", released_at="2024-10-25", value=999.0),
        ],
    )
    with PointInTimeStore() as store:
        store.ingest([obs(date(2024, 9, 30), date(2024, 10, 25), 104.0)])
        with pytest.raises(ConflictError):
            store.ingest_jsonl(path, batch_size=2)
        assert [(row.period, row.value) for row in store.observations("GDP")] == [
            (date(2024, 3, 31), 101.0),
            (date(2024, 6, 30), 103.4),
            (date(2024, 9, 30), 104.0),
        ]


def test_ingest_stream_reads_generators(tmp_path: Path) -> None:
    rows = (item for item in [obs(), obs(value=102.5, released_at=date(2024, 5, 30))])
    with PointInTimeStore() as store:
        assert store.ingest_stream(rows, batch_size=1) == IngestResult(
            inserted=2, duplicates=0
        )


def test_ingest_stream_rejects_non_observation() -> None:
    with PointInTimeStore() as store:
        with pytest.raises(TypeError):
            store.ingest_stream([obs(), "GDP"])  # type: ignore[list-item]
        assert store.observations("GDP") == []

    with PointInTimeStore() as store:
        with pytest.raises(TypeError):
            store.ingest_stream([obs(), "GDP"], batch_size=1)  # type: ignore[list-item]
        assert store.observations("GDP") == [obs()]


@pytest.mark.parametrize("batch_size", [0, -1, True, 1.5, "2"])
def test_ingest_stream_rejects_bad_batch_size(batch_size: object) -> None:
    with PointInTimeStore() as store, pytest.raises(ValueError, match="batch_size"):
        store.ingest_stream([], batch_size=batch_size)  # type: ignore[arg-type]
