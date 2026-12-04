import csv
import io
import json
import logging
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel

from app.cases import (
    acknowledge,
    assign,
    close,
    create_case,
    escalate,
    get_case,
    list_cases,
)
from app.db import DB_PATH, connect, initialize_db
from app.intelligence.fusion import fuse_all
from app.intelligence.role1_temporal import analyze_all as temporal_all
from app.intelligence.role2_hydraulic import analyze_all as hydraulic_all
from app.intelligence.role3_citizen_nlp import analyze_reports
from app.intelligence.role4_ranker import DEMO_AS_OF, rank_dmas
from app.scenarios import (
    replay_scenario,
    reset_database,
    seed_initial_cases,
    seed_sensor_status,
)


logging.basicConfig(level=logging.INFO, format="%(message)s")

POLICY_VERSION = "fusion-v1.0"
ROLE_VERSIONS = {
    "R1": "temporal-v1.0",
    "R2": "hydraulic-v1.0",
    "R3": "citizen-nlp-v1.0",
    "R4": "impact-ranker-v1.0",
}
_OPEN_WORK_ORDER_STATUSES = ("open", "assigned", "in_progress", "escalated")


class CaseCreateRequest(BaseModel):
    dma_id: str
    actor: str
    wo_id: str | None = None
    owner: str | None = None
    notes: str | None = None
    priority_rank: int | None = None


class CaseActionRequest(BaseModel):
    actor: str
    owner: str | None = None
    crew_id: str | None = None
    resolution_code: str | None = None
    notes: str | None = None
    closed_at: str | None = None


class FallbackRequest(BaseModel):
    enabled: bool


def create_app(db_path: str | Path = DB_PATH) -> FastAPI:
    application = FastAPI(title="NeuraHack Water Operations API", version=POLICY_VERSION)
    application.state.db_path = Path(db_path)
    application.state.fallback_mode = _env_enabled("MODEL_SERVICE_DOWN")
    application.state.requests_total = 0
    application.state.fusion_decisions_total = 0
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://localhost:3000"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    connection = connect(application.state.db_path)
    try:
        initialize_db(connection)
        has_baseline = connection.execute(
            "SELECT COUNT(*) FROM dma_master"
        ).fetchone()[0]
        has_cases = connection.execute("SELECT COUNT(*) FROM cases").fetchone()[0]
        has_sensor_status = connection.execute(
            "SELECT COUNT(*) FROM sensor_feed_status"
        ).fetchone()[0]
    finally:
        connection.close()
    if not has_baseline:
        reset_database(application.state.db_path)
    else:
        if not has_cases:
            seed_initial_cases(application.state.db_path)
        if not has_sensor_status:
            seed_sensor_status(application.state.db_path)

    @application.middleware("http")
    async def count_requests(request, call_next):
        application.state.requests_total += 1
        return await call_next(request)

    @application.get("/api/queue")
    def get_queue():
        payload = build_queue(
            application.state.db_path,
            model_service_down=application.state.fallback_mode,
        )
        application.state.fusion_decisions_total += payload.pop(
            "_fusion_decisions", 0
        )
        return payload

    @application.get("/api/dmas/{dma_id}")
    def get_dma_details(dma_id: str):
        connection = _open_db(application.state.db_path)
        try:
            dma = connection.execute(
                "SELECT * FROM dma_master WHERE dma_id = ?", (dma_id,)
            ).fetchone()
            if dma is None:
                raise HTTPException(status_code=404, detail="DMA not found")
            metrics = [
                _metric_for_response(dict(row))
                for row in connection.execute(
                    "SELECT * FROM dma_metrics WHERE dma_id = ? "
                    "ORDER BY ts DESC LIMIT 28",
                    (dma_id,),
                )
            ]
            work_orders = [
                dict(row)
                for row in connection.execute(
                    "SELECT * FROM work_orders WHERE dma_id = ? "
                    "AND status IN (?, ?, ?, ?) ORDER BY opened_at DESC",
                    (dma_id, *_OPEN_WORK_ORDER_STATUSES),
                )
            ]
            reports = _table_rows(connection, "citizen_reports")
            gazetteer = _table_rows(connection, "landmark_gazetteer")
            citizen_results = analyze_reports(
                reports,
                gazetteer=gazetteer,
                dma_ids=[row["dma_id"] for row in _table_rows(connection, "dma_master")],
            )
            citizen = next(
                (row for row in citizen_results if row.get("dma_id") == dma_id),
                {
                    "raw_report_count": 0,
                    "unique_report_count": 0,
                    "reports": [],
                },
            )
            critical_sites = [
                dict(row)
                for row in connection.execute(
                    "SELECT * FROM critical_sites WHERE dma_id = ?", (dma_id,)
                )
            ]
            active_case = connection.execute(
                "SELECT * FROM cases WHERE dma_id = ? AND status != 'closed' "
                "ORDER BY created_at DESC LIMIT 1",
                (dma_id,),
            ).fetchone()
            sensor_status = [
                dict(row)
                for row in connection.execute(
                    "SELECT * FROM sensor_feed_status WHERE dma_id = ?", (dma_id,)
                )
            ]
            return {
                "dma": dict(dma),
                "recent_metrics": metrics,
                "open_work_orders": work_orders,
                "citizen_reports": citizen["reports"],
                "raw_report_count": citizen["raw_report_count"],
                "unique_report_count": citizen["unique_report_count"],
                "critical_sites": critical_sites,
                "active_case": dict(active_case) if active_case is not None else None,
                "sensor_feed_status": sensor_status,
            }
        finally:
            connection.close()

    @application.get("/api/cases")
    def get_cases(include_closed: bool = True):
        return {"cases": list_cases(application.state.db_path, include_closed)}

    @application.get("/api/cases/{case_id}/audit/export")
    def export_case_audit(
        case_id: str, format: Literal["json", "csv"] = Query(default="json")
    ):
        try:
            case = get_case(case_id, application.state.db_path)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

        audit_history = case.pop("audit_history")
        if format == "json":
            return {"case": case, "audit_history": audit_history}

        case_fields = (
            "case_id",
            "dma_id",
            "wo_id",
            "status",
            "owner",
            "assigned_crew_id",
            "priority_rank",
            "resolution_code",
            "notes",
            "created_at",
            "updated_at",
            "closed_at",
        )
        audit_fields = (
            "audit_id",
            "actor",
            "action",
            "from_status",
            "to_status",
            "audit_owner",
            "audit_notes",
            "ts",
        )
        output = io.StringIO(newline="")
        writer = csv.DictWriter(
            output,
            fieldnames=(
                *(f"case_{field}" for field in case_fields),
                *audit_fields,
            ),
        )
        writer.writeheader()
        for audit in audit_history or [{}]:
            row = {
                f"case_{field}": case.get(field)
                for field in case_fields
            }
            row.update(
                {
                    "audit_id": audit.get("id"),
                    "actor": audit.get("actor"),
                    "action": audit.get("action"),
                    "from_status": audit.get("from_status"),
                    "to_status": audit.get("to_status"),
                    "audit_owner": audit.get("owner"),
                    "audit_notes": audit.get("notes"),
                    "ts": audit.get("ts"),
                }
            )
            writer.writerow(row)
        return Response(
            content=output.getvalue(),
            media_type="text/csv",
            headers={
                "Content-Disposition": f'attachment; filename="{case_id}-audit.csv"'
            },
        )

    @application.post("/api/cases", status_code=201)
    def post_case(request: CaseCreateRequest):
        try:
            return create_case(
                request.dma_id,
                request.actor,
                wo_id=request.wo_id,
                owner=request.owner,
                notes=request.notes,
                priority_rank=request.priority_rank,
                db_path=application.state.db_path,
            )
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @application.post("/api/cases/{case_id}/{action}")
    def post_case_action(case_id: str, action: str, request: CaseActionRequest):
        try:
            if action == "assign":
                if request.owner is None:
                    raise HTTPException(
                        status_code=422, detail="owner is required for assignment"
                    )
                return assign(
                    case_id,
                    request.owner,
                    request.crew_id,
                    request.actor,
                    request.notes,
                    application.state.db_path,
                )
            if action == "acknowledge":
                return acknowledge(
                    case_id,
                    request.actor,
                    request.notes,
                    application.state.db_path,
                )
            if action == "escalate":
                return escalate(
                    case_id,
                    request.actor,
                    request.notes,
                    application.state.db_path,
                )
            if action == "close":
                if request.resolution_code is None:
                    raise HTTPException(
                        status_code=422, detail="resolution_code is required"
                    )
                return close(
                    case_id,
                    request.actor,
                    request.resolution_code,
                    request.notes,
                    request.closed_at,
                    application.state.db_path,
                )
            raise HTTPException(
                status_code=404,
                detail="Action must be assign, acknowledge, escalate, or close",
            )
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @application.post("/api/scenarios/{scenario_id}/replay")
    def post_scenario_replay(scenario_id: str):
        try:
            result = replay_scenario(
                scenario_id,
                application.state.db_path,
                fallback_mode=application.state.fallback_mode,
            )
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        application.state.fusion_decisions_total += result["fusion_decisions"]
        return result

    @application.post("/api/scenarios/reset")
    def post_scenario_reset():
        result = reset_database(application.state.db_path)
        application.state.fallback_mode = False
        return result

    @application.post("/api/resilience/fallback")
    def post_fallback_toggle(request: FallbackRequest):
        application.state.fallback_mode = request.enabled
        return {"fallback_mode": application.state.fallback_mode}

    @application.get("/api/ingest/quarantine")
    def get_quarantine():
        connection = _open_db(application.state.db_path)
        try:
            rows = [
                dict(row)
                for row in connection.execute(
                    "SELECT id, source_file, row_index, reason, raw_snippet, created_at "
                    "FROM ingest_quarantine ORDER BY id"
                )
            ]
            for row in rows:
                row["raw_snippet"] = json.loads(row["raw_snippet"])
            return {"count": len(rows), "rows": rows}
        finally:
            connection.close()

    @application.get("/health")
    def health():
        try:
            connection = _open_db(application.state.db_path)
        except sqlite3.Error:
            return {
                "status": "error",
                "db_ok": False,
                "global_ingest_status": "down",
                "fallback_mode": application.state.fallback_mode,
                "loaded_dmas": 0,
                "quarantined_rows": 0,
                "policy_version": POLICY_VERSION,
                "role_versions": ROLE_VERSIONS,
            }
        try:
            loaded_dmas = connection.execute(
                "SELECT COUNT(*) FROM dma_master"
            ).fetchone()[0]
            quarantined = connection.execute(
                "SELECT COUNT(*) FROM ingest_quarantine"
            ).fetchone()[0]
            db_ok = connection.execute("PRAGMA quick_check").fetchone()[0] == "ok"
            global_status = _global_ingest_status(connection)
        except sqlite3.Error:
            db_ok = False
            loaded_dmas = 0
            quarantined = 0
            global_status = "down"
        finally:
            connection.close()
        return {
            "status": "ok" if db_ok else "error",
            "db_ok": db_ok,
            "global_ingest_status": global_status,
            "fallback_mode": application.state.fallback_mode,
            "loaded_dmas": loaded_dmas,
            "quarantined_rows": quarantined,
            "policy_version": POLICY_VERSION,
            "role_versions": ROLE_VERSIONS,
        }

    @application.get("/metrics")
    def metrics():
        connection = _open_db(application.state.db_path)
        try:
            ingest_rejected = connection.execute(
                "SELECT COUNT(*) FROM ingest_quarantine"
            ).fetchone()[0]
            case_transitions = connection.execute(
                "SELECT COUNT(*) FROM case_audit_log"
            ).fetchone()[0]
        finally:
            connection.close()
        return {
            "requests_total": application.state.requests_total,
            "ingest_rejected_total": ingest_rejected,
            "fusion_decisions_total": application.state.fusion_decisions_total,
            "case_transitions_total": case_transitions,
            "fallback_active": application.state.fallback_mode,
        }

    return application


def build_queue(
    db_path: str | Path = DB_PATH,
    model_service_down: bool | None = None,
) -> dict[str, Any]:
    connection = _open_db(db_path)
    try:
        metrics = _table_rows(connection, "dma_metrics")
        pressure_events = _table_rows(connection, "pressure_events")
        work_orders = _table_rows(connection, "work_orders")
        citizen_reports = _table_rows(connection, "citizen_reports")
        critical_sites = _table_rows(connection, "critical_sites")
        crews = _table_rows(connection, "crews")
        dmas = _table_rows(connection, "dma_master")
        gazetteer = _table_rows(connection, "landmark_gazetteer")
        sensor_status = _table_rows(connection, "sensor_feed_status")
        global_status = _global_ingest_status(connection)
    finally:
        connection.close()

    dma_ids = [str(row["dma_id"]) for row in dmas]
    as_of = _analysis_time(metrics)
    fallback = (
        _env_enabled("MODEL_SERVICE_DOWN")
        if model_service_down is None
        else model_service_down
    )
    if fallback:
        ranked = rank_dmas(
            critical_sites=critical_sites,
            crews=crews,
            work_orders=work_orders,
            dma_master=dmas,
            citizen_reports=citizen_reports,
            as_of=as_of,
            model_service_down=True,
        )
        temporal_by_dma: dict[str, dict[str, Any]] = {}
        citizen_by_dma: dict[str, dict[str, Any]] = {}
        fusion_by_dma: dict[str, dict[str, Any]] = {}
        fusion_decisions = 0
    else:
        temporal = temporal_all(metrics)
        hydraulic = hydraulic_all(
            pressure_events,
            work_orders,
            sensor_status,
            dma_ids=dma_ids,
            as_of=as_of,
        )
        citizen = analyze_reports(
            citizen_reports,
            gazetteer=gazetteer,
            dma_ids=dma_ids,
        )
        fused = fuse_all(temporal, hydraulic, citizen)
        ranked = rank_dmas(
            fused,
            temporal,
            hydraulic,
            citizen,
            critical_sites,
            crews,
            work_orders,
            dmas,
            citizen_reports,
            as_of=as_of,
            model_service_down=False,
        )
        temporal_by_dma = {row["dma_id"]: row for row in temporal}
        citizen_by_dma = {
            row["dma_id"]: row for row in citizen if row.get("dma_id") is not None
        }
        fusion_by_dma = {row["dma_id"]: row for row in fused}
        fusion_decisions = len(fused)
    dma_metadata = {str(row["dma_id"]): dict(row) for row in dmas}

    queue = []
    for row in ranked:
        dma_id = row["dma_id"]
        temporal_role = temporal_by_dma.get(dma_id, {})
        citizen_role = citizen_by_dma.get(dma_id, {})
        fusion = fusion_by_dma.get(dma_id, {})
        dma = dma_metadata.get(dma_id, {})
        queue.append(
            {
                **row,
                "dma_name": dma.get("name", dma_id),
                "centroid_lat": dma.get("centroid_lat"),
                "centroid_lon": dma.get("centroid_lon"),
                "patterns": list(temporal_role.get("patterns") or []),
                "factor_breakdown": row["factors"],
                "evidence": fusion.get(
                    "evidence",
                    {"fallback": [row["explanation"]]} if fallback else {},
                ),
                "caveats": list(fusion.get("caveats") or []),
                "next_step": row["policy_action"],
                "hydraulic_confidence": (
                    fusion.get("role_confidences", {}).get("hydraulic")
                    if fusion
                    else None
                ),
                "hydraulic_role_status": fusion.get("hydraulic_status"),
                "pressure_feed_status": fusion.get("feed_status"),
                "raw_report_count": citizen_role.get(
                    "raw_report_count", row["raw_report_count"]
                ),
                "unique_report_count": citizen_role.get("unique_report_count"),
                "conflict_detected": bool(fusion.get("conflict_detected")),
                "bangla_alert_summary": _bangla_alert(
                    {**row, "dma_name": dma.get("name", dma_id)},
                    temporal_role,
                    fusion,
                    fallback,
                ),
            }
        )

    return {
        "global_ingest_status": global_status,
        "fallback_mode": fallback,
        "policy_version": POLICY_VERSION,
        "role_versions": ROLE_VERSIONS,
        "queue": queue,
        "_fusion_decisions": fusion_decisions,
    }


def _bangla_alert(
    row: dict[str, Any],
    temporal: dict[str, Any],
    fusion: dict[str, Any],
    fallback: bool,
) -> str:
    dma_name = row.get("dma_name", row["dma_id"])
    if fallback:
        return "স্বয়ংক্রিয় বিশ্লেষণ বন্ধ; কাজের বয়স ও কাঁচা প্রতিবেদনের ভিত্তিতে মানব যাচাই প্রয়োজন।"
    patterns = set(temporal.get("patterns") or [])
    if "billing_artifact" in patterns:
        return f"{dma_name}: মিটার/বিলিং অমিলের সংকেত আছে; যাচাই প্রয়োজন।"
    if fusion.get("conflict_detected"):
        return f"{dma_name}: প্রতিবেদন বেড়েছে, কিন্তু প্রবাহের মেট্রিকে সমর্থন নেই; আগে যাচাই করুন।"
    if row.get("role_gaps"):
        return f"{dma_name}: একটি হাইড্রোলিক সংকেত অনুপলব্ধ; অবশিষ্ট তথ্য দিয়ে সতর্ক যাচাই করুন।"
    if row.get("rank_frozen"):
        caveat = next(
            (
                item
                for item in fusion.get("caveats", [])
                if "last live" in item.lower()
            ),
            "",
        )
        last_live_at = caveat.rsplit("last live ", 1)[-1].rstrip(")") if caveat else "অজানা"
        return f"{dma_name}: চাপের তথ্য বিলম্বিত; শেষ লাইভ পাঠ {last_live_at}, র‌্যাঙ্ক স্থির রাখা হয়েছে।"
    if "physical_leak_suspected" in patterns:
        uplift = temporal.get("nf_uplift_pct")
        if uplift is not None:
            return f"{dma_name}: রাতের প্রবাহ {uplift:+.1f}% বেড়েছে; সন্দেহ যাচাই করুন।"
        return f"{dma_name}: অস্বাভাবিক প্রবাহের সংকেত আছে; যাচাই প্রয়োজন।"
    if "heat_demand_surge" in patterns:
        return f"{dma_name}: ব্যবহার ও প্রবাহ একসঙ্গে বেড়েছে; অস্বাভাবিক ধারা যাচাই করুন।"
    return f"{dma_name}: নতুন অস্বাভাবিক সংকেত নেই; পর্যবেক্ষণ চালান।"


def _metric_for_response(row: dict[str, Any]) -> dict[str, Any]:
    row["data_quality_flags"] = json.loads(row["data_quality_flags"])
    row["generated"] = bool(row["generated"])
    return row


def _analysis_time(metrics: list[dict[str, Any]]) -> str:
    latest = max(
        (str(row["ts"]) for row in metrics),
        default=DEMO_AS_OF.isoformat().replace("+00:00", "Z"),
    )
    demo = DEMO_AS_OF.isoformat(timespec="seconds").replace("+00:00", "Z")
    return max(latest, demo)


def _global_ingest_status(connection: sqlite3.Connection) -> str:
    statuses = [
        row[0]
        for row in connection.execute(
            "SELECT DISTINCT global_ingest_status FROM sensor_feed_status"
        )
    ]
    if "down" in statuses:
        return "down"
    if "degraded" in statuses:
        return "degraded"
    return "ok"


def _table_rows(connection: sqlite3.Connection, table: str) -> list[dict[str, Any]]:
    allowed = {
        "dma_metrics",
        "pressure_events",
        "work_orders",
        "citizen_reports",
        "critical_sites",
        "crews",
        "dma_master",
        "landmark_gazetteer",
        "sensor_feed_status",
    }
    if table not in allowed:
        raise ValueError(f"Unsupported table: {table}")
    return [dict(row) for row in connection.execute(f"SELECT * FROM {table}")]


def _open_db(db_path: str | Path) -> sqlite3.Connection:
    connection = connect(db_path)
    initialize_db(connection)
    return connection


def _env_enabled(name: str) -> bool:
    return os.getenv(name, "").strip().casefold() in {"1", "true", "yes", "on"}


app = create_app()
