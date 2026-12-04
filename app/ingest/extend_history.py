import argparse
import csv
import random
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.db import DB_PATH, connect, initialize_db
from app.ingest.loader import SAMPLES_DIR, load_baseline_samples


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT = PROJECT_ROOT / "Data_Pack_extension" / "extended_dma_metrics.csv"
METRIC_COLUMNS = (
    "dma_id",
    "ts",
    "metered_consumption_kl",
    "night_flow_kl_h",
    "inflow_kl",
    "data_quality_flags",
)


def extend_history(
    db_path: str | Path = DB_PATH,
    samples_dir: str | Path = SAMPLES_DIR,
    output_path: str | Path = DEFAULT_OUTPUT,
    seed: int = 42,
) -> list[dict[str, Any]]:
    db_file = Path(db_path)
    if not db_file.exists():
        load_baseline_samples(db_file, samples_dir)

    connection = connect(db_file)
    try:
        initialize_db(connection)
        generated = _generate_rows(connection, seed)
        output = Path(output_path)
        output.parent.mkdir(parents=True, exist_ok=True)
        _write_csv(output, generated)
        _insert_generated_rows(connection, generated)
        connection.commit()
        return generated
    finally:
        connection.close()


def _generate_rows(
    connection: sqlite3.Connection, seed: int
) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    rows: list[dict[str, Any]] = []
    dmas = connection.execute("SELECT dma_id FROM dma_master ORDER BY dma_id").fetchall()

    for dma in dmas:
        baseline = connection.execute(
            "SELECT dma_id, ts, metered_consumption_kl, night_flow_kl_h, inflow_kl "
            "FROM dma_metrics "
            "WHERE dma_id = ? AND generated = 0 AND data_quality_flags = '[\"ok\"]' "
            "ORDER BY ts LIMIT 1",
            (dma["dma_id"],),
        ).fetchone()
        if baseline is None:
            raise ValueError(f"No normal metric row available for {dma['dma_id']}")
        if baseline["inflow_kl"] is None:
            raise ValueError(f"Normal baseline is missing inflow for {dma['dma_id']}")

        baseline_date = _parse_utc(baseline["ts"]).date()
        base_metered = float(baseline["metered_consumption_kl"])
        base_night_flow = float(baseline["night_flow_kl_h"])
        base_inflow = float(baseline["inflow_kl"])

        for days_back in range(56, 0, -1):
            date = baseline_date - timedelta(days=days_back)
            metered = _jitter(base_metered, rng)
            inflow = max(_jitter(base_inflow, rng), metered + 0.001)
            night_flow = min(_jitter(base_night_flow, rng), inflow / 24 - 0.001)
            row = {
                "dma_id": baseline["dma_id"],
                "ts": datetime.combine(date, datetime.min.time(), timezone.utc)
                .isoformat(timespec="seconds")
                .replace("+00:00", "Z"),
                "metered_consumption_kl": round(metered, 3),
                "night_flow_kl_h": round(night_flow, 3),
                "inflow_kl": round(inflow, 3),
                "data_quality_flags": ["ok"],
                "generated": True,
            }
            rows.append(row)

    return rows


def _jitter(value: float, rng: random.Random) -> float:
    multiplier = min(1.03, max(0.97, rng.gauss(1.0, 0.01)))
    return value * multiplier


def _parse_utc(timestamp: str) -> datetime:
    if not timestamp.endswith("Z"):
        raise ValueError(f"Expected UTC timestamp ending in Z: {timestamp}")
    try:
        return datetime.fromisoformat(timestamp[:-1] + "+00:00")
    except ValueError as error:
        raise ValueError(f"Invalid UTC timestamp: {timestamp}") from error


def _write_csv(output_path: Path, rows: list[dict[str, Any]]) -> None:
    fieldnames = [*METRIC_COLUMNS, "generated"]
    with output_path.open("w", encoding="utf-8", newline="") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    **row,
                    "data_quality_flags": "|".join(row["data_quality_flags"]),
                    "generated": "true",
                }
            )


def _insert_generated_rows(
    connection: sqlite3.Connection, rows: list[dict[str, Any]]
) -> None:
    connection.executemany(
        "INSERT OR REPLACE INTO dma_metrics "
        "(dma_id, ts, metered_consumption_kl, night_flow_kl_h, inflow_kl, "
        "data_quality_flags, generated) VALUES (?, ?, ?, ?, ?, ?, 1)",
        [
            (
                row["dma_id"],
                row["ts"],
                row["metered_consumption_kl"],
                row["night_flow_kl_h"],
                row["inflow_kl"],
                '["ok"]',
            )
            for row in rows
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Extend baseline DMA history by 56 days.")
    parser.add_argument("--db", type=Path, default=DB_PATH)
    parser.add_argument("--samples", type=Path, default=SAMPLES_DIR)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    rows = extend_history(args.db, args.samples, args.output, args.seed)
    print(f"Generated and loaded {len(rows)} DMA metric rows into {args.db}")
    print(f"Wrote extended history to {args.output}")


if __name__ == "__main__":
    main()
