# NeuraHack Water Operations

NeuraHack is a synthetic-data demo for prioritizing water-network observations for human review. It combines DMA metrics, pressure events, citizen reports, work orders, and critical-site context into an explainable queue. It does not confirm leaks or dispatch crews automatically.

## Deliverables map

| # | Deliverable | Where to Find It |
|---|---|---|
| 1 | Working end-to-end app | [`app/`](app/) (FastAPI) + [`ui/`](ui/) (Operator UI) |
| 2 | Setup & deployment | [`README.md`](README.md), [`run.sh`](run.sh), [`docker-compose.yml`](docker-compose.yml), [`deploy/`](deploy/) |
| 3 | Architecture diagram | [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) |
| 4 | ≥3 Intelligence roles & validation | [`app/intelligence/`](app/intelligence/), [`tests/test_intelligence.py`](tests/test_intelligence.py), [`docs/DATA_NOTE.md`](docs/DATA_NOTE.md) |
| 5 | Operator UI (DMA map, queue, cases, explanations) | [`ui/`](ui/) (<http://localhost:5173>) |
| 6 | Data & responsible-design notes | [`docs/DATA_NOTE.md`](docs/DATA_NOTE.md), [`docs/RESPONSIBLE_DESIGN.md`](docs/RESPONSIBLE_DESIGN.md) |
| 7 | Observability evidence | [`docs/OBSERVABILITY_EVIDENCE.md`](docs/OBSERVABILITY_EVIDENCE.md), `/health`, `/metrics` |
| 8 | Resilience demonstration | Fallback toggle (`/api/resilience/fallback`), [`invalid_ingest.csv`](Data_Pack/samples/invalid_ingest.csv) quarantine |
| 9 | Load-test method & results | [`tests/load_test.py`](tests/load_test.py), [`docs/LOAD_TEST_REPORT.md`](docs/LOAD_TEST_REPORT.md) |
| 10 | Live demo & pre-demo check | [`scripts/pre_demo_check.py`](scripts/pre_demo_check.py), `python -m app.cli replay B` / `C` |

## A-to-Z: run from a clean machine

### 1. Install Git and choose a launch method

For the Docker path, install Git and Docker first:

- **Windows:** Install [Docker Desktop for Windows](https://docs.docker.com/desktop/setup/install/windows-install/). Use the WSL 2 backend when prompted, finish installation, launch Docker Desktop, and wait until it reports that the engine is running. Run the commands below in PowerShell or a WSL terminal.
- **macOS:** Install [Docker Desktop for Mac](https://docs.docker.com/desktop/setup/install/mac-install/), launch it, and wait until Docker Desktop reports that it is running.
- **Linux:** Install [Docker Engine](https://docs.docker.com/engine/install/) and the [Docker Compose plugin](https://docs.docker.com/compose/install/linux/), then start the Docker service using the instructions for your distribution.

Open a new terminal after installation and verify that both the Docker client and Compose are available and the engine is responding:

```sh
docker --version
docker compose version
docker info
```

`docker info` must return server information. If it says it cannot connect to the daemon, start Docker Desktop (Windows/macOS) or the Docker service (Linux) before continuing. Docker builds the Python API and Node UI in containers, so Python and Node.js do not need to be installed on the host.

For the local, non-Docker option, install Git, Python 3.10 or newer (including `venv` and `pip`), Node.js 20 or newer with npm, and `curl`. On Windows, use a WSL2 Linux distribution for this option; Docker Desktop is the simpler Windows path.

### 2. Clone the public repository

Open Terminal, PowerShell, or a WSL terminal. Clone the repository, then change into the project directory (all following commands should be run from this directory):

```sh
git clone https://github.com/ahmadeshtiak/neurahack-2026-water-command.git
cd neurahack-2026-water-command
```

### 3A. Start both services with Docker Compose (recommended)

Build the API and UI images and start both services in the background:

```sh
docker compose up --build -d
```

The first build downloads the base images and installs dependencies inside the images, so it may take a few minutes. Compose starts the FastAPI service, waits for its health check, and only then starts the UI. On first startup, the API initializes the SQLite database from the bundled `Data_Pack/` and `Data_Pack_extension/` files; no manual data import or database setup is required.

Check that the API is healthy and the UI is running:

```sh
docker compose ps
docker compose logs --tail=100 api ui
```

The `api` service should show `healthy`; the `ui` service should show `running`. For live logs, use `docker compose logs -f api ui`. Press `Ctrl+C` to stop following logs; this does not stop the containers.

Open:

- Operator UI: <http://localhost:5173>
- API and Swagger: <http://localhost:8000/docs>
- API health: <http://localhost:8000/health>

Verify that health returns `HTTP 200` and `db_ok: true`:

```sh
curl -i http://localhost:8000/health
```

In Windows PowerShell, use `curl.exe -i http://localhost:8000/health` if `curl` resolves to the PowerShell alias.

To run Compose in the foreground instead, use `docker compose up --build`; the logs stay in that terminal. Press `Ctrl+C` to stop the services.

To restart the existing containers:

```sh
docker compose restart
```

To stop and remove the containers and Compose network:

```sh
docker compose down
```

There is no database volume in the demo Compose setup. Removing the containers with `docker compose down` also removes their local demo database; the next `up` initializes a fresh baseline.

To run only the backend/API (without building or starting the UI):

```sh
docker compose up --build api
```

The API-only mode exposes <http://localhost:8000/docs> and <http://localhost:8000/health>. Stop it with `Ctrl+C` if running in the foreground, then use `docker compose down` to remove its container.

#### Docker troubleshooting

- **Docker daemon unavailable:** Start Docker Desktop or the Linux Docker service, then retry `docker info`.
- **API is unhealthy or UI is not starting:** Check `docker compose ps` and `docker compose logs api`; the UI waits for the API health check to pass.
- **Port 8000 or 5173 is already allocated:** Stop another app using that port. If you started this project with `./run.sh`, stop it with `Ctrl+C` before starting Compose.
- **Need a clean demo state:** Run `docker compose exec api python -m app.cli reset`. This resets the database inside the running API container to the baseline.
- **Build from the right directory:** Run Compose commands from the cloned `neurahack-2026-water-command` project root, where `docker-compose.yml` is located.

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

Then start the API and UI with `./run.sh`. The Vite UI in `ui/` includes an interactive schematic DMA centroid locator (not service-area boundaries) and uses `VITE_API_BASE_URL` (default `http://localhost:8000`).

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
