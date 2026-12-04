import csv
import io
import json
import logging
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.db import connect
from app.main import create_app


@pytest.fixture
def api_client(tmp_path):
    application = create_app(tmp_path / "api.sqlite3")
    with TestClient(application) as client:
        yield client


def test_reset_and_all_five_scenario_replays(api_client):
    for scenario_id in "ABCDE":
        reset = api_client.post("/api/scenarios/reset")
        assert reset.status_code == 200
        assert reset.json()["invalid_rows_quarantined"] == 6

        response = api_client.post(f"/api/scenarios/{scenario_id}/replay")
        assert response.status_code == 200, response.text
        result = response.json()

        if scenario_id == "A":
            jatrabari = result["details"]["dma"]
            assert "billing_artifact" in jatrabari["patterns"]
            assert "physical_leak_suspected" not in jatrabari["patterns"]
            assert jatrabari["rank"] > 1
        elif scenario_id == "B":
            dhanmondi = result["details"]["dma"]
            assert result["details"]["raw_report_count"] == 10
            assert result["details"]["unique_report_count"] == 6
            assert dhanmondi["conflict_detected"]
            assert dhanmondi["policy_action"] == "verification_first"
            assert dhanmondi["review_required"]
            assert dhanmondi["hydraulic_confidence"] <= 0.6
        elif scenario_id == "C":
            assert result["global_ingest_status"] == "degraded"
            dmas = result["details"]["dmas"]
            gul = dmas["DMA-GUL-014"]
            mdp = dmas["DMA-MDP-007"]
            dhn = dmas["DMA-DHN-003"]
            assert gul["pressure_feed_status"] == "stale"
            assert gul["rank_frozen"]
            assert any("14:32:00Z" in item for item in gul["caveats"])
            assert mdp["pressure_feed_status"] == "offline"
            assert mdp["role_gaps"] == ["hydraulic_offline"]
            assert dhn["pressure_feed_status"] == "live"
            assert dhn["confidence"] > gul["confidence"]
            connection = connect(api_client.app.state.db_path)
            try:
                observation = connection.execute(
                    "SELECT ts, night_flow_kl_h FROM dma_metrics "
                    "WHERE dma_id = 'DMA-GUL-014' AND generated = 0 "
                    "ORDER BY ts DESC LIMIT 1"
                ).fetchone()
                assert observation["ts"] == "2025-12-01T00:00:00Z"
                assert observation["night_flow_kl_h"] == 21.5
            finally:
                connection.close()
        elif scenario_id == "D":
            patterns = set(result["details"]["dma"]["patterns"])
            assert {"physical_leak_suspected", "heat_demand_surge"} <= patterns
        else:
            case = result["details"]["case"]
            assert case["status"] == "closed"
            assert case["owner"] == "crew_lead_night"
            assert case["closed_at"] == "2025-12-01T20:15:00Z"
            assert case["resolution_code"] == "leak_repaired"
            gul_before = next(
                row for row in result["before_queue"] if row["dma_id"] == "DMA-GUL-014"
            )
            gul_after = result["details"]["dma"]
            assert gul_after["rank"] > gul_before["rank"]
            connection = connect(api_client.app.state.db_path)
            try:
                work_order = connection.execute(
                    "SELECT assignee_role FROM work_orders WHERE wo_id = 'WO-8831'"
                ).fetchone()
                audit = connection.execute(
                    "SELECT action, owner, notes FROM case_audit_log "
                    "WHERE case_id = 'CASE-WO-8831' ORDER BY id"
                ).fetchall()
                assert work_order["assignee_role"] == "crew_lead_night"
                assert audit[-1]["action"] == "closed"
                assert audit[-1]["owner"] == "crew_lead_night"
                assert audit[-1]["notes"] == "Acoustic survey confirmed joint leak; clamped."
            finally:
                connection.close()


def test_case_workflow_appends_immutable_audit_and_preserves_owner(api_client):
    api_client.post("/api/scenarios/reset")
    created = api_client.post(
        "/api/cases",
        json={"dma_id": "DMA-MOT-012", "actor": "operator-a"},
    )
    assert created.status_code == 201
    case = created.json()
    assert case["status"] == "open"
    assert case["owner"] is None
    assert case["assigned_crew_id"] is None

    assigned = api_client.post(
        f"/api/cases/{case['case_id']}/assign",
        json={
            "owner": "operator-b",
            "crew_id": "CREW-N1",
            "actor": "operator-a",
            "notes": "Assign for verification",
        },
    )
    acknowledged = api_client.post(
        f"/api/cases/{case['case_id']}/acknowledge",
        json={"actor": "operator-b", "notes": "Acknowledged"},
    )
    closed = api_client.post(
        f"/api/cases/{case['case_id']}/close",
        json={
            "actor": "operator-b",
            "resolution_code": "verified",
            "notes": "Work completed",
        },
    )
    assert assigned.status_code == acknowledged.status_code == closed.status_code == 200
    result = closed.json()
    assert result["status"] == "closed"
    assert result["owner"] == "operator-b"
    assert [row["action"] for row in result["audit_history"]] == [
        "created",
        "assigned",
        "acknowledged",
        "closed",
    ]

    connection = connect(api_client.app.state.db_path)
    try:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "UPDATE case_audit_log SET notes = 'changed' WHERE case_id = ?",
                (case["case_id"],),
            )
    finally:
        connection.close()


def test_fallback_health_metrics_quarantine_and_safe_queue_wording(api_client):
    api_client.post("/api/scenarios/reset")
    toggled = api_client.post(
        "/api/resilience/fallback", json={"enabled": True}
    )
    assert toggled.status_code == 200
    queue_response = api_client.get("/api/queue")
    assert queue_response.status_code == 200
    queue = queue_response.json()
    assert queue["fallback_mode"]
    assert all(row["fallback_mode"] and row["review_required"] for row in queue["queue"])

    health = api_client.get("/health")
    metrics = api_client.get("/metrics")
    quarantine = api_client.get("/api/ingest/quarantine")
    assert health.status_code == metrics.status_code == quarantine.status_code == 200
    assert health.json()["db_ok"]
    assert health.json()["loaded_dmas"] == 8
    assert health.json()["quarantined_rows"] == 6
    assert quarantine.json()["count"] == 6
    assert metrics.json()["ingest_rejected_total"] == 6
    assert metrics.json()["fallback_active"]

    api_client.post("/api/resilience/fallback", json={"enabled": False})
    normal_queue = api_client.get("/api/queue").json()
    assert not normal_queue["fallback_mode"]
    normal_metrics = api_client.get("/metrics").json()
    assert normal_metrics["fusion_decisions_total"] >= 8
    assert normal_metrics["case_transitions_total"] >= 3
    assert not normal_metrics["fallback_active"]
    encoded_queue = json.dumps(normal_queue, ensure_ascii=False).casefold()
    for banned in ("theft", "fraud", "illegal use proven", "confirmed leak"):
        assert banned not in encoded_queue


def test_queue_and_dma_detail_endpoints_return_operator_data(api_client):
    queue = api_client.get("/api/queue")
    assert queue.status_code == 200
    assert queue.json()["policy_version"]
    assert queue.json()["queue"]
    queue_by_dma = {
        row["dma_id"]: row for row in queue.json()["queue"]
    }
    assert len(queue_by_dma) == 8
    assert queue_by_dma["DMA-GUL-014"]["centroid_lat"] == pytest.approx(23.7563)
    assert queue_by_dma["DMA-GUL-014"]["centroid_lon"] == pytest.approx(90.3689)
    assert all(
        row["centroid_lat"] is not None and row["centroid_lon"] is not None
        for row in queue_by_dma.values()
    )

    details = api_client.get("/api/dmas/DMA-GUL-014")
    assert details.status_code == 200
    payload = details.json()
    assert payload["recent_metrics"]
    assert payload["open_work_orders"]
    assert payload["citizen_reports"]
    assert payload["critical_sites"]
    assert payload["active_case"]["owner"] == "crew_lead_night"

    cases = api_client.get("/api/cases")
    assert cases.status_code == 200
    assert any(case["case_id"] == "CASE-WO-8831" for case in cases.json()["cases"])


def test_case_audit_export_supports_json_and_csv(api_client):
    api_client.post("/api/scenarios/reset")

    json_export = api_client.get(
        "/api/cases/CASE-WO-8831/audit/export?format=json"
    )
    assert json_export.status_code == 200
    json_payload = json_export.json()
    assert json_payload["case"]["case_id"] == "CASE-WO-8831"
    assert json_payload["case"]["owner"] == "crew_lead_night"
    assert [row["action"] for row in json_payload["audit_history"]] == ["created"]

    csv_export = api_client.get(
        "/api/cases/CASE-WO-8831/audit/export?format=csv"
    )
    assert csv_export.status_code == 200
    assert csv_export.headers["content-type"].startswith("text/csv")
    assert "attachment;" in csv_export.headers["content-disposition"]
    row = next(csv.DictReader(io.StringIO(csv_export.text)))
    assert row["case_case_id"] == "CASE-WO-8831"
    assert row["case_owner"] == "crew_lead_night"
    assert row["action"] == "created"

    missing = api_client.get("/api/cases/CASE-MISSING/audit/export")
    assert missing.status_code == 404


def test_policy_versions_and_frontend_cors_origins(api_client):
    queue = api_client.get("/api/queue").json()
    health = api_client.get("/health").json()
    expected_roles = {
        "R1": "temporal-v1.0",
        "R2": "hydraulic-v1.0",
        "R3": "citizen-nlp-v1.0",
        "R4": "impact-ranker-v1.0",
    }
    assert queue["policy_version"] == "fusion-v1.0"
    assert queue["role_versions"] == expected_roles
    assert health["policy_version"] == "fusion-v1.0"
    assert health["role_versions"] == expected_roles

    for origin in ("http://localhost:5173", "http://localhost:3000"):
        response = api_client.options(
            "/api/queue",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "GET",
            },
        )
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == origin


def test_offline_hydraulic_role_emits_structured_role_gap(api_client, caplog):
    api_client.post("/api/scenarios/reset")
    with caplog.at_level(
        logging.INFO, logger="app.intelligence.role2_hydraulic"
    ):
        response = api_client.post("/api/scenarios/C/replay")

    assert response.status_code == 200
    gap_events = [
        json.loads(record.getMessage())
        for record in caplog.records
        if record.name == "app.intelligence.role2_hydraulic"
        and json.loads(record.getMessage()).get("event") == "role.gap"
    ]
    assert any(
        event["dma_id"] == "DMA-MDP-007"
        and event["role_gap"] == "hydraulic_offline"
        for event in gap_events
    )
