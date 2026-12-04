import csv
import json
import statistics
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping

from app.ingest.validator import validate_holdout_row


PROJECT_ROOT = Path(__file__).resolve().parents[2]
HOLDOUT_PATH = PROJECT_ROOT / "Data_Pack" / "samples" / "holdout_injection.csv"
_BASELINE_WINDOW = 56


def analyze_all(
    metrics: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    grouped: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for metric in metrics:
        dma_id = metric.get("dma_id")
        if dma_id:
            grouped[str(dma_id)].append(metric)
    return [analyze_dma(dma_id, records) for dma_id, records in sorted(grouped.items())]


def analyze_dma(
    dma_id: str,
    metrics: Iterable[Mapping[str, Any]],
    as_of: str | None = None,
) -> dict[str, Any]:
    records = [dict(row) for row in metrics if row.get("dma_id") == dma_id]
    if as_of is not None:
        records = [row for row in records if _timestamp(row) <= as_of]
    records.sort(key=_timestamp)
    if not records:
        return {
            "dma_id": dma_id,
            "temporal_score": 0.0,
            "patterns": [],
            "nf_uplift_pct": None,
            "apparent_loss_kl": None,
            "confidence": 0.0,
            "temporal_confidence": 0.0,
            "evidence": ["No DMA metric observations available"],
            "baseline": None,
        }

    current = records[-1]
    current_flags = _quality_flags(current.get("data_quality_flags"))
    history = [
        row
        for row in records[:-1]
        if "ok" in _quality_flags(row.get("data_quality_flags"))
        and "billing_batch" not in _quality_flags(row.get("data_quality_flags"))
        and _number(row.get("night_flow_kl_h")) is not None
    ][-_BASELINE_WINDOW:]
    current_nf = _number(current.get("night_flow_kl_h"))
    baseline_nf_values = [
        _number(row.get("night_flow_kl_h"))
        for row in history
        if _number(row.get("night_flow_kl_h")) is not None
    ]
    baseline_nf = statistics.median(baseline_nf_values) if baseline_nf_values else None
    nf_mad = (
        statistics.median(abs(value - baseline_nf) for value in baseline_nf_values)
        if baseline_nf is not None
        else None
    )
    nf_uplift_pct = (
        ((current_nf - baseline_nf) / baseline_nf * 100)
        if current_nf is not None and baseline_nf not in (None, 0)
        else None
    )
    nf_z_score = _robust_z(current_nf, baseline_nf, nf_mad, baseline_nf_values)

    current_metered = _number(current.get("metered_consumption_kl"))
    current_inflow = _number(current.get("inflow_kl"))
    apparent_loss = (
        current_inflow - current_metered
        if current_inflow is not None and current_metered is not None
        else None
    )
    baseline_losses = [
        inflow - metered
        for row in history
        if (inflow := _number(row.get("inflow_kl"))) is not None
        and (metered := _number(row.get("metered_consumption_kl"))) is not None
    ]
    baseline_loss = statistics.median(baseline_losses) if baseline_losses else None
    loss_up = (
        apparent_loss is not None
        and baseline_loss is not None
        and apparent_loss > baseline_loss + max(5.0, abs(baseline_loss) * 0.15)
    )
    nf_flat = (
        nf_uplift_pct is not None
        and abs(nf_uplift_pct) < 10
        and nf_z_score <= 2.5
    )

    patterns: list[str] = []
    evidence: list[str] = []
    billing_artifact = "billing_batch" in current_flags or (
        apparent_loss is not None and apparent_loss < 0 and nf_flat
    )
    if billing_artifact:
        patterns.append("billing_artifact")
        evidence.append("Billing-batch flag or negative apparent loss with flat night flow")

    leak_signal = nf_uplift_pct is not None and (
        nf_uplift_pct >= 15 or nf_z_score > 2.5
    )
    if leak_signal and not billing_artifact and (
        current_inflow is None or loss_up
    ):
        patterns.append("physical_leak_suspected")
        evidence.append(
            f"Night flow is {nf_uplift_pct:.1f}% above its DMA baseline"
            if nf_uplift_pct is not None
            else "Night flow is unusually high versus its DMA baseline"
        )
        if current_inflow is not None and apparent_loss is not None:
            evidence.append(f"Apparent loss is {apparent_loss:.1f} kL")

    if _detect_heat_surge(records, current):
        patterns.append("heat_demand_surge")
        evidence.append(
            "Metered consumption and inflow rose together while night flow or apparent loss stayed relatively flat"
        )

    has_inflow = current_inflow is not None
    if not has_inflow:
        evidence.append("inflow_kl missing")
    if not patterns:
        evidence.append("No distinct NRW pattern detected in the latest observation")
    if nf_uplift_pct is not None:
        evidence.append(f"Night-flow uplift: {nf_uplift_pct:+.1f}%")

    temporal_score = 0.08
    if "physical_leak_suspected" in patterns:
        uplift_strength = max(nf_uplift_pct or 0.0, 0.0) / 50
        temporal_score = max(temporal_score, min(0.95, 0.58 + 0.35 * uplift_strength))
    if "heat_demand_surge" in patterns:
        temporal_score = max(temporal_score, 0.52)
    if "billing_artifact" in patterns:
        temporal_score = min(temporal_score, 0.18)
    if nf_uplift_pct is not None and not billing_artifact:
        temporal_score = max(
            temporal_score,
            min(0.8, max(0.0, nf_uplift_pct) / 60),
        )

    baseline_coverage = min(len(baseline_nf_values), _BASELINE_WINDOW) / _BASELINE_WINDOW
    confidence = min(0.95, 0.55 + 0.4 * baseline_coverage)
    if not has_inflow:
        confidence = min(confidence, 0.55)
    return {
        "dma_id": dma_id,
        "temporal_score": round(temporal_score, 4),
        "patterns": patterns,
        "nf_uplift_pct": round(nf_uplift_pct, 2) if nf_uplift_pct is not None else None,
        "apparent_loss_kl": round(apparent_loss, 2) if apparent_loss is not None else None,
        "confidence": round(confidence, 3),
        "temporal_confidence": round(confidence, 3),
        "evidence": evidence,
        "baseline": {
            "night_flow_median": round(baseline_nf, 3) if baseline_nf is not None else None,
            "night_flow_mad": round(nf_mad, 3) if nf_mad is not None else None,
            "apparent_loss_median": round(baseline_loss, 3) if baseline_loss is not None else None,
            "sample_count": len(baseline_nf_values),
        },
    }


def analyze_holdout_file(
    metrics_history: Iterable[Mapping[str, Any]],
    holdout_path: str | Path = HOLDOUT_PATH,
    valid_dma_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    history = [dict(row) for row in metrics_history]
    if valid_dma_ids is None:
        valid_dma_ids = {str(row["dma_id"]) for row in history if row.get("dma_id")}
    results: list[dict[str, Any]] = []
    with Path(holdout_path).open(encoding="utf-8-sig", newline="") as csv_file:
        for row_index, raw_row in enumerate(csv.DictReader(csv_file), start=1):
            validation = validate_holdout_row(raw_row, valid_dma_ids)
            if not validation.valid or validation.record is None:
                raise ValueError(
                    f"Invalid holdout row {row_index}: {validation.reason}"
                )
            target = validation.record
            results.append(
                analyze_dma(
                    target["dma_id"],
                    [*history, target],
                    as_of=target["ts"],
                )
            )
    return results


def _detect_heat_surge(
    records: list[dict[str, Any]], current: Mapping[str, Any]
) -> bool:
    current_time = _timestamp(current)
    prior = next(
        (
            row
            for row in reversed(records[:-1])
            if _number(row.get("metered_consumption_kl")) is not None
            and _number(row.get("inflow_kl")) is not None
            and _number(row.get("night_flow_kl_h")) is not None
            and "billing_batch" not in _quality_flags(row.get("data_quality_flags"))
            and _timestamp(row) < current_time
        ),
        None,
    )
    if prior is None:
        return False
    previous_metered = _number(prior.get("metered_consumption_kl"))
    previous_inflow = _number(prior.get("inflow_kl"))
    previous_nf = _number(prior.get("night_flow_kl_h"))
    current_metered = _number(current.get("metered_consumption_kl"))
    current_inflow = _number(current.get("inflow_kl"))
    current_nf = _number(current.get("night_flow_kl_h"))
    if None in (
        previous_metered,
        previous_inflow,
        previous_nf,
        current_metered,
        current_inflow,
        current_nf,
    ):
        return False
    assert previous_metered is not None and previous_inflow is not None
    assert current_metered is not None and current_inflow is not None
    metered_change = (current_metered - previous_metered) / max(previous_metered, 1)
    inflow_change = (current_inflow - previous_inflow) / max(previous_inflow, 1)
    nf_change = abs(current_nf - previous_nf) / max(previous_nf, 1)
    previous_loss = previous_inflow - previous_metered
    current_loss = current_inflow - current_metered
    loss_change = abs(current_loss - previous_loss) / max(abs(previous_loss), 1)
    return (
        metered_change >= 0.05
        and inflow_change >= 0.05
        and (nf_change <= 0.05 or loss_change <= 0.1)
    )


def _robust_z(
    value: float | None,
    center: float | None,
    mad: float | None,
    values: list[float],
) -> float:
    if value is None or center is None:
        return 0.0
    scale = 1.4826 * mad if mad is not None else 0
    if scale == 0 and len(values) > 1:
        scale = statistics.pstdev(values)
    if scale == 0:
        return 0.0 if value == center else float("inf")
    return (value - center) / scale


def _quality_flags(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(flag) for flag in value]
    if isinstance(value, str):
        if value.startswith("["):
            parsed = json.loads(value)
            if isinstance(parsed, list):
                return [str(flag) for flag in parsed]
        return [flag.strip() for flag in value.split("|") if flag.strip()]
    raise TypeError("data_quality_flags must be a list or serialized array")


def _number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    result = float(value)
    if result != result or result in (float("inf"), float("-inf")):
        raise ValueError("metric values must be finite")
    return result


def _timestamp(row: Mapping[str, Any]) -> str:
    timestamp = row.get("ts")
    if not isinstance(timestamp, str):
        raise ValueError("metric record is missing a timestamp")
    datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    return timestamp
