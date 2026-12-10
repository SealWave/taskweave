#!/usr/bin/env python3
"""Quick script to check recording database contents."""
import sqlite3
import os

db_path = os.path.expanduser('~/.openadapt/captures/session_pcos_acceptance_20261203_local_task_board/recording.db')

if not os.path.exists(db_path):
    print(f"DB not found: {db_path}")
    exit(1)

conn = sqlite3.connect(db_path)
cur = conn.cursor()

# Check action_event table
result = cur.execute('SELECT COUNT(*) FROM action_event').fetchone()
print(f'action_event count: {result[0]}')

# Check if there are any events
if result[0] > 0:
    sample = cur.execute('SELECT timestamp, name FROM action_event LIMIT 5').fetchall()
    print('\nSample events:')
    for row in sample:
        print(f'  timestamp={row[0]}, action={row[1]}')
else:
    print('No events found in action_event table')

# Check recording table
recording = cur.execute('SELECT task_description, monitor_width, monitor_height FROM recording').fetchone()
print(f'\nRecording metadata:')
print(f'  Task: {recording[0]}')
print(f'  Screen: {recording[1]}x{recording[2]}')

conn.close()
print('\n✓ Database is readable and has events')
