import csv
import json
import sqlite3
from pathlib import Path

import pytest

from app.db import connect
from app.ingest.extend_history import extend_history
from app.ingest.loader import load_baseline_samples
from app.intelligence.fusion import fuse_all, fuse_dma
from app.intelligence.role1_temporal import analyze_all as temporal_all
from app.intelligence.role1_temporal import analyze_dma, analyze_holdout_file
from app.intelligence.role2_hydraulic import analyze_all as hydraulic_all
from app.intelligence.role3_citizen_nlp import analyze_reports
from app.intelligence.role4_ranker import rank_dmas


ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "Data_Pack" / "samples"
SCENARIOS = ROOT / "Data_Pack" / "scenarios"
AS_OF = "2025-12-01T21:00:00Z"


@pytest.fixture(scope="module")
def demo_data(tmp_path_factory):
    root = tmp_path_factory.mktemp("intelligence")
    database = root / "demo.sqlite3"
    load_baseline_samples(database)
    extend_history(database, output_path=root / "extended.csv")
    connection = connect(database)
    try:
        return {
            "metrics": _table(connection, "dma_metrics"),
            "events": _table(connection, "pressure_events"),
            "orders": _table(connection, "work_orders"),
            "reports": _table(connection, "citizen_reports"),
            "sites": _table(connection, "critical_sites"),
            "crews": _table(connection, "crews"),
            "dmas": _table(connection, "dma_master"),
            "dma_ids": {
                row["dma_id"]
                for row in connection.execute("SELECT dma_id FROM dma_master")
            },
        }
    finally:
        connection.close()


def test_baseline_ranking_uses_temporal_hydraulic_and_impact_signals(demo_data):
    temporal = temporal_all(demo_data["metrics"])
    hydraulic = hydraulic_all(
        demo_data["events"],
        demo_data["orders"],
        dma_ids=demo_data["dma_ids"],
        as_of=AS_OF,
    )
    citizen = analyze_reports(
        demo_data["reports"], dma_ids=demo_data["dma_ids"]
    )
    fused = fuse_all(temporal, hydraulic, citizen)
    ranked = rank_dmas(
        fused,
        temporal,
        hydraulic,
        citizen,
        demo_data["sites"],
        demo_data["crews"],
        demo_data["orders"],
        demo_data["dmas"],
        demo_data["reports"],
        as_of="2025-12-01T18:00:00Z",
    )

    gul_temporal = _by_dma(temporal, "DMA-GUL-014")
    gul_hydraulic = _by_dma(hydraulic, "DMA-GUL-014")
    gul_rank = _by_dma(ranked, "DMA-GUL-014")
    assert gul_temporal["nf_uplift_pct"] == pytest.approx(18.1, abs=2.0)
    assert "physical_leak_suspected" in gul_temporal["patterns"]
    assert gul_hydraulic["max_wo_age_days"] >= 13
    assert gul_rank["rank"] <= 2
    assert gul_rank["factors"]["critical_sites"] > 0.5
    assert gul_rank["dispatch_status"] == "dispatchable_tonight (CREW-N1)"


def test_billing_artifact_is_not_scored_as_a_leak(demo_data):
    temporal = analyze_dma(
        "DMA-DHN-003",
        demo_data["metrics"],
        as_of="2025-11-30T00:00:00Z",
    )
    hydraulic = _by_dma(
        hydraulic_all(
            demo_data["events"],
            demo_data["orders"],
            dma_ids=demo_data["dma_ids"],
            as_of=AS_OF,
        ),
        "DMA-DHN-003",
    )
    citizen = _by_dma(
        analyze_reports(demo_data["reports"], dma_ids=demo_data["dma_ids"]),
        "DMA-DHN-003",
    )
    fused = fuse_dma("DMA-DHN-003", temporal, hydraulic, citizen)

    assert "billing_artifact" in temporal["patterns"]
    assert "physical_leak_suspected" not in temporal["patterns"]
    assert fused["policy_action"] == "meter_audit_review"
    assert fused["review_required"]
    assert fused["confidence"] <= 0.5
    assert fused["fusion_risk_score"] <= 0.25


def test_holdout_partial_rows_flag_only_the_positive_control(demo_data):
    results = analyze_holdout_file(
        demo_data["metrics"],
        valid_dma_ids=demo_data["dma_ids"],
    )
    brd = _by_dma(results, "DMA-BRD-005")
    utt = _by_dma(results, "DMA-UTT-011")

    assert "physical_leak_suspected" in brd["patterns"]
    assert "physical_leak_suspected" not in utt["patterns"]
    assert "inflow_kl missing" in brd["evidence"]
    assert brd["confidence"] < 0.7


def test_offline_role_gap_and_kill_switch_fallback(demo_data):
    status_path = (
        SCENARIOS / "scenario_c_stale_pressure" / "pressure_feed_status.json"
    )
    sensor_status = json.loads(status_path.read_text(encoding="utf-8"))
    temporal = temporal_all(demo_data["metrics"])
    hydraulic = hydraulic_all(
        demo_data["events"],
        demo_data["orders"],
        sensor_status,
        dma_ids=demo_data["dma_ids"],
        as_of="2025-12-01T18:00:00Z",
    )
    citizen = analyze_reports(
        demo_data["reports"], dma_ids=demo_data["dma_ids"]
    )
    mdp_hydraulic = _by_dma(hydraulic, "DMA-MDP-007")
    mdp_fusion = fuse_dma(
        "DMA-MDP-007",
        _by_dma(temporal, "DMA-MDP-007"),
        mdp_hydraulic,
        _by_dma(citizen, "DMA-MDP-007"),
    )
    gul_fusion = fuse_dma(
        "DMA-GUL-014",
        _by_dma(temporal, "DMA-GUL-014"),
        _by_dma(hydraulic, "DMA-GUL-014"),
        _by_dma(citizen, "DMA-GUL-014"),
    )
    assert mdp_hydraulic["role_status"] == "unavailable"
    assert mdp_fusion["role_gaps"] == ["hydraulic_offline"]
    assert _by_dma(hydraulic, "DMA-GUL-014")["role_status"] == "degraded"
    assert gul_fusion["rank_frozen"]
    assert gul_fusion["caveats"]

    fallback = rank_dmas(
        critical_sites=demo_data["sites"],
        crews=demo_data["crews"],
        work_orders=demo_data["orders"],
        dma_master=demo_data["dmas"],
        citizen_reports=demo_data["reports"],
        as_of="2025-12-01T18:00:00Z",
        model_service_down=True,
    )
    assert fallback
    assert all(row["fallback_mode"] for row in fallback)
    assert all(row["review_required"] and row["confidence"] <= 0.25 for row in fallback)
    assert all(row["fallback_inputs"] is not None for row in fallback)


def test_report_burst_conflicts_with_flat_dma_metrics(demo_data):
    scenario_dir = SCENARIOS / "scenario_b_report_flood"
    with (scenario_dir / "dma_metrics_overlay.csv").open(
        encoding="utf-8", newline=""
    ) as csv_file:
        overlay = next(csv.DictReader(csv_file))
    with (scenario_dir / "citizen_reports_burst.csv").open(
        encoding="utf-8", newline=""
    ) as csv_file:
        burst_reports = list(csv.DictReader(csv_file))

    temporal = analyze_dma(
        "DMA-DHN-003",
        [*demo_data["metrics"], overlay],
        as_of=overlay["ts"],
    )
    citizen = _by_dma(
        analyze_reports(burst_reports, dma_ids=demo_data["dma_ids"]),
        "DMA-DHN-003",
    )
    hydraulic = _by_dma(
        hydraulic_all(
            demo_data["events"],
            demo_data["orders"],
            dma_ids=demo_data["dma_ids"],
            as_of=overlay["ts"],
        ),
        "DMA-DHN-003",
    )
    fused = fuse_dma("DMA-DHN-003", temporal, hydraulic, citizen)

    assert citizen["raw_report_count"] == 10
    assert citizen["unique_report_count"] == 6
    assert citizen["burst_detected"]
    assert fused["conflict_detected"]
    assert fused["review_required"]
    assert fused["policy_action"] == "verification_first"
    assert fused["confidence"] <= 0.45


def test_combined_scenario_keeps_leak_and_demand_surge_patterns(demo_data):
    scenario_path = (
        SCENARIOS / "scenario_d_combined_stress" / "dma_metrics_overlay.csv"
    )
    with scenario_path.open(encoding="utf-8", newline="") as csv_file:
        overlays = list(csv.DictReader(csv_file))
    result = analyze_dma(
        "DMA-MDP-007",
        [*demo_data["metrics"], *overlays],
        as_of=overlays[-1]["ts"],
    )

    assert "physical_leak_suspected" in result["patterns"]
    assert "heat_demand_surge" in result["patterns"]


def test_landmark_mapping_resolves_dhanmondi_and_flags_mirpur_ambiguity():
    reports = [
        {
            "report_id": "RPT-DHN",
            "ts": "2025-12-01T17:00:00Z",
            "text": "No water",
            "landmark": "Dhanmondi",
            "dma_id_hint": "",
        },
        {
            "report_id": "RPT-MIR",
            "ts": "2025-12-01T17:01:00Z",
            "text": "Low pressure in Mirpur",
            "landmark": "Mirpur",
            "dma_id_hint": "",
        },
    ]
    results = analyze_reports(reports)

    assert _by_dma(results, "DMA-DHN-003")["raw_report_count"] == 1
    unmapped = next(row for row in results if row["dma_id"] is None)
    assert unmapped["resolution_status"] == "unmapped_review"
    assert unmapped["raw_report_count"] == 1


def _table(connection: sqlite3.Connection, table: str) -> list[dict]:
    return [dict(row) for row in connection.execute(f"SELECT * FROM {table}")]


def _by_dma(rows, dma_id):
    return next(row for row in rows if row["dma_id"] == dma_id)
