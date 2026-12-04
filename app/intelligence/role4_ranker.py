import os
from datetime import datetime, timezone
from math import asin, cos, radians, sin, sqrt
from typing import Any, Iterable, Mapping


DEMO_AS_OF = datetime.fromisoformat("2025-12-01T18:00:00+00:00")
_OPEN_STATUSES = {"open", "assigned", "in_progress", "escalated"}
_ACTION_SKILL = {
    "suspected_leak": "acoustic_survey",
    "verification_first": "acoustic_survey",
    "pressure_survey": "pressure_survey",
    "meter_audit_review": "meter_audit",
}


def rank_dmas(
    fusion_results: Iterable[Mapping[str, Any]] = (),
    temporal_results: Iterable[Mapping[str, Any]] = (),
    hydraulic_results: Iterable[Mapping[str, Any]] = (),
    citizen_results: Iterable[Mapping[str, Any]] = (),
    critical_sites: Iterable[Mapping[str, Any]] = (),
    crews: Iterable[Mapping[str, Any]] = (),
    work_orders: Iterable[Mapping[str, Any]] = (),
    dma_master: Iterable[Mapping[str, Any]] = (),
    citizen_reports: Iterable[Mapping[str, Any]] = (),
    as_of: str | datetime | None = None,
    model_service_down: bool | None = None,
) -> list[dict[str, Any]]:
    fusions = {str(row["dma_id"]): dict(row) for row in fusion_results}
    temporal = {str(row["dma_id"]): dict(row) for row in temporal_results}
    hydraulic = {str(row["dma_id"]): dict(row) for row in hydraulic_results}
    citizen = {str(row["dma_id"]): dict(row) for row in citizen_results if row.get("dma_id")}
    sites = [dict(row) for row in critical_sites]
    crew_rows = [dict(row) for row in crews]
    orders = [dict(row) for row in work_orders]
    dmas = [dict(row) for row in dma_master]
    raw_reports = [dict(row) for row in citizen_reports]
    now = _parse_datetime(as_of) if as_of is not None else DEMO_AS_OF
    fallback = (
        _env_enabled("MODEL_SERVICE_DOWN")
        if model_service_down is None
        else model_service_down
    )
    dma_ids = set(fusions) | {str(row["dma_id"]) for row in dmas if row.get("dma_id")}
    dma_ids.update(str(row["dma_id"]) for row in orders if row.get("dma_id"))
    dma_ids.update(str(row["dma_id"]) for row in raw_reports if row.get("dma_id"))
    if not dma_ids:
        dma_ids = set(temporal) | set(hydraulic) | set(citizen)

    metrics_by_dma = {str(row["dma_id"]): row for row in dmas if row.get("dma_id")}
    raw_report_counts: dict[str, int] = {}
    for report in raw_reports:
        dma_id = report.get("dma_id_hint") or report.get("dma_id")
        if dma_id:
            raw_report_counts[str(dma_id)] = raw_report_counts.get(str(dma_id), 0) + 1

    ranked: list[dict[str, Any]] = []
    for dma_id in sorted(dma_ids):
        dma_orders = [
            row
            for row in orders
            if row.get("dma_id") == dma_id
            and str(row.get("status", "")).lower() in _OPEN_STATUSES
        ]
        critical_factor = _critical_site_factor(
            dma_id, sites, metrics_by_dma.get(dma_id)
        )
        sla_factor = _sla_urgency(dma_orders)
        if fallback:
            fallback_row = _fallback_result(
                dma_id, dma_orders, raw_report_counts.get(dma_id, 0), now
            )
            fusion_score = fallback_row["fusion_risk_score"]
            temporal_score = 0.0
            hydraulic_score = 0.0
            citizen_score = 0.0
            confidence = fallback_row["confidence"]
            review_required = True
            policy_action = fallback_row["policy_action"]
            explanation = fallback_row["explanation"]
            role_gaps: list[str] = []
            rank_frozen = False
            factors = {
                "temporal": temporal_score,
                "hydraulic": hydraulic_score,
                "citizen": citizen_score,
                "critical_sites": 0.0,
                "sla": 0.0,
            }
            rank_score = fusion_score
            fallback_inputs = fallback_row["fallback_inputs"]
            fallback_mode = True
        else:
            fusion = fusions.get(dma_id, {})
            temporal_score = _score(temporal.get(dma_id, {}).get("temporal_score"))
            hydraulic_score = _score(hydraulic.get(dma_id, {}).get("hydraulic_score"))
            citizen_score = _score(citizen.get(dma_id, {}).get("citizen_score"))
            fusion_score = _score(fusion.get("fusion_risk_score"))
            factors = {
                "temporal": round(temporal_score, 4),
                "hydraulic": round(hydraulic_score, 4),
                "citizen": round(citizen_score, 4),
                "critical_sites": round(critical_factor, 4),
                "sla": round(sla_factor, 4),
            }
            rank_score = (
                0.45 * fusion_score
                + 0.15 * temporal_score
                + 0.1 * hydraulic_score
                + 0.1 * citizen_score
                + 0.12 * critical_factor
                + 0.08 * sla_factor
            )
            confidence = _score(fusion.get("confidence"))
            review_required = bool(fusion.get("review_required", True))
            policy_action = str(fusion.get("policy_action", "monitor_review"))
            explanation = str(fusion.get("explanation", "Needs verification"))
            role_gaps = list(fusion.get("role_gaps") or [])
            rank_frozen = bool(fusion.get("rank_frozen"))
            fallback_inputs = None
            fallback_mode = False

        ranked.append(
            {
                "dma_id": dma_id,
                "fusion_risk_score": round(fusion_score, 4),
                "rank_score": round(rank_score, 4),
                "rank": 0,
                "confidence": confidence,
                "review_required": review_required,
                "policy_action": policy_action,
                "explanation": explanation,
                "role_gaps": role_gaps,
                "rank_frozen": rank_frozen,
                "fallback_mode": fallback_mode,
                "fallback_inputs": fallback_inputs,
                "factors": factors,
                "critical_sites": [
                    site
                    for site in sites
                    if site.get("dma_id") == dma_id
                    and str(site.get("site_type", "")).lower()
                    in {"clinic", "hospital", "school"}
                ],
                "sla_hours_remaining": min(
                    (
                        float(order["sla_hours_remaining"])
                        for order in dma_orders
                        if order.get("sla_hours_remaining") not in (None, "")
                    ),
                    default=None,
                ),
                "open_wo_count": len(dma_orders),
                "raw_report_count": raw_report_counts.get(dma_id, 0),
                "recommended_crew_type": _ACTION_SKILL.get(policy_action),
                "dispatch_status": "pending_allocation",
            }
        )

    ranked.sort(key=lambda row: (-row["rank_score"], row["dma_id"]))
    for rank, row in enumerate(ranked, start=1):
        row["rank"] = rank
    _allocate_crews(ranked, crew_rows, now)
    return ranked


def _allocate_crews(
    ranked: list[dict[str, Any]],
    crews: list[dict[str, Any]],
    as_of: datetime,
) -> None:
    crew_skills = {str(crew.get("crew_type")) for crew in crews}
    available_by_skill: dict[str, list[dict[str, Any]]] = {}
    for crew in crews:
        skill = str(crew.get("crew_type", ""))
        if (
            crew.get("status") == "available"
            and _in_shift(crew, as_of)
            and skill
        ):
            available_by_skill.setdefault(skill, []).append(
                {**crew, "remaining_jobs": int(crew.get("max_jobs_per_shift") or 0)}
            )
    for crew_list in available_by_skill.values():
        crew_list.sort(key=lambda crew: str(crew.get("crew_id", "")))

    for row in ranked:
        skill = row["recommended_crew_type"]
        if skill is None:
            row["dispatch_status"] = "not_applicable"
            continue
        slots = available_by_skill.get(skill, [])
        assigned = next((crew for crew in slots if crew["remaining_jobs"] > 0), None)
        if assigned is not None:
            assigned["remaining_jobs"] -= 1
            row["dispatch_status"] = (
                f"dispatchable_tonight ({assigned.get('crew_id', 'crew')})"
            )
        elif skill not in crew_skills:
            row["dispatch_status"] = "needs_different_crew"
        else:
            row["dispatch_status"] = "queued_next_shift"


def _critical_site_factor(
    dma_id: str,
    sites: list[dict[str, Any]],
    dma: Mapping[str, Any] | None,
) -> float:
    weights = {"clinic": 1.0, "hospital": 1.0, "school": 0.75}
    candidates = []
    for site in sites:
        if site.get("dma_id") != dma_id:
            continue
        site_type = str(site.get("site_type", "")).lower()
        if site_type not in weights:
            continue
        proximity = 0.65
        if dma is not None and all(
            dma.get(key) not in (None, "") for key in ("centroid_lat", "centroid_lon")
        ):
            distance_km = _haversine_km(
                float(dma["centroid_lat"]),
                float(dma["centroid_lon"]),
                float(site["lat"]),
                float(site["lon"]),
            )
            proximity = (
                1.0
                if distance_km <= 0.5
                else 0.7
                if distance_km <= 1.0
                else 0.35
                if distance_km <= 2.0
                else 0.1
            )
        candidates.append(weights[site_type] * proximity)
    return max(candidates, default=0.0)


def _sla_urgency(orders: list[dict[str, Any]]) -> float:
    hours = [
        float(order["sla_hours_remaining"])
        for order in orders
        if order.get("sla_hours_remaining") not in (None, "")
    ]
    return max((max(0.0, min(1.0, 1 - value / 168)) for value in hours), default=0.0)


def _fallback_result(
    dma_id: str,
    orders: list[dict[str, Any]],
    raw_report_count: int,
    as_of: datetime,
) -> dict[str, Any]:
    oldest_age = max(
        (
            max(
                0.0,
                (as_of - _parse_datetime(str(order["opened_at"]))).total_seconds()
                / 86400,
            )
            for order in orders
            if order.get("opened_at")
        ),
        default=0.0,
    )
    order_signal = min(oldest_age / 30, 1.0)
    report_signal = min(raw_report_count / 5, 1.0)
    score = 0.55 * order_signal + 0.45 * report_signal
    return {
        "dma_id": dma_id,
        "fusion_risk_score": round(score, 4),
        "confidence": 0.25,
        "policy_action": "verification_first",
        "explanation": "Fallback rank based on open-work age and report volume; needs verification",
        "fallback_inputs": {
            "open_wo_age_days": round(oldest_age, 2),
            "raw_report_count": raw_report_count,
            "open_wo_age_signal": round(order_signal, 4),
            "raw_report_volume_signal": round(report_signal, 4),
        },
    }


def _in_shift(crew: Mapping[str, Any], as_of: datetime) -> bool:
    start = crew.get("shift_start")
    end = crew.get("shift_end")
    if not start or not end:
        return True
    return _parse_datetime(str(start)) <= as_of <= _parse_datetime(str(end))


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    lat1_r, lat2_r = radians(lat1), radians(lat2)
    delta_lat = radians(lat2 - lat1)
    delta_lon = radians(lon2 - lon1)
    value = (
        sin(delta_lat / 2) ** 2
        + cos(lat1_r) * cos(lat2_r) * sin(delta_lon / 2) ** 2
    )
    return 6371 * 2 * asin(sqrt(value))


def _parse_datetime(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as error:
            raise ValueError(f"Invalid ISO-8601 timestamp: {value}") from error
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _score(value: Any) -> float:
    if value is None:
        return 0.0
    score = float(value)
    if score != score or score in (float("inf"), float("-inf")):
        raise ValueError("Ranker inputs must be finite")
    return min(1.0, max(0.0, score))


def _env_enabled(name: str) -> bool:
    return os.getenv(name, "").strip().casefold() in {"1", "true", "yes", "on"}
