"""
Standalone recording worker — runs in its own process.
Calls openadapt_capture.recorder.record() with a SIGTERM-aware stop event.
"""
# CORS policy is defined exclusively in main.py — this worker file is CORS-free (Req 6.1, 6.2)
import multiprocessing
import os
import signal
import sys
import threading
import time
from contextlib import contextmanager
from copy import deepcopy

def _record_with_new_capture(task_description: str, capture_dir: str, status_path: str) -> None:
    """Record using the new cross-platform input capture system."""
    import json
    import sqlite3
    from pathlib import Path
    
    def _write_status(status: str, **extra):
        data = {"status": status, "capture_dir": capture_dir, **extra}
        with open(status_path, "w") as f:
            json.dump(data, f)
    
    def _log(msg: str):
        """Log to debug file."""
        try:
            log_path = Path.home() / ".openadapt" / "record_worker_debug.log"
            with open(log_path, "a") as f:
                f.write(f"[{time.time()}] {msg}\n")
        except:
            pass
    
    _log("=== _record_with_new_capture called ===")
    
    # DEBUG: Create marker file to prove this function was called
    marker = Path(capture_dir) / "NEW_CAPTURE_USED.txt"
    marker.write_text(f"New capture system was called at {time.time()}\n")
    _log(f"Marker file created: {marker}")
    
    _write_status("initializing_new_capture")
    _log("Status: initializing_new_capture")
    
    try:
        from app.input_capture import create_input_listener, InputEvent
        _write_status("import_success")
        _log("Import success")
    except Exception as e:
        _write_status("error", error=f"Import failed: {e}")
        _log(f"Import failed: {e}")
        return
    
    # Create database
    db_path = Path(capture_dir) / "recording.db"
    try:
        conn = sqlite3.connect(str(db_path))
        cur = conn.cursor()
        _write_status("database_created")
    except Exception as e:
        _write_status("error", error=f"Database creation failed: {e}")
        return
    
    # Create minimal schema
    cur.execute("""
        CREATE TABLE IF NOT EXISTS recording (
            id INTEGER PRIMARY KEY,
            timestamp REAL,
            monitor_width INTEGER,
            monitor_height INTEGER,
            pixel_ratio REAL,
            double_click_interval REAL,
            double_click_distance INTEGER,
            platform TEXT,
            task_description TEXT,
            video_start_time REAL,
            config TEXT,
            original_recording_id INTEGER
        )
    """)
    
    cur.execute("""
        CREATE TABLE IF NOT EXISTS action_event (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            timestamp REAL,
            recording_timestamp REAL,
            recording_id INTEGER,
            screenshot_timestamp REAL,
            screenshot_id INTEGER,
            window_event_timestamp REAL,
            window_event_id INTEGER,
            browser_event_timestamp REAL,
            browser_event_id INTEGER,
            mouse_x INTEGER,
            mouse_y INTEGER,
            mouse_dx INTEGER,
            mouse_dy INTEGER,
            active_segment_description TEXT,
            available_segment_descriptions TEXT,
            mouse_button_name TEXT,
            mouse_pressed BOOLEAN,
            key_name TEXT,
            key_char TEXT,
            key_vk TEXT,
            canonical_key_name TEXT,
            canonical_key_char TEXT,
            canonical_key_vk TEXT,
            parent_id INTEGER,
            element_state TEXT,
            disabled BOOLEAN
        )
    """)
    
    # Insert recording metadata
    import platform as plat
    cur.execute("""
        INSERT INTO recording (timestamp, monitor_width, monitor_height, pixel_ratio,
                              double_click_interval, double_click_distance, platform,
                              task_description)
        VALUES (?, 1920, 1080, 1.0, 0.5, 5, ?, ?)
    """, (time.time(), plat.system().lower(), task_description))
    recording_id = cur.lastrowid
    conn.commit()
    
    # Set up termination events
    terminate = multiprocessing.Event()
    
    def handle_signal(signum, frame):
        terminate.set()
    
    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)
    
    # Event handler
    last_mouse_pos = [None, None]
    event_count = [0]  # Mutable counter
    
    def on_input_event(event: InputEvent):
        event_count[0] += 1
        _log(f"Event callback #{event_count[0]}: {event.event_type}")
        if event_count[0] == 1:
            _write_status("first_event_received", event_type=event.event_type)
            _log(f"First event received: {event.event_type}")
        if event.event_type == 'mouse_move':
            action_name = 'move'
            dx = None
            dy = None
            if last_mouse_pos[0] is not None:
                dx = event.x - last_mouse_pos[0]
                dy = event.y - last_mouse_pos[1]
            last_mouse_pos[0] = event.x
            last_mouse_pos[1] = event.y
            
            cur.execute("""
                INSERT INTO action_event (name, timestamp, recording_id, mouse_x, mouse_y, mouse_dx, mouse_dy)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (action_name, event.timestamp, recording_id, event.x, event.y, dx, dy))
        
        elif event.event_type == 'mouse_click':
            action_name = 'click' if event.pressed else 'release'
            cur.execute("""
                INSERT INTO action_event (name, timestamp, recording_id, mouse_x, mouse_y, 
                                        mouse_button_name, mouse_pressed)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (action_name, event.timestamp, recording_id, event.x, event.y, event.button, event.pressed))
        
        elif event.event_type in ('key_press', 'key_release'):
            action_name = 'press' if event.event_type == 'key_press' else 'release'
            cur.execute("""
                INSERT INTO action_event (name, timestamp, recording_id, key_name)
                VALUES (?, ?, ?, ?)
            """, (action_name, event.timestamp, recording_id, event.key))
        
        conn.commit()
    
    # Start capturing
    _write_status("starting_listener")
    _log("About to create listener...")
    try:
        listener = create_input_listener(on_input_event)
        _write_status("listener_created")
        _log("Listener created successfully")
        listener.start()
        _write_status("listener_started")
        _log("Listener started successfully")
    except Exception as e:
        import traceback
        error_detail = f"{e}\n{traceback.format_exc()}"
        _write_status("error", error=f"Listener start failed: {e}")
        _log(f"Listener start failed: {error_detail}")
        conn.close()
        return
    
    # Wait for termination
    _write_status("recording", started_at=time.time())
    _log("Entering recording loop, waiting for termination...")
    while not terminate.is_set():
        time.sleep(0.1)
    
    # Stop capturing
    _write_status("stopping", events_captured=event_count[0])
    _log(f"Stopping, captured {event_count[0]} events")
    listener.stop()
    conn.close()
    _write_status("done", events_captured=event_count[0])
    _log(f"Done, final count: {event_count[0]} events")


def run(task_description: str, capture_dir: str, status_path: str) -> None:
    """
    Launch a recording session and block until a stop file appears or SIGTERM.
    Writes JSON status to status_path as it progresses.
    """
    import json

    def _write_status(status: str, **extra):
        data = {"status": status, "capture_dir": capture_dir, **extra}
        with open(status_path, "w") as f:
            json.dump(data, f)

    _write_status("starting")

    # Use OpenAdapt recording (proven to work)
    # NOTE: The custom evdev/pynput implementation doesn't work in subprocess context.
    # OpenAdapt's implementation handles this correctly, so we use it.
    try:
        from openadapt_capture.recorder import record
    except ImportError as e:
        _write_status("error", error=f"openadapt_capture not available: {e}")
        return

    terminate_recording   = multiprocessing.Event()
    terminate_processing  = multiprocessing.Event()

    # Signal handler so pkill/SIGTERM stops cleanly
    def _handle_signal(signum, frame):
        terminate_recording.set()
        terminate_processing.set()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    _write_status("recording", started_at=time.time())

    try:
        with _capture_window_metadata():
            record(
                task_description=task_description,
                capture_dir=capture_dir,
                terminate_processing=terminate_processing,
                terminate_recording=terminate_recording,
            )
    except Exception as e:
        _write_status("error", error=str(e))
        return

    _write_status("done", capture_dir=capture_dir)


def _window_event_from_kde(geometry) -> dict:
    """Adapt a KWin geometry result to OpenAdapt's window-event schema."""
    if any(int(value) != value for value in (
            geometry.window.left, geometry.window.top,
            geometry.window.width, geometry.window.height)):
        raise ValueError("KWin returned fractional window coordinates unsupported by this capture")
    state = {
        "title": geometry.title,
        "left": int(geometry.window.left),
        "top": int(geometry.window.top),
        "width": int(geometry.window.width),
        "height": int(geometry.window.height),
        "window_id": geometry.window_id,
        "meta": {"window_id": geometry.window_id, "title": geometry.title},
        "data": {},
    }
    return {**state, "state": state}


def _cached_kde_window_reader(query, refresh_interval: float = 0.2):
    """Cache safe KWin active-window metadata between OpenAdapt polls."""
    lock = threading.Lock()
    cache = {"timestamp": 0.0, "value": {}}

    def read_window_data(include_window_data: bool = False) -> dict:
        now = time.monotonic()
        with lock:
            if now - cache["timestamp"] >= refresh_interval or not cache["value"]:
                try:
                    cache["value"] = _window_event_from_kde(query())
                except Exception:
                    cache["value"] = {}
                cache["timestamp"] = now
            return deepcopy(cache["value"])

    return read_window_data


@contextmanager
def _capture_window_metadata():
    """Enable OpenAdapt window events and use KWin on Wayland instead of X11."""
    from openadapt_capture import window
    from openadapt_capture.config import RecordingConfig, config_override

    original_reader = window.get_active_window_data
    patched = False
    capture_window_data = True
    
    if (sys.platform.startswith("linux")
            and (os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"
                 or bool(os.environ.get("WAYLAND_DISPLAY")))):
        from app.desktop.kde_window import query_active_window_geometry
        reader = _cached_kde_window_reader(query_active_window_geometry)
        
        # Test if KWin D-Bus is accessible
        if not reader():
            # KWin not accessible (likely running with pkexec/sudo)
            # Disable window metadata capture gracefully
            import logging
            logging.warning("KWin D-Bus not accessible - disabling window metadata capture")
            capture_window_data = False
        else:
            # KWin accessible, use it
            window.get_active_window_data = reader
            patched = True
    
    try:
        with config_override(RecordingConfig(capture_window_data=capture_window_data)):
            yield
    finally:
        if patched:
            window.get_active_window_data = original_reader


if __name__ == "__main__":
    # argv: task_description capture_dir status_path
    if len(sys.argv) != 4:
        print("Usage: record_worker.py <task_description> <capture_dir> <status_path>")
        sys.exit(1)
    run(sys.argv[1], sys.argv[2], sys.argv[3])
