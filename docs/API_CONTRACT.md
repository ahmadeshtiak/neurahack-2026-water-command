# API contract

Captured from the running local API on 2026-12-04. Placeholder strings show response types; object keys and nesting are taken from live responses. Arrays show one representative item when non-empty, not the full number of items.

Base URL: `http://localhost:8000`. Swagger/OpenAPI is available at `/docs`.

## `GET /api/queue`

Returns the ranked DMA entries. `fallback_inputs` is `null` in normal mode and contains fallback inputs when the kill switch is active.

```json
{
  "global_ingest_status": "ok",
  "fallback_mode": false,
  "policy_version": "fusion-v1.0",
  "role_versions": {
    "R1": "temporal-v1.0",
    "R2": "hydraulic-v1.0",
    "R3": "citizen-nlp-v1.0",
    "R4": "impact-ranker-v1.0"
  },
  "queue": [
    {
      "dma_id": "<string>",
      "fusion_risk_score": "<number>",
      "rank_score": "<number>",
      "rank": "<integer>",
      "confidence": "<number>",
      "review_required": "<boolean>",
      "policy_action": "<string>",
      "explanation": "<string>",
      "role_gaps": ["<string>"],
      "rank_frozen": "<boolean>",
      "fallback_mode": "<boolean>",
      "fallback_inputs": null,
      "factors": {
        "temporal": "<number>",
        "hydraulic": "<number>",
        "citizen": "<number>",
        "critical_sites": "<number>",
        "sla": "<number>"
      },
      "critical_sites": [
        {
          "site_id": "<string>",
          "name": "<string>",
          "site_type": "<string>",
          "dma_id": "<string>",
          "lat": "<number>",
          "lon": "<number>"
        }
      ],
      "sla_hours_remaining": "<number>",
      "open_wo_count": "<integer>",
      "raw_report_count": "<integer>",
      "recommended_crew_type": "<string>",
      "dispatch_status": "<string>",
      "dma_name": "<string>",
      "centroid_lat": "<number or null>",
      "centroid_lon": "<number or null>",
      "patterns": ["<string>"],
      "factor_breakdown": {
        "temporal": "<number>",
        "hydraulic": "<number>",
        "citizen": "<number>",
        "critical_sites": "<number>",
        "sla": "<number>"
      },
      "evidence": {
        "temporal": ["<string>"],
        "hydraulic": ["<string>"],
        "citizen": ["<string>"]
      },
      "caveats": ["<string>"],
      "next_step": "<string>",
      "hydraulic_confidence": "<number>",
      "hydraulic_role_status": "<string>",
      "pressure_feed_status": "<string>",
      "unique_report_count": "<integer>",
      "conflict_detected": "<boolean>",
      "bangla_alert_summary": "<string>"
    }
  ]
}
```

## `GET /api/dmas/{dma_id}`

```json
{
  "dma": {
    "dma_id": "<string>",
    "name": "<string>",
    "zone_code": "<string>",
    "centroid_lat": "<number>",
    "centroid_lon": "<number>",
    "population_est": "<integer>",
    "pipe_km_est": "<number>",
    "parent_dma_id": null
  },
  "recent_metrics": [
    {
      "dma_id": "<string>",
      "ts": "<ISO-8601 string>",
      "metered_consumption_kl": "<number>",
      "night_flow_kl_h": "<number>",
      "inflow_kl": "<number or null>",
      "data_quality_flags": ["<string>"],
      "generated": "<boolean>"
    }
  ],
  "open_work_orders": [
    {
      "wo_id": "<string>",
      "dma_id": "<string>",
      "opened_at": "<ISO-8601 string>",
      "type": "<string>",
      "status": "<string>",
      "priority_hint": "<string or null>",
      "sla_hours_remaining": "<number or null>",
      "assignee_role": "<string or null>",
      "closed_at": null,
      "resolution_code": null,
      "notes": null
    }
  ],
  "citizen_reports": [
    {
      "report_id": "<string>",
      "ts": "<ISO-8601 string>",
      "text": "<string>",
      "intents": ["<string>"],
      "duplicate": "<boolean>",
      "resolution_status": "<string>"
    }
  ],
  "raw_report_count": "<integer>",
  "unique_report_count": "<integer>",
  "critical_sites": [
    {
      "site_id": "<string>",
      "name": "<string>",
      "site_type": "<string>",
      "dma_id": "<string>",
      "lat": "<number>",
      "lon": "<number>"
    }
  ],
  "active_case": {
    "case_id": "<string>",
    "dma_id": "<string>",
    "wo_id": "<string or null>",
    "status": "<string>",
    "owner": "<string or null>",
    "assigned_crew_id": "<string or null>",
    "priority_rank": "<integer or null>",
    "resolution_code": "<string or null>",
    "notes": "<string or null>",
    "created_at": "<ISO-8601 string>",
    "updated_at": "<ISO-8601 string>",
    "closed_at": "<ISO-8601 string or null>"
  },
  "sensor_feed_status": [
    {
      "dma_id": "<string>",
      "sensor_id": "<string>",
      "feed_status": "<live | stale | offline>",
      "last_live_at": "<ISO-8601 string or null>",
      "overlay_ts": "<ISO-8601 string or null>",
      "global_ingest_status": "<ok | degraded | down>"
    }
  ]
}
```

`active_case` is `null` when the DMA has no active case. Arrays can be empty. Citizen report text is returned as stored; use synthetic/demo data only.

## `GET /api/cases`

Returns `{"cases": [...]}`. Each case item has this shape:

```json
{
  "case_id": "<string>",
  "dma_id": "<string>",
  "wo_id": "<string or null>",
  "status": "<open | assigned | acknowledged | escalated | closed>",
  "owner": "<string or null>",
  "assigned_crew_id": "<string or null>",
  "priority_rank": "<integer or null>",
  "resolution_code": "<string or null>",
  "notes": "<string or null>",
  "created_at": "<ISO-8601 string>",
  "updated_at": "<ISO-8601 string>",
  "closed_at": "<ISO-8601 string or null>",
  "audit_history": [
    {
      "id": "<integer>",
      "actor": "<string>",
      "action": "<created | assigned | acknowledged | escalated | closed>",
      "from_status": "<string or null>",
      "to_status": "<string>",
      "owner": "<string or null>",
      "notes": "<string or null>",
      "ts": "<ISO-8601 string>"
    }
  ]
}
```

## `POST /api/scenarios/B/replay`

Returns HTTP 200 on success. `details.dma` is a full queue entry with the same keys as an item in `/api/queue`.

```json
{
  "scenario": "B",
  "fusion_decisions": "<integer>",
  "global_ingest_status": "<string>",
  "before_queue": [
    {
      "rank": "<integer>",
      "dma_id": "<string>",
      "confidence": "<number>",
      "patterns": ["<string>"],
      "policy_action": "<string>",
      "review_required": "<boolean>"
    }
  ],
  "after_queue": [
    {
      "rank": "<integer>",
      "dma_id": "<string>",
      "confidence": "<number>",
      "patterns": ["<string>"],
      "policy_action": "<string>",
      "review_required": "<boolean>"
    }
  ],
  "details": {
    "dma": {
      "dma_id": "<string>",
      "fusion_risk_score": "<number>",
      "rank_score": "<number>",
      "rank": "<integer>",
      "confidence": "<number>",
      "review_required": "<boolean>",
      "policy_action": "<string>",
      "explanation": "<string>",
      "role_gaps": ["<string>"],
      "rank_frozen": "<boolean>",
      "fallback_mode": "<boolean>",
      "fallback_inputs": null,
      "factors": {
        "temporal": "<number>",
        "hydraulic": "<number>",
        "citizen": "<number>",
        "critical_sites": "<number>",
        "sla": "<number>"
      },
      "critical_sites": [
        {
          "site_id": "<string>",
          "name": "<string>",
          "site_type": "<string>",
          "dma_id": "<string>",
          "lat": "<number>",
          "lon": "<number>"
        }
      ],
      "sla_hours_remaining": "<number>",
      "open_wo_count": "<integer>",
      "raw_report_count": "<integer>",
      "recommended_crew_type": "<string>",
      "dispatch_status": "<string>",
      "dma_name": "<string>",
      "patterns": ["<string>"],
      "factor_breakdown": {
        "temporal": "<number>",
        "hydraulic": "<number>",
        "citizen": "<number>",
        "critical_sites": "<number>",
        "sla": "<number>"
      },
      "evidence": {
        "temporal": ["<string>"],
        "hydraulic": ["<string>"],
        "citizen": ["<string>"]
      },
      "caveats": ["<string>"],
      "next_step": "<string>",
      "hydraulic_confidence": "<number>",
      "hydraulic_role_status": "<string>",
      "pressure_feed_status": "<string>",
      "unique_report_count": "<integer>",
      "conflict_detected": "<boolean>",
      "bangla_alert_summary": "<string>"
    },
    "raw_report_count": "<integer>",
    "unique_report_count": "<integer>",
    "conflict_detected": "<boolean>"
  }
}
```

The captured Scenario B response had 10 raw reports, 6 unique reports, `policy_action="verification_first"`, and `review_required=true`.

## Case audit export

`GET /api/cases/{case_id}/audit/export?format=json` returns:

```json
{
  "case": {
    "case_id": "<string>",
    "dma_id": "<string>",
    "wo_id": "<string or null>",
    "status": "<string>",
    "owner": "<string or null>",
    "assigned_crew_id": "<string or null>",
    "priority_rank": "<integer or null>",
    "resolution_code": "<string or null>",
    "notes": "<string or null>",
    "created_at": "<ISO-8601 string>",
    "updated_at": "<ISO-8601 string>",
    "closed_at": "<ISO-8601 string or null>"
  },
  "audit_history": [
    {
      "id": "<integer>",
      "actor": "<string>",
      "action": "<string>",
      "from_status": "<string or null>",
      "to_status": "<string>",
      "owner": "<string or null>",
      "notes": "<string or null>",
      "ts": "<ISO-8601 string>"
    }
  ]
}
```

`format=csv` returns `text/csv` with a `Content-Disposition` attachment header. CSV columns are `case_case_id`, `case_dma_id`, `case_wo_id`, `case_status`, `case_owner`, `case_assigned_crew_id`, `case_priority_rank`, `case_resolution_code`, `case_notes`, `case_created_at`, `case_updated_at`, `case_closed_at`, `audit_id`, `actor`, `action`, `from_status`, `to_status`, `audit_owner`, `audit_notes`, and `ts`.

## Health and CORS

`GET /health` includes `status`, `db_ok`, `global_ingest_status`, `fallback_mode`, `loaded_dmas`, `quarantined_rows`, `policy_version`, and `role_versions`. CORS preflight was tested for `http://localhost:5173` and `http://localhost:3000`; both origins are explicitly allowed.
