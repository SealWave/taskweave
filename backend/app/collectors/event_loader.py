"""
EventLoader — reads all unprocessed OpenAdapt sessions and normalizes events.

Replaces the single-session, latest-DB-only approach of openadapt_client.py.
Supports multi-session ingestion with deduplication via processed_sessions table.
"""
import sqlite3
import os
import glob
import math
import json
from datetime import datetime
from typing import Optional

from app.processing.privacy import should_exclude_event

OPENADAPT_CAPTURES_DIR = os.path.expanduser("~/.openadapt/captures")


def get_all_openadapt_dbs() -> list[str]:
    """Return paths to all OpenAdapt SQLite DBs, sorted by modification time (oldest first).
    Handles both old-style *.db and new-style recording.db captures."""
    root = os.path.realpath(OPENADAPT_CAPTURES_DIR)
    if not os.path.isdir(root):
        return []
    # New openadapt_capture format: each session dir has recording.db
    recording_dbs = glob.glob(
        os.path.join(OPENADAPT_CAPTURES_DIR, "**", "recording.db"), recursive=True
    )
    # Legacy: any .db file
    legacy_dbs = glob.glob(
        os.path.join(OPENADAPT_CAPTURES_DIR, "**", "*.db"), recursive=True
    )
    # Merge, deduplicate
    all_dbs = []
    for candidate in {*recording_dbs, *legacy_dbs}:
        try:
            resolved = os.path.realpath(candidate)
            if os.path.commonpath((root, resolved)) != root or not os.path.isfile(resolved):
                continue
            all_dbs.append(resolved)
        except (OSError, ValueError):
            continue
    all_dbs.sort(key=lambda path: os.path.getmtime(path))
    return all_dbs


def _session_id_from_path(db_path: str) -> str:
    """Derive a stable session ID from the DB file path.
    For recording.db files, use the parent directory name as session ID.
    """
    if os.path.basename(db_path) == "recording.db":
        # New openadapt_capture format: use parent dir relative to captures root
        rel = os.path.relpath(os.path.dirname(db_path), OPENADAPT_CAPTURES_DIR)
        return rel.replace(os.sep, "/")
    # Legacy: use the file path relative to captures root
    rel = os.path.relpath(db_path, OPENADAPT_CAPTURES_DIR)
    return rel.replace(os.sep, "/")


def _timestamp_to_float(val) -> float:
    """Normalize OpenAdapt timestamp (float unix or string) to float."""
    if val is None:
        return 0.0
    try:
        return float(val)
    except (TypeError, ValueError):
        return 0.0


def _optional_finite_float(val) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    try:
        number = float(val)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _recording_screen_geometry(cursor) -> dict | None:
    """Read only the versioned monitor coordinate contract from recording metadata."""
    try:
        columns = {row[1] for row in cursor.execute("PRAGMA table_info(recording)")}
        required = {"monitor_width", "monitor_height"}
        if not required.issubset(columns):
            return None
        selected = ["monitor_width", "monitor_height"]
        selected.append("pixel_ratio" if "pixel_ratio" in columns else "NULL AS pixel_ratio")
        selected.append("config" if "config" in columns else "NULL AS config")
        row = cursor.execute(f"SELECT {', '.join(selected)} FROM recording LIMIT 1").fetchone()
        if row is None:
            return None
        width_value = _optional_finite_float(row[0])
        height_value = _optional_finite_float(row[1])
        if (width_value is None or not width_value.is_integer() or width_value <= 0
                or height_value is None or not height_value.is_integer() or height_value <= 0):
            return None
        width, height = int(width_value), int(height_value)
        config = row[3]
        try:
            config = json.loads(config) if isinstance(config, str) else config
        except (TypeError, json.JSONDecodeError):
            return None
        ratio = _optional_finite_float(row[2])
        if ratio is None and isinstance(config, dict):
            ratio = _optional_finite_float(config.get("pixel_ratio"))
        ratio = 1.0 if ratio is None else ratio
        if ratio <= 0:
            return None
        # Window-scoped recordings use frame-relative coordinates. Until their
        # window bounds are retained end-to-end, mark that space unsupported.
        window_capture = isinstance(config, dict) and bool(
            config.get("window_capture") or config.get("capture_window"))
        return {
            "schema_version": 1,
            "width": width,
            "height": height,
            "pixel_ratio": ratio,
            "coordinate_space": "window_pixels" if window_capture else "monitor_pixels",
        }
    except sqlite3.Error:
        return None


def load_events_from_db(db_path: str, privacy_filter: bool = True) -> list[dict]:
    """
    Load all action events from a single OpenAdapt DB file.
    Returns normalized event dicts.
    """
    events = []
    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        recording_task_description = ""
        recording_columns = {row[1] for row in cursor.execute("PRAGMA table_info(recording)")}
        if "task_description" in recording_columns:
            description_row = cursor.execute(
                "SELECT task_description FROM recording ORDER BY id LIMIT 1"
            ).fetchone()
            if description_row and isinstance(description_row[0], str):
                recording_task_description = description_row[0].strip()[:500]

        # Scroll deltas exist in some OpenAdapt generations but not all.
        # Select them when present, and represent old schemas as missing data.
        action_columns = {row[1] for row in cursor.execute("PRAGMA table_info(action_event)")}
        screen_geometry = _recording_screen_geometry(cursor)
        scroll_dx = "ae.mouse_dx" if "mouse_dx" in action_columns else "NULL"
        scroll_dy = "ae.mouse_dy" if "mouse_dy" in action_columns else "NULL"
        button_column = next((name for name in ("mouse_button_name", "mouse_button", "button", "button_name")
                              if name in action_columns), None)
        mouse_button = f"ae.{button_column}" if button_column else "NULL"

        window_columns = {row[1] for row in cursor.execute("PRAGMA table_info(window_event)")}
        window_join = ""
        window_title = "NULL"
        window_left = window_top = window_width = window_height = "NULL"
        if "title" in window_columns:
            window_title = "we.title"
            if "window_event_id" in action_columns and "id" in window_columns:
                window_join = "LEFT JOIN window_event we ON ae.window_event_id = we.id"
            elif "window_event_timestamp" in action_columns and "timestamp" in window_columns:
                window_join = "LEFT JOIN window_event we ON ae.window_event_timestamp = we.timestamp"
            if window_join:
                window_left = "we.left" if "left" in window_columns else "NULL"
                window_top = "we.top" if "top" in window_columns else "NULL"
                window_width = "we.width" if "width" in window_columns else "NULL"
                window_height = "we.height" if "height" in window_columns else "NULL"
            else:
                window_title = "NULL"

        # Prefer OpenAdapt's explicit window_event_id link. Timestamp matching is
        # retained only for older recording schemas that have no foreign key.
        cursor.execute(f"""
            SELECT
                ae.timestamp,
                ae.name AS action_name,
                ae.key_char,
                ae.key_name,
                ae.mouse_x,
                ae.mouse_y,
                {scroll_dx} AS mouse_dx,
                {scroll_dy} AS mouse_dy,
                {mouse_button} AS mouse_button,
                {window_title} AS window_title,
                {window_left} AS window_left,
                {window_top} AS window_top,
                {window_width} AS window_width,
                {window_height} AS window_height
            FROM action_event ae
            {window_join}
            ORDER BY ae.timestamp ASC
        """)

        rows = cursor.fetchall()
        conn.close()

        for row in rows:
            ts = _timestamp_to_float(row["timestamp"])
            action_name = row["action_name"] or ""
            key_char = row["key_char"]
            key_name = row["key_name"]
            mouse_x = row["mouse_x"]
            mouse_y = row["mouse_y"]
            mouse_button = row["mouse_button"]
            if mouse_button and str(action_name).lower() == "press":
                action_name = "mousedown"
            elif mouse_button and str(action_name).lower() == "release":
                action_name = "mouseup"
            window_title = row["window_title"] or "Unknown Window"

            # Derive app name heuristic from window title
            app_name = ""
            if window_title and window_title != "Unknown Window":
                parts = window_title.split(" - ")
                app_name = parts[-1] if len(parts) > 1 else window_title.split()[-1]

            if privacy_filter and should_exclude_event(app_name, window_title):
                continue

            rectangle = tuple(row[name] for name in
                               ("window_left", "window_top", "window_width", "window_height"))
            window_geometry = None
            if (window_title != "Unknown Window"
                    and all(isinstance(value, (int, float)) and math.isfinite(float(value))
                            for value in rectangle)
                    and rectangle[2] > 0 and rectangle[3] > 0):
                window_geometry = {
                    "schema_version": 1, "coordinate_space": "monitor_pixels",
                    "title": window_title, "left": float(rectangle[0]),
                    "top": float(rectangle[1]), "width": float(rectangle[2]),
                    "height": float(rectangle[3]),
                }

            events.append({
                "timestamp": ts,
                "action_name": action_name,
                "key_char": key_char,
                "key_name": key_name,
                "mouse_x": mouse_x,
                "mouse_y": mouse_y,
                "mouse_dx": _optional_finite_float(row["mouse_dx"]),
                "mouse_dy": _optional_finite_float(row["mouse_dy"]),
                "mouse_button": mouse_button,
                "window_title": window_title,
                "window_geometry": window_geometry,
                "app_name": app_name,
                "screen_geometry": screen_geometry,
                "recording_task_description": recording_task_description,
            })

    except Exception as e:
        print(f"EventLoader: error reading {db_path}: {e}")

    return events


def load_screenshots_from_db(db_path: str) -> list[dict]:
    """
    Load screenshots from recording database.
    
    Args:
        db_path: Path to recording.db file
    
    Returns:
        List of screenshot dicts with timestamp and png_data
    """
    screenshots = []
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        
        # Check if screenshot table exists
        table_check = cursor.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='screenshot'"
        ).fetchone()
        
        if not table_check:
            conn.close()
            return []
        
        # Load screenshots with non-null png_data
        cursor.execute("""
            SELECT id, timestamp, png_data
            FROM screenshot
            WHERE png_data IS NOT NULL
            ORDER BY timestamp ASC
        """)
        
        for row in cursor.fetchall():
            screenshots.append({
                "id": row[0],
                "timestamp": _timestamp_to_float(row[1]),
                "png_data": row[2],  # Raw PNG bytes
            })
        
        conn.close()
    except sqlite3.Error as e:
        print(f"EventLoader: error reading screenshots from {db_path}: {e}")
    
    return screenshots


def load_unprocessed_sessions() -> list[dict]:
    """
    Return list of {session_id, db_path, events, screenshots} for sessions not yet in processed_sessions.
    """
    from app.db.pipeline_store import get_processed_session_ids

    all_dbs = get_all_openadapt_dbs()
    processed = get_processed_session_ids()

    unprocessed = []
    for db_path in all_dbs:
        session_id = _session_id_from_path(db_path)
        if session_id in processed:
            continue
        events = load_events_from_db(db_path)
        if not events:
            continue
        
        # Load screenshots (may be empty if not captured)
        screenshots = load_screenshots_from_db(db_path)
        
        unprocessed.append({
            "session_id": session_id,
            "db_path": db_path,
            "events": events,
            "screenshots": screenshots,
        })

    return unprocessed
