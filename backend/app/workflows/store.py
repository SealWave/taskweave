"""Editable workflow drafts and immutable published revisions."""

import json
import uuid
from datetime import datetime, timezone

from app.db import memory_store
from app.workflows.schema import WorkflowDocument, validate_graph


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def init_workflow_tables() -> None:
    conn = memory_store.get_connection()
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS workflow_drafts (
            id TEXT PRIMARY KEY,
            pipeline_id TEXT,
            version INTEGER NOT NULL,
            document_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS workflow_revisions (
            id TEXT PRIMARY KEY,
            draft_id TEXT NOT NULL,
            revision_number INTEGER NOT NULL,
            document_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(draft_id, revision_number)
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS workflow_revisions_by_draft ON workflow_revisions(draft_id, revision_number)")
        conn.commit()
    finally:
        conn.close()


def _draft_from_row(row) -> dict | None:
    if row is None:
        return None
    return {"id": row[0], "pipeline_id": row[1], "version": row[2],
            "document": json.loads(row[3]), "created_at": row[4], "updated_at": row[5]}


def create_draft(document: WorkflowDocument, pipeline_id: str | None) -> dict:
    draft_id, timestamp = str(uuid.uuid4()), _now()
    conn = memory_store.get_connection()
    try:
        conn.execute("""INSERT INTO workflow_drafts
            (id, pipeline_id, version, document_json, created_at, updated_at)
            VALUES (?, ?, 1, ?, ?, ?)""",
            (draft_id, pipeline_id, document.model_dump_json(), timestamp, timestamp))
        conn.commit()
    finally:
        conn.close()
    return get_draft(draft_id)


def get_draft(draft_id: str) -> dict | None:
    conn = memory_store.get_connection()
    try:
        row = conn.execute("""SELECT id, pipeline_id, version, document_json,
            created_at, updated_at FROM workflow_drafts WHERE id = ?""", (draft_id,)).fetchone()
        return _draft_from_row(row)
    finally:
        conn.close()


def update_draft(draft_id: str, document: WorkflowDocument, expected_version: int) -> dict:
    conn = memory_store.get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT version FROM workflow_drafts WHERE id = ?", (draft_id,)).fetchone()
        if row is None:
            raise KeyError("Workflow draft not found")
        if row[0] != expected_version:
            raise ValueError("Workflow draft version conflict")
        conn.execute("""UPDATE workflow_drafts SET version = version + 1,
            document_json = ?, updated_at = ? WHERE id = ?""",
            (document.model_dump_json(), _now(), draft_id))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return get_draft(draft_id)


def publish_draft(draft_id: str, expected_version: int) -> dict:
    conn = memory_store.get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT version, document_json FROM workflow_drafts WHERE id = ?", (draft_id,)).fetchone()
        if row is None:
            raise KeyError("Workflow draft not found")
        if row[0] != expected_version:
            raise ValueError("Workflow draft version conflict")
        document = WorkflowDocument.model_validate_json(row[1])
        from app.workflows.composition import expand_static_bot_calls
        document = expand_static_bot_calls(document)
        validate_graph(document)
        next_number = conn.execute("""SELECT COALESCE(MAX(revision_number), 0) + 1
            FROM workflow_revisions WHERE draft_id = ?""", (draft_id,)).fetchone()[0]
        revision_id, timestamp = str(uuid.uuid4()), _now()
        conn.execute("""INSERT INTO workflow_revisions
            (id, draft_id, revision_number, document_json, created_at)
            VALUES (?, ?, ?, ?, ?)""",
            (revision_id, draft_id, next_number, document.model_dump_json(), timestamp))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return get_revision(revision_id)


def get_revision(revision_id: str) -> dict | None:
    conn = memory_store.get_connection()
    try:
        row = conn.execute("""SELECT id, draft_id, revision_number, document_json,
            created_at FROM workflow_revisions WHERE id = ?""", (revision_id,)).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    return {"id": row[0], "draft_id": row[1], "revision_number": row[2],
            "document": json.loads(row[3]), "created_at": row[4]}
