"""Durable metadata for planning conversations associated with a pipeline."""

import base64
import json
from datetime import datetime, timezone
import uuid

from app.db.memory_store import get_connection


class ConversationConflict(Exception):
    pass


def init_conversations_table() -> None:
    conn = get_connection()
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS pipeline_conversations (
            id TEXT PRIMARY KEY,
            pipeline_id TEXT NOT NULL,
            status TEXT NOT NULL,
            goal TEXT,
            plan_id TEXT,
            error TEXT,
            model_call_count INTEGER NOT NULL DEFAULT 0,
            input_tokens INTEGER,
            output_tokens INTEGER,
            total_tokens INTEGER,
            usage_availability TEXT NOT NULL DEFAULT 'unavailable',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS pipeline_conversations_by_pipeline ON pipeline_conversations(pipeline_id, created_at DESC, id DESC)")
        # In-process background tasks do not survive a backend restart.
        conn.execute("UPDATE pipeline_conversations SET status = 'failed', error = 'Backend restarted before planning finished', updated_at = ? WHERE status IN ('queued', 'running')",
                     (datetime.now(timezone.utc).isoformat(),))
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_active_conversation_per_pipeline ON pipeline_conversations(pipeline_id) WHERE status IN ('queued', 'running')")
        conn.commit()
    finally:
        conn.close()


def cursor_encode(value: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(value, separators=(",", ":")).encode()).decode().rstrip("=")


def cursor_decode(cursor: str | None) -> dict | None:
    if cursor is None:
        return None
    try:
        return json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
    except Exception as exc:
        raise ValueError("Cursor is invalid") from exc


def create_conversation(pipeline_id: str, goal: str | None = None) -> dict:
    now = datetime.now(timezone.utc).isoformat()
    conversation_id = str(uuid.uuid4())
    conn = get_connection()
    try:
        conn.execute("""INSERT INTO pipeline_conversations
            (id, pipeline_id, status, goal, created_at, updated_at)
            VALUES (?, ?, 'queued', ?, ?, ?)""", (conversation_id, pipeline_id, goal, now, now))
        conn.commit()
    except Exception as exc:
        conn.rollback()
        if "one_active_conversation_per_pipeline" in str(exc) or "UNIQUE constraint failed" in str(exc):
            raise ConversationConflict("A planning run is already active for this pipeline") from exc
        raise
    finally:
        conn.close()
    return get_conversation(conversation_id)


def get_conversation(conversation_id: str) -> dict | None:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM pipeline_conversations WHERE id = ?", (conversation_id,)).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    keys = ["id", "pipeline_id", "status", "goal", "plan_id", "error", "model_call_count",
            "input_tokens", "output_tokens", "total_tokens", "usage_availability", "created_at", "updated_at"]
    result = dict(zip(keys, row))
    result["token_usage"] = {"input_tokens": result.pop("input_tokens"),
                             "output_tokens": result.pop("output_tokens"),
                             "total_tokens": result.pop("total_tokens"),
                             "availability": result.pop("usage_availability"),
                             "model_calls": result["model_call_count"]}
    return result


def update_conversation(conversation_id: str, **fields) -> dict | None:
    allowed = {"status", "plan_id", "error", "model_call_count", "input_tokens", "output_tokens",
               "total_tokens", "usage_availability"}
    changes = {key: value for key, value in fields.items() if key in allowed}
    if not changes:
        return get_conversation(conversation_id)
    changes["updated_at"] = datetime.now(timezone.utc).isoformat()
    assignments = ", ".join(f"{key} = ?" for key in changes)
    conn = get_connection()
    try:
        conn.execute(f"UPDATE pipeline_conversations SET {assignments} WHERE id = ?",
                     (*changes.values(), conversation_id))
        conn.commit()
    finally:
        conn.close()
    return get_conversation(conversation_id)


def update_usage_summary(conversation_id: str, records: list[dict]) -> dict | None:
    def exact_sum(key):
        values = [record.get(key) for record in records]
        return sum(values) if values and all(isinstance(value, int) and not isinstance(value, bool) for value in values) else None
    seen = any(record.get("usage_available") for record in records)
    complete = bool(records) and all(record.get("input_tokens") is not None and record.get("output_tokens") is not None
                                      for record in records)
    availability = "available" if complete else ("partial" if seen else "unavailable")
    return update_conversation(conversation_id, model_call_count=len(records),
                               input_tokens=exact_sum("input_tokens"), output_tokens=exact_sum("output_tokens"),
                               total_tokens=exact_sum("total_tokens"), usage_availability=availability)


def list_conversations(pipeline_id: str, limit: int = 20, cursor: str | None = None) -> dict:
    if not 1 <= limit <= 100:
        raise ValueError("Limit must be between 1 and 100")
    decoded = cursor_decode(cursor)
    conn = get_connection()
    try:
        if decoded is None:
            rows = conn.execute("""SELECT * FROM pipeline_conversations WHERE pipeline_id = ?
                ORDER BY created_at DESC, id DESC LIMIT ?""", (pipeline_id, limit + 1)).fetchall()
        else:
            stamp, conversation_id = decoded.get("created_at"), decoded.get("id")
            if not isinstance(stamp, str) or not isinstance(conversation_id, str):
                raise ValueError("Cursor is invalid")
            rows = conn.execute("""SELECT * FROM pipeline_conversations WHERE pipeline_id = ?
                AND (created_at < ? OR (created_at = ? AND id < ?))
                ORDER BY created_at DESC, id DESC LIMIT ?""",
                (pipeline_id, stamp, stamp, conversation_id, limit + 1)).fetchall()
    finally:
        conn.close()
    has_more = len(rows) > limit
    rows = rows[:limit]
    data = []
    for row in rows:
        keys = ["id", "pipeline_id", "status", "goal", "plan_id", "error", "model_call_count",
                "input_tokens", "output_tokens", "total_tokens", "usage_availability", "created_at", "updated_at"]
        item = dict(zip(keys, row))
        item["token_usage"] = {"input_tokens": item.pop("input_tokens"),
                               "output_tokens": item.pop("output_tokens"),
                               "total_tokens": item.pop("total_tokens"),
                               "availability": item.pop("usage_availability"),
                               "model_calls": item["model_call_count"]}
        data.append(item)
    next_cursor = cursor_encode({"created_at": data[-1]["created_at"], "id": data[-1]["id"]}) if has_more and data else None
    return {"data": data, "pagination": {"next_cursor": next_cursor, "has_more": has_more}}
