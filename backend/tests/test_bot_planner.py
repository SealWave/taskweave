import pytest
import json
from unittest.mock import patch, MagicMock
from app.models.task_tree import TaskTree, TaskNode, AutomationPlan


def _make_tree():
    node = TaskNode(
        id="n1",
        name="navigate_linkedin",
        description="Open LinkedIn",
        depends_on=[],
        estimated_type="web_required",
        inputs=[],
        outputs=["url"],
    )
    return TaskTree(
        pipeline_id="p1",
        main_task="Post on LinkedIn",
        goal="Publish a post",
        requires_research=False,
        nodes=[node],
    )


MOCK_PLAN = {
    "steps": [
        {
            "id": "n1",
            "name": "navigate_linkedin",
            "step_type": "web_agent",
            "bot_name": None,
            "bot_spec": None,
            "llm_prompt": None,
            "web_action": {
                "url": "https://linkedin.com",
                "goal": "Navigate to post editor",
                "input_keys": [],
                "output_keys": ["url"],
            },
            "inputs": {},
            "outputs": ["url"],
            "depends_on": [],
        }
    ]
}


@patch("app.agents.bot_planner.get_all_bot_tool_names", return_value=[])
@patch("app.agents.base_agent.get_client")
@patch("app.agents.base_agent.get_lm_model", return_value="test-model")
def test_bot_planner_produces_plan(mock_model, mock_get_client, mock_tools):
    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value.choices[0].message.content = json.dumps(
        {"thought": "Planned", "result": MOCK_PLAN}
    )
    mock_get_client.return_value = mock_client

    from app.agents.bot_planner import run_bot_planner

    tree = _make_tree()
    plan, trace = run_bot_planner(tree)
    assert isinstance(plan, AutomationPlan)
    assert len(plan.steps) == 1
    assert plan.steps[0].step_type == "web_agent"


@patch("app.agents.bot_planner.get_all_bot_tool_names", return_value=["linkedin_navigate"])
@patch("app.agents.base_agent.get_client")
@patch("app.agents.base_agent.get_lm_model", return_value="test-model")
def test_bot_planner_uses_existing_bot(mock_model, mock_get_client, mock_tools):
    existing_plan = {
        "steps": [
            {
                "id": "n1",
                "name": "navigate_linkedin",
                "step_type": "existing_bot",
                "bot_name": "linkedin_navigate",
                "bot_spec": None,
                "llm_prompt": None,
                "web_action": None,
                "inputs": {},
                "outputs": ["url"],
                "depends_on": [],
            }
        ]
    }
    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value.choices[0].message.content = json.dumps(
        {"thought": "Reused bot", "result": existing_plan}
    )
    mock_get_client.return_value = mock_client

    from app.agents.bot_planner import run_bot_planner

    plan, _ = run_bot_planner(_make_tree())
    assert plan.steps[0].step_type == "existing_bot"
    assert plan.steps[0].bot_name == "linkedin_navigate"


def test_bot_planner_rejects_an_empty_model_plan():
    from app.agents.bot_planner import _validate_plan_coverage

    with pytest.raises(ValueError, match="missing task IDs: n1"):
        _validate_plan_coverage(_make_tree(), [])


def test_bot_planner_rejects_unknown_or_mismatched_task_ids():
    from app.agents.bot_planner import _validate_plan_coverage
    from app.models.task_tree import PlanStep

    with pytest.raises(ValueError, match="unknown task IDs: forged"):
        _validate_plan_coverage(_make_tree(), [PlanStep(
            id="forged", step_type="web_agent", web_action={"url": "https://example.com"},
        )])


def test_bot_planner_rejects_model_invented_existing_bot():
    from app.agents.bot_planner import _validate_plan_coverage
    from app.models.task_tree import PlanStep

    with pytest.raises(ValueError, match="names an unavailable bot"):
        _validate_plan_coverage(_make_tree(), [PlanStep(
            id="n1", step_type="existing_bot", bot_name="hallucinated_bot",
            outputs=["url"],
        )], existing_bots=[])


def test_bot_planner_validates_nested_bot_contract_against_source_keys():
    from app.agents.bot_planner import _validate_plan_coverage
    from app.models.task_tree import PlanStep

    tree = TaskTree(pipeline_id="p1", main_task="Open Firefox", goal="Open Firefox", nodes=[
        TaskNode(id="n1", name="open_firefox", outputs=["browser_started"]),
    ])
    valid = PlanStep(id="n1", name="Open Firefox", step_type="new_bot", outputs=["browser_started"],
                     bot_spec={"name": "firefox_launcher", "description": "Launch Firefox.",
                               "input_params": {}, "output_keys": {"browser_started": "boolean"},
                               "required_capabilities": ["app_launch"], "target_app": "Firefox",
                               "target_url": None})
    _validate_plan_coverage(tree, [valid], existing_bots=[])

    invalid = PlanStep.from_dict({**valid.to_dict(), "bot_spec": {
        **valid.bot_spec, "output_keys": ["browser_started"],
        "required_capabilities": ["browser_control"],
    }})
    with pytest.raises(ValueError, match="invalid output_keys"):
        _validate_plan_coverage(tree, [invalid], existing_bots=[])


def test_bot_planner_validates_web_action_keys_and_step_type_fields():
    from app.agents.bot_planner import _validate_plan_coverage
    from app.models.task_tree import PlanStep

    tree = TaskTree(pipeline_id="p1", main_task="Visit site", goal="Visit site", nodes=[
        TaskNode(id="n0", name="find_url", estimated_type="llm_required", outputs=["url"]),
        TaskNode(id="n1", name="visit", estimated_type="web_required", depends_on=["n0"],
                 inputs=["destination"], outputs=["page_url"]),
    ])
    source_step = PlanStep(id="n0", name="Find URL", step_type="llm_inline",
                           llm_prompt="Find URL", outputs=["url"])
    step = PlanStep(id="n1", name="Visit", step_type="web_agent", depends_on=["n0"],
                    inputs={"destination": "url"}, outputs=["page_url"],
                    web_action={"url": "https://example.com", "goal": "Open the page",
                                "input_keys": ["destination"], "output_keys": ["page_url"]})
    _validate_plan_coverage(tree, [source_step, step], existing_bots=[])

    step.web_action["input_keys"] = {}
    with pytest.raises(ValueError, match="keys do not match source task"):
        _validate_plan_coverage(tree, [source_step, step], existing_bots=[])


def test_bot_planner_retries_once_with_validation_feedback():
    first = MagicMock()
    first.run.return_value = {"steps": []}
    first.reasoning_trace = []
    second = MagicMock()
    second.run.return_value = {"steps": [dict(MOCK_PLAN["steps"][0])]}
    second.reasoning_trace = []

    with patch("app.agents.bot_planner.get_all_bot_tool_names", return_value=[]), \
            patch("app.agents.bot_planner.BaseAgent", side_effect=[first, second]) as base_agent_class:
        from app.agents.bot_planner import run_bot_planner
        plan, _ = run_bot_planner(_make_tree())

    assert [step.id for step in plan.steps] == ["n1"]
    assert base_agent_class.call_args_list[0].kwargs["max_duration_seconds"] == 180
    assert base_agent_class.call_args_list[0].kwargs["max_output_tokens"] == 512
    assert "Do not call tools" in base_agent_class.call_args_list[0].kwargs["system_prompt"]
    retry_prompt = second.run.call_args.args[0]
    assert "failed validation" in retry_prompt
    assert "missing task IDs: n1" in retry_prompt


def test_bot_planner_rejects_dependencies_that_differ_from_source():
    from app.agents.bot_planner import _validate_plan_coverage
    from app.models.task_tree import PlanStep

    with pytest.raises(ValueError, match="dependencies do not match"):
        _validate_plan_coverage(_make_tree(), [PlanStep(
            id="n1", step_type="web_agent", web_action={"url": "https://example.com"},
            depends_on=["missing"],
        )])


def test_bot_planner_requires_exact_source_input_and_output_keys():
    from app.agents.bot_planner import _validate_plan_coverage
    from app.models.task_tree import PlanStep

    tree = TaskTree(pipeline_id="p1", main_task="prepare navigation", goal="prepare navigation", nodes=[
        TaskNode(id="n1", name="find_url", estimated_type="llm_required", outputs=["url"]),
        TaskNode(id="n2", name="prepare_navigation", estimated_type="llm_required", depends_on=["n1"],
                 inputs=["destination"], outputs=["navigation"]),
    ])
    first = PlanStep(id="n1", step_type="llm_inline", llm_prompt="choose the fixed URL",
                     outputs=["url"])
    second = PlanStep(id="n2", step_type="llm_inline", llm_prompt="prepare navigation",
                      depends_on=["n1"], inputs={"destination": "url"}, outputs=["navigation"])
    _validate_plan_coverage(tree, [first, second])

    missing_output = PlanStep.from_dict({**first.to_dict(), "outputs": []})
    with pytest.raises(ValueError, match="outputs do not match"):
        _validate_plan_coverage(tree, [missing_output, second])

    invented_source = PlanStep.from_dict({**second.to_dict(), "inputs": {"destination": "missing"}})
    with pytest.raises(ValueError, match="unavailable source outputs"):
        _validate_plan_coverage(tree, [first, invented_source])

    missing_input = PlanStep.from_dict({**second.to_dict(), "inputs": {}})
    with pytest.raises(ValueError, match="inputs do not match"):
        _validate_plan_coverage(tree, [first, missing_input])


def test_bot_planner_rejects_ambiguous_ancestor_output_bindings():
    from app.agents.bot_planner import _validate_plan_coverage
    from app.models.task_tree import PlanStep

    tree = TaskTree(pipeline_id="p1", main_task="use a value", goal="use a value", nodes=[
        TaskNode(id="n1", name="first_source", estimated_type="llm_required", outputs=["url"]),
        TaskNode(id="n2", name="second_source", estimated_type="llm_required", depends_on=["n1"], outputs=["url"]),
        TaskNode(id="n3", name="consume_url", estimated_type="llm_required", depends_on=["n2"], inputs=["destination"]),
    ])
    steps = [
        PlanStep(id="n1", step_type="llm_inline", llm_prompt="source one", outputs=["url"]),
        PlanStep(id="n2", step_type="llm_inline", llm_prompt="source two",
                 depends_on=["n1"], outputs=["url"]),
        PlanStep(id="n3", step_type="llm_inline", llm_prompt="consume the source",
                 depends_on=["n2"], inputs={"destination": "url"}),
    ]
    with pytest.raises(ValueError, match="ambiguous source outputs"):
        _validate_plan_coverage(tree, steps)


def test_deterministic_recording_cannot_be_planned_as_inline_llm():
    from app.agents.bot_planner import _validate_plan_coverage
    from app.models.task_tree import PlanStep

    tree = TaskTree(pipeline_id="p1", main_task="Add a task", goal="Task appears", nodes=[
        TaskNode(id="n1", name="add_task", description="Type task and click Add",
                 estimated_type="deterministic", inputs=[], outputs=[]),
    ])
    with pytest.raises(ValueError, match="Deterministic source task"):
        _validate_plan_coverage(tree, [PlanStep(
            id="n1", name="add_task", step_type="llm_inline", llm_prompt="Add task",
            inputs={}, outputs=[], depends_on=[],
        )], existing_bots=[])


def test_bot_planner_normalizes_empty_optional_fields_to_null():
    from unittest.mock import patch
    from app.agents.bot_planner import run_bot_planner

    response = {"steps": [dict(MOCK_PLAN["steps"][0], llm_prompt="stale union field", bot_name="")]}
    agent = MagicMock()
    agent.run.return_value = response
    agent.reasoning_trace = []
    with patch("app.agents.bot_planner.get_all_bot_tool_names", return_value=[]), \
            patch("app.agents.bot_planner.BaseAgent", return_value=agent):
        plan, _ = run_bot_planner(_make_tree())
    assert plan.steps[0].llm_prompt is None
    assert plan.steps[0].bot_name is None


def test_invalid_model_plan_falls_back_only_for_capture_grounded_deterministic_nodes():
    from app.agents.bot_planner import _deterministic_capture_fallback

    tree = TaskTree(pipeline_id="capture", main_task="Add a task", goal="Add a task", nodes=[
        TaskNode(id="capture-task", name="replay_recorded_actions",
                 description="Replay 4 recorded desktop actions in order (mouse_move, click, type, key_press).",
                 estimated_type="deterministic"),
    ])
    result = _deterministic_capture_fallback(tree)

    assert result is not None
    plan, trace = result
    assert plan.steps[0].step_type == "new_bot"
    assert plan.steps[0].bot_spec["required_capabilities"] == ["key_press", "keyboard_type", "mouse_click"]
    assert trace[0]["stage"] == "typed_capture_plan_fallback"


def test_deterministic_fallback_does_not_apply_to_model_generated_tasks():
    from app.agents.bot_planner import _deterministic_capture_fallback

    tree = TaskTree(pipeline_id="p1", main_task="custom", nodes=[
        TaskNode(id="n1", name="create_report", description="Create a report",
                 estimated_type="deterministic"),
    ])
    assert _deterministic_capture_fallback(tree) is None
