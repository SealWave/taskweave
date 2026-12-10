from datetime import datetime, timedelta
import sqlite3
from app.db.memory_store import get_connection

def get_privacy_settings():
    """
    Retrieves settings from the database.
    """
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT screenshot_capture_enabled, raw_retention_hours, pre_capture_exclusions FROM settings LIMIT 1")
    row = cursor.fetchone()
    conn.close()
    if row:
        return {
            "screenshot_capture_enabled": bool(row[0]),
            "raw_retention_hours": row[1],
            "pre_capture_exclusions": [x.strip() for x in row[2].split(",") if x.strip()]
        }
    return {
        "screenshot_capture_enabled": True,
        "raw_retention_hours": 24,
        "pre_capture_exclusions": []
    }

def should_exclude_event(app_name, window_title):
    """
    Checks if an event should be ignored based on application or window title.
    """
    settings = get_privacy_settings()
    exclusions = settings["pre_capture_exclusions"]
    
    app_lower = (app_name or "").lower()
    title_lower = (window_title or "").lower()
    
    for exc in exclusions:
        exc_lower = exc.lower()
        if exc_lower in app_lower or exc_lower in title_lower:
            return True
            
    return False

def purge_expired_raw_data():
    """
    Deletes raw events and screenshots older than configured retention hours.
    """
    settings = get_privacy_settings()
    retention_hours = settings["raw_retention_hours"]
    
    conn = get_connection()
    cursor = conn.cursor()
    
    # Calculate ISO threshold
    threshold_time = (datetime.now() - timedelta(hours=retention_hours)).isoformat()
    
    # Count how many we are going to delete
    cursor.execute("SELECT COUNT(*) FROM raw_events WHERE timestamp < ?", (threshold_time,))
    raw_count = cursor.fetchone()[0]
    
    cursor.execute("SELECT COUNT(*) FROM world_state WHERE timestamp < ?", (threshold_time,))
    state_count = cursor.fetchone()[0]
    
    deleted_total = raw_count + state_count
    
    if deleted_total > 0:
        cursor.execute("DELETE FROM raw_events WHERE timestamp < ?", (threshold_time,))
        cursor.execute("DELETE FROM world_state WHERE timestamp < ?", (threshold_time,))
        
        # Log to audit_logs
        cursor.execute("""
            INSERT INTO audit_logs (timestamp, action, details)
            VALUES (?, 'DATA_PURGE', ?)
        """, (
            datetime.now().isoformat(),
            f"Successfully purged {raw_count} raw events and {state_count} world state snapshots older than {retention_hours} hours."
        ))
        print(f"Purge Engine: Deleted {deleted_total} expired records.")
        
    conn.commit()
    conn.close()
    return deleted_total
