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

## A-to-Z: run from a clean machine

### 1. Install Git and choose a launch method

The quickest clean-machine setup is Docker Compose:

- **Windows/macOS:** Install and start [Docker Desktop](https://www.docker.com/products/docker-desktop/); it includes Docker Compose.
- **Linux:** Install Docker Engine and the Docker Compose v2 plugin, and make sure the Docker daemon is running.
- Verify Compose is available with `docker compose version`.

Docker runs the API and UI in containers, so you do not need to install Python or Node.js on the host.

For the local, non-Docker option, install Git, Python 3.10 or newer (including `venv` and `pip`), Node.js 20 or newer with npm, and `curl`. On Windows, use a WSL2 Linux distribution for this option; Docker Desktop is the simpler Windows path.

### 2. Clone the public repository

Open Terminal, PowerShell, or a WSL terminal and run:

```sh
git clone https://github.com/ahmadeshtiak/neurahack-2026-water-command.git
cd neurahack-2026-water-command
```

### 3A. Start both services with Docker Compose (recommended)

From the project directory:

```sh
docker compose up --build
```

The first run downloads the images and installs container dependencies; allow a few minutes. Compose starts the FastAPI service, waits for its health check, then starts the UI. The baseline data is initialized automatically; no manual database setup is needed.

Open:

- Operator UI: <http://localhost:5173>
- API and Swagger: <http://localhost:8000/docs>
- API health: <http://localhost:8000/health>

Verify the API returned HTTP 200:

```sh
curl -i http://localhost:8000/health
```

In Windows PowerShell, use `curl.exe -i http://localhost:8000/health` if `curl` resolves to the PowerShell alias.

To run in the background and inspect service status/logs:

```sh
docker compose up --build -d
docker compose ps
docker compose logs -f api ui
```

Press `Ctrl+C` to stop viewing logs, then stop and remove the containers with:

```sh
docker compose down
```

To run only the backend/API (without the UI):

```sh
docker compose up --build api
```

### 3B. Start locally without Docker

Use this option on Linux/macOS or inside WSL2. From the project directory:

```sh
./run.sh
```

The script creates `.venv` if needed, installs Python requirements, resets SQLite to the clean demo baseline, starts the API, waits for `/health`, installs frontend packages from the lockfile if needed, then starts the Vite UI. Keep this terminal open; press `Ctrl+C` to stop both services.

Open <http://localhost:5173> for the UI, <http://localhost:8000/docs> for Swagger, and <http://localhost:8000/health> for health status.

If you prefer to set up the dependencies yourself, install Python requirements at the project root and UI dependencies from `ui/`:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cd ui
npm ci
npm run build
cd ..
```

Then start the API and UI with `./run.sh`. The UI is a Vite app in `ui/` and uses `VITE_API_BASE_URL` (default `http://localhost:8000`).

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
