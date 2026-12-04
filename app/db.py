import sqlite3
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = PROJECT_ROOT / "neurahack.sqlite3"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS dma_master (
    dma_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    zone_code TEXT NOT NULL,
    centroid_lat REAL NOT NULL,
    centroid_lon REAL NOT NULL,
    population_est INTEGER,
    pipe_km_est REAL,
    parent_dma_id TEXT
);

CREATE TABLE IF NOT EXISTS critical_sites (
    site_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    site_type TEXT NOT NULL,
    dma_id TEXT NOT NULL,
    lat REAL NOT NULL,
    lon REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS crews (
    crew_id TEXT PRIMARY KEY,
    crew_name TEXT NOT NULL,
    crew_type TEXT NOT NULL,
    assignee_role TEXT,
    shift TEXT NOT NULL,
    shift_start TEXT NOT NULL,
    shift_end TEXT NOT NULL,
    status TEXT NOT NULL,
    base_zone_code TEXT,
    max_jobs_per_shift INTEGER
);

CREATE TABLE IF NOT EXISTS landmark_gazetteer (
    landmark_id TEXT PRIMARY KEY,
    landmark TEXT NOT NULL,
    aliases TEXT NOT NULL,
    dma_id TEXT NOT NULL,
    lat REAL NOT NULL,
    lon REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS dma_metrics (
    dma_id TEXT NOT NULL,
    ts TEXT NOT NULL,
    metered_consumption_kl REAL NOT NULL,
    night_flow_kl_h REAL NOT NULL,
    inflow_kl REAL,
    data_quality_flags TEXT NOT NULL,
    generated INTEGER NOT NULL DEFAULT 0 CHECK (generated IN (0, 1)),
    PRIMARY KEY (dma_id, ts)
);

CREATE TABLE IF NOT EXISTS citizen_reports (
    report_id TEXT PRIMARY KEY,
    ts TEXT NOT NULL,
    channel TEXT NOT NULL,
    text TEXT NOT NULL,
    language TEXT NOT NULL,
    landmark TEXT,
    dma_id_hint TEXT,
    lat REAL,
    lon REAL,
    duplicate_of TEXT
);

CREATE TABLE IF NOT EXISTS work_orders (
    wo_id TEXT PRIMARY KEY,
    dma_id TEXT NOT NULL,
    opened_at TEXT NOT NULL,
    type TEXT NOT NULL,
    status TEXT NOT NULL,
    priority_hint TEXT,
    sla_hours_remaining REAL,
    assignee_role TEXT,
    closed_at TEXT,
    resolution_code TEXT,
    notes TEXT
);

CREATE TABLE IF NOT EXISTS pressure_events (
    event_id TEXT PRIMARY KEY,
    dma_id TEXT NOT NULL,
    ts_start TEXT NOT NULL,
    ts_end TEXT,
    severity TEXT NOT NULL,
    pressure_kpa REAL NOT NULL,
    sensor_id TEXT,
    feed_status TEXT
);

CREATE TABLE IF NOT EXISTS ingest_quarantine (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_file TEXT NOT NULL,
    row_index INTEGER NOT NULL,
    reason TEXT NOT NULL,
    raw_snippet TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS ground_truth_validation (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_file TEXT NOT NULL,
    row_index INTEGER NOT NULL,
    dma_id TEXT,
    ts TEXT,
    ground_truth_tag TEXT,
    UNIQUE (source_file, row_index)
);

CREATE TABLE IF NOT EXISTS cases (
    case_id TEXT PRIMARY KEY,
    dma_id TEXT NOT NULL,
    wo_id TEXT,
    status TEXT NOT NULL CHECK (
        status IN ('open', 'assigned', 'acknowledged', 'escalated', 'closed')
    ),
    owner TEXT,
    assigned_crew_id TEXT,
    priority_rank INTEGER,
    resolution_code TEXT,
    notes TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    closed_at TEXT
);

CREATE TABLE IF NOT EXISTS case_audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id TEXT NOT NULL REFERENCES cases(case_id),
    actor TEXT NOT NULL,
    action TEXT NOT NULL CHECK (
        action IN ('created', 'assigned', 'acknowledged', 'escalated', 'closed')
    ),
    from_status TEXT,
    to_status TEXT NOT NULL,
    owner TEXT,
    notes TEXT,
    ts TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sensor_feed_status (
    dma_id TEXT NOT NULL,
    sensor_id TEXT NOT NULL,
    feed_status TEXT NOT NULL CHECK (feed_status IN ('live', 'stale', 'offline')),
    last_live_at TEXT,
    overlay_ts TEXT,
    global_ingest_status TEXT NOT NULL DEFAULT 'ok'
        CHECK (global_ingest_status IN ('ok', 'degraded', 'down')),
    PRIMARY KEY (dma_id, sensor_id)
);

CREATE INDEX IF NOT EXISTS idx_cases_dma_status ON cases(dma_id, status);
CREATE INDEX IF NOT EXISTS idx_case_audit_case_ts ON case_audit_log(case_id, ts);

CREATE TRIGGER IF NOT EXISTS case_audit_log_immutable_update
BEFORE UPDATE ON case_audit_log
BEGIN
    SELECT RAISE(ABORT, 'case_audit_log is append-only');
END;

CREATE TRIGGER IF NOT EXISTS case_audit_log_immutable_delete
BEFORE DELETE ON case_audit_log
BEGIN
    SELECT RAISE(ABORT, 'case_audit_log is append-only');
END;
"""


def connect(db_path: str | Path = DB_PATH) -> sqlite3.Connection:
    connection = sqlite3.connect(str(db_path))
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize_db(connection: sqlite3.Connection) -> None:
    connection.executescript(_SCHEMA)
    connection.commit()
