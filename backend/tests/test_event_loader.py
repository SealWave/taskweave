import sqlite3
import os
import tempfile
import pytest
from app.collectors.event_loader import load_events_from_db, _session_id_from_path, get_all_openadapt_dbs


def _make_openadapt_db(path: str):
    """Create a minimal OpenAdapt-like DB for testing."""
    conn = sqlite3.connect(path)
    conn.execute(
        """CREATE TABLE action_event (
        timestamp REAL, name TEXT, key_char TEXT, key_name TEXT,
        mouse_x INTEGER, mouse_y INTEGER, window_event_timestamp REAL
    )"""
    )
    conn.execute(
        """CREATE TABLE window_event (
        timestamp REAL, title TEXT
    )"""
    )
    conn.execute("INSERT INTO window_event VALUES (1.0, 'Google Chrome')")
    conn.execute(
        "INSERT INTO action_event VALUES (1.0, 'click', NULL, NULL, 100, 200, 1.0)"
    )
    conn.execute(
        "INSERT INTO action_event VALUES (1.5, 'type', 'H', NULL, NULL, NULL, 1.0)"
    )
    conn.execute(
        "INSERT INTO action_event VALUES (1.6, 'type', 'i', NULL, NULL, NULL, 1.0)"
    )
    conn.commit()
    conn.close()


def test_load_events_returns_list(tmp_path):
    db = str(tmp_path / "test.db")
    _make_openadapt_db(db)
    events = load_events_from_db(db, privacy_filter=False)
    assert len(events) == 3


def test_load_events_timestamps_float(tmp_path):
    db = str(tmp_path / "test.db")
    _make_openadapt_db(db)
    events = load_events_from_db(db, privacy_filter=False)
    for e in events:
        assert isinstance(e["timestamp"], float)


def test_load_events_reads_scroll_deltas_when_openadapt_schema_has_them(tmp_path):
    db = tmp_path / "scroll.db"
    conn = sqlite3.connect(db)
    conn.execute("""CREATE TABLE action_event (
        timestamp REAL, name TEXT, key_char TEXT, key_name TEXT,
        mouse_x REAL, mouse_y REAL, mouse_dx REAL, mouse_dy REAL,
        window_event_timestamp REAL)""")
    conn.execute("CREATE TABLE window_event (timestamp REAL, title TEXT)")
    conn.execute("INSERT INTO window_event VALUES (1.0, 'Firefox')")
    conn.execute("INSERT INTO action_event VALUES (1.0, 'scroll', NULL, NULL, 50, 60, 0, -120, 1.0)")
    conn.commit()
    conn.close()

    events = load_events_from_db(str(db), privacy_filter=False)

    assert events[0]["mouse_dx"] == 0.0
    assert events[0]["mouse_dy"] == -120.0


def test_load_events_preserves_explicit_mouse_button_for_drag_capture(tmp_path):
    db = tmp_path / "drag.db"
    conn = sqlite3.connect(db)
    conn.execute("""CREATE TABLE action_event (
        timestamp REAL, name TEXT, key_char TEXT, key_name TEXT,
        mouse_x REAL, mouse_y REAL, mouse_button_name TEXT, window_event_timestamp REAL)""")
    conn.execute("CREATE TABLE window_event (timestamp REAL, title TEXT)")
    conn.execute("INSERT INTO window_event VALUES (1.0, 'Firefox')")
    conn.execute("INSERT INTO action_event VALUES (1.0, 'press', NULL, NULL, 10, 20, 'left', 1.0)")
    conn.execute("INSERT INTO action_event VALUES (1.1, 'move', NULL, NULL, 40, 50, 'left', 1.0)")
    conn.execute("INSERT INTO action_event VALUES (1.2, 'release', NULL, NULL, 40, 50, 'left', 1.0)")
    conn.commit()
    conn.close()

    events = load_events_from_db(str(db), privacy_filter=False)
    assert [event["action_name"] for event in events] == ["mousedown", "move", "mouseup"]
    assert [event["mouse_button"] for event in events] == ["left", "left", "left"]


def test_load_events_uses_window_event_id_and_preserves_window_bounds(tmp_path):
    db = tmp_path / "window-bounds.db"
    conn = sqlite3.connect(db)
    conn.execute("""CREATE TABLE action_event (
        id INTEGER PRIMARY KEY, timestamp REAL, name TEXT, key_char TEXT, key_name TEXT,
        mouse_x REAL, mouse_y REAL, mouse_button_name TEXT,
        window_event_id INTEGER, window_event_timestamp REAL)""")
    conn.execute("""CREATE TABLE window_event (
        id INTEGER PRIMARY KEY, timestamp REAL, title TEXT, left REAL, top REAL,
        width REAL, height REAL, window_id INTEGER)""")
    conn.execute("INSERT INTO window_event VALUES (17, 1.0, 'Task board — Firefox', 320, 33, 1280, 800, 8)")
    # The foreign key is authoritative when timestamps differ by recorder jitter.
    conn.execute("INSERT INTO action_event VALUES (1, 1.02, 'click', NULL, NULL, 740, 350, 'left', 17, 0.99)")
    conn.commit()
    conn.close()

    events = load_events_from_db(str(db), privacy_filter=False)

    assert events[0]["window_title"] == "Task board — Firefox"
    assert events[0]["window_geometry"] == {
        "schema_version": 1, "coordinate_space": "monitor_pixels",
        "title": "Task board — Firefox", "left": 320.0, "top": 33.0,
        "width": 1280.0, "height": 800.0,
    }


def test_load_events_tolerates_legacy_schema_without_scroll_deltas(tmp_path):
    db = str(tmp_path / "legacy.db")
    _make_openadapt_db(db)

    events = load_events_from_db(db, privacy_filter=False)

    assert all(event["mouse_dx"] is None and event["mouse_dy"] is None for event in events)


def test_session_id_from_path():
    sid = _session_id_from_path(
        "/home/user/.openadapt/captures/session1/recording.db"
    )
    # For new-style recording.db files, the session ID is the parent directory
    # relative to the captures root — NOT the full path including recording.db
    assert "session1" in sid
    assert not sid.endswith("recording.db"), (
        "session_id should be the directory name, not include the filename"
    )


def test_missing_db_returns_empty():
    events = load_events_from_db("/nonexistent/path/db.db", privacy_filter=False)
    assert events == []


def test_capture_discovery_ignores_symlinks_outside_capture_root(tmp_path, monkeypatch):
    import app.collectors.event_loader as loader

    root = tmp_path / "captures"
    session = root / "safe-session"
    session.mkdir(parents=True)
    safe_db = session / "recording.db"
    _make_openadapt_db(str(safe_db))
    outside = tmp_path / "private.db"
    _make_openadapt_db(str(outside))
    try:
        (root / "linked.db").symlink_to(outside)
    except OSError:
        pytest.skip("symlink creation is unavailable")
    monkeypatch.setattr(loader, "OPENADAPT_CAPTURES_DIR", str(root))

    assert get_all_openadapt_dbs() == [str(safe_db.resolve())]


def test_openadapt_user_task_description_is_preserved_as_source_metadata(tmp_path):
    db = tmp_path / "task-description.db"
    _make_openadapt_db(str(db))
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE recording (id INTEGER PRIMARY KEY, task_description TEXT)")
    conn.execute("INSERT INTO recording (task_description) VALUES (?)",
                 ("Add a task to the local PCOS test board",))
    conn.commit()
    conn.close()

    events = load_events_from_db(str(db), privacy_filter=False)

    assert events
    assert all(event["recording_task_description"] == "Add a task to the local PCOS test board"
               for event in events)
