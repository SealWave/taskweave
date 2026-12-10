import asyncio
from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field
import os
import json
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse

from app.db.memory_store import init_db, get_connection
from app.processing.world_state import WorldStateManager
from app.processing.segmentation import TaskSegmentation
from app.processing.routing import evaluate_subtasks_for_bots
from app.processing.privacy import purge_expired_raw_data, get_privacy_settings
from app.processing.pipeline_ingestion import process_all_unprocessed_sessions
from app.db.pipeline_store import list_pipelines, get_pipeline_by_id, delete_pipeline, rename_pipeline, get_ingestion_trace
from app.db.automation_store import (
    list_automation_plans, get_automation_plan,
    list_agent_runs, get_agent_run_trace, get_all_bot_tool_names,
    get_agent_run, get_runs_for_plan, delete_automation_plan,
    rename_automation_plan, get_runs_for_pipeline,
)
from app.captures.store import capture_id_for_session, session_operation, CaptureConflict

app = FastAPI(title="PCOS API", description="Personal Cognitive Operating System MVP")
from app.workflows.routes import router as workflow_router
app.include_router(workflow_router)
from app.ai.routes import router as ai_router
app.include_router(ai_router)
from app.bots.routes import router as typed_bot_router
app.include_router(typed_bot_router)
from app.desktop.routes import router as desktop_internal_router
app.include_router(desktop_internal_router)
from app.captures.routes import router as capture_router
app.include_router(capture_router)


def _workspace_problem(path: str, status: int, detail: str) -> JSONResponse:
    titles = {
        400: "Invalid request",
        404: "Resource not found",
        409: "Resource conflict",
        422: "Validation failed",
        500: "Local service error",
        503: "Local service unavailable",
    }
    slug = {400: "bad-request", 404: "not-found", 409: "conflict", 422: "validation-error",
            500: "internal-error", 503: "service-unavailable"}.get(status, "request-error")
    return JSONResponse(
        status_code=status,
        media_type="application/problem+json",
        content={"type": f"https://pcos.local/errors/{slug}", "title": titles.get(status, "Request error"),
                 "status": status, "detail": detail, "instance": path},
    )


def _is_workspace_endpoint(path: str) -> bool:
    return (
        path.startswith("/api/captures/")
        or path.startswith("/api/capture-trash/")
        or path.startswith("/api/pipeline-conversations/")
        or (path.startswith("/api/pipelines/") and path.endswith("/conversations"))
        or path == "/api/typed-bots/drafts"
    )


@app.exception_handler(StarletteHTTPException)
async def scoped_http_problem(request: Request, exc: StarletteHTTPException):
    if _is_workspace_endpoint(request.url.path):
        return _workspace_problem(request.url.path, exc.status_code, str(exc.detail))
    return await http_exception_handler(request, exc)


@app.exception_handler(RequestValidationError)
async def scoped_validation_problem(request: Request, exc: RequestValidationError):
    if _is_workspace_endpoint(request.url.path):
        return _workspace_problem(request.url.path, 422, "Request parameters or body are invalid")
    return await request_validation_exception_handler(request, exc)

# CORS: locked to localhost-only. This is the single CORS source of truth for the backend.
# record_worker.py contains no CORS configuration — that file is verified to be CORS-free.
_LOCALHOST_ORIGINS = [
    "pcos://app",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_LOCALHOST_ORIGINS,
    allow_origin_regex=r"^http://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

world_state_mgr = WorldStateManager()
segmentation_engine = TaskSegmentation()

_last_openadapt_warn = 0.0
_last_ingestion_warn = 0.0

async def poll_pipeline_ingestion():
    """Discover new OpenAdapt sessions at startup, then check for more every 2 minutes."""
    global _last_ingestion_warn
    while True:
        try:
            # Recording parsing and model inference are synchronous and can take
            # minutes. Keep health, UI requests, and stop controls responsive;
            # await each batch so automatic ingestion never overlaps itself.
            pipelines = await asyncio.to_thread(process_all_unprocessed_sessions)
            if pipelines:
                print(f"Pipeline poller: created {len(pipelines)} new pipeline(s).")
            _last_ingestion_warn = 0.0   # reset rate-limit on success
        except Exception as e:
            import time
            now = time.time()
            if now - _last_ingestion_warn > 60:
                print(f"Error in pipeline ingestion poller: {e}")
                _last_ingestion_warn = now
        await asyncio.sleep(120)

async def poll_purger():
    """Background task that purges expired raw data every hour."""
    while True:
        await asyncio.sleep(3600)  # Run every hour
        try:
            deleted = purge_expired_raw_data()
            print(f"Purger: Cleaned {deleted} expired records.")
        except Exception as e:
            print(f"Error in purger: {e}")


async def poll_run_recovery():
    """Periodically settle stale durable runs after their worker leases expire."""
    while True:
        await asyncio.sleep(10)
        try:
            from app.ai.runs import recover_expired_agent_runs
            from app.workflows.runner import recover_expired_workflow_runs
            agent_runs, workflow_runs = await asyncio.gather(
                asyncio.to_thread(recover_expired_agent_runs),
                asyncio.to_thread(recover_expired_workflow_runs),
            )
            if agent_runs or workflow_runs:
                print(f"Run recovery: settled {len(agent_runs)} agent and {len(workflow_runs)} workflow runs.")
        except Exception as error:
            print(f"Error in run recovery poller: {type(error).__name__}")

@app.on_event("startup")
async def startup_event():
    print("Starting PCOS backend...")
    init_db()
    from app.ai.runs import recover_expired_agent_runs
    from app.workflows.runner import recover_expired_workflow_runs
    await asyncio.gather(
        asyncio.to_thread(recover_expired_agent_runs),
        asyncio.to_thread(recover_expired_workflow_runs),
    )
    asyncio.create_task(poll_purger())
    asyncio.create_task(poll_pipeline_ingestion())
    asyncio.create_task(poll_run_recovery())

@app.get("/")
def read_root():
    return {"status": "PCOS is running", "version": "0.1.0"}

@app.get("/api/tasks")
def get_tasks():
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id, start_time, end_time, description, estimated_intent, confidence, status FROM tasks ORDER BY id DESC LIMIT 50")
    rows = cursor.fetchall()
    conn.close()
    
    tasks = []
    for row in rows:
        tasks.append({
            "id": row[0],
            "start_time": row[1],
            "end_time": row[2],
            "description": row[3],
            "estimated_intent": row[4],
            "confidence": row[5],
            "status": row[6]
        })
    return {"tasks": tasks}

@app.get("/api/world_state")
def get_world_state():
    return world_state_mgr.get_state()

@app.get("/api/bots")
def get_bots():
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id, name, description, repetition_count, determinism_score, script_content, status, preconditions, success_criteria FROM bots ORDER BY id DESC")
    rows = cursor.fetchall()
    conn.close()
    
    bots = []
    for row in rows:
        bots.append({
            "id": row[0],
            "name": row[1],
            "description": row[2],
            "repetition_count": row[3],
            "determinism_score": row[4],
            "script_content": row[5],
            "status": row[6],
            "preconditions": json.loads(row[7]) if row[7] else {},
            "success_criteria": row[8]
        })
    return {"bots": bots}

@app.post("/api/bots/{bot_id}/dry_run")
def dry_run_bot(bot_id: int):
    raise HTTPException(status_code=403, detail="Bot dry-run is disabled until isolated execution is available")

@app.post("/api/bots/{bot_id}/approve")
def approve_bot(bot_id: int):
    raise HTTPException(status_code=403, detail="Bot approval is disabled until a capability and approval policy is available")

@app.get("/api/settings")
def get_settings():
    return get_privacy_settings()

@app.post("/api/settings")
def update_settings(payload: dict):
    conn = get_connection()
    cursor = conn.cursor()
    screenshot_enabled = 1 if payload.get("screenshot_capture_enabled", True) else 0
    retention = int(payload.get("raw_retention_hours", 24))
    exclusions = payload.get("pre_capture_exclusions", [])
    exclusions_str = ",".join(exclusions) if isinstance(exclusions, list) else exclusions
    cursor.execute(
        "UPDATE settings SET screenshot_capture_enabled=?, raw_retention_hours=?, pre_capture_exclusions=?",
        (screenshot_enabled, retention, exclusions_str)
    )
    conn.commit()
    conn.close()
    return {"status": "success", "message": "Settings updated."}

@app.get("/api/audit_logs")
def get_audit_logs():
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id, timestamp, action, details FROM audit_logs ORDER BY id DESC LIMIT 100")
    rows = cursor.fetchall()
    conn.close()
    return {"logs": [{"id": r[0], "timestamp": r[1], "action": r[2], "details": r[3]} for r in rows]}

@app.post("/api/purge")
def trigger_purge():
    deleted = purge_expired_raw_data()
    return {"status": "success", "deleted": deleted}


# ── Pipeline Ingestion & Inference (Sub-System 1) ────────────────────────────

@app.get("/api/pipelines")
def get_pipelines():
    return {"pipelines": list_pipelines()}


@app.get("/api/pipelines/{pipeline_id}")
def get_pipeline(pipeline_id: str):
    pipeline = get_pipeline_by_id(pipeline_id)
    if not pipeline:
        raise HTTPException(status_code=404, detail="Pipeline not found")
    return pipeline.to_dict()


@app.get("/api/pipelines/{pipeline_id}/subtasks")
def get_pipeline_subtasks(pipeline_id: str):
    pipeline = get_pipeline_by_id(pipeline_id)
    if not pipeline:
        raise HTTPException(status_code=404, detail="Pipeline not found")
    return {"subtasks": [st.to_dict() for st in pipeline.subtasks]}


@app.delete("/api/pipelines/batch")
def delete_pipelines_batch(payload: dict):
    """Delete multiple pipelines. Body: {"ids": ["id1", "id2"]}"""
    ids = payload.get("ids", [])
    if not ids:
        raise HTTPException(status_code=400, detail="No ids provided")
    for pid in ids:
        delete_pipeline(pid)
    return {"status": "deleted", "count": len(ids)}


@app.delete("/api/pipelines/{pipeline_id}")
def delete_pipeline_route(pipeline_id: str):
    """Delete a single pipeline by ID."""
    pipeline = get_pipeline_by_id(pipeline_id)
    if not pipeline:
        raise HTTPException(status_code=404, detail="Pipeline not found")
    delete_pipeline(pipeline_id)
    return {"status": "deleted", "id": pipeline_id}


@app.patch("/api/pipelines/{pipeline_id}/subtasks")
def patch_pipeline_subtasks(pipeline_id: str, payload: dict):
    """Update subtask names/descriptions/types from graph edits."""
    pipeline = get_pipeline_by_id(pipeline_id)
    if not pipeline:
        raise HTTPException(status_code=404, detail="Pipeline not found")
    subtasks_data = payload.get("subtasks", [])
    # Merge user edits into existing subtasks
    subtask_map = {st.id: st for st in pipeline.subtasks}
    for edit in subtasks_data:
        sid = edit.get("id")
        if sid in subtask_map:
            if edit.get("label"):
                subtask_map[sid].name = edit["label"]
            if edit.get("description") is not None:
                subtask_map[sid].description = edit["description"]
            if edit.get("subtype"):
                subtype = edit["subtype"]
                subtask_map[sid].requires_llm = subtype == "llm_required"
                subtask_map[sid].requires_web_agent = subtype == "web_required"
                subtask_map[sid].is_deterministic = subtype == "deterministic"
    pipeline.subtasks = list(subtask_map.values())
    from app.db.pipeline_store import save_pipeline
    save_pipeline(pipeline)
    return {"status": "updated", "id": pipeline_id}


@app.patch("/api/pipelines/{pipeline_id}")
def patch_pipeline(pipeline_id: str, payload: dict):
    """Update pipeline name."""
    pipeline = get_pipeline_by_id(pipeline_id)
    if not pipeline:
        raise HTTPException(status_code=404, detail="Pipeline not found")
    name = payload.get("name", "").strip()
    if name:
        rename_pipeline(pipeline_id, name)
    return {"status": "updated", "id": pipeline_id}


@app.get("/api/pipelines/{pipeline_id}/ingestion_trace")
def get_pipeline_ingestion_trace(pipeline_id: str):
    """Return the AI annotation trace for a pipeline's ingestion run."""
    trace_json = get_ingestion_trace(pipeline_id)
    if trace_json is None:
        return {"trace": [], "message": "No trace available for this pipeline"}
    return {"trace": json.loads(trace_json)}


@app.get("/api/pipelines/{pipeline_id}/agent_runs")
def get_pipeline_agent_runs_route(pipeline_id: str):
    """Return all agent runs linked to this pipeline's ingestion."""
    runs = get_runs_for_pipeline(pipeline_id)
    result = []
    for r in runs:
        trace_raw = r.get("reasoning_trace")
        result.append({
            **{k: v for k, v in r.items() if k != "reasoning_trace"},
            "trace": json.loads(trace_raw) if trace_raw else [],
        })
    return {"runs": result}


@app.post("/api/pipelines/process")
def trigger_pipeline_processing():
    """Manually trigger ingestion of all unprocessed OpenAdapt sessions."""
    try:
        pipelines = process_all_unprocessed_sessions()
        return {
            "status": "success",
            "pipelines_created": len(pipelines),
            "pipeline_ids": [p.id for p in pipelines],
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/system/platform")
async def get_platform_info():
    """Get system platform information for display server detection."""
    import platform
    
    os_name = platform.system().lower()
    display_server = os.environ.get("XDG_SESSION_TYPE", "unknown")
    is_wayland = display_server == "wayland"
    wayland_display = os.environ.get("WAYLAND_DISPLAY", "")
    
    return {
        "os": os_name,
        "display_server": display_server,
        "is_wayland": is_wayland,
        "wayland_display": wayland_display,
        "supports_sudo": os_name == "linux",
    }


@app.post("/api/recording/start")
async def start_recording(request: Request):
    """Start an OpenAdapt recording session using openadapt_capture.recorder."""
    import subprocess
    import sys
    import time
    import json
    from pathlib import Path

    try:
        body = await request.json()
    except Exception:
        body = {}
    task_description = (body.get("task_description", "") or "").strip() if isinstance(body, dict) else ""
    use_sudo = body.get("use_sudo", False) if isinstance(body, dict) else False
    
    if not task_description:
        task_description = "Recorded task"
    # Save captures to ~/.pcos/captures/<timestamp>/
    captures_root = Path.home() / ".openadapt" / "captures"
    captures_root.mkdir(parents=True, exist_ok=True)
    session_name = f"session_{int(time.time())}"
    capture_dir = str(captures_root / session_name)
    status_path = str(Path(capture_dir).parent / f"{session_name}_status.json")

    # Ensure capture dir exists so worker can write status immediately
    os.makedirs(capture_dir, exist_ok=True)

    worker_script = os.path.join(os.path.dirname(__file__), "record_worker.py")
    python_bin = sys.executable

    # Inherit X11 environment variables for XWayland compatibility
    worker_env = os.environ.copy()
    
    # Build command
    if use_sudo:
        # Use pkexec to run with elevated permissions (shows system password dialog)
        # This allows input capture on Wayland
        # We need to pass environment variables explicitly since pkexec doesn't preserve them
        backend_dir = os.path.dirname(__file__)  # Get backend/app directory
        backend_parent = os.path.dirname(backend_dir)  # Get backend directory
        
        env_vars = [
            f"DISPLAY={os.environ.get('DISPLAY', ':0')}",
            f"XAUTHORITY={os.environ.get('XAUTHORITY', os.path.expanduser('~/.Xauthority'))}",
            f"WAYLAND_DISPLAY={os.environ.get('WAYLAND_DISPLAY', '')}",
            f"XDG_RUNTIME_DIR={os.environ.get('XDG_RUNTIME_DIR', '')}",
            f"XDG_SESSION_TYPE={os.environ.get('XDG_SESSION_TYPE', '')}",
            f"HOME={os.environ.get('HOME', '')}",
            f"USER={os.environ.get('USER', '')}",
            f"PYTHONPATH={backend_parent}",  # Add Python path so imports work
        ]
        
        command = [
            "pkexec",
            "env"
        ] + env_vars + [
            python_bin,
            worker_script,
            task_description,
            capture_dir,
            status_path
        ]
    else:
        # Normal execution (works on X11, Windows, macOS)
        command = [
            python_bin,
            worker_script,
            task_description,
            capture_dir,
            status_path
        ]
    
    try:
        proc = subprocess.Popen(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            env=worker_env,
        )
        # Store pid + paths in a simple state file so stop can find it
        state = {
            "pid": proc.pid,
            "capture_dir": capture_dir,
            "status_path": status_path,
            "task_description": task_description,  # task_description persisted in state for round-trip (Req 5.4)
            "started_at": time.time(),
        }
        state_path = Path.home() / ".pcos" / "recording_state.json"
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(state))

        return {
            "status": "recording",
            "pid": proc.pid,
            "capture_dir": capture_dir,
            "message": "Recording started. Perform your task, then click Stop.",
            "elevated": use_sudo,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/recording/stop")
def stop_recording():
    """Stop the active recording session."""
    import json
    import signal as sig
    from pathlib import Path

    state_path = Path.home() / ".pcos" / "recording_state.json"
    if not state_path.exists():
        return {"status": "stopped", "message": "No active recording found."}

    try:
        state = json.loads(state_path.read_text())
        pid = state.get("pid")
        capture_dir = state.get("capture_dir", "")
        if pid:
            try:
                os.kill(pid, sig.SIGTERM)
            except ProcessLookupError:
                pass  # Already dead
        state_path.unlink(missing_ok=True)
        return {
            "status": "stopped",
            "capture_dir": capture_dir,
            "task_description": state.get("task_description", ""),  # Req 5.6
            "message": "Recording stopped. Click 'Process' to create a pipeline.",
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/recording/status")
def recording_status():
    """Check if OpenAdapt is currently recording."""
    import json
    from pathlib import Path

    state_path = Path.home() / ".pcos" / "recording_state.json"
    if not state_path.exists():
        return {"is_recording": False}

    try:
        state = json.loads(state_path.read_text())
        pid = state.get("pid")
        started_at = state.get("started_at")
        capture_dir = state.get("capture_dir", "")

        # Check if process is still alive
        is_alive = False
        if pid:
            try:
                os.kill(pid, 0)
                is_alive = True
            except ProcessLookupError:
                is_alive = False

        if not is_alive:
            state_path.unlink(missing_ok=True)
            return {"is_recording": False}

        return {
            "is_recording": True,
            "pid": pid,
            "started_at": started_at,
            "capture_dir": capture_dir,
            "task_description": state.get("task_description", ""),  # Req 5.5
        }
    except Exception:
        return {"is_recording": False}


@app.get("/api/captures")
def list_captures():
    """List all OpenAdapt capture sessions with metadata."""
    import glob
    from pathlib import Path

    captures_root = Path.home() / ".openadapt" / "captures"
    captures_root.mkdir(parents=True, exist_ok=True)

    from app.db.pipeline_store import get_capture_ingestion_statuses, get_processed_session_links
    processed_links = get_processed_session_links()
    ingestion_statuses = get_capture_ingestion_statuses()

    captures = []
    # Find all recording.db files under captures root
    db_files = sorted(
        glob.glob(str(captures_root / "**" / "recording.db"), recursive=True),
        key=os.path.getmtime,
        reverse=True,
    )

    for db_path in db_files:
        try:
            capture_root_resolved = captures_root.resolve()
            session_dir = Path(os.path.dirname(db_path)).resolve()
            resolved_db = Path(db_path).resolve()
            if not session_dir.is_relative_to(capture_root_resolved) or not resolved_db.is_relative_to(capture_root_resolved):
                continue
            session_id = session_dir.relative_to(capture_root_resolved).as_posix()
            stat = os.stat(resolved_db)
        except (OSError, ValueError):
            continue
        # Count events from DB directly
        event_count = 0
        start_time = None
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
            except Exception:
                pass
            conn.close()
        except Exception:
            pass

        captures.append({
            "capture_id": capture_id_for_session(session_id),
            "session_id": session_id,
            "db_path": str(resolved_db),
            "event_count": event_count,
            "start_time": start_time,
            "modified_at": stat.st_mtime,
            "status": "processed" if session_id in processed_links else "unprocessed",
            "pipeline_id": processed_links.get(session_id),
            "ingestion_status": ingestion_statuses.get(session_id),
        })

    return {"captures": captures}


@app.post("/api/pipelines/process/session/{session_id:path}")
def process_single_session(session_id: str):
    """Process a single capture session by session_id."""
    from app.collectors.event_loader import load_events_from_db
    from app.processing.pipeline_ingestion import ingest_session
    from app.ai.pipeline_annotator import PipelineAnnotationError
    from app.db.pipeline_store import mark_session_processed, record_capture_ingestion_retry

    from app.captures.store import safe_session_dir
    try:
        with session_operation(session_id):
            session_dir = safe_session_dir(session_id)
            from app.captures.store import is_recording_session
            if is_recording_session(session_id):
                raise HTTPException(status_code=409, detail="Stop the recording before processing this capture")
            db_path = str(session_dir / "recording.db")
            if not os.path.isfile(db_path):
                raise HTTPException(status_code=404, detail="Capture session was not found")

            events = load_events_from_db(db_path, privacy_filter=True)
            if not events:
                raise HTTPException(status_code=400, detail="No processable events found in session")

            pipelines = ingest_session(session_id, db_path, events)
            if not pipelines:
                raise HTTPException(status_code=500, detail="Pipeline creation failed; check that the local model is running")

            mark_session_processed(session_id, db_path, pipelines[0].id)
    except PipelineAnnotationError as exc:
        public_message = "LM Studio annotation is unavailable or incomplete. Check the model connection and retry."
        record_capture_ingestion_retry(session_id, exc.code, public_message)
        raise HTTPException(status_code=503, detail=public_message) from exc
    except CaptureConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    return {
        "status": "success",
        "session_id": session_id,
        "pipelines_created": len(pipelines),
        "pipeline_ids": [p.id for p in pipelines],
    }


# ── Agent Orchestration Layer (Sub-System 2) ─────────────────────────────────

@app.get("/api/automations")
def get_automation_plans():
    return {"plans": list_automation_plans()}


@app.get("/api/automations/{plan_id}")
def get_automation_plan_detail(plan_id: str):
    plan = get_automation_plan(plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="Automation plan not found")
    return plan.to_dict()


class CreateAutomationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    model_profiles: dict[str, str] = Field(default_factory=dict)


@app.post("/api/automations/create/{pipeline_id}")
def create_automation_plan(pipeline_id: str, request: CreateAutomationRequest | None = None):
    """Trigger the full orchestration pipeline for a given pipeline."""
    from app.executor.orchestrator import orchestrate_pipeline
    from app.ai.profiles import get_model_profile
    from openai import APIConnectionError, APITimeoutError
    profiles = request.model_profiles if request else {}
    allowed_roles = {"pipeline_reader", "bot_planner"}
    if set(profiles) - allowed_roles:
        raise HTTPException(status_code=422, detail="Unknown agent role in model_profiles")
    for profile_id in profiles.values():
        if get_model_profile(profile_id) is None:
            raise HTTPException(status_code=422, detail="Model profile not found")
    try:
        plan = orchestrate_pipeline(pipeline_id, model_profiles=profiles)
        return {"status": "success", "plan_id": plan.id, "plan_status": plan.status}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except (APIConnectionError, APITimeoutError) as e:
        raise HTTPException(
            status_code=503,
            detail="LM Studio is not running. Start LM Studio and load a model, then try again."
        )
    except Exception as e:
        # Surface the real error message instead of a generic 500
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/agent_runs")
def get_agent_runs():
    return {"runs": list_agent_runs()}


@app.get("/api/agent_runs/{run_id}")
def get_agent_run_detail(run_id: str):
    """Return full detail for a single agent run including input/output and trace."""
    run = get_agent_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Agent run not found")
    trace = run.get("reasoning_trace")
    return {
        **{k: v for k, v in run.items() if k != "reasoning_trace"},
        "trace": json.loads(trace) if trace else [],
    }


@app.get("/api/agent_runs/{run_id}/trace")
def get_run_trace(run_id: str):
    trace = get_agent_run_trace(run_id)
    if trace is None:
        raise HTTPException(status_code=404, detail="Agent run not found")
    return {"trace": json.loads(trace)}


@app.get("/api/lm_studio/status")
def lm_studio_status():
    """Check if the configured LLM provider is reachable."""
    import httpx
    from app.ai.llm_client import get_lm_url, get_active_provider, get_lm_model, get_lm_api_key
    lm_url = get_lm_url()
    provider = get_active_provider()
    try:
        if provider == "gemini":
            from app.ai.providers import gemini_free_model_inventory
            models, details = gemini_free_model_inventory(get_lm_api_key())
            configured = get_lm_model()
            detail = next((item for item in details if item["id"] == configured), None)
            return {"status": "online", "provider": provider, "url": lm_url,
                    "active_model": configured, "models": models,
                    "model_details": details, "context_length": detail.get("context_length") if detail else None,
                    "model_available": configured in models,
                    "credential_configured": True, "free_tier_models_only": True}
        r = httpx.get(f"{lm_url}/models", timeout=5.0,
                      headers={"Authorization": f"Bearer {get_lm_api_key()}"})
        models = r.json().get("data", [])
        return {
            "status": "online",
            "provider": provider,
            "url": lm_url,
            "active_model": get_lm_model(),
            "models": [m.get("id") for m in models],
        }
    except Exception as e:
        return {"status": "offline", "provider": provider, "url": lm_url,
                "error": "Gemini API key or provider connection is unavailable" if provider == "gemini"
                else str(e), "credential_configured": bool(get_lm_api_key() and get_lm_api_key() != "no-key")}


@app.get("/api/lm_studio/providers")
def get_providers():
    """Return available provider presets and the currently active one."""
    from app.ai.llm_client import PROVIDER_PRESETS, get_active_provider, get_lm_model
    return {
        "providers": [
            {"id": k, "label": v["label"], "default_model": v.get("default_model", ""),
             "base_url": v["base_url"], "free_tier_only": k == "gemini",
             "credential_configured": (bool(os.environ.get(v.get("api_key_env", "")))
                                        if v.get("api_key_env") else True)}
            for k, v in PROVIDER_PRESETS.items()
        ],
        "active": get_active_provider(),
        "active_model": get_lm_model(),
    }


@app.post("/api/lm_studio/config")
def update_lm_config(payload: dict):
    """Update LLM provider config — supports switching to DeepSeek, OpenAI, Ollama, or custom."""
    from app.ai.llm_client import (
        save_config, get_lm_url, get_lm_model, get_active_provider, PROVIDER_PRESETS
    )

    provider = payload.get("provider", get_active_provider()).strip()
    if provider not in PROVIDER_PRESETS:
        raise HTTPException(status_code=422, detail="Unknown model provider")
    model = (payload.get("lm_model") or payload.get("model") or "").strip()
    context_length = None
    if provider == "gemini":
        from app.ai.profiles import GEMINI_FREE_MODELS
        from app.ai.providers import gemini_free_model_inventory
        if not os.environ.get("GEMINI_API_KEY"):
            raise HTTPException(status_code=409, detail="Save a Gemini API key in desktop Settings first")
        model = model or PROVIDER_PRESETS[provider]["default_model"]
        if model not in GEMINI_FREE_MODELS:
            raise HTTPException(status_code=422, detail="Only supported free-tier Gemini models can be selected")
        try:
            models, details = gemini_free_model_inventory(os.environ["GEMINI_API_KEY"])
        except Exception as exc:
            raise HTTPException(status_code=503, detail="Could not read Gemini model metadata") from exc
        selected = next((detail for detail in details if detail["id"] == model), None)
        if (model not in models or selected is None
                or not isinstance(selected.get("context_length"), int)):
            raise HTTPException(status_code=422, detail="Selected free-tier Gemini model is not available to this key")
        context_length = selected.get("context_length")

    if provider in PROVIDER_PRESETS and not payload.get("lm_studio_url"):
        url = PROVIDER_PRESETS[provider]["base_url"]
        if not model:
            model = PROVIDER_PRESETS[provider].get("default_model", "")
    else:
        url = (payload.get("lm_studio_url") or "").strip() or get_lm_url()

    os.environ["PCOS_LM_STUDIO_URL"] = url
    os.environ["PCOS_LM_MODEL"] = model
    if context_length:
        os.environ["PCOS_LM_CONTEXT_LENGTH"] = str(context_length)
    else:
        os.environ.pop("PCOS_LM_CONTEXT_LENGTH", None)
    save_config(url, model, provider, context_length=context_length)

    return {
        "status": "updated",
        "provider": provider,
        "lm_studio_url": url,
        "lm_model": model,
    }


@app.get("/api/bot_tools")
def get_bot_tools():
    names = get_all_bot_tool_names()
    return {"bot_tools": names}


@app.get("/api/bot_tools/{bot_name}")
def get_bot_tool_detail(bot_name: str):
    """Return full detail for a single bot including its script."""
    from app.db.automation_store import get_bot_tool
    tool = get_bot_tool(bot_name)
    if not tool:
        raise HTTPException(status_code=404, detail=f"Bot '{bot_name}' not found")
    return tool


@app.post("/api/bot_tools/{bot_name}/run")
def run_bot_endpoint(bot_name: str):
    """Live bot execution is unavailable until policy and isolation exist."""
    raise HTTPException(status_code=403, detail="Live bot execution is disabled; use plan simulation")


@app.post("/api/automations/{plan_id}/execute")
async def execute_automation_plan(plan_id: str):
    """Live plan execution is unavailable until policy and isolation exist."""
    raise HTTPException(status_code=403, detail="Live automation execution is disabled; use plan simulation")


@app.post("/api/automations/{plan_id}/simulate")
def simulate_automation_plan(plan_id: str):
    from app.executor.simulation import simulate_plan, InvalidPlanError
    try:
        run = simulate_plan(plan_id)
    except InvalidPlanError as exc:
        raise HTTPException(status_code=400 if str(exc) != "Automation plan not found" else 404,
                            detail=str(exc)) from exc
    return {"run_id": run["id"], "mode": run["mode"], "status": run["status"]}


@app.get("/api/automations/{plan_id}/permission_review")
def get_automation_permission_review(plan_id: str):
    """Informational review only; this endpoint never grants execution."""
    from app.policy.review import review_plan_permissions
    plan = get_automation_plan(plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="Automation plan not found")
    return review_plan_permissions(plan)


@app.get("/api/automation_runs/{run_id}")
def get_automation_run_detail(run_id: str):
    from app.db.automation_store import get_automation_run
    run = get_automation_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Automation run not found")
    return run


@app.get("/api/automation_runs/{run_id}/events")
def get_automation_run_events(run_id: str):
    from fastapi.responses import StreamingResponse
    from app.db.automation_store import get_automation_run
    run = get_automation_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Automation run not found")

    def event_stream():
        for event in run["events"]:
            yield f"data: {json.dumps(event)}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache"})


@app.get("/api/automations/{plan_id}/simulation_runs")
def get_plan_simulation_runs(plan_id: str):
    from app.db.automation_store import get_automation_runs_for_plan
    if get_automation_plan(plan_id) is None:
        raise HTTPException(status_code=404, detail="Automation plan not found")
    return {"runs": get_automation_runs_for_plan(plan_id)}

@app.get("/api/automations/{plan_id}/runs")
def get_plan_runs(plan_id: str):
    """Return all agent runs for a specific automation plan, with full trace."""
    runs = get_runs_for_plan(plan_id)
    result = []
    for r in runs:
        trace_raw = r.get("reasoning_trace")
        result.append({
            **{k: v for k, v in r.items() if k != "reasoning_trace"},
            "trace": json.loads(trace_raw) if trace_raw else [],
        })
    return {"runs": result}


@app.delete("/api/automations/batch")
def delete_automations_batch(payload: dict):
    """Delete multiple automation plans. Body: {"ids": ["id1", "id2"]}"""
    ids = payload.get("ids", [])
    if not ids:
        raise HTTPException(status_code=400, detail="No ids provided")
    for aid in ids:
        delete_automation_plan(aid)
    return {"status": "deleted", "count": len(ids)}


@app.delete("/api/automations/{plan_id}")
def delete_automation_route(plan_id: str):
    """Delete a single automation plan and its agent runs."""
    plan = get_automation_plan(plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="Automation plan not found")
    delete_automation_plan(plan_id)
    return {"status": "deleted", "id": plan_id}


@app.patch("/api/automations/{plan_id}")
def patch_automation(plan_id: str, payload: dict):
    """Update automation plan name."""
    plan = get_automation_plan(plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="Automation plan not found")
    name = payload.get("name", "").strip()
    if name:
        rename_automation_plan(plan_id, name)
    return {"status": "updated", "id": plan_id}


@app.post("/api/automations/create/{pipeline_id}/stream")
async def create_automation_stream(pipeline_id: str):
    """
    SSE endpoint — streams live agent progress while orchestrating a pipeline.

    Each data line is a JSON object with one of these shapes:
      {"event": "agent_start",   "agent": "pipeline_reader"}
      {"event": "agent_step",    "agent": "...", "iteration": 0, "thought": "...", "action": {...}}
      {"event": "agent_done",    "agent": "...", "status": "completed", "llm_calls": 3, "duration_ms": 1200}
      {"event": "plan_complete", "plan_id": "...", "status": "ready",   "step_count": 5}
      {"event": "error",         "message": "..."}
    Terminates with: data: [DONE]
    """
    from fastapi.responses import StreamingResponse
    from app.agents.base_agent import AgentError
    from openai import APIConnectionError, APITimeoutError

    async def event_stream():
        import asyncio

        queue: asyncio.Queue = asyncio.Queue()
        loop = asyncio.get_event_loop()

        def _send(payload: dict):
            loop.call_soon_threadsafe(queue.put_nowait, json.dumps(payload))

        def run_orchestration():
            from app.executor.orchestrator import orchestrate_pipeline
            try:
                # Pass _send as the sse_callback — no monkey-patching of BaseAgent.run
                plan = orchestrate_pipeline(pipeline_id, sse_callback=_send)
                _send({
                    "event": "plan_complete",
                    "plan_id": plan.id,
                    "status": plan.status,
                    "step_count": len(plan.steps),
                })
            except (ValueError, RuntimeError, AgentError,
                    APIConnectionError, APITimeoutError, Exception) as e:
                _send({"event": "error", "message": str(e)})
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)  # sentinel

        loop.run_in_executor(None, run_orchestration)

        while True:
            item = await queue.get()
            if item is None:
                yield "data: [DONE]\n\n"
                break
            yield f"data: {item}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
