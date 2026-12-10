"""
Orchestrator — top-level coordinator for Sub-System 2.

Runs planning for a given Pipeline:
  PipelineReader → BotPlanner → typed capture-backed bot drafts → save AutomationPlan

Does NOT execute the plan. That is done by automation_executor.py.
"""
import json
import uuid
from datetime import datetime
from typing import Callable, Optional

from app.agents.pipeline_reader import run_pipeline_reader
from app.agents.bot_planner import run_bot_planner
from app.db.pipeline_store import get_pipeline_by_id, update_pipeline_status
from app.db.automation_store import (
    save_automation_plan,
    start_agent_run,
    finish_agent_run,
    update_plan_status,
)
from app.models.task_tree import AutomationPlan
from app.models.pipeline import Pipeline


def _log_agent_run(agent_name: str, plan_id: str, input_data: dict, result: dict, trace: list,
                   error: str = None, pipeline_id: str | None = None,
                   conversation_id: str | None = None, token_usage: list[dict] | None = None):
    run_id = str(uuid.uuid4())
    safe_input = f"Planning context for {agent_name}" if conversation_id else json.dumps(input_data)[:500]
    safe_output = ("Agent failed" if error else f"{agent_name} completed") if conversation_id else (json.dumps(result)[:500] if result else error or "")
    safe_trace = "[]" if conversation_id else json.dumps(trace, indent=2)
    start_agent_run(run_id, agent_name, plan_id, safe_input, pipeline_id, conversation_id)
    finish_agent_run(
        run_id=run_id,
        status="failed" if error else "completed",
        output_summary=safe_output,
        reasoning_trace=safe_trace,
        llm_call_count=len(token_usage or []) if conversation_id else len(trace),
        token_usage=token_usage,
    )


def orchestrate_pipeline(
    pipeline_id: str,
    sse_callback: Optional[Callable[[dict], None]] = None,
    model_profiles: dict[str, str] | None = None,
    conversation_id: str | None = None,
    goal: str | None = None,
) -> AutomationPlan:
    """
    Full orchestration run for a pipeline.
    sse_callback is forwarded to each agent so the SSE endpoint can stream live events.
    Returns the created AutomationPlan (status='planned').
    Raises on unrecoverable failure.
    """
    print(f"Orchestrator: starting for pipeline {pipeline_id}")
    profiles = model_profiles or {}
    from app.workflows.conversations import update_conversation, update_usage_summary
    from app.workflows.ledger import append_event
    usage_records: list[dict] = []

    def notify(event: dict) -> None:
        if sse_callback is not None:
            try:
                sse_callback(event)
            except Exception:
                pass
        if conversation_id is None:
            return
        event_type = event.get("event")
        if event_type == "agent_step":
            return  # Reasoning/private thoughts are never part of the durable conversation.
        if event_type == "agent_usage":
            usage = {key: event.get(key) for key in
                     ("call_index", "model", "input_tokens", "output_tokens", "total_tokens", "usage_available")}
            usage["agent"] = event.get("agent", "agent")
            usage_records.append(usage)
            payload = usage
        elif event_type in {"agent_start", "agent_done"}:
            payload = {key: event[key] for key in ("agent", "status", "llm_calls", "duration_ms") if key in event}
        else:
            return
        try:
            append_event("run", conversation_id, "assistant", event_type, payload)
        except Exception as exc:
            print(f"Could not persist safe conversation event: {exc}")

    agent_callback = notify if conversation_id else sse_callback
    unknown_roles = set(profiles) - {"pipeline_reader", "bot_planner"}
    if unknown_roles:
        raise ValueError(f"Unknown model roles: {sorted(unknown_roles)}")

    # Load pipeline
    pipeline = get_pipeline_by_id(pipeline_id)
    if not pipeline:
        raise ValueError(f"Pipeline {pipeline_id} not found")

    # Accept pipelines that have been annotated (ready or inferred).
    # "segmented" pipelines missed the LLM annotation step — re-annotate on the fly.
    ACCEPTABLE_STATUSES = {"ready", "inferred"}
    if pipeline.status not in ACCEPTABLE_STATUSES:
        if pipeline.status == "segmented":
            from app.ai.pipeline_annotator import fully_annotate_pipeline
            from app.db.pipeline_store import save_pipeline
            print(f"  Pipeline {pipeline_id} is in 'segmented' state — running LLM annotation first...")
            try:
                pipeline = fully_annotate_pipeline(pipeline)
                pipeline.status = "ready"
                save_pipeline(pipeline)
            except Exception as ann_err:
                raise ValueError(
                    f"Pipeline {pipeline_id} is not annotated (status={pipeline.status}) "
                    f"and on-the-fly annotation failed: {ann_err}"
                ) from ann_err
        else:
            raise ValueError(
                f"Pipeline {pipeline_id} cannot be orchestrated (status={pipeline.status}). "
                f"Expected one of: {ACCEPTABLE_STATUSES}"
            )

    plan_id = str(uuid.uuid4())
    if conversation_id:
        update_conversation(conversation_id, status="running")

    # ── Step 1: Pipeline Reader ───────────────────────────────────────────────
    print("  [1/3] Pipeline Reader Agent...")
    reader_usage_start = len(usage_records)
    try:
        task_tree, reader_trace = run_pipeline_reader(
            pipeline, sse_callback=agent_callback,
            model_profile_id=profiles.get("pipeline_reader"), goal=goal)
        append_safe = conversation_id is not None
        if append_safe:
            append_event("run", conversation_id, "assistant", "message",
                         {"agent": "pipeline_reader", "summary": f"Pipeline analyzed into {len(task_tree.nodes)} tasks."})
        _log_agent_run("pipeline_reader", plan_id, {"pipeline_id": pipeline_id},
                       task_tree.to_dict(), reader_trace, pipeline_id=pipeline_id,
                       conversation_id=conversation_id,
                       token_usage=usage_records[reader_usage_start:])
        print(f"       TaskTree: {len(task_tree.nodes)} nodes, requires_research={task_tree.requires_research}")
    except Exception as e:
        _log_agent_run("pipeline_reader", plan_id, {"pipeline_id": pipeline_id},
                       {}, [], error=str(e), pipeline_id=pipeline_id, conversation_id=conversation_id,
                       token_usage=usage_records[reader_usage_start:])
        print(f"  [1/3] FAILED: {e}")
        raise RuntimeError(f"Pipeline Reader failed: {e}") from e

    # ── Step 2: Bot Planner ───────────────────────────────────────────────────
    print("  [2/3] Bot Planner Agent...")
    planner_usage_start = len(usage_records)
    try:
        plan, planner_trace = run_bot_planner(
            task_tree, sse_callback=agent_callback,
            model_profile_id=profiles.get("bot_planner"))
        plan.id = plan_id   # use the pre-generated id for consistent logging
        if conversation_id:
            append_event("run", conversation_id, "assistant", "message",
                         {"agent": "bot_planner", "summary": f"Planning produced {len(plan.steps)} steps."})
        _log_agent_run("bot_planner", plan_id, task_tree.to_dict(),
                       plan.to_dict(), planner_trace, pipeline_id=pipeline_id,
                       conversation_id=conversation_id,
                       token_usage=usage_records[planner_usage_start:])
        print(f"       Plan: {len(plan.steps)} steps")
    except Exception as e:
        _log_agent_run("bot_planner", plan_id, task_tree.to_dict(), {}, [], error=str(e),
                       pipeline_id=pipeline_id, conversation_id=conversation_id,
                       token_usage=usage_records[planner_usage_start:])
        raise

    # ── Step 3: Typed bot drafts (for each new_bot step) ──────────────────────
    new_bot_steps = [s for s in plan.steps if s.step_type == "new_bot" and s.bot_spec]
    print(f"  [3/3] Typed capture bot drafts ({len(new_bot_steps)} drafts)...")
    manual_review_required = False

    for i, step in enumerate(new_bot_steps):
        spec = step.bot_spec
        bot_name = spec.get("name", f"bot_{step.id[:8]}")
        print(f"       Building bot {i + 1}/{len(new_bot_steps)}: {bot_name}")

        builder_usage_start = len(usage_records)
        try:
            from app.bots.capture_builder import create_capture_bot_draft
            draft = create_capture_bot_draft(
                pipeline, step.id, bot_name, spec.get("description", ""))
            step.typed_bot_draft_id = draft["id"]
            definition = draft.get("definition", {})
            workflow = definition.get("workflow", {}) if isinstance(definition, dict) else {}
            workflow_steps = workflow.get("steps") if isinstance(workflow, dict) else None
            if (not isinstance(workflow_steps, list) or not workflow_steps
                    or any(not isinstance(item, dict) or item.get("kind") == "stop"
                           for item in workflow_steps)):
                manual_review_required = True
            if conversation_id:
                append_event("run", conversation_id, "assistant", "message",
                             {"agent": "bot_builder", "summary": f"Created a typed draft for {bot_name}."})
            _log_agent_run("bot_builder", plan_id, spec,
                           {"typed_bot_draft_id": draft["id"], "step_count": len(draft["definition"]["workflow"]["steps"])}, [],
                           pipeline_id=pipeline_id, conversation_id=conversation_id,
                           token_usage=usage_records[builder_usage_start:])
            step.bot_name = bot_name
            step.status = "built"
            print(f"       ✓ Typed bot draft '{bot_name}' created")

        except Exception as e:
            print(f"       ✗ Bot builder failed for '{bot_name}': {e}")
            step.status = "failed"
            _log_agent_run("bot_builder", plan_id, spec, {}, [], error=str(e),
                           pipeline_id=pipeline_id, conversation_id=conversation_id,
                           token_usage=usage_records[builder_usage_start:])
            # Don't raise — continue building other bots; executor will handle failed steps

    # Mark all non-failed steps as ready
    for step in plan.steps:
        if step.status == "pending":
            step.status = "ready"

    # Determine overall plan status
    failed_count = sum(1 for s in plan.steps if s.status == "failed")
    # A saved draft can still contain compiler stop steps. Keep the plan in
    # the review state until every generated workflow is executable as typed.
    plan.status = "ready" if failed_count == 0 and not manual_review_required else "planned"

    # Save plan
    save_automation_plan(plan)
    if conversation_id:
        append_event("run", conversation_id, "assistant", "plan_complete",
                     {"plan_id": plan.id, "status": plan.status, "summary": f"Plan created with {len(plan.steps)} steps."})
        update_conversation(conversation_id, status="completed", plan_id=plan.id)
        update_usage_summary(conversation_id, usage_records)
    print(f"Orchestrator: plan {plan.id} saved (status={plan.status}, failed_steps={failed_count}, "
          f"manual_review_required={manual_review_required})")

    return plan
