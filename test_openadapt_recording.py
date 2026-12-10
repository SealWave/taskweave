#!/usr/bin/env python3
"""Test if OpenAdapt can record events at all."""
import sys
import os
import time
import multiprocessing
import sqlite3

sys.path.insert(0, '/home/jaasiel/Documents/Agents/pcos/backend')

# Test recording for 5 seconds
capture_dir = "/tmp/test_openadapt_recording"
os.makedirs(capture_dir, exist_ok=True)

print(f"Starting test recording in: {capture_dir}")
print("Move your mouse and click during the next 5 seconds...")

try:
    from openadapt_capture.recorder import record
    
    terminate_recording = multiprocessing.Event()
    terminate_processing = multiprocessing.Event()
    
    # Start recording in a separate process
    def run_recording():
        record(
            task_description="Test recording",
            capture_dir=capture_dir,
            terminate_processing=terminate_processing,
            terminate_recording=terminate_recording,
        )
    
    proc = multiprocessing.Process(target=run_recording)
    proc.start()
    
    # Wait 5 seconds
    time.sleep(5)
    
    # Stop recording
    terminate_recording.set()
    terminate_processing.set()
    proc.join(timeout=10)
    
    if proc.is_alive():
        proc.terminate()
        proc.join()
    
    print("\n✓ Recording stopped")
    
    # Check the database
    db_path = os.path.join(capture_dir, "recording.db")
    if not os.path.exists(db_path):
        print(f"❌ No recording.db created at {db_path}")
        sys.exit(1)
    
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    
    event_count = cur.execute("SELECT COUNT(*) FROM action_event").fetchone()[0]
    print(f"\n✓ Events recorded: {event_count}")
    
    if event_count > 0:
        sample = cur.execute("SELECT name, timestamp FROM action_event LIMIT 3").fetchall()
        print("Sample events:")
        for name, ts in sample:
            print(f"  - {name} at {ts}")
    else:
        print("❌ No events recorded!")
        print("\nPossible issues:")
        print("  1. Input permissions not granted")
        print("  2. OpenAdapt not configured for your display server")
        print("  3. Event capturing disabled")
    
    conn.close()
    
except Exception as e:
    print(f"❌ Error: {e}")
    import traceback
    traceback.print_exc()
    sys.exit(1)
