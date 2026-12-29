import tempfile
from datetime import date
from pathlib import Path

import pyarrow.parquet as pq

from marketstream import (
    ConflictError,
    Observation,
    PointInTimeStore,
    check_series,
    read_observations_csv,
    replay_releases,
    write_as_of_parquet,
)

DATA = Path(__file__).with_name("releases.csv")
FEED = Path(__file__).with_name("releases.jsonl")


def main() -> None:
    with PointInTimeStore() as store:
        result = store.ingest_csv(DATA)
        print(f"ingested {result.inserted} rows, skipped {result.duplicates} duplicates")

        with PointInTimeStore() as feed_store:
            first = feed_store.ingest_jsonl(FEED)
            again = feed_store.ingest_jsonl(FEED)
            print(
                f"jsonl feed: ingested {first.inserted} rows,"
                f" rerun inserted {again.inserted}"
                f" and skipped {again.duplicates} duplicates"
            )

        history = read_observations_csv(DATA)
        replay = replay_releases(store, history)
        print(
            f"replayed {len(replay.release_dates)} release dates,"
            f" inserted {replay.ingested.inserted},"
            f" skipped {replay.ingested.duplicates} duplicates"
        )

        for as_of in (date(2024, 4, 26), date(2024, 5, 30), date(2024, 7, 26)):
            rows = store.as_of("SYN:GDP_Q", as_of)
            text = ", ".join(
                f"{row.period.isoformat()}={row.value:.1f}" for row in rows
            )
            print(f"as of {as_of.isoformat()}: {text}")

        print("vintages for 2024-03-31:")
        for row in store.history("SYN:GDP_Q", date(2024, 3, 31)):
            print(f"  released {row.released_at.isoformat()}: {row.value:.1f}")

        quality = check_series(store, "SYN:GDP_Q", "quarterly")
        print(
            f"quality SYN:GDP_Q: {quality.period_count} periods,"
            f" {quality.observation_count} observations, ok={quality.ok}"
        )

        try:
            store.ingest(
                [
                    Observation(
                        "SYN:GDP_Q", date(2024, 3, 31), date(2024, 4, 26), 999.0
                    )
                ]
            )
        except ConflictError as exc:
            print(f"conflict rejected: {exc}")

        with tempfile.TemporaryDirectory() as tmp:
            panel = Path(tmp) / "gdp_panel.parquet"
            count = write_as_of_parquet(
                store,
                "SYN:GDP_Q",
                [date(2024, 4, 26), date(2024, 5, 30), date(2024, 7, 26)],
                panel,
            )
            columns = ", ".join(pq.read_schema(panel).names)
            print(f"parquet panel: {count} rows ({columns})")


if __name__ == "__main__":
    main()
