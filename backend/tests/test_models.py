import pytest
from app.models.pipeline import PipelineStep, PipelineSubtask, Pipeline
from app.models.task_tree import TaskNode, TaskTree, PlanStep, AutomationPlan, BotSpec


def test_pipeline_step_roundtrip():
    step = PipelineStep(timestamp=1234.5, action_type="click", target="Chrome @ (100,200)", value=None)
    d = step.to_dict()
    restored = PipelineStep.from_dict(d)
    assert restored.timestamp == step.timestamp
    assert restored.action_type == step.action_type
    assert restored.target == step.target


def test_pipeline_subtask_roundtrip():
    step = PipelineStep(timestamp=1.0, action_type="type", target="LinkedIn", value="Hello world")
    st = PipelineSubtask(name="Write post", description="User typed post content", steps=[step])
    d = st.to_dict()
    restored = PipelineSubtask.from_dict(d)
    assert restored.name == st.name
    assert len(restored.steps) == 1
    assert restored.steps[0].value == "Hello world"


def test_pipeline_roundtrip():
    step = PipelineStep(timestamp=1.0, action_type="click", target="LinkedIn")
    st = PipelineSubtask(name="Navigate", steps=[step])
    p = Pipeline(
        session_id="test/session",
        source_db_path="/tmp/test.db",
        created_at="2026-01-01T00:00:00",
        main_task="Post on LinkedIn",
        main_intent="User wants to post content",
        confidence=0.9,
        subtasks=[st],
        raw_event_count=5,
        duration_s=120.0,
        status="ready",
    )
    d = p.to_dict()
    restored = Pipeline.from_dict(d)
    assert restored.main_task == p.main_task
    assert restored.confidence == p.confidence
    assert len(restored.subtasks) == 1
    assert len(restored.subtasks[0].steps) == 1


def test_confidence_is_float():
    p = Pipeline(confidence=0.75)
    assert isinstance(p.to_dict()["confidence"], float)


def test_automation_plan_roundtrip():
    step = PlanStep(name="click_post", step_type="new_bot", outputs=["url"])
    plan = AutomationPlan(pipeline_id="p1", created_at="2026-01-01T00:00:00", steps=[step])
    d = plan.to_dict()
    restored = AutomationPlan.from_dict(d)
    assert len(restored.steps) == 1
    assert restored.steps[0].name == "click_post"
