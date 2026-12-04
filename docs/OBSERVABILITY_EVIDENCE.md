# Observability evidence

Captured from the locally launched API on 2026-12-04. `./run.sh` reset the baseline and ran the invalid-ingest sample. HTTP requests then reset/replayed Scenario B, reset/replayed Scenario C, acknowledged the seeded GUL case, fetched health/metrics/quarantine, and reset the database back to baseline.

The data pack is synthetic. The rejected-row snippets below contain no personal data; the validation path also redacts PII-like fields and phone/email values before storage. Structured log events omit raw rows, report text, and case notes.

## `GET /health` after Scenario C

HTTP 200:

```json
{
  "status": "ok",
  "db_ok": true,
  "global_ingest_status": "degraded",
  "fallback_mode": false,
  "loaded_dmas": 8,
  "quarantined_rows": 6,
  "policy_version": "fusion-v1.0",
  "role_versions": {
    "R1": "temporal-v1.0",
    "R2": "hydraulic-v1.0",
    "R3": "citizen-nlp-v1.0",
    "R4": "impact-ranker-v1.0"
  }
}
```

## `GET /metrics` after B, C, and the case transition

HTTP 200:

```json
{
  "requests_total": 16,
  "ingest_rejected_total": 6,
  "fusion_decisions_total": 40,
  "case_transitions_total": 4,
  "fallback_active": false
}
```

## `GET /api/ingest/quarantine`

HTTP 200. All six captured rejections:

```json
{
  "count": 6,
  "rows": [
    {
      "id": 1,
      "source_file": "invalid_ingest.csv",
      "row_index": 1,
      "reason": "value below minimum",
      "raw_snippet": {
        "data_quality_flags": "ok",
        "dma_id": "DMA-GUL-014",
        "ground_truth_tag": "",
        "inflow_kl": "745.0",
        "metered_consumption_kl": "-50.0",
        "night_flow_kl_h": "18.9",
        "ts": "2025-12-02T00:00:00Z"
      },
      "created_at": "2026-12-04T06:35:05.097Z"
    },
    {
      "id": 2,
      "source_file": "invalid_ingest.csv",
      "row_index": 2,
      "reason": "invalid timestamp",
      "raw_snippet": {
        "data_quality_flags": "ok",
        "dma_id": "DMA-GUL-014",
        "ground_truth_tag": "",
        "inflow_kl": "745.0",
        "metered_consumption_kl": "707.0",
        "night_flow_kl_h": "18.9",
        "ts": "not-a-timestamp"
      },
      "created_at": "2026-12-04T06:35:05.097Z"
    },
    {
      "id": 3,
      "source_file": "invalid_ingest.csv",
      "row_index": 3,
      "reason": "unknown dma_id",
      "raw_snippet": {
        "data_quality_flags": "ok",
        "dma_id": "DMA-XXX-999",
        "ground_truth_tag": "",
        "inflow_kl": "745.0",
        "metered_consumption_kl": "707.0",
        "night_flow_kl_h": "18.9",
        "ts": "2025-12-02T00:00:00Z"
      },
      "created_at": "2026-12-04T06:35:05.098Z"
    },
    {
      "id": 4,
      "source_file": "invalid_ingest.csv",
      "row_index": 4,
      "reason": "invalid data quality flag",
      "raw_snippet": {
        "data_quality_flags": "unknown_flag",
        "dma_id": "DMA-DHN-003",
        "ground_truth_tag": "",
        "inflow_kl": "392.0",
        "metered_consumption_kl": "382.5",
        "night_flow_kl_h": "12.4",
        "ts": "2025-12-02T00:00:00Z"
      },
      "created_at": "2026-12-04T06:35:05.098Z"
    },
    {
      "id": 5,
      "source_file": "invalid_ingest.csv",
      "row_index": 5,
      "reason": "invalid number type",
      "raw_snippet": {
        "data_quality_flags": "ok",
        "dma_id": "DMA-MDP-007",
        "ground_truth_tag": "",
        "inflow_kl": "715.0",
        "metered_consumption_kl": "abc",
        "night_flow_kl_h": "23.4",
        "ts": "2025-12-02T00:00:00Z"
      },
      "created_at": "2026-12-04T06:35:05.098Z"
    },
    {
      "id": 6,
      "source_file": "invalid_ingest.csv",
      "row_index": 6,
      "reason": "missing required field: dma_id",
      "raw_snippet": {
        "data_quality_flags": "ok",
        "dma_id": "",
        "ground_truth_tag": "",
        "inflow_kl": "410.0",
        "metered_consumption_kl": "400.0",
        "night_flow_kl_h": "15.0",
        "ts": "2025-12-02T00:00:00Z"
      },
      "created_at": "2026-12-04T06:35:05.098Z"
    }
  ]
}
```

## Structured log samples

These are actual JSON log messages captured while running the reset, Scenario B, Scenario C, and acknowledgement requests. They contain identifiers and decision metadata only; no raw report text or case notes.

```json
{"event":"ingest.rejected","reason":"value below minimum","row_index":1,"source_file":"invalid_ingest.csv"}
{"confidence":0.45,"dma_id":"DMA-DHN-003","event":"fusion.decision","policy_action":"verification_first","review_required":true,"role_gaps":[]}
{"dma_id":"DMA-MDP-007","event":"role.gap","feed_status":"offline","last_live_at":"2025-12-01T10:05:00Z","role":"R2","role_gap":"hydraulic_offline"}
{"case_id":"CASE-WO-8831","event":"case.transition","from_status":"open","owner":"crew_lead_night","to_status":"acknowledged"}
```

Scenario B returned 10 raw / 6 unique reports and required verification. Scenario C reported GUL-014 as stale with a frozen rank, MDP-007 as offline with `hydraulic_offline`, and DHN-003 as live. The case transition preserved `crew_lead_night`.
