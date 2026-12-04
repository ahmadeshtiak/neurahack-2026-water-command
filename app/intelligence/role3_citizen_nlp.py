import csv
import math
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping


PROJECT_ROOT = Path(__file__).resolve().parents[2]
GAZETTEER_PATH = PROJECT_ROOT / "Data_Pack" / "samples" / "landmark_gazetteer.csv"
_KEYWORDS = {
    "low_pressure": (
        "low pressure",
        "pressure low",
        "pani kom",
        "pani kome",
        "পানির চাপ কম",
        "পানির চাপ খুব কম",
        "চাপ একদম কম",
        "পানি কম",
    ),
    "no_water": (
        "no water",
        "no supply",
        "pani nei",
        "pani nai",
        "পানি নেই",
        "পানি নাই",
        "পানি আসে না",
        "line dry",
        "line is dry",
    ),
    "leak": ("leak", "pipe burst", "পাইপ ফাটা"),
}
_AMBIGUOUS_TERMS = ("জলাবদ্ধতা", "waterlogging", "water logged")


def analyze_reports(
    reports: Iterable[Mapping[str, Any]],
    gazetteer: Iterable[Mapping[str, Any]] | str | Path = GAZETTEER_PATH,
    dma_ids: Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    aliases = _load_gazetteer(gazetteer)
    valid_dma_ids = set(dma_ids or ())
    valid_dma_ids.update(item["dma_id"] for item in aliases)
    normalized_reports = []
    for source in reports:
        report = dict(source)
        report["normalized_text"] = _normalize(report.get("text", ""))
        report["intents"] = _intent_tags(report["normalized_text"])
        report["landmark_key"] = _normalize(
            " ".join(
                str(part)
                for part in (report.get("landmark"), report.get("text"))
                if part
            )
        )
        dma_id, resolution = _resolve_dma(report, aliases, valid_dma_ids)
        report["resolved_dma_id"] = dma_id
        report["resolution_status"] = resolution
        report["parsed_ts"] = _parse_datetime(report["ts"])
        normalized_reports.append(report)

    by_dma: dict[str, list[dict[str, Any]]] = defaultdict(list)
    unmapped: list[dict[str, Any]] = []
    for report in normalized_reports:
        if report["resolved_dma_id"] is None:
            unmapped.append(report)
        else:
            by_dma[report["resolved_dma_id"]].append(report)
    for dma_id in valid_dma_ids:
        by_dma.setdefault(dma_id, [])

    results = [
        _summarize_dma(dma_id, records)
        for dma_id, records in sorted(by_dma.items())
    ]
    if unmapped:
        ambiguous_count = sum(
            "ambiguous_intent" in report["intents"] for report in unmapped
        )
        results.append(
            {
                "dma_id": None,
                "citizen_score": 0.0,
                "raw_report_count": len(unmapped),
                "unique_report_count": len(unmapped),
                "burst_detected": False,
                "ambiguous_count": ambiguous_count,
                "resolution_status": "unmapped_review",
                "evidence": [
                    f"{len(unmapped)} report(s) need landmark/DMA review",
                    *[
                        f"{report.get('report_id', 'Report')}: unmapped_review"
                        for report in unmapped
                    ],
                ],
            }
        )
    return results


def _summarize_dma(
    dma_id: str, reports: list[dict[str, Any]]
) -> dict[str, Any]:
    reports.sort(key=lambda report: report["parsed_ts"])
    if reports:
        window_start = reports[-1]["parsed_ts"].timestamp() - 3600
        reports = [
            report
            for report in reports
            if report["parsed_ts"].timestamp() >= window_start
        ]
    vectors = _tfidf_vectors(reports)
    unique_reports: list[dict[str, Any]] = []
    unique_indices: list[int] = []
    duplicate_report_ids: set[str] = set()
    duplicate_count = 0
    for index, report in enumerate(reports):
        is_duplicate = bool(report.get("duplicate_of"))
        if not is_duplicate:
            for prior_index, prior in zip(unique_indices, unique_reports):
                if (report["parsed_ts"] - prior["parsed_ts"]).total_seconds() > 3600:
                    continue
                same_intent_landmark = (
                    bool(report["intents"])
                    and report["intents"] == prior["intents"]
                    and report["landmark_key"] == prior["landmark_key"]
                )
                if same_intent_landmark or _cosine(vectors[index], vectors[prior_index]) >= 0.78:
                    is_duplicate = True
                    break
        if is_duplicate:
            duplicate_count += 1
            duplicate_report_ids.add(str(report.get("report_id", "")))
        else:
            unique_reports.append(report)
            unique_indices.append(index)

    unique_times = [report["parsed_ts"] for report in unique_reports]
    burst_detected = any(
        (unique_times[end] - unique_times[start]).total_seconds() <= 3600
        for start in range(len(unique_times))
        for end in range(start + 2, len(unique_times))
    )
    ambiguous_count = sum(
        "ambiguous_intent" in report["intents"] for report in reports
    )
    unique_count = len(unique_reports)
    scored_intents = sum(
        bool(set(report["intents"]) & {"low_pressure", "no_water", "leak"})
        for report in unique_reports
    )
    volume_score = min(unique_count / 5, 1.0)
    intent_score = scored_intents / unique_count if unique_count else 0.0
    citizen_score = min(1.0, 0.65 * volume_score + 0.35 * intent_score)
    evidence = [
        f"{len(reports)} raw report(s), {unique_count} unique after deduplication",
        f"{ambiguous_count} report(s) have ambiguous intent",
    ]
    if burst_detected:
        evidence.append("Three or more unique reports arrived within a 60-minute window")
    if duplicate_count:
        evidence.append(f"{duplicate_count} duplicate report(s) were suppressed")
    return {
        "dma_id": dma_id,
        "citizen_score": round(citizen_score, 4),
        "raw_report_count": len(reports),
        "unique_report_count": unique_count,
        "burst_detected": burst_detected,
        "ambiguous_count": ambiguous_count,
        "duplicate_count": duplicate_count,
        "resolution_status": "mapped",
        "reports": [
            {
                "report_id": report.get("report_id"),
                "ts": report.get("ts"),
                "text": report.get("text"),
                "intents": list(report["intents"]),
                "duplicate": str(report.get("report_id", ""))
                in duplicate_report_ids,
                "resolution_status": report["resolution_status"],
            }
            for report in reports
        ],
        "evidence": evidence,
    }


def _resolve_dma(
    report: Mapping[str, Any],
    aliases: list[dict[str, Any]],
    valid_dma_ids: set[str],
) -> tuple[str | None, str]:
    hint = str(report.get("dma_id_hint") or "").strip()
    if hint:
        return (hint, "mapped") if hint in valid_dma_ids else (None, "unmapped_review")

    haystack = _normalize(
        " ".join(
            str(part)
            for part in (report.get("landmark"), report.get("text"))
            if part
        )
    )
    if "mirpur" in haystack and not any(
        token in haystack for token in ("mirpur 10", "mirpur 12", "pallabi")
    ):
        return None, "unmapped_review"
    if "মিরপুর" in haystack and not any(
        token in haystack for token in ("১০", "১২", "পল্লবী")
    ):
        return None, "unmapped_review"

    matches = {
        entry["dma_id"]
        for entry in aliases
        for alias in entry["aliases"]
        if alias and _contains_phrase(haystack, _normalize(alias))
    }
    if len(matches) == 1:
        return next(iter(matches)), "mapped"
    return None, "unmapped_review"


def _load_gazetteer(
    gazetteer: Iterable[Mapping[str, Any]] | str | Path,
) -> list[dict[str, Any]]:
    if isinstance(gazetteer, (str, Path)):
        with Path(gazetteer).open(encoding="utf-8-sig", newline="") as csv_file:
            source_rows = list(csv.DictReader(csv_file))
    else:
        source_rows = [dict(row) for row in gazetteer]
    result = []
    for row in source_rows:
        aliases = row.get("aliases", "")
        result.append(
            {
                "dma_id": str(row["dma_id"]),
                "aliases": [
                    alias.strip()
                    for alias in str(aliases).split("|")
                    if alias.strip()
                ]
                + ([str(row["landmark"])] if row.get("landmark") else []),
            }
        )
    return result


def _intent_tags(text: str) -> list[str]:
    intents = [
        intent
        for intent, keywords in _KEYWORDS.items()
        if any(_normalize(keyword) in text for keyword in keywords)
    ]
    if any(_normalize(term) in text for term in _AMBIGUOUS_TERMS):
        intents.append("ambiguous_intent")
    return intents


def _normalize(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    text = re.sub(r"[^\w\s]+", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def _contains_phrase(text: str, phrase: str) -> bool:
    return f" {phrase} " in f" {text} "


def _parse_datetime(value: Any) -> datetime:
    if not isinstance(value, str):
        raise TypeError("Citizen report is missing an ISO-8601 timestamp")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError(f"Invalid citizen report timestamp: {value}") from error


def _tfidf_vectors(reports: list[dict[str, Any]]) -> list[dict[str, float]]:
    tokenized = [
        Counter(report["normalized_text"].split())
        for report in reports
    ]
    document_frequency: Counter[str] = Counter()
    for tokens in tokenized:
        document_frequency.update(tokens.keys())
    document_count = max(len(reports), 1)
    vectors: list[dict[str, float]] = []
    for tokens in tokenized:
        vector = {
            token: count * (math.log((document_count + 1) / (frequency + 1)) + 1)
            for token, count in tokens.items()
            for frequency in [document_frequency[token]]
        }
        magnitude = math.sqrt(sum(weight * weight for weight in vector.values()))
        vectors.append(
            {token: weight / magnitude for token, weight in vector.items()}
            if magnitude
            else {}
        )
    return vectors


def _cosine(left: Mapping[str, float], right: Mapping[str, float]) -> float:
    if not left or not right:
        return 0.0
    return sum(weight * right.get(token, 0.0) for token, weight in left.items())
