import json
import logging
from typing import Any, Iterable, Mapping


logger = logging.getLogger("app.intelligence.fusion")


def fuse_all(
    temporal_results: Iterable[Mapping[str, Any]],
    hydraulic_results: Iterable[Mapping[str, Any]],
    citizen_results: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    temporal = {str(row["dma_id"]): dict(row) for row in temporal_results}
    hydraulic = {str(row["dma_id"]): dict(row) for row in hydraulic_results}
    citizen = {
        str(row["dma_id"]): dict(row)
        for row in citizen_results
        if row.get("dma_id") is not None
    }
    dma_ids = sorted(set(temporal) | set(hydraulic) | set(citizen))
    return [
        fuse_dma(
            dma_id,
            temporal.get(dma_id),
            hydraulic.get(dma_id),
            citizen.get(dma_id),
        )
        for dma_id in dma_ids
    ]


def fuse_dma(
    dma_id: str,
    temporal: Mapping[str, Any] | None,
    hydraulic: Mapping[str, Any] | None,
    citizen: Mapping[str, Any] | None,
) -> dict[str, Any]:
    temporal = dict(temporal or {})
    hydraulic = dict(hydraulic or {})
    citizen = dict(citizen or {})
    temporal_score = _score(temporal.get("temporal_score"))
    hydraulic_available = (
        hydraulic.get("role_status") != "unavailable"
        and hydraulic.get("hydraulic_score") is not None
    )
    hydraulic_score = _score(hydraulic.get("hydraulic_score"))
    citizen_score = _score(citizen.get("citizen_score"))
    patterns = set(temporal.get("patterns") or [])
    physical_leak = "physical_leak_suspected" in patterns
    billing_artifact = "billing_artifact" in patterns
    unique_reports = int(citizen.get("unique_report_count") or 0)
    report_burst = bool(citizen.get("burst_detected")) and unique_reports >= 3
    flat_hydraulics = (
        not physical_leak
        and (
            temporal.get("nf_uplift_pct") is None
            or float(temporal["nf_uplift_pct"]) < 15
        )
    )
    conflict = report_burst and flat_hydraulics and not billing_artifact

    role_gaps = list(hydraulic.get("role_gaps") or [])
    offline = not hydraulic_available
    stale = hydraulic.get("feed_status") == "stale" or (
        hydraulic.get("role_status") == "degraded"
    )
    if offline and "hydraulic_offline" not in role_gaps:
        role_gaps.append("hydraulic_offline")

    if offline:
        risk = 0.65 * temporal_score + 0.35 * citizen_score
    else:
        risk = (
            0.5 * temporal_score
            + 0.3 * hydraulic_score
            + 0.2 * citizen_score
        )
    if billing_artifact:
        risk = min(risk, 0.25)
    elif conflict:
        risk *= 0.8
    risk = min(1.0, max(0.0, risk))

    temporal_confidence = _score(temporal.get("confidence"))
    hydraulic_confidence = (
        _score(hydraulic.get("confidence")) if hydraulic_available else 0.0
    )
    citizen_confidence = 0.85 if citizen.get("raw_report_count", 0) else 0.7
    if offline:
        confidence = (
            temporal_confidence * 0.65 + citizen_confidence * 0.35
        ) * 0.75
    else:
        confidence = (
            temporal_confidence * 0.5
            + hydraulic_confidence * 0.3
            + citizen_confidence * 0.2
        )
    if (
        physical_leak
        and hydraulic_available
        and hydraulic_score >= 0.3
        and unique_reports > 0
    ):
        confidence = max(confidence, 0.85)
    if conflict:
        confidence = min(confidence, 0.45)
        if hydraulic_available:
            hydraulic_confidence *= 0.6
    if billing_artifact:
        confidence = min(confidence, 0.5)
    if stale:
        confidence *= 0.7
        if not billing_artifact and not conflict:
            policy_action = "verification_first"
            explanation = (
                "Pressure feed is delayed; rank is frozen and needs verification"
            )
    confidence = round(min(0.98, max(0.0, confidence)), 3)

    if billing_artifact:
        policy_action = "meter_audit_review"
        explanation = (
            "Negative apparent loss with flat night flow indicates a billing/metering artifact, not physical loss"
        )
    elif conflict:
        policy_action = "verification_first"
        explanation = "Report spike not corroborated by DMA flow metrics"
    elif physical_leak:
        policy_action = "suspected_leak"
        explanation = "Multiple signals indicate suspected loss; verify acoustically before excavation"
    elif "heat_demand_surge" in patterns:
        policy_action = "demand_surge_review"
        explanation = "Demand and inflow rose together; review the unusual pattern before dispatch"
    elif hydraulic_available and hydraulic_score >= 0.4:
        policy_action = "pressure_survey"
        explanation = "Hydraulic stress warrants field verification"
    else:
        policy_action = "monitor_review"
        explanation = "Continue monitoring; needs verification if additional evidence appears"

    review_required = (
        conflict
        or billing_artifact
        or offline
        or stale
        or confidence < 0.55
        or bool(temporal.get("evidence") and "inflow_kl missing" in temporal["evidence"])
    )
    caveats = list(hydraulic.get("caveats") or [])
    if hydraulic.get("caveat") and hydraulic["caveat"] not in caveats:
        caveats.append(str(hydraulic["caveat"]))
    if stale:
        last_live_at = hydraulic.get("last_live_at") or "unknown"
        caveat = f"Pressure feed delayed (last live {last_live_at})"
        if caveat not in caveats:
            caveats.append(caveat)

    contributions = {
        "temporal": round(temporal_score, 4),
        "hydraulic": round(hydraulic_score, 4) if hydraulic_available else None,
        "citizen": round(citizen_score, 4),
    }
    evidence = {
        "temporal": list(temporal.get("evidence") or []),
        "hydraulic": list(hydraulic.get("evidence") or []),
        "citizen": list(citizen.get("evidence") or []),
    }
    result = {
        "dma_id": dma_id,
        "fusion_risk_score": round(risk, 4),
        "confidence": confidence,
        "review_required": review_required,
        "policy_action": policy_action,
        "conflict_detected": conflict,
        "rank_frozen": stale,
        "role_gaps": role_gaps,
        "role_contributions": contributions,
        "hydraulic_status": hydraulic.get("role_status", "unavailable"),
        "feed_status": hydraulic.get("feed_status", "unknown"),
        "role_confidences": {
            "temporal": round(temporal_confidence, 3),
            "hydraulic": (
                round(hydraulic_confidence, 3) if hydraulic_available else None
            ),
            "citizen": round(citizen_confidence, 3),
        },
        "explanation": explanation,
        "caveats": caveats,
        "evidence": evidence,
    }
    _log_decision(result)
    return result


def _score(value: Any) -> float:
    if value is None:
        return 0.0
    score = float(value)
    if score != score or score in (float("inf"), float("-inf")):
        raise ValueError("Role scores and confidence values must be finite")
    return min(1.0, max(0.0, score))


def _log_decision(result: Mapping[str, Any]) -> None:
    event = {
        "event": "fusion.decision",
        "dma_id": result["dma_id"],
        "confidence": result["confidence"],
        "review_required": result["review_required"],
        "policy_action": result["policy_action"],
        "role_gaps": result["role_gaps"],
    }
    logger.info("%s", json.dumps(event, sort_keys=True))
