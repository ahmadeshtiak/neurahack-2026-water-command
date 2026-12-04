# Architecture

The API reads the SQLite baseline and computes the queue on request. The integrated Vite operator UI lives in the project-root `ui/` directory and is available both through the local launcher and as a separate Compose service.

```mermaid
flowchart LR
    DP[Data_Pack CSVs and scenarios] --> IV[Ingest normalizer and schema/business validation]
    IV -->|valid rows| DB[(SQLite)]
    IV -->|rejected rows, redacted snippets| Q[Ingest quarantine]
    DB --> R1[R1 Temporal / NRW Sentinel]
    DB --> R2[R2 Hydraulic / Stress Analyst]
    DB --> R3[R3 Citizen Signal NLP]
    R1 --> F[Fusion policy]
    R2 --> F
    R3 --> F
    F --> R4[R4 Impact and fallback ranker]
    R4 --> API[FastAPI queue and DMA endpoints]
    API --> UI[Operator UI]
    UI -->|human case actions| CS[Case workflow service]
    CS --> DB
    API --> OBS[health, metrics, and structured logs]
    Q --> OBS
```

## Runtime flow

1. Startup creates the schema. An empty database is populated from the baseline samples, the invalid-ingest sample is quarantined, 56-day synthetic history is generated, and baseline cases/sensor statuses are seeded.
2. `GET /api/queue` runs the temporal, hydraulic, and citizen roles, combines their results in fusion, and passes the fused risk to the impact ranker. If `MODEL_SERVICE_DOWN` is enabled, the ranker uses open-work-order age and raw report volume instead.
3. Case creation, assignment, acknowledgement, escalation, and closure are explicit API actions. Each state change appends a row to the immutable case audit log.
4. Scenario reset/replay is available from the CLI and API. `/health`, `/metrics`, quarantine results, and JSON log events support demo observability.

The operator UI is the Vite application in the project-root `ui/`. It calls the FastAPI endpoints directly using `VITE_API_BASE_URL` (default `http://localhost:8000`) and plots the DMA master centroids returned in the queue; the map is a locator view, not a complete boundary map. For local development, `./run.sh` starts the API and UI together; Docker Compose defines matching API and UI services.
