# Hackathon Progress

Updated: 2026-12-04

## Step 1 — Data ingest and baseline history

**Status: Complete**

- Inspected the data-pack conventions, schemas, and invalid-ingest sample.
- Added SQLite schema, CSV normalization/validation, baseline loading, quarantine logging, and reproducible 56-day history generation.
- Kept `ground_truth_tag` in `ground_truth_validation`, separate from `dma_metrics`.
- Verified all 8 baseline CSVs load, all 6 invalid rows are quarantined, and 448 generated rows provide 56 days for each of 8 DMAs.
- Verification: `tests/test_ingest.py` — 5 passed.
- Outputs: `neurahack.sqlite3` and `Data_Pack_extension/extended_dma_metrics.csv`.

## Step 2 — Intelligence roles and fusion

**Status: Complete**

### Pre-implementation edge checks

- [x] `inflow_kl` can be omitted from a schema-valid metric row.
- [x] An empty `inflow_kl` is normalized to omission and accepted.
- [x] `WO-9100` and `WO-9155` assignee roles are normalized to SQL `NULL`.
- [x] Metric quality flags are stored as JSON arrays, not pipe-delimited strings.
- [x] The actual holdout CSV's sparse rows use a dedicated validator; labels remain separate and do not enter scoring.

### Implementation checklist

- [x] Role 1: temporal / NRW sentinel, multi-pattern detection, and partial-record confidence
- [x] Role 2: hydraulic / stress analyst, SLA age, sensor status, and role-gap output
- [x] Role 3: mixed-language intent tags, landmark resolution, ambiguity review, and deduplication
- [x] Fusion policy: conflict/artifact/degraded-data rules, safe explanations, and structured decisions
- [x] Role 4: factorized impact ranking, crew limits, and deterministic kill-switch fallback
- [x] `tests/test_intelligence.py` covers the requested acceptance checks plus report-burst conflict, combined-cause detection, and ambiguous landmark mapping.

- Verification: `tests/test_ingest.py tests/test_intelligence.py` — 12 passed.
- Baseline: GUL-014 ranks in the top two with approximately +18% night-flow uplift, a 13+ day open work order, critical-site impact, and CREW-N1 dispatch availability.
- Scenario checks: billing artifact, report-burst conflict, holdout positive/negative controls, stale/offline pressure feeds, fallback mode, and simultaneous leak/demand-surge patterns all pass.

## Step 3 — FastAPI, cases, replay, and observability

**Status: Complete**

- [x] Case, append-only audit, and sensor-feed tables
- [x] Human-owned case transitions and owner preservation
- [x] Baseline reset, Scenario A–E replay, and CLI
- [x] FastAPI queue, DMA, case, replay, resilience, quarantine, health, and metrics endpoints
- [x] `tests/test_api_and_scenarios.py` acceptance checks

- Verification: `tests/test_ingest.py tests/test_intelligence.py tests/test_api_and_scenarios.py` — 16 passed.
- All five scenario replays meet their checks, including preserving the original metric timestamp under Scenario C and preserving WO-8831's owner through Scenario E.
- Case transitions append protected audit rows; queue fallback, quarantine counts, health, metrics, and safe wording are verified.
- CLI smoke test passed: `python -m app.cli reset` followed by `python -m app.cli replay B`.

## Step 4 — UI integration

**Status: Complete**

- [x] Moved the provided JalGuard dashboard from `JALGUARD-main/ui/` into the project-root `ui/`.
- [x] Added a Vite package manifest and lockfile; `VITE_API_BASE_URL` defaults to `http://localhost:8000`.
- [x] Replaced demo-only queue and case interactions with live FastAPI requests, including DMA details, audit export, scenarios A–E/reset, fallback, health, metrics, and quarantine.
- [x] Surfaced confidence, five ranking factors, review flags, frozen ranks, role gaps, evidence, and API-provided Bangla alerts.
- [x] Updated the local launcher and UI container build context to use the actual Vite commands and exclude generated dependencies.
- Verification: `cd ui && npm install` completed with 0 vulnerabilities; `cd ui && npm run build` succeeded.
- Browser smoke check: UI loaded live queue and observability; Scenario B showed 10 raw / 6 unique reports and `verification_first`; Scenario C showed GUL-014 frozen and MDP-007's hydraulic role gap; a case assignment and fallback toggle completed through the API.
- Backend regression: `./.venv/bin/python -m scripts.pre_demo_check` — 19 passed; scenario checks and guardrails passed.
- [x] Completed the 8-step manual acceptance checklist on 2026-12-04:
  - Test 1: quarantine has 6 distinct reasons; active metric/report/work-order/pressure tables have 465/5/4/3 records; 448 generated rows provide 56 days for each of 8 DMAs; all 17 original metric rows and values remain present.
  - Test 2: GUL-014 ranks #1, exposes all five factors and evidence (+18.2%, WO-8831 13.4 days, clinic/site impact), CREW-N1 dispatch allocation is capped at two, Bangla alert is present, and banned queue wording is absent.
  - Test 3: UI assigned and escalated CASE-WO-8831 with notes; owner stayed `crew_lead_night`; append-only audit entries plus JSON and CSV audit downloads (HTTP 200, `text/csv` for CSV) verified.
  - Tests 4–6: UI-replayed B/C/A/D/E. B: 10 raw / 6 unique, confidence lowered from 0.915 to 0.45, hydraulic confidence from 0.90 to 0.54, and `verification_first`; the UI shows the flow-conflict explanation and hydraulic confidence. C: GUL stale/frozen with 14:32 caveat and confidence 0.915→0.595; MDP offline with `hydraulic_offline`; DHN live at unchanged 0.915; original 17 row values/timestamps retained. A: JTR billing artifact at rank 3 and confidence 0.50. D: MDP has both physical-leak and heat-surge patterns with separate evidence. E: WO-8831 closed, owner preserved, resolution/audit notes recorded; GUL fell to rank 3.
  - Test 7: UI fallback toggle switched on/off; fallback queue returned 8/8 items with `review_required=true` and confidence 0.25, then normal queue resumed.
  - Test 8: final pre-demo checker — 19 passed, Scenario B/C checks, secret scan, wording scan, and baseline restore all passed. Required judge-facing documents exist; load report records 1,479 requests, p95 442.68 ms, and 0.0% errors.
- UI build after the final evidence-label refinement: `cd ui && npm ci && npm run build` succeeded with 0 dependency vulnerabilities.
- Final state: clean baseline restored (`fallback_mode=false`, ingest `ok`, 8 DMAs, 465 metric rows including 448 generated).

## Step 5 — Deployment, load test, and documentation

**Status: Implemented; Docker acceptance is environment-blocked**

- [x] Added `deploy/Dockerfile.api`, `deploy/Dockerfile.ui`, and root `docker-compose.yml`.
- [x] Added the API healthcheck and UI `VITE_API_BASE_URL` setting.
- [x] Added `tests/load_test.py` (20 async workers, configurable duration, response validation, p50/p95/p99, throughput, and error rate).
- [x] Added `README.md`, `docs/ARCHITECTURE.md`, `docs/DATA_NOTE.md`, and `docs/RESPONSIBLE_DESIGN.md`.
- [x] Ran the full regression suite: `tests/test_ingest.py tests/test_intelligence.py tests/test_api_and_scenarios.py` — 16 passed.
- [x] Local Uvicorn health check returned HTTP 200 with `db_ok=true`, 8 DMAs, and 6 quarantined rows.
- [x] Ran a 30-second local host load test on `GET /api/queue`: 1,479 requests, 48.93 requests/s, p50 406.05 ms, p95 442.68 ms, p99 484.23 ms, 0 errors (0.0%).
- [ ] Docker image build and `docker compose up --build api` healthcheck: not verified because Docker is not installed in this environment (`docker: command not found`).
- [x] Local API + UI launch through `./run.sh` returns the UI at port 5173 and API health at port 8000.
- [ ] Docker image build and full Compose UI launch: not verified because Docker is unavailable in this environment.

The exact load command, output, and host details are in `docs/LOAD_TEST_REPORT.md`. The local load-test result is not a containerized performance claim.

## Submission deliverables and pre-demo rubric crosswalk

- [x] Working end-to-end application: FastAPI and the Vite operator UI were launched together; browser checks covered live queue, DMA detail, case action, scenarios, fallback, and observability.
- [x] Setup/deployment instructions: `README.md` documents dependencies, `./run.sh`, Compose, tests, and replay commands. The local integrated launcher was verified; Docker image/Compose execution remains unverified because Docker is unavailable.
- [x] Architecture/data-flow diagram: `docs/ARCHITECTURE.md` documents Data_Pack → ingestion/quarantine → R1–R4 → fusion → API/UI/case workflow → observability.
- [x] Intelligence evidence/validation: temporal, hydraulic, and citizen roles are named; holdout validation, invalid-row rejection, B conflict, and D combined-pattern evidence are documented and tested.
- [x] Operator app: live ranked queue, five factor scores, evidence/explanations, Bangla alert, DMA detail, and human-owned case workflow are connected to the API.
- [x] Data and responsible-design notes: `docs/DATA_NOTE.md` and `docs/RESPONSIBLE_DESIGN.md` cover generated history, validation limitations, false positives, human review, and no punitive automation.
- [x] Observability: `docs/OBSERVABILITY_EVIDENCE.md` contains captured health, metrics, quarantine rows, and structured logs.
- [x] Resilience: Scenario C stale/offline behavior and the fallback kill-switch were exercised; normal fusion resumes when fallback is disabled.
- [x] Load-test evidence: `docs/LOAD_TEST_REPORT.md` records method, 1,479 requests, p50/p95/p99, throughput, and 0.0% errors.
- [x] Live demo readiness: the eight-step checklist and 19-test pre-demo checker passed; the database is reset to baseline.
- [x] Recommended extras: automated ingest/scenario/API tests, policy/role versions, and JSON/CSV case-audit export are present.
- [ ] Clean-machine Docker/Compose launch: not verified in this environment; run `docker compose up --build` on a Docker-enabled machine before claiming container launch acceptance.

### Pre-demo checklist

- [x] At least two ingest source types and all four signal tables are populated.
- [x] At least three intelligence roles are named and demonstrated; fusion conflict and multi-role signals are shown.
- [x] Ranked factors, multiple evidence-backed patterns, and the two-job CREW-N1 dispatch cap are visible.
- [x] Case owner, status, transitions, immutable audit, and audit exports are verified.
- [x] Scenario B report flood and Scenario C stale/offline feeds are rehearsed.
- [x] Safe wording, human review, fallback, health/metrics, and load-test results are verified.
- [ ] Compose deployment on a clean Docker-enabled machine: still requires external verification.
