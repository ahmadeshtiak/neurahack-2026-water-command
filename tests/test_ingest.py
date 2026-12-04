import csv
import json
import sqlite3

from app.db import connect
from app.ingest.extend_history import extend_history
from app.ingest.loader import load_baseline_samples, run_invalid_ingest_test
from app.ingest.validator import validate_holdout_row, validate_row


def test_optional_inflow_accepts_missing_and_empty_values():
    valid_dma_ids = {"DMA-BRD-005"}
    row = {
        "dma_id": "DMA-BRD-005",
        "ts": "2025-12-02T00:00:00Z",
        "metered_consumption_kl": "378.0",
        "night_flow_kl_h": "14.2",
        "data_quality_flags": "ok",
    }

    for candidate in (row, {**row, "inflow_kl": ""}):
        result = validate_row(candidate, "dma_metrics", valid_dma_ids)
        assert result.valid
        assert result.record is not None and "inflow_kl" not in result.record


def test_actual_holdout_rows_validate_without_using_ground_truth():
    from pathlib import Path

    holdout_path = Path(__file__).resolve().parents[1] / "Data_Pack/samples/holdout_injection.csv"
    with holdout_path.open(encoding="utf-8", newline="") as csv_file:
        rows = list(csv.DictReader(csv_file))
    result = validate_holdout_row(rows[0], {"DMA-BRD-005"})

    assert result.valid
    assert result.record == {
        "dma_id": "DMA-BRD-005",
        "ts": "2025-12-02T00:00:00Z",
        "night_flow_kl_h": 14.2,
    }
    assert result.ground_truth_tag == "physical_leak_onset"


def test_baseline_samples_load_into_sqlite(tmp_path):
    database = tmp_path / "baseline.sqlite3"
    counts = load_baseline_samples(database)

    assert counts == {
        "dma_master": 8,
        "critical_sites": 5,
        "crews": 5,
        "landmark_gazetteer": 8,
        "dma_metrics": 17,
        "citizen_reports": 5,
        "work_orders": 4,
        "pressure_events": 3,
    }

    connection = connect(database)
    try:
        for table, expected_count in counts.items():
            assert connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == expected_count
        assert connection.execute(
            "SELECT assignee_role FROM work_orders WHERE wo_id = 'WO-9100'"
        ).fetchone()[0] is None
        assert connection.execute(
            "SELECT assignee_role FROM work_orders WHERE wo_id = 'WO-9155'"
        ).fetchone()[0] is None
        flags = connection.execute(
            "SELECT data_quality_flags FROM dma_metrics WHERE dma_id = 'DMA-DHN-003' "
            "AND ts = '2025-11-30T00:00:00Z'"
        ).fetchone()[0]
        assert json.loads(flags) == ["billing_batch"]
        assert "ground_truth_tag" not in {
            row["name"] for row in connection.execute("PRAGMA table_info(dma_metrics)")
        }
        assert connection.execute(
            "SELECT COUNT(*) FROM ground_truth_validation"
        ).fetchone()[0] == 17
    finally:
        connection.close()


def test_invalid_ingest_quarantines_all_six_rows(tmp_path):
    database = tmp_path / "invalid.sqlite3"
    result = run_invalid_ingest_test(database)

    assert result["accepted"] == 0
    assert result["metrics_added"] == 0
    assert result["rejected"] == 6
    assert len(set(result["reasons"].values())) == 6
    assert result["reasons"][2] == "invalid timestamp"
    assert result["reasons"][3] == "unknown dma_id"
    connection = connect(database)
    try:
        assert connection.execute(
            "SELECT COUNT(*) FROM ingest_quarantine"
        ).fetchone()[0] == 6
        assert connection.execute(
            "SELECT COUNT(*) FROM dma_metrics"
        ).fetchone()[0] == 0
    finally:
        connection.close()


def test_history_extension_creates_56_reproducible_rows_per_dma(tmp_path):
    database = tmp_path / "extended.sqlite3"
    output = tmp_path / "extended_dma_metrics.csv"
    load_baseline_samples(database)

    generated = extend_history(database, output_path=output)
    assert len(generated) == 8 * 56
    assert extend_history(database, output_path=output) == generated

    with output.open(encoding="utf-8", newline="") as csv_file:
        csv_rows = list(csv.DictReader(csv_file))
    assert len(csv_rows) == len(generated)
    assert all(row["generated"] == "true" for row in csv_rows)

    connection = connect(database)
    try:
        history = connection.execute(
            "SELECT dma_id, COUNT(*) AS days, SUM(generated) AS generated_days "
            "FROM dma_metrics GROUP BY dma_id"
        ).fetchall()
        assert len(history) == 8
        assert all(row["days"] >= 56 and row["generated_days"] == 56 for row in history)
        assert connection.execute(
            "SELECT COUNT(*) FROM dma_metrics WHERE generated = 0"
        ).fetchone()[0] == 17
        assert connection.execute(
            "SELECT COUNT(*) FROM dma_metrics WHERE generated = 1 "
            "AND (inflow_kl <= metered_consumption_kl "
            "OR night_flow_kl_h >= inflow_kl / 24)"
        ).fetchone()[0] == 0
    finally:
        connection.close()
