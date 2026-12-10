"""
AutomationStore — CRUD for AutomationPlan, agent_runs, and bot_tools.
"""
import json
import uuid
from datetime import datetime
from typing import Optional

from app.db.memory_store import get_connection
from app.models.task_tree import AutomationPlan, PlanStep


DEMO_SEEDED_TRACE_RUN_IDS = tuple(sorted(
    str(uuid.uuid5(uuid.NAMESPACE_URL, f"pcos.demo.youtube.trace.{ordinal}"))
    for ordinal in ("reader", "planner", "builder_launch", "builder_navigate")
))


def is_seeded_demo_trace_run(run_id: str) -> bool:
    """Identify legacy fabricated demo traces so they are never shown as real runs."""
    return run_id in DEMO_SEEDED_TRACE_RUN_IDS


def init_automation_tables():
    """Create automation-related tables if they don't exist."""
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS automation_plans (
            id TEXT PRIMARY KEY,
            pipeline_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            status TEXT DEFAULT 'planned',
            plan_json TEXT NOT NULL,
            FOREIGN KEY(pipeline_id) REFERENCES pipelines(id)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS agent_runs (
            id TEXT PRIMARY KEY,
            agent_name TEXT NOT NULL,
            plan_id TEXT,
            started_at TEXT NOT NULL,
            finished_at TEXT,
            status TEXT DEFAULT 'running',
            input_summary TEXT,
            output_summary TEXT,
            reasoning_trace TEXT,
            llm_call_count INTEGER DEFAULT 0,
            FOREIGN KEY(plan_id) REFERENCES automation_plans(id)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS bot_tools (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            description TEXT,
            interface_json TEXT NOT NULL,
            script_content TEXT NOT NULL,
            target_app TEXT,
            status TEXT DEFAULT 'active',
            created_at TEXT NOT NULL,
            last_run_at TEXT,
            run_count INTEGER DEFAULT 0,
            success_count INTEGER DEFAULT 0
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS automation_runs (
            id TEXT PRIMARY KEY,
            plan_id TEXT NOT NULL,
            mode TEXT NOT NULL,
            status TEXT NOT NULL,
            started_at TEXT NOT NULL,
            finished_at TEXT NOT NULL,
            events_json TEXT NOT NULL,
            summary_json TEXT NOT NULL,
            FOREIGN KEY(plan_id) REFERENCES automation_plans(id)
        )
    """)

    # Safe migrations — add columns if not already present
    for col_sql in [
        "ALTER TABLE agent_runs ADD COLUMN pipeline_id TEXT",
        "ALTER TABLE agent_runs ADD COLUMN conversation_id TEXT",
        "ALTER TABLE agent_runs ADD COLUMN token_usage_json TEXT",
        "ALTER TABLE automation_plans ADD COLUMN name TEXT",
    ]:
        try:
            cursor.execute(col_sql)
            conn.commit()
        except Exception:
            pass  # column already exists

    conn.commit()
    conn.close()


# ── AutomationPlan ────────────────────────────────────────────────────────────

def save_automation_plan(plan: AutomationPlan) -> None:
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT OR REPLACE INTO automation_plans (id, pipeline_id, created_at, status, plan_json)
        VALUES (?, ?, ?, ?, ?)
    """, (plan.id, plan.pipeline_id, plan.created_at, plan.status, json.dumps(plan.to_dict())))
    conn.commit()
    conn.close()


def get_automation_plan(plan_id: str) -> Optional[AutomationPlan]:
    conn = get_connection()
    cursor = conn.cursor()
    # Fetch both the JSON blob and the live status column so that
    # update_plan_status changes are visible immediately (Req 10.1)
    cursor.execute(
        "SELECT plan_json, status FROM automation_plans WHERE id = ?", (plan_id,)
    )
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    plan = AutomationPlan.from_dict(json.loads(row[0]))
    plan.status = row[1]  # override with the live DB status column
    if plan.status == "ready" and _plan_requires_manual_review(plan):
        # Older rows may have been marked ready before typed drafts were checked
        # for compiler stop steps. Reconcile the exposed status without rewriting
        # historical plan data or any captured workflow.
        plan.status = "planned"
    return plan


def _plan_requires_manual_review(plan: AutomationPlan) -> bool:
    """Treat missing, empty, or compiler-stopped typed drafts as review-only."""
    for step in plan.steps:
        if step.status == "failed":
            return True
        if step.step_type != "new_bot":
            continue
        if not step.typed_bot_draft_id:
            return True
        try:
            from app.bots.store import get_bot_draft
            draft = get_bot_draft(step.typed_bot_draft_id)
        except Exception:
            return True
        definition = draft.get("definition", {}) if isinstance(draft, dict) else {}
        workflow = definition.get("workflow", {}) if isinstance(definition, dict) else {}
        steps = workflow.get("steps") if isinstance(workflow, dict) else None
        if (not isinstance(steps, list) or not steps
                or any(not isinstance(item, dict) or item.get("kind") == "stop"
                       for item in steps)):
            return True
        pointer_operations = {"mouse_move", "mouse_click", "mouse_drag", "mouse_scroll"}
        for item in steps:
            if not isinstance(item, dict):
                return True
            action = item.get("desktop_action")
            if (isinstance(action, dict)
                    and action.get("operation") in pointer_operations
                    and (action.get("coordinate_space") != "window_normalized"
                         or not item.get("target_window_title")
                         or not isinstance(item.get("target_window_geometry"), dict))):
                return True
    return False


def list_automation_plans(limit: int = 50) -> list[dict]:
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT id FROM automation_plans
        ORDER BY created_at DESC LIMIT ?
    """, (limit,))
    rows = cursor.fetchall()
    conn.close()
    plans = (get_automation_plan(row[0]) for row in rows)
    return [{"id": plan.id, "pipeline_id": plan.pipeline_id,
             "status": plan.status, "created_at": plan.created_at}
            for plan in plans if plan is not None]


def update_plan_status(plan_id: str, status: str) -> None:
    """Update the status of a plan. If plan_id does not exist, this is a no-op (no exception raised)."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE automation_plans SET status = ? WHERE id = ?", (status, plan_id))
    conn.commit()   # commit before close — SQLite UPDATE on non-existent row is a no-op — correct behaviour per Req 10.2
    conn.close()


def delete_automation_plan(plan_id: str) -> None:
    """Delete an automation plan and its associated agent runs. No-op if not found."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM automation_runs WHERE plan_id = ?", (plan_id,))
    cursor.execute("DELETE FROM agent_runs WHERE plan_id = ?", (plan_id,))
    cursor.execute("DELETE FROM automation_plans WHERE id = ?", (plan_id,))
    conn.commit()
    conn.close()


def save_automation_run(run: dict) -> None:
    conn = get_connection()
    conn.execute(
        """INSERT INTO automation_runs
           (id, plan_id, mode, status, started_at, finished_at, events_json, summary_json)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (run["id"], run["plan_id"], run["mode"], run["status"],
         run["started_at"], run["finished_at"], json.dumps(run["events"]),
         json.dumps(run["summary"])),
    )
    conn.commit()
    conn.close()


def get_automation_run(run_id: str) -> Optional[dict]:
    conn = get_connection()
    row = conn.execute(
        """SELECT id, plan_id, mode, status, started_at, finished_at,
                  events_json, summary_json FROM automation_runs WHERE id = ?""",
        (run_id,),
    ).fetchone()
    conn.close()
    if not row:
        return None
    return {"id": row[0], "plan_id": row[1], "mode": row[2],
            "status": row[3], "started_at": row[4], "finished_at": row[5],
            "events": json.loads(row[6]), "summary": json.loads(row[7])}


def get_automation_runs_for_plan(plan_id: str) -> list[dict]:
    conn = get_connection()
    rows = conn.execute(
        """SELECT id FROM automation_runs WHERE plan_id = ?
           ORDER BY started_at DESC""", (plan_id,)
    ).fetchall()
    conn.close()
    return [get_automation_run(row[0]) for row in rows]


def rename_automation_plan(plan_id: str, name: str) -> None:
    """Set a human-readable name for an automation plan."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE automation_plans SET name = ? WHERE id = ?", (name.strip(), plan_id))
    conn.commit()
    conn.close()


def get_runs_for_pipeline(pipeline_id: str) -> list[dict]:
    """Return all agent runs associated with a pipeline (ingestion traces)."""
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            SELECT id, agent_name, plan_id, started_at, finished_at, status,
                   llm_call_count, input_summary, output_summary, reasoning_trace
            FROM agent_runs WHERE pipeline_id = ? AND id NOT IN (?, ?, ?, ?)
            ORDER BY started_at ASC
        """, (pipeline_id, *DEMO_SEEDED_TRACE_RUN_IDS))
        rows = cursor.fetchall()
        conn.close()
        return [
            {"id": r[0], "agent_name": r[1], "plan_id": r[2],
             "started_at": r[3], "finished_at": r[4], "status": r[5],
             "llm_call_count": r[6], "input_summary": r[7],
             "output_summary": r[8], "reasoning_trace": r[9]}
            for r in rows
        ]
    except Exception:
        conn.close()
        return []


# ── Agent Runs ────────────────────────────────────────────────────────────────

def start_agent_run(run_id: str, agent_name: str, plan_id: Optional[str], input_summary: str,
                    pipeline_id: Optional[str] = None, conversation_id: Optional[str] = None) -> None:
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO agent_runs (id, agent_name, plan_id, pipeline_id, conversation_id, started_at, status, input_summary)
        VALUES (?, ?, ?, ?, ?, ?, 'running', ?)
    """, (run_id, agent_name, plan_id, pipeline_id, conversation_id, datetime.now().isoformat(), input_summary[:500]))
    conn.commit()
    conn.close()


def finish_agent_run(
    run_id: str,
    status: str,
    output_summary: str,
    reasoning_trace: str,
    llm_call_count: int = 0,
    token_usage: Optional[list[dict]] = None,
) -> None:
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        UPDATE agent_runs
        SET finished_at = ?, status = ?, output_summary = ?, reasoning_trace = ?, llm_call_count = ?, token_usage_json = ?
        WHERE id = ?
    """, (
        datetime.now().isoformat(),
        status,
        output_summary[:500],
        reasoning_trace,
        llm_call_count,
        json.dumps(token_usage or []),
        run_id,
    ))
    conn.commit()
    conn.close()


def list_agent_runs(limit: int = 100) -> list[dict]:
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT id, agent_name, plan_id, started_at, finished_at, status, llm_call_count
        FROM agent_runs WHERE id NOT IN (?, ?, ?, ?)
        ORDER BY started_at DESC LIMIT ?
    """, (*DEMO_SEEDED_TRACE_RUN_IDS, limit))
    rows = cursor.fetchall()
    conn.close()
    return [
        {"id": r[0], "agent_name": r[1], "plan_id": r[2], "started_at": r[3],
         "finished_at": r[4], "status": r[5], "llm_call_count": r[6]}
        for r in rows
    ]


def get_agent_run_trace(run_id: str) -> Optional[str]:
    if is_seeded_demo_trace_run(run_id):
        return None
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT reasoning_trace FROM agent_runs WHERE id = ?", (run_id,))
    row = cursor.fetchone()
    conn.close()
    return row[0] if row else None


def get_agent_run(run_id: str) -> Optional[dict]:
    """Return full detail for a single agent run including input/output summaries."""
    if is_seeded_demo_trace_run(run_id):
        return None
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT id, agent_name, plan_id, started_at, finished_at, status,
               llm_call_count, input_summary, output_summary, reasoning_trace
        FROM agent_runs WHERE id = ?
    """, (run_id,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    return {
        "id": row[0], "agent_name": row[1], "plan_id": row[2],
        "started_at": row[3], "finished_at": row[4], "status": row[5],
        "llm_call_count": row[6], "input_summary": row[7],
        "output_summary": row[8], "reasoning_trace": row[9],
    }


def get_runs_for_plan(plan_id: str) -> list[dict]:
    """Return all agent runs associated with a plan, ordered by start time."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT id, agent_name, plan_id, started_at, finished_at, status,
               llm_call_count, input_summary, output_summary, reasoning_trace
        FROM agent_runs WHERE plan_id = ? AND id NOT IN (?, ?, ?, ?)
        ORDER BY started_at ASC
    """, (plan_id, *DEMO_SEEDED_TRACE_RUN_IDS))
    rows = cursor.fetchall()
    conn.close()
    return [
        {
            "id": r[0], "agent_name": r[1], "plan_id": r[2],
            "started_at": r[3], "finished_at": r[4], "status": r[5],
            "llm_call_count": r[6], "input_summary": r[7],
            "output_summary": r[8], "reasoning_trace": r[9],
        }
        for r in rows
    ]


# ── Bot Tools ─────────────────────────────────────────────────────────────────

def register_bot_tool(
    name: str,
    description: str,
    interface_json: dict,
    script_content: str,
    target_app: str = "",
) -> str:
    """Register a bot tool. Returns the tool id."""
    import uuid
    tool_id = str(uuid.uuid4())
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT OR REPLACE INTO bot_tools
            (id, name, description, interface_json, script_content, target_app, status, created_at)
        VALUES (?, ?, ?, ?, ?, ?, 'active', ?)
    """, (
        tool_id, name, description,
        json.dumps(interface_json), script_content, target_app,
        datetime.now().isoformat(),
    ))
    conn.commit()
    conn.close()
    return tool_id


def get_bot_tool(name: str) -> Optional[dict]:
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT id, name, description, interface_json, script_content, target_app, status
        FROM bot_tools WHERE name = ?
    """, (name,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    return {
        "id": row[0], "name": row[1], "description": row[2],
        "interface": json.loads(row[3]), "script_content": row[4],
        "target_app": row[5], "status": row[6],
    }


def get_all_bot_tool_names() -> list[str]:
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT name FROM bot_tools WHERE status = 'active'")
    rows = cursor.fetchall()
    conn.close()
    return [r[0] for r in rows]


def record_bot_run(name: str, success: bool) -> None:
    conn = get_connection()
    cursor = conn.cursor()
    if success:
        cursor.execute("""
            UPDATE bot_tools
            SET run_count = run_count + 1, success_count = success_count + 1, last_run_at = ?
            WHERE name = ?
        """, (datetime.now().isoformat(), name))
    else:
        cursor.execute("""
            UPDATE bot_tools SET run_count = run_count + 1, last_run_at = ? WHERE name = ?
        """, (datetime.now().isoformat(), name))
    conn.commit()
    conn.close()
