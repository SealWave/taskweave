import sqlite3
import os
import glob
import time
from datetime import datetime
from app.processing.privacy import should_exclude_event

# OpenAdapt stores captures inside ~/.openadapt/captures/
OPENADAPT_CAPTURES_DIR = os.path.expanduser("~/.openadapt/captures")

_last_missing_warn = 0.0  # throttle the "no DB found" warning to once per 60s

def get_latest_openadapt_db():
    """
    Finds the most recently modified SQLite database in the OpenAdapt captures directory.
    """
    if not os.path.exists(OPENADAPT_CAPTURES_DIR):
        return None
    
    # OpenAdapt creates directories for each capture session, which contain a .db file.
    # We search recursively for any .db files.
    db_files = glob.glob(os.path.join(OPENADAPT_CAPTURES_DIR, "**", "*.db"), recursive=True)
    if not db_files:
        return None
        
    # Sort files by modification time (most recent first)
    db_files.sort(key=os.path.getmtime, reverse=True)
    return db_files[0]

def fetch_recent_events(limit=100):
    """
    Fetches recent action and window events from the active OpenAdapt database.
    """
    db_path = get_latest_openadapt_db()
    if not db_path:
        global _last_missing_warn
        now = time.time()
        if now - _last_missing_warn > 60:
            print(f"Warning: No OpenAdapt database found in {OPENADAPT_CAPTURES_DIR}")
            _last_missing_warn = now
        return []
        
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        
        # Query joining action_event and window_event on their timestamps
        # during capture, window_event_id is unresolved, so we match on window_event_timestamp
        cursor.execute("""
            SELECT 
                ae.timestamp, 
                ae.name AS action_name, 
                ae.key_char, 
                ae.key_name, 
                we.title AS window_title
            FROM action_event ae
            LEFT JOIN window_event we ON ae.window_event_timestamp = we.timestamp
            ORDER BY ae.timestamp DESC
            LIMIT ?
        """, (limit,))
        
        rows = cursor.fetchall()
        conn.close()
        
        events = []
        for row in rows:
            timestamp_val = row[0]
            # Convert float timestamp to isoformat string if possible
            try:
                dt = datetime.fromtimestamp(timestamp_val)
                timestamp_str = dt.isoformat()
            except Exception:
                timestamp_str = str(timestamp_val)
                
            action_name = row[1]
            key_char = row[2]
            key_name = row[3]
            window_title = row[4]
            
            # Reconstruct description/text representation
            event_text = f"Action: {action_name}"
            if key_name or key_char:
                event_text += f" (Key: {key_name or key_char})"
                
            # OpenAdapt doesn't have an explicit 'app_name' column in window_event, 
            # so we try to parse it from the window title, or leave it empty.
            app_name = ""
            if window_title:
                # Basic heuristic: last part of window title is often the app name (e.g. "main.py - VS Code")
                parts = window_title.split(" - ")
                if len(parts) > 1:
                    app_name = parts[-1]
                else:
                    app_name = window_title.split(" ")[-1]
            
            # Privacy pre-capture exclusion filter
            if should_exclude_event(app_name, window_title):
                continue
            
            events.append({
                "timestamp": timestamp_str,
                "app_name": app_name,
                "window_title": window_title or "Unknown Window",
                "ocr_text": event_text
            })
            
        return events
    except Exception as e:
        print(f"Error querying OpenAdapt database: {e}")
        return []
