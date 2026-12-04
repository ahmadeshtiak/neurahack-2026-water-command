import json
import math
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import ValidationError


PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCHEMAS_DIR = PROJECT_ROOT / "Data_Pack" / "schemas"
_METRIC_NUMBERS = {
    "metered_consumption_kl",
    "night_flow_kl_h",
    "inflow_kl",
}
_STRICT_UTC = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$")
_PII_KEYS = re.compile(
    r"(?:phone|email|address|contact|reporter|name|text|notes|message)", re.IGNORECASE
)
_EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
_PHONE = re.compile(r"(?<!\w)(?:\+?\d[\d ()-]{7,}\d)(?!\w)")


@dataclass
class ValidationResult:
    record: dict[str, Any] | None
    reason: str | None = None
    ground_truth_tag: str | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return self.record is not None


def normalize_row(
    raw_row: Mapping[str, Any], schema: Mapping[str, Any], schema_name: str
) -> dict[str, Any]:
    properties = schema.get("properties", {})
    normalized: dict[str, Any] = {
        key: raw_row[key] for key in properties if key in raw_row
    }

    if schema_name == "dma_metrics":
        flags = normalized.get("data_quality_flags", "")
        if isinstance(flags, str):
            normalized["data_quality_flags"] = [
                flag.strip() for flag in flags.split("|") if flag.strip()
            ]

    for key, definition in properties.items():
        if key not in normalized:
            continue
        value = normalized[key]
        if (
            schema_name == "dma_metrics"
            and key == "inflow_kl"
            and isinstance(value, str)
            and value.strip().lower() in {"", "null"}
        ):
            normalized.pop(key)
            continue
        if isinstance(value, str) and value.strip().lower() == "null":
            value = None
        elif isinstance(value, str) and value.strip() == "":
            value = None if "null" in _schema_types(definition) else value
        normalized[key] = value

        if value is None:
            continue
        types = _schema_types(definition)
        if "number" in types or "integer" in types:
            try:
                number = float(value)
                if not math.isfinite(number):
                    raise ValueError("number must be finite")
                if "integer" in types and "number" not in types:
                    if not number.is_integer():
                        raise ValueError("number must be an integer")
                    normalized[key] = int(number)
                else:
                    normalized[key] = number
            except (TypeError, ValueError) as error:
                raise ValueError("invalid number type") from error

    return normalized


def validate_row(
    raw_row: Mapping[str, Any],
    schema_name: str,
    valid_dma_ids: set[str] | None = None,
) -> ValidationResult:
    schema_path = SCHEMAS_DIR / f"{schema_name}.schema.json"
    with schema_path.open(encoding="utf-8") as schema_file:
        schema = json.load(schema_file)

    try:
        record = normalize_row(raw_row, schema, schema_name)
    except ValueError as error:
        return ValidationResult(None, str(error))

    ground_truth_tag = record.pop("ground_truth_tag", None)
    for required in schema.get("required", []):
        if record.get(required) is None or (
            isinstance(record.get(required), str) and not record[required].strip()
        ):
            return ValidationResult(
                None, f"missing required field: {required}", ground_truth_tag
            )

    if schema_name == "dma_metrics":
        timestamp = record.get("ts")
        if not isinstance(timestamp, str) or not _STRICT_UTC.fullmatch(timestamp):
            return ValidationResult(None, "invalid timestamp", ground_truth_tag)
        try:
            datetime.fromisoformat(timestamp[:-1] + "+00:00")
        except ValueError:
            return ValidationResult(None, "invalid timestamp", ground_truth_tag)

    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    error = next(iter(validator.iter_errors(record)), None)
    if error is not None:
        reason = _schema_error_reason(error)
        return ValidationResult(None, reason, ground_truth_tag)

    if valid_dma_ids is not None:
        dma_id = record.get("dma_id")
        if dma_id is None:
            dma_id = record.get("dma_id_hint")
        if dma_id is not None and dma_id not in valid_dma_ids:
            return ValidationResult(None, "unknown dma_id", ground_truth_tag)

    warnings: list[str] = []
    if schema_name == "dma_metrics" and record.get("inflow_kl") is not None:
        if record["night_flow_kl_h"] >= record["inflow_kl"] / 24:
            warnings.append("night_flow_not_below_average_inflow")

    return ValidationResult(record, ground_truth_tag=ground_truth_tag, warnings=warnings)


def validate_holdout_row(
    raw_row: Mapping[str, Any], valid_dma_ids: set[str]
) -> ValidationResult:
    schema_path = SCHEMAS_DIR / "dma_metrics.schema.json"
    with schema_path.open(encoding="utf-8") as schema_file:
        metric_schema = json.load(schema_file)
    fields = ("dma_id", "ts", "night_flow_kl_h")
    schema = {
        "type": "object",
        "required": list(fields),
        "properties": {key: metric_schema["properties"][key] for key in fields},
    }
    record = {key: raw_row[key] for key in fields if key in raw_row}
    ground_truth_tag = raw_row.get("ground_truth_tag") or None

    for required in fields:
        if record.get(required) is None or (
            isinstance(record.get(required), str) and not record[required].strip()
        ):
            return ValidationResult(
                None, f"missing required field: {required}", ground_truth_tag
            )
    if record["dma_id"] not in valid_dma_ids:
        return ValidationResult(None, "unknown dma_id", ground_truth_tag)
    if not isinstance(record.get("ts"), str) or not _STRICT_UTC.fullmatch(record["ts"]):
        return ValidationResult(None, "invalid timestamp", ground_truth_tag)
    try:
        datetime.fromisoformat(record["ts"][:-1] + "+00:00")
    except ValueError:
        return ValidationResult(None, "invalid timestamp", ground_truth_tag)
    try:
        night_flow = float(record["night_flow_kl_h"])
        if not math.isfinite(night_flow):
            raise ValueError("night flow must be finite")
        record["night_flow_kl_h"] = night_flow
    except (TypeError, ValueError):
        return ValidationResult(None, "invalid number type", ground_truth_tag)

    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    error = next(iter(validator.iter_errors(record)), None)
    if error is not None:
        return ValidationResult(
            None, _schema_error_reason(error), ground_truth_tag
        )
    return ValidationResult(record, ground_truth_tag=ground_truth_tag)


def redact_raw_row(raw_row: Mapping[str, Any]) -> str:
    redacted: dict[str, Any] = {}
    for key, value in raw_row.items():
        if _PII_KEYS.search(key):
            redacted[key] = "[REDACTED]"
            continue
        if isinstance(value, str):
            value = _EMAIL.sub("[REDACTED_EMAIL]", value)
            value = _PHONE.sub("[REDACTED_PHONE]", value)
        redacted[key] = value
    return json.dumps(redacted, ensure_ascii=False, sort_keys=True)


def _schema_types(definition: Mapping[str, Any]) -> set[str]:
    schema_type = definition.get("type", [])
    if isinstance(schema_type, str):
        return {schema_type}
    return set(schema_type)


def _schema_error_reason(error: ValidationError) -> str:
    field_name = str(next(iter(error.absolute_path), ""))
    if error.validator == "format" and error.validator_value == "date-time":
        return "invalid timestamp"
    if error.validator == "minimum":
        return "value below minimum"
    if error.validator == "type":
        if field_name in _METRIC_NUMBERS or error.validator_value in (
            "number",
            "integer",
        ):
            return "invalid number type"
    if error.validator == "enum" and field_name == "data_quality_flags":
        return "invalid data quality flag"
    if error.validator == "enum":
        return f"invalid value for {field_name}"
    return f"schema validation failed: {field_name or error.message}"
