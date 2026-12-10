import sqlite3
import os

DB_PATH = os.environ.get("PCOS_DB_PATH") or os.path.join(os.path.dirname(__file__), "..", "..", "pcos_memory.db")

def get_connection() -> sqlite3.Connection:
    """Return a brand-new connection on every call. Caller is responsible for closing.
    WAL mode is enabled to allow concurrent readers alongside a single writer."""
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=10)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn

def init_db():
    conn = get_connection()
    cursor = conn.cursor()
    
    # Raw Events Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS raw_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            event_type TEXT NOT NULL,
            app_name TEXT,
            window_title TEXT,
            content TEXT,
            raw_openadapt_id INTEGER
        )
    """)
    
    # World State snapshots
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS world_state (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            active_application TEXT,
            active_window_title TEXT,
            current_project TEXT
        )
    """)

    # Tasks (Episodic Memory)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            start_time TEXT,
            end_time TEXT,
            description TEXT,
            estimated_intent TEXT,
            confidence REAL,
            status TEXT -- 'running', 'completed', 'paused'
        )
    """)
    
    # Subtasks
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS subtasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER,
            description TEXT,
            estimated_intent TEXT,
            confidence REAL,
            FOREIGN KEY(task_id) REFERENCES tasks(id)
        )
    """)

    # Bots Registry
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS bots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            description TEXT,
            repetition_count INTEGER,
            determinism_score REAL,
            script_content TEXT,
            status TEXT DEFAULT 'candidate', -- 'candidate', 'dry_run', 'approved'
            preconditions TEXT,
            success_criteria TEXT
        )
    """)

    # Privacy Settings
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            screenshot_capture_enabled INTEGER CHECK (screenshot_capture_enabled IN (0, 1)),
            raw_retention_hours INTEGER,
            pre_capture_exclusions TEXT
        )
    """)

    # Check if settings is empty, seed defaults
    cursor.execute("SELECT COUNT(*) FROM settings")
    if cursor.fetchone()[0] == 0:
        cursor.execute("""
            INSERT INTO settings (screenshot_capture_enabled, raw_retention_hours, pre_capture_exclusions)
            VALUES (1, 24, '1Password,Bitwarden,Keepass,KeePassXC,Private Browsing,Incognito')
        """)

    # Audit Logs
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            action TEXT NOT NULL,
            details TEXT
        )
    """)
    
    conn.commit()
    conn.close()

    # Initialize extended tables for pipeline ingestion and orchestration
    from app.db.pipeline_store import init_pipeline_tables
    from app.db.automation_store import init_automation_tables
    init_pipeline_tables()
    init_automation_tables()
    from app.workflows.store import init_workflow_tables
    init_workflow_tables()
    from app.workflows.ledger import init_ledger_table
    init_ledger_table()
    from app.workflows.conversations import init_conversations_table
    init_conversations_table()
    from app.ai.profiles import init_ai_tables
    init_ai_tables()
    from app.ai.runs import init_agent_run_tables
    init_agent_run_tables()
    from app.workflows.grants import init_browser_grants
    init_browser_grants()
    from app.workflows.runner import init_workflow_runs
    init_workflow_runs()
    from app.auth.local_identity import init_local_identity_tables
    init_local_identity_tables()
    from app.workflows.approvals import init_approval_tables
    init_approval_tables()
    from app.bots.store import init_bot_tables
    init_bot_tables()
    from app.desktop.grants import init_desktop_grants
    init_desktop_grants()
    from app.desktop.approvals import init_desktop_approval_tables
    init_desktop_approval_tables()
    from app.desktop.agent_permissions import init_agent_permission_tables
    init_agent_permission_tables()
    from app.desktop.runs import init_desktop_runs
    init_desktop_runs()
    from app.captures.store import init_capture_trash
    init_capture_trash()
