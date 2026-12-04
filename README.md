# NeuraHack Water Operations

NeuraHack is a synthetic-data demo for prioritizing water-network observations for human review. It combines DMA metrics, pressure events, citizen reports, work orders, and critical-site context into an explainable queue. It does not confirm leaks or dispatch crews automatically.

## Deliverables map

| # | Deliverable | Where to Find It |
|---|---|---|
| 1 | Working end-to-end app | [`app/`](app/) (FastAPI) + [`ui/`](ui/) (Operator UI) |
| 2 | Setup & deployment | [`README.md`](README.md), [`run.sh`](run.sh), [`docker-compose.yml`](docker-compose.yml), [`deploy/`](deploy/) |
| 3 | Architecture diagram | [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) |
| 4 | ≥3 Intelligence roles & validation | [`app/intelligence/`](app/intelligence/), [`tests/test_intelligence.py`](tests/test_intelligence.py), [`docs/DATA_NOTE.md`](docs/DATA_NOTE.md) |
| 5 | Operator UI (queue, cases, explanations) | [`ui/`](ui/) (<http://localhost:5173>) |
| 6 | Data & responsible-design notes | [`docs/DATA_NOTE.md`](docs/DATA_NOTE.md), [`docs/RESPONSIBLE_DESIGN.md`](docs/RESPONSIBLE_DESIGN.md) |
| 7 | Observability evidence | [`docs/OBSERVABILITY_EVIDENCE.md`](docs/OBSERVABILITY_EVIDENCE.md), `/health`, `/metrics` |
| 8 | Resilience demonstration | Fallback toggle (`/api/resilience/fallback`), [`invalid_ingest.csv`](Data_Pack/samples/invalid_ingest.csv) quarantine |
| 9 | Load-test method & results | [`tests/load_test.py`](tests/load_test.py), [`docs/LOAD_TEST_REPORT.md`](docs/LOAD_TEST_REPORT.md) |
| 10 | Live demo & pre-demo check | [`scripts/pre_demo_check.py`](scripts/pre_demo_check.py), `python -m app.cli replay B` / `C` |

## Run the API and UI

Requirements: Docker Engine and the Docker Compose plugin.

```sh
docker compose up --build
```

The API listens at <http://localhost:8000>, and the operator UI is at <http://localhost:5173>. Confirm the API is ready:

```sh
curl -i http://localhost:8000/health
```

## Local launch without Docker

On Linux/macOS, `./run.sh` creates and activates `.venv` if needed, installs the declared Python dependencies, resets the database to the clean baseline, starts the API, waits for `/health`, and starts the Vite UI. It installs UI dependencies from the lockfile when needed. Press `Ctrl+C` to stop both processes.

```sh
./run.sh
```

Open <http://localhost:5173> for the UI, <http://localhost:8000/docs> for Swagger, and <http://localhost:8000/health> for health status. The browser API base URL defaults to `http://localhost:8000`; override it with `VITE_API_BASE_URL` when launching Vite if needed.

The UI is a Vite app in `ui/`, wired to the response shapes in `docs/API_CONTRACT.md`. It includes the live ranked queue and DMA details, human-owned case transitions and audit exports, Scenario A–E replay/reset, the fallback toggle, health/metrics, and ingest quarantine. To install or build it separately:

```sh
cd ui
npm install
npm run build
```

The Compose UI service uses port 5173 and `VITE_API_BASE_URL=http://localhost:8000`. Stop local processes with `Ctrl+C`; use `docker compose down` to remove containers.

## Data loading and database

On startup, the API initializes SQLite. If its database has no DMA master records, it runs the baseline reset: loads the eight baseline CSVs from `Data_Pack/samples/`, quarantines rejected rows, generates and inserts 56 days of reproducible history, then seeds cases and sensor-feed status. `Data_Pack_extension/extended_dma_metrics.csv` contains the generated history export. A scenario reset rebuilds this baseline before replay.

To explicitly reset and replay the report-flood and stale-pressure scenarios:

```sh
docker compose exec api python -m app.cli reset
docker compose exec api python -m app.cli replay B
docker compose exec api python -m app.cli reset
docker compose exec api python -m app.cli replay C
```

Useful endpoints include `/api/queue`, `/api/cases`, `/api/ingest/quarantine`, `/health`, and `/metrics`. API reference docs are available at `/docs`.

The queue and health response include `policy_version` and R1–R4 `role_versions`. Case audit export is available as JSON or CSV:

```sh
curl -OJ 'http://localhost:8000/api/cases/CASE-WO-8831/audit/export?format=csv'
curl -s 'http://localhost:8000/api/cases/CASE-WO-8831/audit/export?format=json'
```

The API permits browser origins `http://localhost:5173` and `http://localhost:3000`.

## Tests and load test

For local Python development, use Python 3.10+ and install the dependencies:

```sh
python -m pip install -r requirements.txt
python -m pytest -q
```

Run the API locally before the modest-concurrency queue load test:

```sh
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

In another terminal:

```sh
python tests/load_test.py --url http://localhost:8000/api/queue --workers 20 --duration 30
```

The latest measured results and execution environment are recorded in [docs/LOAD_TEST_REPORT.md](docs/LOAD_TEST_REPORT.md).

Ten minutes before the demo, run the automated verification:

```sh
./.venv/bin/python -m scripts.pre_demo_check
```

It runs the full test suite, checks Scenarios B and C, scans `app/` for secret patterns, checks queue wording, and resets the database to the clean baseline at the end.

## Project notes

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) describes the API and decision flow.
- [docs/DATA_NOTE.md](docs/DATA_NOTE.md) documents normalization, generated history, and holdout checks.
- [docs/RESPONSIBLE_DESIGN.md](docs/RESPONSIBLE_DESIGN.md) records human-review and data-handling boundaries.
- [docs/API_CONTRACT.md](docs/API_CONTRACT.md) documents response shapes for the UI integration.
- [docs/OBSERVABILITY_EVIDENCE.md](docs/OBSERVABILITY_EVIDENCE.md) contains captured API and structured-log examples.
- [HACKATHON_PROGRESS.md](HACKATHON_PROGRESS.md) tracks hackathon implementation status.
