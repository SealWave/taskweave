"""Draft and immutable-revision persistence for typed bot definitions."""

import json
import base64
import uuid
from datetime import datetime, timezone

from app.bots.contracts import BotDefinition
from app.db import memory_store


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def init_bot_tables() -> None:
    conn = memory_store.get_connection()
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS bot_drafts (
            id TEXT PRIMARY KEY,
            version INTEGER NOT NULL,
            definition_json TEXT NOT NULL,
            source_pipeline_id TEXT,
            source_task_node_id TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""")
        columns = {row[1] for row in conn.execute("PRAGMA table_info(bot_drafts)")}
        if "source_pipeline_id" not in columns:
            conn.execute("ALTER TABLE bot_drafts ADD COLUMN source_pipeline_id TEXT")
        if "source_task_node_id" not in columns:
            conn.execute("ALTER TABLE bot_drafts ADD COLUMN source_task_node_id TEXT")
        conn.execute("""CREATE TABLE IF NOT EXISTS bot_revisions (
            id TEXT PRIMARY KEY,
            draft_id TEXT NOT NULL,
            revision_number INTEGER NOT NULL,
            definition_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(draft_id, revision_number)
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS bot_revisions_by_draft ON bot_revisions(draft_id, revision_number)")
        conn.commit()
    finally:
        conn.close()


def _draft_from_row(row) -> dict | None:
    if row is None:
        return None
    return {"id": row[0], "version": row[1], "definition": json.loads(row[2]),
            "source_pipeline_id": row[3], "source_task_node_id": row[4],
            "created_at": row[5], "updated_at": row[6]}


def get_bot_draft(draft_id: str) -> dict | None:
    conn = memory_store.get_connection()
    try:
        row = conn.execute("""SELECT id, version, definition_json, source_pipeline_id,
            source_task_node_id, created_at, updated_at
            FROM bot_drafts WHERE id = ?""", (draft_id,)).fetchone()
    finally:
        conn.close()
    return _draft_from_row(row)


def list_bot_drafts(limit: int = 20, cursor: str | None = None) -> dict:
    if not 1 <= limit <= 100:
        raise ValueError("Limit must be between 1 and 100")
    decoded = None
    if cursor is not None:
        try:
            decoded = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        except Exception as exc:
            raise ValueError("Cursor is invalid") from exc
        if not isinstance(decoded, dict) or not isinstance(decoded.get("updated_at"), str) or not isinstance(decoded.get("id"), str):
            raise ValueError("Cursor is invalid")
    conn = memory_store.get_connection()
    try:
        if decoded is None:
            rows = conn.execute("""SELECT id, version, definition_json, source_pipeline_id,
                source_task_node_id, created_at, updated_at
                FROM bot_drafts ORDER BY updated_at DESC, id DESC LIMIT ?""", (limit + 1,)).fetchall()
        else:
            stamp, draft_id = decoded["updated_at"], decoded["id"]
            rows = conn.execute("""SELECT id, version, definition_json, source_pipeline_id,
                source_task_node_id, created_at, updated_at
                FROM bot_drafts WHERE updated_at < ? OR (updated_at = ? AND id < ?)
                ORDER BY updated_at DESC, id DESC LIMIT ?""", (stamp, stamp, draft_id, limit + 1)).fetchall()
    finally:
        conn.close()
    has_more = len(rows) > limit
    drafts = [_draft_from_row(row) for row in rows[:limit]]
    next_cursor = None
    if has_more and drafts:
        encoded = json.dumps({"updated_at": drafts[-1]["updated_at"], "id": drafts[-1]["id"]}, separators=(",", ":"))
        next_cursor = base64.urlsafe_b64encode(encoded.encode()).decode().rstrip("=")
    return {"data": drafts, "pagination": {"next_cursor": next_cursor, "has_more": has_more}}


def create_bot_draft(definition: BotDefinition, source_pipeline_id: str | None = None,
                     source_task_node_id: str | None = None) -> dict:
    draft_id, timestamp = str(uuid.uuid4()), _now()
    conn = memory_store.get_connection()
    try:
        conn.execute("""INSERT INTO bot_drafts
            (id, version, definition_json, source_pipeline_id, source_task_node_id,
             created_at, updated_at) VALUES (?, 1, ?, ?, ?, ?, ?)""",
            (draft_id, definition.model_dump_json(), source_pipeline_id, source_task_node_id,
             timestamp, timestamp))
        conn.commit()
    finally:
        conn.close()
    return get_bot_draft(draft_id)


def update_bot_draft(draft_id: str, definition: BotDefinition, expected_version: int) -> dict:
    conn = memory_store.get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT version FROM bot_drafts WHERE id = ?", (draft_id,)).fetchone()
        if row is None:
            raise KeyError("Bot draft not found")
        if row[0] != expected_version:
            raise ValueError("Bot draft version conflict")
        conn.execute("""UPDATE bot_drafts SET version = version + 1,
            definition_json = ?, updated_at = ? WHERE id = ?""",
            (definition.model_dump_json(), _now(), draft_id))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return get_bot_draft(draft_id)


def get_bot_revision(revision_id: str) -> dict | None:
    conn = memory_store.get_connection()
    try:
        row = conn.execute("""SELECT id, draft_id, revision_number, definition_json, created_at
            FROM bot_revisions WHERE id = ?""", (revision_id,)).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    return {"id": row[0], "draft_id": row[1], "revision_number": row[2],
            "definition": json.loads(row[3]), "created_at": row[4]}


def publish_bot_draft(draft_id: str, expected_version: int) -> dict:
    conn = memory_store.get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT version, definition_json FROM bot_drafts WHERE id = ?", (draft_id,)).fetchone()
        if row is None:
            raise KeyError("Bot draft not found")
        if row[0] != expected_version:
            raise ValueError("Bot draft version conflict")
        BotDefinition.model_validate_json(row[1])
        revision_number = conn.execute("""SELECT COALESCE(MAX(revision_number), 0) + 1
            FROM bot_revisions WHERE draft_id = ?""", (draft_id,)).fetchone()[0]
        revision_id, timestamp = str(uuid.uuid4()), _now()
        conn.execute("""INSERT INTO bot_revisions
            (id, draft_id, revision_number, definition_json, created_at)
            VALUES (?, ?, ?, ?, ?)""", (revision_id, draft_id, revision_number, row[1], timestamp))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return get_bot_revision(revision_id)
