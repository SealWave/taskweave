"""Append-only, user-visible desktop run state independent of process handles."""

import json
import uuid
from datetime import datetime, timezone

from app.db import memory_store


_TERMINAL = {"completed", "verified", "failed", "cancelled", "unknown_outcome"}
_STATUSES = {"pending", "running", *_TERMINAL}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def init_desktop_runs() -> None:
    conn = memory_store.get_connection()
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS desktop_runs (
            id TEXT PRIMARY KEY, workflow_revision_id TEXT NOT NULL, grant_id TEXT NOT NULL,
            operation TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS desktop_run_events (
            seq INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, event_json TEXT NOT NULL,
            FOREIGN KEY(run_id) REFERENCES desktop_runs(id)
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS desktop_run_events_by_run ON desktop_run_events(run_id, seq)")
        columns = {row[1] for row in conn.execute("PRAGMA table_info(desktop_runs)")}
        if "parent_agent_run_id" not in columns:
            conn.execute("ALTER TABLE desktop_runs ADD COLUMN parent_agent_run_id TEXT")
        conn.execute("CREATE INDEX IF NOT EXISTS desktop_runs_by_parent_agent ON desktop_runs(parent_agent_run_id)")
        conn.commit()
    finally:
        conn.close()


def create_desktop_run(workflow_revision_id: str, grant_id: str, operation: str,
                       parent_agent_run_id: str | None = None) -> dict:
    if parent_agent_run_id is not None and (
            not isinstance(parent_agent_run_id, str) or not parent_agent_run_id
            or len(parent_agent_run_id) > 128):
        raise ValueError("Parent agent run ID must be a non-empty string of at most 128 characters")
    timestamp = _now()
    run = {"id": str(uuid.uuid4()), "workflow_revision_id": workflow_revision_id,
           "parent_agent_run_id": parent_agent_run_id,
           "grant_id": grant_id, "operation": operation, "status": "pending",
           "created_at": timestamp, "updated_at": timestamp}
    conn = memory_store.get_connection()
    try:
        conn.execute("""INSERT INTO desktop_runs
            (id, workflow_revision_id, grant_id, operation, status, created_at, updated_at,
             parent_agent_run_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                     (run["id"], run["workflow_revision_id"], run["grant_id"], run["operation"],
                      run["status"], timestamp, timestamp, parent_agent_run_id))
        conn.execute("INSERT INTO desktop_run_events (run_id, event_json) VALUES (?, ?)",
                     (run["id"], json.dumps({"type": "pending", "at": timestamp,
                                             **({"parent_agent_run_id": parent_agent_run_id}
                                                if parent_agent_run_id else {})})))
        conn.commit()
    finally:
        conn.close()
    return {**run, "events": [{"type": "pending", "at": timestamp}]}


def append_desktop_run_event(run_id: str, event_type: str, details: dict | None = None) -> None:
    if event_type not in {"started", "verification_failed", *(_TERMINAL)}:
        raise ValueError("Invalid desktop run event")
    timestamp = _now()
    event = {"type": event_type, "at": timestamp, **(details or {})}
    status = "running" if event_type in {"started", "verification_failed"} else event_type
    conn = memory_store.get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT status FROM desktop_runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            raise ValueError("Desktop run not found")
        if row[0] in _TERMINAL:
            raise ValueError("Desktop run is terminal")
        conn.execute("INSERT INTO desktop_run_events (run_id, event_json) VALUES (?, ?)",
                     (run_id, json.dumps(event, separators=(",", ":"))))
        conn.execute("UPDATE desktop_runs SET status = ?, updated_at = ? WHERE id = ?",
                     (status, timestamp, run_id))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_desktop_run(run_id: str) -> dict | None:
    conn = memory_store.get_connection()
    try:
        row = conn.execute("""SELECT id, workflow_revision_id, grant_id, operation, status, created_at, updated_at,
                                    parent_agent_run_id
            FROM desktop_runs WHERE id = ?""", (run_id,)).fetchone()
        events = conn.execute("SELECT event_json FROM desktop_run_events WHERE run_id = ? ORDER BY seq", (run_id,)).fetchall()
    finally:
        conn.close()
    if row is None:
        return None
    return {"id": row[0], "workflow_revision_id": row[1], "grant_id": row[2], "operation": row[3],
            "status": row[4], "created_at": row[5], "updated_at": row[6],
            "parent_agent_run_id": row[7],
            "events": [json.loads(item[0]) for item in events]}


def list_desktop_runs(limit: int = 100) -> list[dict]:
    """Return bounded audit summaries; event details remain available per run."""
    conn = memory_store.get_connection()
    try:
        rows = conn.execute("""SELECT id FROM desktop_runs ORDER BY created_at DESC LIMIT ?""",
                            (max(1, min(limit, 100)),)).fetchall()
    finally:
        conn.close()
    return [run for (run_id,) in rows if (run := get_desktop_run(run_id)) is not None]


def list_active_desktop_runs() -> list[dict]:
    conn = memory_store.get_connection()
    try:
        rows = conn.execute("SELECT id FROM desktop_runs WHERE status IN ('pending','running')").fetchall()
    finally:
        conn.close()
    return [run for (run_id,) in rows if (run := get_desktop_run(run_id)) is not None]
