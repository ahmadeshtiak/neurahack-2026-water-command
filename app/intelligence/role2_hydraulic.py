import json
import logging
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping


logger = logging.getLogger("app.intelligence.role2_hydraulic")
_OPEN_WORK_ORDER_STATUSES = {"open", "assigned", "in_progress", "escalated"}
_SEVERITY_WEIGHT = {"low": 0.08, "medium": 0.16, "high": 0.25}


def analyze_all(
    pressure_events: Iterable[Mapping[str, Any]],
    work_orders: Iterable[Mapping[str, Any]],
    sensor_status: Mapping[str, Any] | Iterable[Mapping[str, Any]] | None = None,
    dma_ids: Iterable[str] | None = None,
    as_of: str | datetime | None = None,
) -> list[dict[str, Any]]:
    events = [dict(row) for row in pressure_events]
    orders = [dict(row) for row in work_orders]
    sensor_by_dma = _sensor_status_by_dma(sensor_status)
    all_dma_ids = set(dma_ids or ())
    all_dma_ids.update(str(row["dma_id"]) for row in events if row.get("dma_id"))
    all_dma_ids.update(str(row["dma_id"]) for row in orders if row.get("dma_id"))
    all_dma_ids.update(sensor_by_dma)
    return [
        analyze_dma(
            dma_id,
            events,
            orders,
            sensor_by_dma.get(dma_id),
            as_of=as_of,
        )
        for dma_id in sorted(all_dma_ids)
    ]


def analyze_dma(
    dma_id: str,
    pressure_events: Iterable[Mapping[str, Any]],
    work_orders: Iterable[Mapping[str, Any]],
    sensor_status: Mapping[str, Any] | None = None,
    as_of: str | datetime | None = None,
) -> dict[str, Any]:
    events = [dict(row) for row in pressure_events if row.get("dma_id") == dma_id]
    orders = [
        dict(row)
        for row in work_orders
        if row.get("dma_id") == dma_id
        and str(row.get("status", "")).lower() in _OPEN_WORK_ORDER_STATUSES
    ]
    now = _resolve_as_of(as_of, events, orders)
    max_age_days = max(
        (
            max(0.0, (now - _parse_datetime(order["opened_at"])).total_seconds() / 86400)
            for order in orders
            if order.get("opened_at")
        ),
        default=0.0,
    )
    sla_hours = [
        float(order["sla_hours_remaining"])
        for order in orders
        if order.get("sla_hours_remaining") not in (None, "")
    ]
    minimum_sla = min(sla_hours) if sla_hours else None
    open_events = [
        event
        for event in events
        if event.get("ts_end") in (None, "")
    ]
    event_stress = sum(
        _SEVERITY_WEIGHT.get(str(event.get("severity", "")).lower(), 0.0)
        for event in open_events
    )
    closed_event_stress = sum(
        _SEVERITY_WEIGHT.get(str(event.get("severity", "")).lower(), 0.0) * 0.2
        for event in events
        if event not in open_events
    )
    work_stress = min(0.45, len(orders) * 0.15 + min(max_age_days / 30, 0.2))
    sla_stress = (
        max(0.0, min(0.3, 0.3 * (1 - minimum_sla / 168)))
        if minimum_sla is not None
        else 0.0
    )
    pressure_stress = min(0.45, event_stress + closed_event_stress)
    score = min(1.0, work_stress + sla_stress + pressure_stress)

    feed_status = str((sensor_status or {}).get("feed_status", "live")).lower()
    last_live_at = (sensor_status or {}).get("last_live_at")
    evidence = [
        f"{len(orders)} open work order(s); oldest is {max_age_days:.1f} days old"
    ]
    if minimum_sla is not None:
        evidence.append(f"Nearest open-work-order SLA: {minimum_sla:g} hours")
    evidence.extend(
        f"{event.get('event_id', 'Pressure event')} is open ({event.get('severity', 'unknown')} severity)"
        for event in open_events
    )
    caveats: list[str] = []
    role_status = "available"
    role_gaps: list[str] = []
    confidence = 0.9 if events or orders else 0.75
    if feed_status == "stale":
        role_status = "degraded"
        confidence = min(confidence, 0.6)
        caveat = f"Pressure feed delayed (last live {last_live_at or 'unknown'})"
        caveats.append(caveat)
        evidence.append(caveat)
    elif feed_status == "offline":
        role_status = "unavailable"
        score = None
        confidence = 0.0
        role_gaps.append("hydraulic_offline")
        caveat = f"Pressure feed offline (last live {last_live_at or 'unknown'})"
        caveats.append(caveat)
        evidence.append(caveat)
        logger.info(
            "%s",
            json.dumps(
                {
                    "event": "role.gap",
                    "role": "R2",
                    "dma_id": dma_id,
                    "role_gap": "hydraulic_offline",
                    "feed_status": feed_status,
                    "last_live_at": last_live_at,
                },
                sort_keys=True,
            ),
        )
    else:
        caveat = None

    return {
        "dma_id": dma_id,
        "hydraulic_score": round(score, 4) if score is not None else None,
        "role_status": role_status,
        "open_wo_count": len(orders),
        "max_wo_age_days": round(max_age_days, 2),
        "min_sla_hours_remaining": minimum_sla,
        "open_pressure_events": [
            {
                "event_id": event.get("event_id"),
                "severity": event.get("severity"),
                "pressure_kpa": event.get("pressure_kpa"),
                "sensor_id": event.get("sensor_id"),
            }
            for event in open_events
        ],
        "confidence": round(confidence, 3),
        "hydraulic_confidence": round(confidence, 3),
        "caveat": caveat,
        "caveats": caveats,
        "role_gaps": role_gaps,
        "feed_status": feed_status,
        "last_live_at": last_live_at,
        "evidence": evidence,
    }


def _sensor_status_by_dma(
    sensor_status: Mapping[str, Any] | Iterable[Mapping[str, Any]] | None,
) -> dict[str, dict[str, Any]]:
    if sensor_status is None:
        return {}
    if isinstance(sensor_status, Mapping):
        if "sensors" in sensor_status:
            sensors = sensor_status["sensors"]
        else:
            return {
                str(dma_id): dict(status)
                for dma_id, status in sensor_status.items()
                if isinstance(status, Mapping)
            }
    else:
        sensors = sensor_status
    result: dict[str, dict[str, Any]] = {}
    for sensor in sensors:
        dma_id = sensor.get("dma_id")
        if not dma_id:
            continue
        current = result.get(str(dma_id))
        priority = {"live": 0, "stale": 1, "offline": 2}
        if current is None or priority.get(sensor.get("feed_status"), 0) > priority.get(
            current.get("feed_status"), 0
        ):
            result[str(dma_id)] = {
                "feed_status": sensor.get("feed_status", "live"),
                "last_live_at": sensor.get("last_live_at"),
            }
    return result


def _resolve_as_of(
    as_of: str | datetime | None,
    events: list[dict[str, Any]],
    orders: list[dict[str, Any]],
) -> datetime:
    if isinstance(as_of, datetime):
        return _utc(as_of)
    if isinstance(as_of, str):
        return _parse_datetime(as_of)
    timestamps = [
        _parse_datetime(row[key])
        for row, key in [
            *((event, "ts_start") for event in events),
            *((order, "opened_at") for order in orders),
        ]
        if row.get(key)
    ]
    return max(timestamps) if timestamps else datetime.now(timezone.utc)


def _parse_datetime(value: str) -> datetime:
    if not isinstance(value, str):
        raise TypeError("Expected an ISO-8601 timestamp")
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError(f"Invalid ISO-8601 timestamp: {value}") from error
    return _utc(result)


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
