from datetime import date

from marketstream import ConflictError, Observation, PointInTimeStore


def main() -> None:
    q1_first = Observation(
        "SYN:GDP_Q", date(2024, 3, 31), date(2024, 4, 26), 101.0
    )
    q1_revision = Observation(
        "SYN:GDP_Q", date(2024, 3, 31), date(2024, 5, 30), 102.5
    )
    q1_second = Observation(
        "SYN:GDP_Q", date(2024, 3, 31), date(2024, 6, 27), 102.1
    )
    q2_first = Observation(
        "SYN:GDP_Q", date(2024, 6, 30), date(2024, 7, 26), 103.4
    )

    with PointInTimeStore() as store:
        result = store.ingest([q1_first, q1_revision, q1_second, q2_first])
        print(f"ingested {result.inserted} rows, skipped {result.duplicates} duplicates")

        replay = store.ingest([q1_first, q2_first])
        print(f"replay inserted {replay.inserted}, skipped {replay.duplicates} duplicates")

        for as_of in (date(2024, 4, 26), date(2024, 5, 30), date(2024, 7, 26)):
            rows = store.as_of("SYN:GDP_Q", as_of)
            text = ", ".join(
                f"{row.period.isoformat()}={row.value:.1f}" for row in rows
            )
            print(f"as of {as_of.isoformat()}: {text}")

        print("vintages for 2024-03-31:")
        for row in store.history("SYN:GDP_Q", date(2024, 3, 31)):
            print(f"  released {row.released_at.isoformat()}: {row.value:.1f}")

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


if __name__ == "__main__":
    main()
