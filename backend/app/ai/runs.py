"""Durable state for saved-agent executions.

The model call itself runs in a FastAPI background task.  This small store is
the hand-off between the HTTP request, the worker, and the frontend poller.
It intentionally stores redacted public results and bounded lifecycle events,
not raw model transcripts or credentials.
"""
import json
import uuid
from datetime import datetime, timedelta, timezone
from threading import Event, Thread
from typing import Any

from app.db import memory_store
from app.workflows.ledger import append_event, redact_public

_TERMINAL = {"completed", "verified", "failed", "cancelled", "stopped", "blocked", "unknown_outcome"}
_MAX_EVENTS = 100
_WORKER_LEASE_SECONDS = 90


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _lease_expiry() -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=_WORKER_LEASE_SECONDS)).isoformat()


def init_agent_run_tables() -> None:
    conn = memory_store.get_connection()
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS agent_runtime_runs (
            id TEXT PRIMARY KEY,
            agent_id TEXT NOT NULL,
            status TEXT NOT NULL,
            run_json TEXT NOT NULL,
            cancel_requested INTEGER NOT NULL DEFAULT 0,
            worker_claimed INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            lease_expires_at TEXT
        )""")
        columns = {row[1] for row in conn.execute("PRAGMA table_info(agent_runtime_runs)")}
        if "lease_expires_at" not in columns:
            conn.execute("ALTER TABLE agent_runtime_runs ADD COLUMN lease_expires_at TEXT")
        conn.execute("CREATE INDEX IF NOT EXISTS agent_runtime_runs_updated ON agent_runtime_runs(updated_at)")
        conn.execute("CREATE INDEX IF NOT EXISTS agent_runtime_runs_lease ON agent_runtime_runs(status, lease_expires_at)")
        _backfill_missing_agent_leases(conn)
        conn.commit()
    finally:
        conn.close()


def _backfill_missing_agent_leases(conn) -> None:
    rows = conn.execute("""SELECT id, updated_at FROM agent_runtime_runs
        WHERE status IN ('pending', 'running') AND lease_expires_at IS NULL""").fetchall()
    for run_id, updated_at in rows:
        try:
            base = datetime.fromisoformat(updated_at)
            if base.tzinfo is None:
                base = base.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            base = datetime.now(timezone.utc) - timedelta(seconds=_WORKER_LEASE_SECONDS)
        expiry = (base + timedelta(seconds=_WORKER_LEASE_SECONDS)).isoformat()
        conn.execute("UPDATE agent_runtime_runs SET lease_expires_at = ? WHERE id = ? AND lease_expires_at IS NULL",
                     (expiry, run_id))


def create_agent_run(agent_id: str, execution: dict[str, Any], prompt: str,
                     allowed_tools: list[str] | None = None) -> dict[str, Any]:
    run_id = str(uuid.uuid4())
    now = _now()
    public_prompt, _ = redact_public(prompt)
    value = {"run_id": run_id, "agent_id": agent_id, "execution": execution,
             "allowed_tools": list(allowed_tools or []),
             "prompt": public_prompt, "events": [], "model_calls": 0}
    conn = memory_store.get_connection()
    try:
        conn.execute("""INSERT INTO agent_runtime_runs
            (id, agent_id, status, run_json, created_at, updated_at, lease_expires_at)
            VALUES (?, ?, 'pending', ?, ?, ?, ?)""",
                     (run_id, agent_id, json.dumps(value, allow_nan=False), now, now,
                      _lease_expiry()))
        conn.commit()
    finally:
        conn.close()
    append_event("run", run_id, "runtime", "decision", {"status": "pending", "execution": execution})
    return get_agent_run(run_id)  # type: ignore[return-value]


def get_agent_run(run_id: str) -> dict[str, Any] | None:
    conn = memory_store.get_connection()
    try:
        row = conn.execute("""SELECT agent_id, status, run_json, cancel_requested, created_at, updated_at,
                                    lease_expires_at
                            FROM agent_runtime_runs WHERE id = ?""", (run_id,)).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    value = json.loads(row[2])
    return {**value, "status": row[1], "cancel_requested": bool(row[3]),
            "created_at": row[4], "updated_at": row[5], "lease_expires_at": row[6]}


def list_active_agent_runs() -> list[dict[str, Any]]:
    conn = memory_store.get_connection()
    try:
        rows = conn.execute(
            "SELECT id FROM agent_runtime_runs WHERE status NOT IN "
            "('completed','verified','failed','cancelled','stopped','blocked','unknown_outcome')"
        ).fetchall()
    finally:
        conn.close()
    return [run for (run_id,) in rows if (run := get_agent_run(run_id)) is not None]


def claim_agent_run(run_id: str) -> bool:
    conn = memory_store.get_connection()
    try:
        cursor = conn.execute("""UPDATE agent_runtime_runs
            SET worker_claimed = 1, status = 'running', updated_at = ?, lease_expires_at = ?
            WHERE id = ? AND status = 'pending' AND worker_claimed = 0
              AND cancel_requested = 0""", (_now(), _lease_expiry(), run_id))
        conn.commit()
        return cursor.rowcount == 1
    finally:
        conn.close()


def is_cancel_requested(run_id: str) -> bool:
    conn = memory_store.get_connection()
    try:
        row = conn.execute("SELECT cancel_requested FROM agent_runtime_runs WHERE id = ?", (run_id,)).fetchone()
        return bool(row and row[0])
    finally:
        conn.close()


def renew_agent_run_lease(run_id: str) -> bool:
    conn = memory_store.get_connection()
    try:
        cursor = conn.execute("""UPDATE agent_runtime_runs SET lease_expires_at = ?, updated_at = ?
            WHERE id = ? AND status IN ('pending', 'running')""",
                              (_lease_expiry(), _now(), run_id))
        conn.commit()
        return cursor.rowcount == 1
    finally:
        conn.close()


def start_agent_run_heartbeat(run_id: str, interval_seconds: float = 30) -> tuple[Event, Thread]:
    """Renew a claimed worker lease while model or desktop calls are in flight."""
    stopped = Event()

    def heartbeat() -> None:
        while not stopped.wait(interval_seconds):
            try:
                if not renew_agent_run_lease(run_id):
                    return
            except Exception:
                # Let the run continue; recovery remains the fallback if the
                # process cannot refresh durable liveness state.
                continue

    thread = Thread(target=heartbeat, name=f"pcos-agent-lease-{run_id[:8]}", daemon=True)
    thread.start()
    return stopped, thread


def set_agent_child_workflow(run_id: str, workflow_run_id: str) -> dict[str, Any] | None:
    """Persist the typed workflow child before its worker starts."""
    return _update(run_id, "running", child_workflow_run_id=workflow_run_id)


def set_agent_active_desktop_run(run_id: str, desktop_run_id: str | None) -> dict[str, Any] | None:
    """Track the broker action that an agent Stop request may need to terminate."""
    return _update(run_id, "running", active_desktop_run_id=desktop_run_id)


def request_cancel_agent_run(run_id: str) -> dict[str, Any] | None:
    requested = False
    conn = memory_store.get_connection()
    try:
        row = conn.execute("SELECT status, worker_claimed FROM agent_runtime_runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            return None
        if row[0] not in _TERMINAL:
            now = _now()
            terminal = row[0] == "pending" and not row[1]
            conn.execute("""UPDATE agent_runtime_runs SET cancel_requested = 1, status = ?, updated_at = ?,
                lease_expires_at = CASE WHEN ? THEN NULL ELSE lease_expires_at END WHERE id = ?""",
                         ("cancelled" if terminal else row[0], now, int(terminal), run_id))
            conn.commit()
            requested = True
    finally:
        conn.close()
    if requested:
        append_event("run", run_id, "user", "decision", {"operation": "stop_requested"})
    return get_agent_run(run_id)


def _update(run_id: str, status: str, *, cancel_status_precedence: bool = False,
            **changes: Any) -> dict[str, Any] | None:
    conn = memory_store.get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT status, run_json, cancel_requested FROM agent_runtime_runs WHERE id = ?",
                           (run_id,)).fetchone()
        if row is None:
            conn.commit()
            return None
        current_status, encoded, cancel_requested = row
        current = json.loads(encoded)
        # Terminal state is immutable. This also prevents a progress callback
        # that read stale state from reviving a run after its worker finished.
        if current_status in _TERMINAL:
            conn.commit()
            return get_agent_run(run_id)
        final_status = ("cancelled" if cancel_status_precedence and cancel_requested
                        and status in {"completed", "unknown_outcome"} else status)
        current.update(changes)
        now = _now()
        lease = None if final_status in _TERMINAL else _lease_expiry()
        conn.execute("""UPDATE agent_runtime_runs
            SET status = ?, run_json = ?, updated_at = ?, lease_expires_at = ? WHERE id = ?""",
                     (final_status, json.dumps(current, allow_nan=False), now, lease, run_id))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return get_agent_run(run_id)


def add_agent_event(run_id: str, event: dict[str, Any]) -> None:
    current = get_agent_run(run_id)
    if current is None:
        return
    public, _ = redact_public(event)
    events = current.get("events", [])
    events.append(public)
    _update(run_id, current["status"], events=events[-_MAX_EVENTS:])


def finish_agent_run(run_id: str, status: str, *, result: Any = None,
                     error: str | None = None, model_calls: int = 0,
                     desktop_actions: list[dict[str, Any]] | None = None,
                     goal_verification: dict[str, Any] | None = None) -> dict[str, Any] | None:
    if status not in _TERMINAL:
        raise ValueError("Invalid terminal agent run status")
    value: dict[str, Any] = {"model_calls": model_calls}
    if result is not None:
        value["result"], value["redacted_fields"] = redact_public(result)
    if error:
        value["error"] = error
    if desktop_actions is not None:
        value["desktop_actions"] = redact_public(desktop_actions)[0]
    if goal_verification is not None:
        value["goal_verification"] = redact_public(goal_verification)[0]
    return _update(run_id, status, cancel_status_precedence=True, **value)


def recover_expired_agent_runs(now: str | None = None) -> list[str]:
    """Settle abandoned runs only after their persisted worker lease expires."""
    cutoff = now or _now()
    recovered: list[tuple[str, str, str]] = []
    conn = memory_store.get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        rows = conn.execute("""SELECT id, status, run_json, cancel_requested, worker_claimed
            FROM agent_runtime_runs
            WHERE status IN ('pending', 'running') AND lease_expires_at IS NOT NULL
              AND lease_expires_at <= ?""", (cutoff,)).fetchall()
        for run_id, status, encoded, cancel_requested, worker_claimed in rows:
            run = json.loads(encoded)
            if status == "pending" and not worker_claimed:
                final_status = "cancelled" if cancel_requested else "failed"
                reason = "worker_never_started"
            else:
                # Desktop permission means an input may have reached the OS just
                # before a crash, even if the action result was not persisted.
                may_have_side_effect = (
                    "desktop_control" in run.get("allowed_tools", [])
                    or bool(run.get("active_desktop_run_id"))
                    or bool(run.get("desktop_actions"))
                    or bool(run.get("child_workflow_run_id"))
                )
                final_status = ("unknown_outcome" if may_have_side_effect else
                                "cancelled" if cancel_requested else "failed")
                reason = "worker_lease_expired"
            timestamp = _now()
            lifecycle_event = {"event": "recovered", "status": final_status,
                               "reason": reason, "at": timestamp}
            events = run.get("events", [])
            events.append(lifecycle_event)
            run["events"] = events[-_MAX_EVENTS:]
            run["recovery_reason"] = reason
            conn.execute("""UPDATE agent_runtime_runs
                SET status = ?, run_json = ?, updated_at = ?, lease_expires_at = NULL
                WHERE id = ? AND status IN ('pending', 'running')""",
                         (final_status, json.dumps(run, allow_nan=False), timestamp, run_id))
            recovered.append((run_id, final_status, reason))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    for run_id, status, reason in recovered:
        try:
            append_event("run", run_id, "runtime", "decision",
                         {"operation": "recovered_after_worker_loss", "status": status,
                          "reason": reason})
        except Exception:
            # The run row remains the durable recovery record if ledger I/O fails.
            pass
    return [run_id for run_id, _status, _reason in recovered]
