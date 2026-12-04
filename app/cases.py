import json
import logging
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from jsonschema import Draft202012Validator, FormatChecker

from app.db import DB_PATH, connect, initialize_db
from app.ingest.validator import SCHEMAS_DIR


logger = logging.getLogger("app.cases")
_TRANSITIONS = {
    "assigned": {"open", "assigned", "acknowledged", "escalated"},
    "acknowledged": {"open", "assigned"},
    "escalated": {"open", "assigned", "acknowledged", "escalated"},
    "closed": {"open", "assigned", "acknowledged", "escalated"},
}


def seed_initial_cases(db_path: str | Path = DB_PATH) -> int:
    connection = connect(db_path)
    created = 0
    try:
        initialize_db(connection)
        with connection:
            orders = connection.execute(
                "SELECT wo_id, dma_id, opened_at, assignee_role, priority_hint "
                "FROM work_orders WHERE status = 'open' ORDER BY wo_id"
            ).fetchall()
            for order in orders:
                case_id = f"CASE-{order['wo_id']}"
                cursor = connection.execute(
                    "INSERT OR IGNORE INTO cases "
                    "(case_id, dma_id, wo_id, status, owner, priority_rank, "
                    "created_at, updated_at) VALUES (?, ?, ?, 'open', ?, ?, ?, ?)",
                    (
                        case_id,
                        order["dma_id"],
                        order["wo_id"],
                        order["assignee_role"],
                        _priority_rank(order["priority_hint"]),
                        order["opened_at"],
                        order["opened_at"],
                    ),
                )
                if cursor.rowcount:
                    _append_audit(
                        connection,
                        case_id,
                        "system:baseline",
                        "created",
                        None,
                        "open",
                        order["assignee_role"],
                        "Seeded from an open baseline work order",
                        order["opened_at"],
                    )
                    created += 1
        return created
    finally:
        connection.close()


def create_case(
    dma_id: str,
    actor: str,
    wo_id: str | None = None,
    owner: str | None = None,
    notes: str | None = None,
    priority_rank: int | None = None,
    db_path: str | Path = DB_PATH,
) -> dict[str, Any]:
    _require_actor(actor)
    connection = _open(db_path)
    case_id = f"CASE-{uuid.uuid4().hex}"
    now = _now()
    try:
        with connection:
            if connection.execute(
                "SELECT 1 FROM dma_master WHERE dma_id = ?", (dma_id,)
            ).fetchone() is None:
                raise ValueError(f"Unknown dma_id: {dma_id}")
            if wo_id:
                order = connection.execute(
                    "SELECT dma_id FROM work_orders WHERE wo_id = ?", (wo_id,)
                ).fetchone()
                if order is None:
                    raise ValueError(f"Unknown work order: {wo_id}")
                if order["dma_id"] != dma_id:
                    raise ValueError("work order belongs to a different DMA")
            connection.execute(
                "INSERT INTO cases "
                "(case_id, dma_id, wo_id, status, owner, priority_rank, notes, "
                "created_at, updated_at) VALUES (?, ?, ?, 'open', ?, ?, ?, ?, ?)",
                (
                    case_id,
                    dma_id,
                    wo_id,
                    owner,
                    priority_rank,
                    notes,
                    now,
                    now,
                ),
            )
            _append_audit(
                connection, case_id, actor, "created", None, "open", owner, notes, now
            )
        return get_case(case_id, db_path)
    finally:
        connection.close()


def assign(
    case_id: str,
    owner: str,
    crew_id: str | None,
    actor: str,
    notes: str | None = None,
    db_path: str | Path = DB_PATH,
) -> dict[str, Any]:
    _require_actor(actor)
    if not owner or not owner.strip():
        raise ValueError("owner is required for assignment")
    return _transition(
        case_id,
        "assigned",
        actor,
        notes,
        db_path,
        owner=owner.strip(),
        assigned_crew_id=crew_id,
    )


def acknowledge(
    case_id: str,
    actor: str,
    notes: str | None = None,
    db_path: str | Path = DB_PATH,
) -> dict[str, Any]:
    _require_actor(actor)
    return _transition(case_id, "acknowledged", actor, notes, db_path)


def escalate(
    case_id: str,
    actor: str,
    notes: str | None = None,
    db_path: str | Path = DB_PATH,
) -> dict[str, Any]:
    _require_actor(actor)
    return _transition(case_id, "escalated", actor, notes, db_path)


def close(
    case_id: str,
    actor: str,
    resolution_code: str,
    notes: str | None,
    closed_at: str | None = None,
    db_path: str | Path = DB_PATH,
) -> dict[str, Any]:
    _require_actor(actor)
    if not resolution_code or not resolution_code.strip():
        raise ValueError("resolution_code is required to close a case")
    timestamp = _timestamp(closed_at) if closed_at else _now()
    return _transition(
        case_id,
        "closed",
        actor,
        notes,
        db_path,
        resolution_code=resolution_code.strip(),
        closed_at=timestamp,
    )


def merge_work_order_update(
    update: Mapping[str, Any],
    actor: str = "scenario:E",
    db_path: str | Path = DB_PATH,
) -> dict[str, Any]:
    _require_actor(actor)
    schema_path = SCHEMAS_DIR / "work_order_update.schema.json"
    with schema_path.open(encoding="utf-8") as schema_file:
        schema = json.load(schema_file)
    errors = list(
        Draft202012Validator(
            schema, format_checker=FormatChecker()
        ).iter_errors(dict(update))
    )
    if errors:
        raise ValueError(f"Invalid work-order update: {errors[0].message}")

    connection = _open(db_path)
    try:
        with connection:
            order = connection.execute(
                "SELECT * FROM work_orders WHERE wo_id = ?", (update["wo_id"],)
            ).fetchone()
            if order is None:
                raise ValueError(f"Unknown work order: {update['wo_id']}")
            fields = ("status", "closed_at", "resolution_code", "notes")
            changes = {key: update[key] for key in fields if key in update}
            if changes:
                assignments = ", ".join(f"{key} = ?" for key in changes)
                connection.execute(
                    f"UPDATE work_orders SET {assignments} WHERE wo_id = ?",
                    (*changes.values(), update["wo_id"]),
                )

            case = connection.execute(
                "SELECT * FROM cases WHERE wo_id = ?", (update["wo_id"],)
            ).fetchone()
            if case is None:
                raise ValueError(
                    f"No case was seeded for work order {update['wo_id']}"
                )
            if update["status"] == "closed" and case["status"] != "closed":
                _transition_in_connection(
                    connection,
                    case,
                    "closed",
                    actor,
                    update.get("notes"),
                    resolution_code=update.get("resolution_code"),
                    closed_at=_timestamp(update.get("closed_at")) if update.get("closed_at") else _now(),
                )
        return get_case(str(case["case_id"]), db_path)
    finally:
        connection.close()


def get_case(case_id: str, db_path: str | Path = DB_PATH) -> dict[str, Any]:
    connection = _open(db_path)
    try:
        row = connection.execute(
            "SELECT * FROM cases WHERE case_id = ?", (case_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"Unknown case: {case_id}")
        return _case_with_audit(connection, dict(row))
    finally:
        connection.close()


def list_cases(
    db_path: str | Path = DB_PATH, include_closed: bool = True
) -> list[dict[str, Any]]:
    connection = _open(db_path)
    try:
        where = "" if include_closed else "WHERE status != 'closed'"
        cases = connection.execute(
            f"SELECT * FROM cases {where} ORDER BY created_at, case_id"
        ).fetchall()
        return [
            _case_with_audit(connection, dict(case))
            for case in cases
        ]
    finally:
        connection.close()


def _transition(
    case_id: str,
    action: str,
    actor: str,
    notes: str | None,
    db_path: str | Path,
    owner: str | None = None,
    assigned_crew_id: str | None = None,
    resolution_code: str | None = None,
    closed_at: str | None = None,
) -> dict[str, Any]:
    connection = _open(db_path)
    try:
        with connection:
            case = connection.execute(
                "SELECT * FROM cases WHERE case_id = ?", (case_id,)
            ).fetchone()
            if case is None:
                raise KeyError(f"Unknown case: {case_id}")
            _transition_in_connection(
                connection,
                case,
                action,
                actor,
                notes,
                owner=owner,
                assigned_crew_id=assigned_crew_id,
                resolution_code=resolution_code,
                closed_at=closed_at,
            )
        return get_case(case_id, db_path)
    finally:
        connection.close()


def _transition_in_connection(
    connection: sqlite3.Connection,
    case: sqlite3.Row,
    action: str,
    actor: str,
    notes: str | None,
    owner: str | None = None,
    assigned_crew_id: str | None = None,
    resolution_code: str | None = None,
    closed_at: str | None = None,
) -> None:
    from_status = str(case["status"])
    if from_status not in _TRANSITIONS.get(action, set()):
        raise ValueError(f"Cannot {action} a case from status {from_status}")
    timestamp = closed_at or _now()
    next_owner = owner if action == "assigned" else case["owner"]
    next_crew = (
        assigned_crew_id
        if action == "assigned" and assigned_crew_id is not None
        else case["assigned_crew_id"]
    )
    next_notes = notes if notes is not None else case["notes"]
    next_resolution = (
        resolution_code
        if action == "closed" and resolution_code is not None
        else case["resolution_code"]
    )
    next_closed_at = timestamp if action == "closed" else case["closed_at"]
    connection.execute(
        "UPDATE cases SET status = ?, owner = ?, assigned_crew_id = ?, "
        "resolution_code = ?, notes = ?, updated_at = ?, closed_at = ? "
        "WHERE case_id = ?",
        (
            action,
            next_owner,
            next_crew,
            next_resolution,
            next_notes,
            timestamp,
            next_closed_at,
            case["case_id"],
        ),
    )
    _append_audit(
        connection,
        str(case["case_id"]),
        actor,
        action,
        from_status,
        action,
        next_owner,
        notes,
        timestamp,
    )


def _append_audit(
    connection: sqlite3.Connection,
    case_id: str,
    actor: str,
    action: str,
    from_status: str | None,
    to_status: str,
    owner: str | None,
    notes: str | None,
    timestamp: str,
) -> None:
    connection.execute(
        "INSERT INTO case_audit_log "
        "(case_id, actor, action, from_status, to_status, owner, notes, ts) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (case_id, actor, action, from_status, to_status, owner, notes, timestamp),
    )
    logger.info(
        "%s",
        json.dumps(
            {
                "event": "case.transition",
                "case_id": case_id,
                "from_status": from_status,
                "to_status": to_status,
                "owner": owner,
            },
            sort_keys=True,
        ),
    )


def _case_with_audit(
    connection: sqlite3.Connection, case: dict[str, Any]
) -> dict[str, Any]:
    case["audit_history"] = [
        dict(row)
        for row in connection.execute(
            "SELECT id, actor, action, from_status, to_status, owner, notes, ts "
            "FROM case_audit_log WHERE case_id = ? ORDER BY id",
            (case["case_id"],),
        )
    ]
    return case


def _open(db_path: str | Path) -> sqlite3.Connection:
    connection = connect(db_path)
    initialize_db(connection)
    return connection


def _priority_rank(priority: str | None) -> int | None:
    return {"high": 1, "medium": 2, "low": 3}.get(str(priority).lower())


def _require_actor(actor: str) -> None:
    if not actor or not actor.strip():
        raise ValueError("actor is required for human-owned case transitions")


def _timestamp(value: str) -> str:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError(f"Invalid ISO-8601 timestamp: {value}") from error
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )
