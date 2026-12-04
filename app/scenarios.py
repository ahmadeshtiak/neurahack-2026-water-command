import csv
import json
import sqlite3
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from app.cases import merge_work_order_update, seed_initial_cases
from app.db import DB_PATH, connect, initialize_db
from app.ingest.extend_history import DEFAULT_OUTPUT, extend_history
from app.ingest.loader import (
    SAMPLES_DIR,
    ingest_csv,
    load_baseline_samples,
    run_invalid_ingest_test,
)
from app.ingest.validator import SCHEMAS_DIR


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCENARIOS_DIR = PROJECT_ROOT / "Data_Pack" / "scenarios"
_SCENARIO_DIRS = {
    "A": "scenario_a_billing_spike",
    "B": "scenario_b_report_flood",
    "C": "scenario_c_stale_pressure",
    "D": "scenario_d_combined_stress",
    "E": "scenario_e_case_closure",
}
_RESET_TABLES = (
    "case_audit_log",
    "cases",
    "sensor_feed_status",
    "ground_truth_validation",
    "ingest_quarantine",
    "pressure_events",
    "work_orders",
    "citizen_reports",
    "dma_metrics",
    "landmark_gazetteer",
    "crews",
    "critical_sites",
    "dma_master",
)


def reset_database(
    db_path: str | Path = DB_PATH,
    samples_dir: str | Path = SAMPLES_DIR,
    extended_output: str | Path | None = None,
) -> dict[str, Any]:
    database_path = Path(db_path)
    connection = connect(database_path)
    try:
        initialize_db(connection)
        connection.executescript(
            "DROP TRIGGER IF EXISTS case_audit_log_immutable_update;"
            "DROP TRIGGER IF EXISTS case_audit_log_immutable_delete;"
        )
        with connection:
            for table in _RESET_TABLES:
                connection.execute(f"DELETE FROM {table}")
            connection.execute(
                "DELETE FROM sqlite_sequence "
                "WHERE name IN ('ingest_quarantine', 'ground_truth_validation', 'case_audit_log')"
            )
    finally:
        connection.close()

    baseline_counts = load_baseline_samples(database_path, samples_dir)
    invalid_result = run_invalid_ingest_test(database_path, samples_dir)
    if extended_output is None:
        output_path = (
            DEFAULT_OUTPUT
            if database_path.resolve() == DB_PATH.resolve()
            else database_path.parent / "Data_Pack_extension" / "extended_dma_metrics.csv"
        )
    else:
        output_path = Path(extended_output)
    generated_rows = extend_history(
        database_path,
        samples_dir,
        output_path,
    )
    case_count = seed_initial_cases(database_path)
    seed_sensor_status(database_path)
    return {
        "baseline_counts": baseline_counts,
        "invalid_rows_quarantined": invalid_result["rejected"],
        "generated_metric_rows": len(generated_rows),
        "seeded_cases": case_count,
        "database": str(database_path),
    }


def replay_scenario(
    scenario_id: str,
    db_path: str | Path = DB_PATH,
    fallback_mode: bool | None = None,
) -> dict[str, Any]:
    scenario_key = str(scenario_id).upper()
    if scenario_key not in _SCENARIO_DIRS:
        raise ValueError(f"Unknown scenario '{scenario_id}'; choose A, B, C, D, or E")
    connection = connect(db_path)
    try:
        initialize_db(connection)
        if connection.execute("SELECT COUNT(*) FROM dma_master").fetchone()[0] == 0:
            raise ValueError("Database is empty; run reset before replaying a scenario")
    finally:
        connection.close()

    from app.main import build_queue

    before_payload = build_queue(db_path, model_service_down=fallback_mode)
    before_queue = before_payload["queue"]
    _apply_scenario(scenario_key, db_path)
    after_payload = build_queue(db_path, model_service_down=fallback_mode)
    after_queue = after_payload["queue"]
    return {
        "scenario": scenario_key,
        "fusion_decisions": before_payload["_fusion_decisions"]
        + after_payload["_fusion_decisions"],
        "global_ingest_status": after_payload["global_ingest_status"],
        "before_queue": [_queue_summary(row) for row in before_queue],
        "after_queue": [_queue_summary(row) for row in after_queue],
        "details": _scenario_details(scenario_key, after_payload, db_path),
    }


def _apply_scenario(scenario_id: str, db_path: str | Path) -> None:
    directory = SCENARIOS_DIR / _SCENARIO_DIRS[scenario_id]
    connection = connect(db_path)
    try:
        dma_ids = {
            row["dma_id"]
            for row in connection.execute("SELECT dma_id FROM dma_master")
        }
        if scenario_id == "A":
            ingest_csv(
                connection,
                directory / "dma_metrics_overlay.csv",
                "dma_metrics",
                dma_ids,
            )
        elif scenario_id == "B":
            ingest_csv(
                connection,
                directory / "dma_metrics_overlay.csv",
                "dma_metrics",
                dma_ids,
            )
            ingest_csv(
                connection,
                directory / "citizen_reports_burst.csv",
                "citizen_reports",
                dma_ids,
            )
        elif scenario_id == "C":
            _apply_pressure_feed_status(connection, directory)
        elif scenario_id == "D":
            ingest_csv(
                connection,
                directory / "dma_metrics_overlay.csv",
                "dma_metrics",
                dma_ids,
            )
        elif scenario_id == "E":
            update_path = directory / "work_order_update.json"
            update = json.loads(update_path.read_text(encoding="utf-8"))
            merge_work_order_update(update, actor="scenario:E", db_path=db_path)
            ingest_csv(
                connection,
                directory / "dma_metrics_normalize.csv",
                "dma_metrics",
                dma_ids,
            )
    finally:
        connection.close()


def _apply_pressure_feed_status(
    connection: sqlite3.Connection, scenario_dir: Path
) -> None:
    status_path = scenario_dir / "pressure_feed_status.json"
    status = json.loads(status_path.read_text(encoding="utf-8"))
    schema_path = SCHEMAS_DIR / "pressure_feed_status.schema.json"
    with schema_path.open(encoding="utf-8") as schema_file:
        schema = json.load(schema_file)
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    error = next(iter(validator.iter_errors(status)), None)
    if error is not None:
        raise ValueError(f"Invalid pressure-feed status: {error.message}")

    overlay_ts = {row["dma_id"]: row["ts"] for row in status["dma_metric_overlay"]}
    with connection:
        for sensor in status["sensors"]:
            connection.execute(
                "INSERT INTO sensor_feed_status "
                "(dma_id, sensor_id, feed_status, last_live_at, overlay_ts, "
                "global_ingest_status) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(dma_id, sensor_id) DO UPDATE SET "
                "feed_status = excluded.feed_status, "
                "last_live_at = excluded.last_live_at, "
                "overlay_ts = excluded.overlay_ts, "
                "global_ingest_status = excluded.global_ingest_status",
                (
                    sensor["dma_id"],
                    sensor["sensor_id"],
                    sensor["feed_status"],
                    sensor["last_live_at"],
                    overlay_ts.get(sensor["dma_id"]),
                    status["global_ingest_status"],
                ),
            )
        for overlay in status["dma_metric_overlay"]:
            latest = connection.execute(
                "SELECT ts, data_quality_flags FROM dma_metrics "
                "WHERE dma_id = ? AND generated = 0 ORDER BY ts DESC LIMIT 1",
                (overlay["dma_id"],),
            ).fetchone()
            if latest is None:
                raise ValueError(
                    f"No observed metrics available for {overlay['dma_id']}"
                )
            flags = json.loads(latest["data_quality_flags"])
            merged_flags = list(dict.fromkeys([*flags, *overlay["data_quality_flags"]]))
            connection.execute(
                "UPDATE dma_metrics SET data_quality_flags = ? "
                "WHERE dma_id = ? AND ts = ?",
                (
                    json.dumps(merged_flags, ensure_ascii=False),
                    overlay["dma_id"],
                    latest["ts"],
                ),
            )


def seed_sensor_status(db_path: str | Path = DB_PATH) -> None:
    connection = connect(db_path)
    try:
        events = connection.execute(
            "SELECT dma_id, sensor_id, ts_start, feed_status FROM pressure_events "
            "WHERE sensor_id IS NOT NULL"
        ).fetchall()
        for event in events:
            connection.execute(
                "INSERT OR REPLACE INTO sensor_feed_status "
                "(dma_id, sensor_id, feed_status, last_live_at, overlay_ts, "
                "global_ingest_status) VALUES (?, ?, ?, ?, NULL, 'ok')",
                (
                    event["dma_id"],
                    event["sensor_id"],
                    event["feed_status"],
                    event["ts_start"],
                ),
            )
    finally:
        connection.close()


def _scenario_details(
    scenario_id: str, queue_payload: dict[str, Any], db_path: str | Path
) -> dict[str, Any]:
    queue_by_dma = {row["dma_id"]: row for row in queue_payload["queue"]}
    if scenario_id == "A":
        return {
            "dma": queue_by_dma["DMA-JTR-002"],
        }
    if scenario_id == "B":
        dma = queue_by_dma["DMA-DHN-003"]
        return {
            "dma": dma,
            "raw_report_count": dma["raw_report_count"],
            "unique_report_count": dma["unique_report_count"],
            "conflict_detected": dma["conflict_detected"],
        }
    if scenario_id == "C":
        return {
            "global_ingest_status": queue_payload["global_ingest_status"],
            "dmas": {
                dma_id: queue_by_dma[dma_id]
                for dma_id in ("DMA-GUL-014", "DMA-MDP-007", "DMA-DHN-003")
            },
        }
    if scenario_id == "D":
        return {"dma": queue_by_dma["DMA-MDP-007"]}
    if scenario_id == "E":
        connection = connect(db_path)
        try:
            case = connection.execute(
                "SELECT * FROM cases WHERE wo_id = 'WO-8831'"
            ).fetchone()
        finally:
            connection.close()
        return {
            "dma": queue_by_dma["DMA-GUL-014"],
            "case": dict(case) if case is not None else None,
        }
    raise ValueError(f"Unknown scenario '{scenario_id}'")


def _queue_summary(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "rank": row["rank"],
        "dma_id": row["dma_id"],
        "confidence": row["confidence"],
        "patterns": row["patterns"],
        "policy_action": row["next_step"],
        "review_required": row["review_required"],
    }
