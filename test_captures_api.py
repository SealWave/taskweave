#!/usr/bin/env python3
"""Test the captures API endpoint logic directly."""
import sys
import os
import glob
from pathlib import Path

# Add backend to path
sys.path.insert(0, '/home/jaasiel/Documents/Agents/pcos/backend')

from app.captures.store import capture_id_for_session

captures_root = Path.home() / ".openadapt" / "captures"
captures_root.mkdir(parents=True, exist_ok=True)

print(f"Scanning: {captures_root}\n")

# Find all recording.db files
db_files = sorted(
    glob.glob(str(captures_root / "**" / "recording.db"), recursive=True),
    key=os.path.getmtime,
    reverse=True,
)

print(f"Found {len(db_files)} recording.db files:\n")

for db_path in db_files:
    try:
        capture_root_resolved = captures_root.resolve()
        session_dir = Path(os.path.dirname(db_path)).resolve()
        resolved_db = Path(db_path).resolve()
        
        if not session_dir.is_relative_to(capture_root_resolved) or not resolved_db.is_relative_to(capture_root_resolved):
            print(f"⚠️  SKIPPED (security): {db_path}")
            continue
            
        session_id = session_dir.relative_to(capture_root_resolved).as_posix()
        stat = os.stat(resolved_db)
    except (OSError, ValueError) as e:
        print(f"⚠️  SKIPPED (error): {db_path} - {e}")
        continue
    
    # Count events from DB directly
    event_count = 0
    start_time = None
    error_msg = None
    
    try:
        import sqlite3
        conn = sqlite3.connect(str(resolved_db))
        cur = conn.cursor()
        
        # Try openadapt_capture schema first
        try:
            cur.execute("SELECT COUNT(*) FROM action_event")
            event_count = cur.fetchone()[0]
            cur.execute("SELECT MIN(timestamp) FROM action_event")
            row = cur.fetchone()
            start_time = row[0] if row else None
        except Exception as e:
            error_msg = str(e)
            
        conn.close()
    except Exception as e:
        error_msg = str(e)
    
    print(f"Session: {session_id}")
    print(f"  DB: {resolved_db}")
    print(f"  Events: {event_count}")
    print(f"  Start time: {start_time}")
    print(f"  Capture ID: {capture_id_for_session(session_id)}")
    if error_msg:
        print(f"  ⚠️  ERROR: {error_msg}")
    print()
