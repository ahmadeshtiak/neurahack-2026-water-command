import csv
import json
import logging
import sqlite3
from pathlib import Path
from typing import Any

from app.db import DB_PATH, connect, initialize_db
from app.ingest.validator import redact_raw_row, validate_row


PROJECT_ROOT = Path(__file__).resolve().parents[2]
SAMPLES_DIR = PROJECT_ROOT / "Data_Pack" / "samples"
logger = logging.getLogger("app.ingest")

BASELINE_FILES = (
    ("dma_master", "dma_master"),
    ("critical_sites", "critical_sites"),
    ("crews", "crews"),
    ("landmark_gazetteer", "landmark_gazetteer"),
    ("dma_metrics", "dma_metrics"),
    ("citizen_reports", "citizen_reports"),
    ("work_orders", "work_orders"),
    ("pressure_events", "pressure_events"),
)


def load_baseline_samples(
    db_path: str | Path = DB_PATH, samples_dir: str | Path = SAMPLES_DIR
) -> dict[str, int]:
    connection = connect(db_path)
    try:
        initialize_db(connection)
        dma_ids = _load_table(connection, Path(samples_dir) / "dma_master.csv", "dma_master")
        counts = {"dma_master": dma_ids}
        valid_dma_ids = {
            row["dma_id"]
            for row in connection.execute("SELECT dma_id FROM dma_master")
        }

        for filename, schema_name in BASELINE_FILES[1:]:
            counts[filename] = _load_table(
                connection,
                Path(samples_dir) / f"{filename}.csv",
                schema_name,
                valid_dma_ids,
            )
        return counts
    finally:
        connection.close()


def run_invalid_ingest_test(
    db_path: str | Path = DB_PATH, samples_dir: str | Path = SAMPLES_DIR
) -> dict[str, Any]:
    connection = connect(db_path)
    try:
        initialize_db(connection)
        if connection.execute("SELECT COUNT(*) FROM dma_master").fetchone()[0] == 0:
            _load_table(connection, Path(samples_dir) / "dma_master.csv", "dma_master")
        valid_dma_ids = {
            row["dma_id"]
            for row in connection.execute("SELECT dma_id FROM dma_master")
        }
        metric_count_before = connection.execute(
            "SELECT COUNT(*) FROM dma_metrics"
        ).fetchone()[0]
        quarantine_id_before = connection.execute(
            "SELECT COALESCE(MAX(id), 0) FROM ingest_quarantine"
        ).fetchone()[0]
        inserted = _load_table(
            connection,
            Path(samples_dir) / "invalid_ingest.csv",
            "dma_metrics",
            valid_dma_ids,
        )
        metric_count = connection.execute(
            "SELECT COUNT(*) FROM dma_metrics"
        ).fetchone()[0]
        quarantine_rows = connection.execute(
            "SELECT row_index, reason FROM ingest_quarantine WHERE id > ? "
            "AND source_file = 'invalid_ingest.csv' ORDER BY row_index",
            (quarantine_id_before,),
        ).fetchall()
        expected_reasons = {
            1: "value below minimum",
            2: "invalid timestamp",
            3: "unknown dma_id",
            4: "invalid data quality flag",
            5: "invalid number type",
            6: "missing required field: dma_id",
        }
        actual_reasons = {row["row_index"]: row["reason"] for row in quarantine_rows}
        if (
            inserted != 0
            or metric_count != metric_count_before
            or actual_reasons != expected_reasons
            or len(set(actual_reasons.values())) != 6
        ):
            raise AssertionError(
                "Invalid ingest acceptance failed: "
                f"inserted={inserted}, metrics={metric_count}, reasons={actual_reasons}"
            )
        return {
            "accepted": inserted,
            "rejected": len(quarantine_rows),
            "metric_count": metric_count,
            "metrics_added": metric_count - metric_count_before,
            "reasons": actual_reasons,
        }
    finally:
        connection.close()


def _load_table(
    connection: sqlite3.Connection,
    csv_path: Path,
    schema_name: str,
    valid_dma_ids: set[str] | None = None,
) -> int:
    inserted = 0
    with csv_path.open(encoding="utf-8-sig", newline="") as csv_file:
        reader = csv.DictReader(csv_file)
        if reader.fieldnames is None:
            raise ValueError(f"CSV has no header: {csv_path}")
        for row_index, raw_row in enumerate(reader, start=1):
            result = validate_row(raw_row, schema_name, valid_dma_ids)
            if not result.valid:
                _quarantine(connection, csv_path.name, row_index, result.reason or "", raw_row)
                continue

            record = result.record
            if record is None:
                raise RuntimeError("Validated row is missing its normalized record")
            for warning in result.warnings:
                _log_event(
                    logging.WARNING,
                    {
                        "event": "ingest.anomaly",
                        "source_file": csv_path.name,
                        "row_index": row_index,
                        "anomaly": warning,
                    },
                )
            _insert_record(connection, schema_name, record)
            if "ground_truth_tag" in reader.fieldnames:
                connection.execute(
                    "INSERT OR REPLACE INTO ground_truth_validation "
                    "(source_file, row_index, dma_id, ts, ground_truth_tag) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (
                        csv_path.name,
                        row_index,
                        record.get("dma_id"),
                        record.get("ts"),
                        result.ground_truth_tag,
                    ),
                )
            inserted += 1
    connection.commit()
    return inserted


def ingest_csv(
    connection: sqlite3.Connection,
    csv_path: str | Path,
    schema_name: str,
    valid_dma_ids: set[str] | None = None,
) -> int:
    return _load_table(connection, Path(csv_path), schema_name, valid_dma_ids)


def _insert_record(
    connection: sqlite3.Connection, table: str, record: dict[str, Any]
) -> None:
    if table == "dma_metrics":
        record = {**record, "generated": False}
    columns = list(record)
    values = [
        json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else value
        for value in (record[column] for column in columns)
    ]
    placeholders = ", ".join("?" for _ in columns)
    column_sql = ", ".join(columns)
    connection.execute(
        f"INSERT OR REPLACE INTO {table} ({column_sql}) VALUES ({placeholders})",
        values,
    )


def _quarantine(
    connection: sqlite3.Connection,
    source_file: str,
    row_index: int,
    reason: str,
    raw_row: dict[str, Any],
) -> None:
    connection.execute(
        "INSERT INTO ingest_quarantine "
        "(source_file, row_index, reason, raw_snippet) VALUES (?, ?, ?, ?)",
        (source_file, row_index, reason, redact_raw_row(raw_row)),
    )
    _log_event(
        logging.WARNING,
        {
            "event": "ingest.rejected",
            "source_file": source_file,
            "row_index": row_index,
            "reason": reason,
        },
    )


def _log_event(level: int, event: dict[str, Any]) -> None:
    logger.log(level, "%s", json.dumps(event, ensure_ascii=False, sort_keys=True))
