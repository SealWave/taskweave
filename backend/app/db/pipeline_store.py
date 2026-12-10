"""
PipelineStore — CRUD operations for Pipeline objects and processed session tracking.
"""
import json
from datetime import datetime
from typing import Optional

from app.db.memory_store import get_connection
from app.models.pipeline import Pipeline


def init_pipeline_tables():
    """Create pipeline-related tables if they don't exist."""
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS pipelines (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            source_db_path TEXT NOT NULL,
            created_at TEXT NOT NULL,
            main_task TEXT,
            main_intent TEXT,
            confidence REAL,
            raw_event_count INTEGER,
            duration_s REAL,
            status TEXT DEFAULT 'raw',
            pipeline_json TEXT NOT NULL
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS processed_sessions (
            session_id TEXT PRIMARY KEY,
            db_path TEXT NOT NULL,
            processed_at TEXT NOT NULL,
            pipeline_id TEXT,
            FOREIGN KEY(pipeline_id) REFERENCES pipelines(id)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS pipeline_ingestion_traces (
            pipeline_id TEXT PRIMARY KEY,
            trace_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY(pipeline_id) REFERENCES pipelines(id)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS capture_ingestion_status (
            session_id TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            error_code TEXT NOT NULL,
            message TEXT NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 1,
            updated_at TEXT NOT NULL
        )
    """)

    # Add name column if it doesn't exist (safe migration)
    try:
        cursor.execute("ALTER TABLE pipelines ADD COLUMN name TEXT")
    except Exception:
        pass  # column already exists

    conn.commit()
    conn.close()


def save_pipeline(pipeline: Pipeline) -> None:
    """Insert or replace a pipeline record."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT OR REPLACE INTO pipelines
            (id, session_id, source_db_path, created_at, main_task, main_intent,
             confidence, raw_event_count, duration_s, status, pipeline_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        pipeline.id,
        pipeline.session_id,
        pipeline.source_db_path,
        pipeline.created_at,
        pipeline.main_task,
        pipeline.main_intent,
        pipeline.confidence,
        pipeline.raw_event_count,
        pipeline.duration_s,
        pipeline.status,
        json.dumps(pipeline.to_dict()),
    ))
    conn.commit()
    conn.close()


def mark_session_processed(session_id: str, db_path: str, pipeline_id: str) -> None:
    """Record that a session has been processed so it won't be re-processed."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT OR REPLACE INTO processed_sessions (session_id, db_path, processed_at, pipeline_id)
        VALUES (?, ?, ?, ?)
    """, (session_id, db_path, datetime.now().isoformat(), pipeline_id))
    cursor.execute("DELETE FROM capture_ingestion_status WHERE session_id = ?", (session_id,))
    conn.commit()
    conn.close()


def record_capture_ingestion_retry(session_id: str, error_code: str, message: str) -> None:
    """Persist a safe, user-visible retry status without retaining provider details."""
    conn = get_connection()
    try:
        conn.execute("""INSERT INTO capture_ingestion_status
            (session_id, status, error_code, message, attempts, updated_at)
            VALUES (?, 'retrying', ?, ?, 1, ?)
            ON CONFLICT(session_id) DO UPDATE SET
                status = 'retrying', error_code = excluded.error_code,
                message = excluded.message, attempts = capture_ingestion_status.attempts + 1,
                updated_at = excluded.updated_at""",
                     (session_id, error_code, message, datetime.now().isoformat()))
        conn.commit()
    finally:
        conn.close()


def get_capture_ingestion_statuses() -> dict[str, dict]:
    conn = get_connection()
    try:
        rows = conn.execute("""SELECT session_id, status, error_code, message, attempts, updated_at
            FROM capture_ingestion_status""").fetchall()
    finally:
        conn.close()
    return {row[0]: {"status": row[1], "error_code": row[2], "message": row[3],
                     "attempts": row[4], "updated_at": row[5]} for row in rows}


def get_processed_session_ids() -> set[str]:
    """Return the set of session IDs already processed."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT session_id FROM processed_sessions")
    rows = cursor.fetchall()
    conn.close()
    return {row[0] for row in rows}


def get_processed_session_links() -> dict[str, str]:
    """Return trusted capture-session to pipeline associations.

    The association is written only after ingestion succeeds.  Keeping this
    lookup in the store avoids making the capture API infer a relationship
    from names, timestamps, or other display metadata.
    """
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """SELECT session_id, pipeline_id FROM processed_sessions
           WHERE pipeline_id IS NOT NULL AND pipeline_id != ''"""
    )
    rows = cursor.fetchall()
    conn.close()
    return {row[0]: row[1] for row in rows}


def get_pipeline_by_id(pipeline_id: str) -> Optional[Pipeline]:
    """Load a Pipeline by its ID."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT pipeline_json FROM pipelines WHERE id = ?", (pipeline_id,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    return Pipeline.from_dict(json.loads(row[0]))


def list_pipelines(limit: int = 50) -> list[dict]:
    """Return summary rows (not full JSON) for the most recent pipelines."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT id, session_id, main_task, confidence, status, created_at, raw_event_count
        FROM pipelines
        ORDER BY created_at DESC
        LIMIT ?
    """, (limit,))
    rows = cursor.fetchall()
    conn.close()
    return [
        {
            "id": r[0],
            "session_id": r[1],
            "main_task": r[2],
            "confidence": r[3],
            "status": r[4],
            "created_at": r[5],
            "raw_event_count": r[6],
        }
        for r in rows
    ]


def update_pipeline_status(pipeline_id: str, status: str) -> None:
    """Update the status field of a pipeline."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE pipelines SET status = ? WHERE id = ?",
        (status, pipeline_id)
    )
    conn.commit()
    conn.close()


def delete_pipeline(pipeline_id: str) -> None:
    """Delete a pipeline and its processed_sessions entry. No-op if not found."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM pipelines WHERE id = ?", (pipeline_id,))
    cursor.execute("DELETE FROM processed_sessions WHERE pipeline_id = ?", (pipeline_id,))
    conn.commit()
    conn.close()


def rename_pipeline(pipeline_id: str, name: str) -> None:
    """Set a human-readable name for a pipeline."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE pipelines SET name = ? WHERE id = ?", (name.strip(), pipeline_id))
    conn.commit()
    conn.close()


def save_ingestion_trace(pipeline_id: str, trace_json: str) -> None:
    """Persist the AI annotation trace for a pipeline."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT OR REPLACE INTO pipeline_ingestion_traces (pipeline_id, trace_json, created_at)
        VALUES (?, ?, ?)
    """, (pipeline_id, trace_json, datetime.now().isoformat()))
    conn.commit()
    conn.close()


def get_ingestion_trace(pipeline_id: str) -> Optional[str]:
    """Return the raw trace JSON string for a pipeline's ingestion run, or None."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT trace_json FROM pipeline_ingestion_traces WHERE pipeline_id = ?",
        (pipeline_id,)
    )
    row = cursor.fetchone()
    conn.close()
    return row[0] if row else None
