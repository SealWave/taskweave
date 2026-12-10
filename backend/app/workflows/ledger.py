"""Append-only, user-visible agent and workflow conversation events."""

import json
import os
import re
from datetime import datetime, timezone

from app.db import memory_store


_SECRET_KEY = re.compile(r"(apikey|secret|password|token|authorization|credential)", re.I)
_BEARER_VALUE = re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]{8,}={0,2}\b", re.I)
_API_KEY_VALUE = re.compile(r"\b(?:sk|rk|pk)-[A-Za-z0-9_-]{12,}\b")
_SUBJECT_TYPES = {"pipeline", "plan", "workflow", "run", "model_profile", "agent_definition", "agent_permission"}
_EVENT_TYPES = {"message", "tool_request", "tool_result", "decision", "correction", "error", "approval",
                "workflow_draft_compiled", "agent_start", "agent_done", "agent_usage", "plan_complete",
                "goal"}


def _validate_usage_fields(value) -> None:
    """Permit only exact, non-negative provider usage counters through secret-key checks."""
    if isinstance(value, dict):
        for key, item in value.items():
            normalized = re.sub(r"[^a-z0-9]", "", key.lower())
            if normalized in {"inputtokens", "outputtokens", "totaltokens"}:
                if item is not None and (not isinstance(item, int) or isinstance(item, bool) or item < 0):
                    raise ValueError("Token usage counts must be non-negative integers or null")
                continue
            if _SECRET_KEY.search(normalized):
                raise ValueError("Conversation payload contains a secret-shaped field")
            _validate_usage_fields(item)
    elif isinstance(value, list):
        for item in value:
            _validate_usage_fields(item)


def _reject_secrets(value) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if _SECRET_KEY.search(re.sub(r"[^a-z0-9]", "", key.lower())):
                raise ValueError("Conversation payload contains a secret-shaped field")
            _reject_secrets(item)
    elif isinstance(value, list):
        for item in value:
            _reject_secrets(item)


def _known_secret_values() -> tuple[str, ...]:
    """Return non-trivial credential values without ever serializing their names."""
    return tuple(value for name, value in os.environ.items()
                 if _SECRET_KEY.search(re.sub(r"[^a-z0-9]", "", name.lower())) and len(value) >= 8)


def redact_public(value):
    """Redact credential-like values and report the public paths that changed."""
    known_values = _known_secret_values()
    fields: list[str] = []

    def visit(item, path):
        if isinstance(item, str):
            redacted = _BEARER_VALUE.sub("[redacted bearer]", item)
            redacted = _API_KEY_VALUE.sub("[redacted key]", redacted)
            for secret in known_values:
                redacted = redacted.replace(secret, "[redacted credential]")
            if redacted != item:
                fields.append(path)
            return redacted
        if isinstance(item, dict):
            return {key: visit(child, f"{path}.{key}") for key, child in item.items()}
        if isinstance(item, list):
            return [visit(child, f"{path}[{index}]") for index, child in enumerate(item)]
        return item

    return visit(value, "$"), fields


def init_ledger_table() -> None:
    conn = memory_store.get_connection()
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS conversation_events (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            subject_type TEXT NOT NULL,
            subject_id TEXT NOT NULL,
            actor TEXT NOT NULL,
            event_type TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )""")
        conn.execute("""CREATE INDEX IF NOT EXISTS conversation_events_by_subject
            ON conversation_events(subject_type, subject_id, seq)""")
        conn.commit()
    finally:
        conn.close()


def append_event(subject_type: str, subject_id: str, actor: str, event_type: str, payload: dict) -> dict:
    if subject_type not in _SUBJECT_TYPES or not subject_id or len(subject_id) > 128:
        raise ValueError("Invalid conversation subject")
    if not actor or len(actor) > 128 or event_type not in _EVENT_TYPES:
        raise ValueError("Invalid conversation actor or event type")
    if not isinstance(payload, dict):
        raise ValueError("Conversation payload must be an object")
    _validate_usage_fields(payload)
    public_payload, redacted_fields = redact_public(payload)
    if redacted_fields:
        public_payload = {**public_payload, "redacted_fields": redacted_fields}
    encoded = json.dumps(public_payload, allow_nan=False, separators=(",", ":"))
    if len(encoded) > 65536:
        raise ValueError("Conversation payload is too large")
    created_at = datetime.now(timezone.utc).isoformat()
    conn = memory_store.get_connection()
    try:
        cursor = conn.execute("""INSERT INTO conversation_events
            (subject_type, subject_id, actor, event_type, payload_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)""",
            (subject_type, subject_id, actor, event_type, encoded, created_at))
        conn.commit()
        seq = cursor.lastrowid
    finally:
        conn.close()
    return {"seq": seq, "subject_type": subject_type, "subject_id": subject_id,
            "actor": actor, "event_type": event_type, "payload": public_payload, "created_at": created_at}


def _event_rows(subject_type: str, subject_id: str, after_seq: int = 0, limit: int | None = None) -> list[dict]:
    if subject_type not in _SUBJECT_TYPES or not subject_id:
        raise ValueError("Invalid conversation subject")
    if not isinstance(after_seq, int) or after_seq < 0:
        raise ValueError("Invalid event cursor or limit")
    conn = memory_store.get_connection()
    try:
        query = """SELECT seq, actor, event_type, payload_json, created_at
            FROM conversation_events WHERE subject_type = ? AND subject_id = ? AND seq > ?
            ORDER BY seq ASC"""
        rows = conn.execute(query, (subject_type, subject_id, after_seq)).fetchall() if limit is None else conn.execute(
            query + " LIMIT ?", (subject_type, subject_id, after_seq, limit)
        ).fetchall()
    finally:
        conn.close()
    return [{"seq": row[0], "subject_type": subject_type, "subject_id": subject_id,
             "actor": row[1], "event_type": row[2], "payload": json.loads(row[3]),
             "created_at": row[4]} for row in rows]


def list_events(subject_type: str, subject_id: str) -> list[dict]:
    """Return all events, preserving the original ledger API behavior."""
    return _event_rows(subject_type, subject_id)


def list_events_page(subject_type: str, subject_id: str, limit: int = 50, after_seq: int = 0) -> dict:
    """Fetch an ordered keyset page and report the next sequence cursor."""
    if not 1 <= limit <= 100:
        raise ValueError("Limit must be between 1 and 100")
    rows = _event_rows(subject_type, subject_id, after_seq, limit + 1)
    has_more = len(rows) > limit
    data = rows[:limit]
    return {"data": data, "pagination": {"next_cursor": data[-1]["seq"] if has_more and data else None,
                                          "has_more": has_more}}
