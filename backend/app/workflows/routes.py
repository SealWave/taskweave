"""Typed HTTP access to workflow drafts, revisions, and conversation history."""

import asyncio
import json
from typing import Literal
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from app.workflows.ledger import append_event, list_events, list_events_page
from app.workflows.conversations import (
    ConversationConflict, create_conversation, cursor_decode, cursor_encode, get_conversation,
    list_conversations, update_conversation,
)
from app.workflows.compiler import compile_pipeline_to_draft
from app.workflows.schema import WorkflowDocument
from app.workflows.store import (
    create_draft, get_draft, get_revision, publish_draft, update_draft,
)
from app.db.pipeline_store import get_pipeline_by_id


router = APIRouter(prefix="/api")


class CreateDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document: WorkflowDocument
    pipeline_id: str | None = None


class UpdateDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    document: WorkflowDocument


class PublishDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)


class StartConversationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    goal: str | None = Field(default=None, max_length=2000)


def _public_planning_error(exc: Exception) -> str:
    """Expose actionable timeout guidance without leaking arbitrary provider errors."""
    from app.agents.base_agent import AgentError, MODEL_TIMEOUT_MESSAGE

    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, AgentError) and str(current) == MODEL_TIMEOUT_MESSAGE:
            return MODEL_TIMEOUT_MESSAGE
        if isinstance(current, ValueError):
            return (
                "The model response did not match the recorded task structure. "
                "No plan was saved. Review the capture or choose another model."
            )
        current = current.__cause__ or current.__context__
    return "Planning could not be completed. Review pipeline readiness and model settings."


def _run_conversation(pipeline_id: str, conversation_id: str, goal: str | None) -> None:
    try:
        from app.executor.orchestrator import orchestrate_pipeline
        plan = orchestrate_pipeline(pipeline_id, conversation_id=conversation_id, goal=goal)
        update_conversation(conversation_id, status="completed", plan_id=plan.id)
    except Exception as exc:
        from app.workflows.conversations import update_usage_summary
        try:
            usage_records = []
            after_seq = 0
            while True:
                page = list_events_page("run", conversation_id, limit=100, after_seq=after_seq)
                usage_records.extend(event["payload"] for event in page["data"] if event["event_type"] == "agent_usage")
                if not page["pagination"]["has_more"]:
                    break
                after_seq = page["pagination"]["next_cursor"]
            update_usage_summary(conversation_id, usage_records)
        except Exception:
            pass
        # Orchestration can wrap a reader failure, so classify the exception
        # chain while keeping all arbitrary provider details redacted.
        public_error = _public_planning_error(exc)
        update_conversation(conversation_id, status="failed", error=public_error)
        append_event("run", conversation_id, "assistant", "error",
                     {"message": public_error})


class TargetScreenGeometry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    schema_version: Literal[1] = 1
    coordinate_space: Literal["monitor_pixels"] = "monitor_pixels"
    width: int = Field(ge=1, le=32768)
    height: int = Field(ge=1, le=32768)
    pixel_ratio: float = Field(default=1.0, gt=0, le=4)


class CaptureOutcomeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    expected_result_text: str | None = Field(default=None, min_length=1, max_length=200)
    target_screen_geometry: TargetScreenGeometry | None = None


@router.post("/pipelines/{pipeline_id}/workflow-draft", status_code=201)
def compile_pipeline_workflow_draft(pipeline_id: str, task_node_id: str | None = Query(None),
                                   body: CaptureOutcomeRequest | None = None):
    """Create a safe, user-editable proposal; never an executable import."""
    try:
        return compile_pipeline_to_draft(pipeline_id, task_node_id,
                                         body.expected_result_text if body else None,
                                         body.target_screen_geometry.model_dump() if body and body.target_screen_geometry else None)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/pipelines/{pipeline_id}/conversations", status_code=202)
def start_pipeline_conversation(pipeline_id: str, background_tasks: BackgroundTasks,
                                body: StartConversationRequest | None = None):
    if get_pipeline_by_id(pipeline_id) is None:
        raise HTTPException(status_code=404, detail="Pipeline not found")
    goal = (body.goal.strip() if body and body.goal else None) or None
    if goal and len(goal) > 2000:
        raise HTTPException(status_code=422, detail="Goal must be at most 2000 characters")
    try:
        conversation = create_conversation(pipeline_id, goal)
    except ConversationConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    update_conversation(conversation["id"], status="running")
    if goal:
        append_event("run", conversation["id"], "user", "goal", {"text": goal})
    background_tasks.add_task(_run_conversation, pipeline_id, conversation["id"], goal)
    return {"conversation_id": conversation["id"], "pipeline_id": pipeline_id,
            "status": "running", "stream_url": f"/api/pipeline-conversations/{conversation['id']}/stream"}


@router.get("/pipelines/{pipeline_id}/conversations")
def pipeline_conversation_page(pipeline_id: str, limit: int = Query(20, ge=1, le=100),
                               cursor: str | None = None):
    if get_pipeline_by_id(pipeline_id) is None:
        raise HTTPException(status_code=404, detail="Pipeline not found")
    try:
        return list_conversations(pipeline_id, limit, cursor)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/pipeline-conversations/{conversation_id}/events")
def pipeline_conversation_events(conversation_id: str, limit: int = Query(50, ge=1, le=100),
                                 cursor: str | None = None):
    if get_conversation(conversation_id) is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    try:
        decoded = cursor_decode(cursor)
        after_seq = decoded.get("seq", 0) if decoded else 0
        if isinstance(after_seq, bool) or not isinstance(after_seq, int) or after_seq < 0:
            raise ValueError("Cursor is invalid")
        page = list_events_page("run", conversation_id, limit=limit, after_seq=after_seq)
        next_sequence = page["pagination"]["next_cursor"]
        page["pagination"]["next_cursor"] = cursor_encode({"seq": next_sequence}) if next_sequence is not None else None
        return page
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/pipeline-conversations/{conversation_id}/stream")
async def stream_pipeline_conversation(conversation_id: str, cursor: int = Query(0, ge=0)):
    if get_conversation(conversation_id) is None:
        raise HTTPException(status_code=404, detail="Conversation not found")

    async def events():
        after_seq = cursor
        while True:
            try:
                page = list_events_page("run", conversation_id, limit=100, after_seq=after_seq)
            except ValueError:
                return
            for event in page["data"]:
                after_seq = event["seq"]
                yield f"id: {after_seq}\ndata: {json.dumps(event, separators=(',', ':'))}\n\n"
            conversation = get_conversation(conversation_id)
            if conversation is None or conversation["status"] in {"completed", "failed", "cancelled", "stopped"}:
                return
            yield ": keep-alive\n\n"
            await asyncio.sleep(0.5)

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/workflows/drafts", status_code=201)
def create_workflow_draft(body: CreateDraftRequest):
    return create_draft(body.document, body.pipeline_id)


@router.get("/workflows/drafts/{draft_id}")
def read_workflow_draft(draft_id: str):
    draft = get_draft(draft_id)
    if draft is None:
        raise HTTPException(status_code=404, detail="Workflow draft not found")
    return draft


@router.put("/workflows/drafts/{draft_id}")
def edit_workflow_draft(draft_id: str, body: UpdateDraftRequest):
    try:
        return update_draft(draft_id, body.document, body.expected_version)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/workflows/drafts/{draft_id}/publish", status_code=201)
def publish_workflow_draft(draft_id: str, body: PublishDraftRequest):
    try:
        return publish_draft(draft_id, body.expected_version)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        status = 409 if "version conflict" in str(exc) else 422
        raise HTTPException(status_code=status, detail=str(exc)) from exc


@router.get("/workflows/revisions/{revision_id}")
def read_workflow_revision(revision_id: str):
    revision = get_revision(revision_id)
    if revision is None:
        raise HTTPException(status_code=404, detail="Workflow revision not found")
    return revision


@router.get("/conversations/{subject_type}/{subject_id}")
def read_conversation(subject_type: str, subject_id: str):
    try:
        return {"events": list_events(subject_type, subject_id)}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
