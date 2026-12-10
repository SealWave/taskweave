import pytest
from unittest.mock import patch, MagicMock
import json
import sqlite3
from copy import deepcopy

from app.models.pipeline import Pipeline, PipelineSubtask, PipelineStep
from app.models.task_tree import TaskTree, TaskNode, AutomationPlan


def _make_ready_pipeline():
    step = PipelineStep(id="s1", timestamp=1.0, action_type="click", target="LinkedIn")
    st = PipelineSubtask(id="st1", name="Navigate", description="Go to LinkedIn", steps=[step])
    return Pipeline(
        id="p1",
        session_id="test",
        source_db_path="/tmp/x.db",
        created_at="2026-01-01",
        main_task="Post on LinkedIn",
        main_intent="Create a post",
        confidence=0.85,
        subtasks=[st],
        raw_event_count=1,
        duration_s=5.0,
        status="ready",
    )


MOCK_TREE = TaskTree(
    pipeline_id="p1",
    main_task="Post on LinkedIn",
    goal="Publish post",
    requires_research=False,
    nodes=[
        TaskNode(
            id="st1",
            name="navigate_linkedin",
            description="Open LinkedIn",
            estimated_type="web_required",
            inputs=[],
            outputs=["url"],
        )
    ],
)

MOCK_PLAN = AutomationPlan(pipeline_id="p1", created_at="2026-01-01", steps=[])


@patch("app.executor.orchestrator.save_automation_plan")
@patch("app.executor.orchestrator.start_agent_run")
@patch("app.executor.orchestrator.finish_agent_run")
@patch("app.executor.orchestrator.run_bot_planner", return_value=(MOCK_PLAN, []))
@patch("app.executor.orchestrator.run_pipeline_reader", return_value=(MOCK_TREE, []))
@patch("app.executor.orchestrator.get_pipeline_by_id")
def test_orchestrate_pipeline_end_to_end(
    mock_get_pipeline, mock_reader, mock_planner, mock_finish, mock_start, mock_save
):
    mock_get_pipeline.return_value = _make_ready_pipeline()
    from app.executor.orchestrator import orchestrate_pipeline

    plan = orchestrate_pipeline("p1")
    assert isinstance(plan, AutomationPlan)
    mock_reader.assert_called_once()
    mock_planner.assert_called_once()
    mock_save.assert_called_once()


def test_orchestrator_builds_typed_draft_from_planned_source_task(tmp_db):
    from app.models.task_tree import PlanStep
    from app.bots.store import get_bot_draft

    pipeline = _make_ready_pipeline()
    plan = AutomationPlan(pipeline_id="p1", steps=[PlanStep(
        id="st1", name="Launch Firefox", step_type="new_bot",
        bot_spec={"name": "launch_firefox", "description": "Open Firefox"},
    )])
    with patch("app.executor.orchestrator.get_pipeline_by_id", return_value=pipeline), \
         patch("app.executor.orchestrator.run_pipeline_reader", return_value=(MOCK_TREE, [])), \
         patch("app.executor.orchestrator.run_bot_planner", return_value=(plan, [])), \
         patch("app.executor.orchestrator.start_agent_run"), \
         patch("app.executor.orchestrator.finish_agent_run"), \
         patch("app.executor.orchestrator.save_automation_plan"):
        from app.executor.orchestrator import orchestrate_pipeline
        result = orchestrate_pipeline("p1")

    assert result.steps[0].typed_bot_draft_id
    assert result.status == "planned"
    draft = get_bot_draft(result.steps[0].typed_bot_draft_id)
    assert draft["source_pipeline_id"] == "p1"
    assert draft["source_task_node_id"] == "st1"
    assert draft["definition"]["workflow"]["steps"][0]["kind"] == "stop"

    # A legacy/stale row may still say ready. Read APIs must derive the
    # review state from the persisted typed draft, including in plan lists.
    result.status = "ready"
    from app.db.automation_store import get_automation_plan, list_automation_plans, save_automation_plan
    save_automation_plan(result)
    assert get_automation_plan(result.id).status == "planned"
    assert next(item for item in list_automation_plans() if item["id"] == result.id)["status"] == "planned"


def test_orchestrator_keeps_plan_ready_when_typed_draft_has_no_review_stops():
    from app.models.task_tree import PlanStep

    pipeline = _make_ready_pipeline()
    plan = AutomationPlan(pipeline_id="p1", steps=[PlanStep(
        id="st1", name="Open task board", step_type="new_bot",
        bot_spec={"name": "open_task_board", "description": "Open the local test board"},
    )])
    executable_draft = {
        "id": "draft-ready",
        "definition": {"workflow": {"steps": [{"kind": "desktop_action"}]}},
    }
    with patch("app.executor.orchestrator.get_pipeline_by_id", return_value=pipeline), \
         patch("app.executor.orchestrator.run_pipeline_reader", return_value=(MOCK_TREE, [])), \
         patch("app.executor.orchestrator.run_bot_planner", return_value=(plan, [])), \
         patch("app.bots.capture_builder.create_capture_bot_draft", return_value=executable_draft), \
         patch("app.executor.orchestrator.start_agent_run"), \
         patch("app.executor.orchestrator.finish_agent_run"), \
         patch("app.executor.orchestrator.save_automation_plan"):
        from app.executor.orchestrator import orchestrate_pipeline
        result = orchestrate_pipeline("p1")

    assert result.status == "ready"


@patch("app.executor.orchestrator.save_automation_plan")
@patch("app.executor.orchestrator.start_agent_run")
@patch("app.executor.orchestrator.finish_agent_run")
@patch("app.executor.orchestrator.run_bot_planner", return_value=(MOCK_PLAN, []))
@patch("app.executor.orchestrator.run_pipeline_reader", return_value=(MOCK_TREE, []))
@patch("app.executor.orchestrator.get_pipeline_by_id")
def test_orchestrator_routes_different_models_to_agents(
    mock_get_pipeline, mock_reader, mock_planner, mock_finish, mock_start, mock_save
):
    mock_get_pipeline.return_value = _make_ready_pipeline()
    from app.executor.orchestrator import orchestrate_pipeline

    orchestrate_pipeline("p1", model_profiles={
        "pipeline_reader": "local-profile", "bot_planner": "cloud-profile",
    })
    assert mock_reader.call_args.kwargs["model_profile_id"] == "local-profile"
    assert mock_planner.call_args.kwargs["model_profile_id"] == "cloud-profile"


@patch("app.executor.orchestrator.get_pipeline_by_id", return_value=None)
def test_orchestrate_raises_on_missing_pipeline(mock_get):
    from app.executor.orchestrator import orchestrate_pipeline

    with pytest.raises(ValueError, match="not found"):
        orchestrate_pipeline("nonexistent")


def test_orchestrate_raises_on_non_ready_pipeline():
    """Unrecognised statuses (not ready/inferred/segmented) must raise ValueError."""
    from app.models.pipeline import Pipeline

    p = _make_ready_pipeline()
    p.status = "raw"  # unknown status — must raise
    with patch("app.executor.orchestrator.get_pipeline_by_id", return_value=p):
        from app.executor.orchestrator import orchestrate_pipeline

        with pytest.raises(ValueError, match="raw"):
            orchestrate_pipeline("p1")


@patch("app.executor.orchestrator.save_automation_plan")
@patch("app.executor.orchestrator.start_agent_run")
@patch("app.executor.orchestrator.finish_agent_run")
@patch("app.executor.orchestrator.run_bot_planner", return_value=(MOCK_PLAN, []))
@patch("app.executor.orchestrator.run_pipeline_reader", return_value=(MOCK_TREE, []))
@patch("app.executor.orchestrator.get_pipeline_by_id")
def test_orchestrate_segmented_pipeline_annotates_on_the_fly(
    mock_get_pipeline, mock_reader, mock_planner, mock_finish, mock_start, mock_save
):
    """'segmented' pipelines must be annotated on-the-fly, not raised as errors."""
    p = _make_ready_pipeline()
    p.status = "segmented"
    mock_get_pipeline.return_value = p

    # The lazy import path used inside orchestrate_pipeline for "segmented" branch
    with patch("app.ai.pipeline_annotator.fully_annotate_pipeline") as mock_annotate, \
         patch("app.db.pipeline_store.save_pipeline"):

        def _fake_annotate(pipeline):
            pipeline.status = "inferred"
            return pipeline

        mock_annotate.side_effect = _fake_annotate

        from app.executor.orchestrator import orchestrate_pipeline
        plan = orchestrate_pipeline("p1")

    mock_annotate.assert_called_once()
    assert isinstance(plan, AutomationPlan)
