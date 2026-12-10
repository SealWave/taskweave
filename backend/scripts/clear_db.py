"""Clear all PCOS data tables."""
import sqlite3
import os

DB = os.path.join(os.path.dirname(__file__), '..', 'pcos_memory.db')
conn = sqlite3.connect(DB)

tables = [
    'raw_events', 'world_state', 'tasks', 'subtasks', 'bots', 'audit_logs',
    'pipeline_ingestion_traces', 'processed_sessions', 'agent_runs',
    'bot_tools', 'automation_plans', 'pipelines',
]
for t in tables:
    try:
        conn.execute(f'DELETE FROM {t}')
        print(f'Cleared: {t}')
    except Exception as e:
        print(f'Skip {t}: {e}')

conn.commit()
conn.close()
print('Done.')
