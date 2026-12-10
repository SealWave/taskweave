import pytest
import json
from unittest.mock import patch, MagicMock
from app.models.pipeline import Pipeline, PipelineSubtask, PipelineStep
from app.models.task_tree import TaskTree


def _make_pipeline():
    step = PipelineStep(id="s1", timestamp=1.0, action_type="click", target="LinkedIn")
    st = PipelineSubtask(id="st1", name="Navigate to LinkedIn", description="Open LinkedIn", steps=[step], is_deterministic=True)
    return Pipeline(
        id="p1",
        session_id="test",
        source_db_path="/tmp/x.db",
        created_at="2026-01-01",
        main_task="Post on LinkedIn",
        main_intent="User wants to create a LinkedIn post",
        confidence=0.9,
        subtasks=[st],
        raw_event_count=1,
        duration_s=5.0,
        status="ready",
    )


MOCK_TREE_RESULT = {
    "main_task": "Post on LinkedIn",
    "goal": "Successfully create and publish a LinkedIn post",
    "requires_research": False,
    "nodes": [
        {
            "id": "st1",
            "name": "navigate_linkedin",
            "description": "Open LinkedIn website",
            "depends_on": [],
            "estimated_type": "web_required",
            "inputs": [],
            "outputs": ["linkedin_url"],
        }
    ],
}


@patch("app.agents.base_agent.get_client")
@patch("app.agents.base_agent.get_lm_model", return_value="test-model")
def test_pipeline_reader_produces_task_tree(mock_model, mock_get_client):
    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value.choices[0].message.content = json.dumps(
        {"thought": "Analyzed pipeline", "result": MOCK_TREE_RESULT}
    )
    mock_get_client.return_value = mock_client

    from app.agents.pipeline_reader import run_pipeline_reader

    pipeline = _make_pipeline()
    tree, trace = run_pipeline_reader(pipeline)
    assert isinstance(tree, TaskTree)
    assert tree.pipeline_id == "p1"
    assert len(tree.nodes) == 1
    assert tree.nodes[0].name == "replay_recorded_actions"
    assert tree.nodes[0].estimated_type == "deterministic"
    mock_get_client.assert_not_called()


@patch("app.agents.base_agent.get_client")
@patch("app.agents.base_agent.get_lm_model", return_value="test-model")
def test_pipeline_reader_preserves_subtask_ids(mock_model, mock_get_client):
    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value.choices[0].message.content = json.dumps(
        {"thought": "Done", "result": MOCK_TREE_RESULT}
    )
    mock_get_client.return_value = mock_client

    from app.agents.pipeline_reader import run_pipeline_reader

    pipeline = _make_pipeline()
    tree, _ = run_pipeline_reader(pipeline)
    node_ids = [n.id for n in tree.nodes]
    assert "st1" in node_ids
    assert tree.nodes[0].name == "replay_recorded_actions"


def test_pipeline_reader_rejects_invented_capture_task_id():
    from app.agents.pipeline_reader import _validate_task_tree_source
    from app.models.task_tree import TaskNode

    pipeline = _make_pipeline()
    tree = TaskTree(pipeline_id=pipeline.id, nodes=[TaskNode(id="invented")])
    with pytest.raises(ValueError, match="unknown task IDs: invented"):
        _validate_task_tree_source(pipeline, tree)


def test_pipeline_reader_rejects_missing_capture_task():
    from app.agents.pipeline_reader import _validate_task_tree_source

    pipeline = _make_pipeline()
    tree = TaskTree(pipeline_id=pipeline.id, nodes=[])
    with pytest.raises(ValueError, match="missing source subtasks: st1"):
        _validate_task_tree_source(pipeline, tree)


def test_pipeline_reader_rejects_unknown_or_out_of_order_dependencies():
    from app.agents.pipeline_reader import _validate_task_tree_source
    from app.models.task_tree import TaskNode

    pipeline = _make_pipeline()
    pipeline.subtasks.append(PipelineSubtask(id="st2", name="Second"))
    tree = TaskTree(pipeline_id=pipeline.id, nodes=[
        TaskNode(id="st1", depends_on=["unknown"]),
        TaskNode(id="st2"),
    ])
    with pytest.raises(ValueError, match="depends on an unknown task"):
        _validate_task_tree_source(pipeline, tree)

    tree.nodes[0].depends_on = ["st2"]
    with pytest.raises(ValueError, match="dependency order"):
        _validate_task_tree_source(pipeline, tree)


def test_fully_replayable_capture_is_planned_from_recorded_actions():
    from app.agents.pipeline_reader import _captured_action_task_tree
    from app.models.pipeline import Pipeline, PipelineStep, PipelineSubtask

    pipeline = Pipeline(id="capture-1", subtasks=[PipelineSubtask(
        id="task-1", name="Misleading model label", description="Wrong guessed intent",
        steps=[PipelineStep(action_type="type", value="typed text"),
               PipelineStep(action_type="click", target="Unknown Window @ (20,30)")],
    )])
    tree = _captured_action_task_tree(pipeline)

    assert tree is not None
    assert tree.main_task == "Replay recorded desktop actions"
    assert tree.nodes[0].estimated_type == "deterministic"
    assert "2 recorded desktop actions" in tree.nodes[0].description
    assert tree.nodes[0].id == "task-1"


def test_unsupported_capture_action_stays_out_of_deterministic_plan():
    from app.agents.pipeline_reader import _captured_action_task_tree
    from app.models.pipeline import Pipeline, PipelineStep, PipelineSubtask

    pipeline = Pipeline(id="capture-2", subtasks=[PipelineSubtask(
        id="task-2", steps=[PipelineStep(action_type="read", target="Unknown Window")],
    )])

    assert _captured_action_task_tree(pipeline) is None
