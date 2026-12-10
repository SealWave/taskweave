"""
Pipeline Reader Agent — reads a Pipeline and produces a TaskTree.

Single CoT pass (no tools needed). Identifies all subtasks, their types,
data dependencies, and whether research will be needed.
"""
import json
from typing import Callable, Optional

from app.agents.base_agent import BaseAgent
from app.models.pipeline import Pipeline
from app.models.task_tree import TaskTree, TaskNode

SYSTEM_PROMPT = """
You are the Pipeline Reader Agent for PCOS (Personal Cognitive Operating System).

Your job is to analyze a recorded desktop pipeline — a structured description of what a user did —
and produce a TaskTree: a hierarchical, dependency-aware decomposition of the automation.

For each subtask, you will:
1. Assign a short name (snake_case, max 5 words joined with underscores)
2. Write a clear description of what must happen during automation
3. Identify its type: "deterministic" (fixed clicks/types), "llm_required" (content must be generated), or "web_required" (live website interaction needed)
4. List what data inputs it needs from previous steps (by key name)
5. List what data it outputs for later steps (by key name)
6. List which prior task IDs it depends on

Also decide:
- main_task: the name of the overall automation
- goal: what success looks like in 1-2 sentences
- requires_research: true if any step involves a website or tool we haven't automated before

Output valid JSON matching this exact schema:
{
  "main_task": "string",
  "goal": "string",
  "requires_research": true|false,
  "nodes": [
    {
      "id": "string (keep from input subtask id)",
      "name": "string",
      "description": "string",
      "depends_on": ["id1", "id2"],
      "estimated_type": "deterministic|llm_required|web_required",
      "inputs": ["key1", "key2"],
      "outputs": ["key3", "key4"]
    }
  ]
}

Rules:
- nodes must be in topological order (dependencies before dependents)
- do not add nodes for subtasks that don't exist in the input
- keep the subtask ids from the input pipeline
"""


def _validate_task_tree_source(pipeline: Pipeline, tree: TaskTree) -> None:
    """Ensure model decomposition remains anchored to the captured subtasks."""
    source_ids = [subtask.id for subtask in pipeline.subtasks]
    if not source_ids:
        raise ValueError("The source pipeline has no subtasks to plan")
    if len(source_ids) != len(set(source_ids)):
        raise ValueError("The source pipeline contains duplicate subtask IDs")
    nodes = tree.nodes
    node_ids = [node.id for node in nodes]
    if len(node_ids) != len(set(node_ids)):
        raise ValueError("Pipeline Reader returned duplicate task IDs")
    if set(node_ids) != set(source_ids):
        missing = sorted(set(source_ids) - set(node_ids))
        unknown = sorted(set(node_ids) - set(source_ids))
        detail = []
        if missing:
            detail.append("missing source subtasks: " + ", ".join(missing))
        if unknown:
            detail.append("unknown task IDs: " + ", ".join(unknown))
        raise ValueError("Pipeline Reader did not preserve capture provenance (" + "; ".join(detail) + ")")
    seen = set()
    valid_types = {"deterministic", "llm_required", "web_required"}
    for node in nodes:
        if node.estimated_type not in valid_types:
            raise ValueError(f"Task {node.id} has unsupported estimated_type")
        if not isinstance(node.depends_on, list) or len(node.depends_on) != len(set(node.depends_on)):
            raise ValueError(f"Task {node.id} has invalid dependencies")
        if set(node.depends_on) - set(source_ids):
            raise ValueError(f"Task {node.id} depends on an unknown task")
        if any(dependency not in seen for dependency in node.depends_on):
            raise ValueError(f"Task tree is not in dependency order at {node.id}")
        for label, values in (("inputs", node.inputs), ("outputs", node.outputs)):
            if (not isinstance(values, list)
                    or any(not isinstance(value, str) or not value for value in values)
                    or len(values) != len(set(values))):
                raise ValueError(f"Task {node.id} has invalid {label}")
        seen.add(node.id)



_REPLAYABLE_CAPTURE_ACTIONS = {"click", "type", "key_press", "drag", "scroll", "wait", "navigate", "mouse_move"}


def _captured_action_task_tree(pipeline: Pipeline) -> TaskTree | None:
    """Build a grounded one-node tree for a fully replayable captured action sequence."""
    if not pipeline.subtasks:
        return None
    all_steps = [step for subtask in pipeline.subtasks for step in subtask.steps]
    if not all_steps or any(step.action_type not in _REPLAYABLE_CAPTURE_ACTIONS for step in all_steps):
        return None
    for subtask in pipeline.subtasks:
        for index, step in enumerate(subtask.steps):
            if step.action_type == "mouse_move":
                end = index
                while end < len(subtask.steps) and subtask.steps[end].action_type == "mouse_move":
                    end += 1
                if end >= len(subtask.steps) or subtask.steps[end].action_type != "click":
                    return None
    nodes = []
    for subtask in pipeline.subtasks:
        action_summary = ", ".join(step.action_type for step in subtask.steps)
        nodes.append(TaskNode(
            id=subtask.id,
            name="replay_recorded_actions",
            description=(f"Replay the {len(subtask.steps)} recorded desktop actions in order "
                         f"({action_summary}). Captured values and coordinates are the source of truth."),
            depends_on=[],
            estimated_type="deterministic",
            inputs=[],
            outputs=[],
        ))
    return TaskTree(
        pipeline_id=pipeline.id,
        main_task=pipeline.source_task_description or "Replay recorded desktop actions",
        goal=(pipeline.source_task_description or
              "Reproduce the captured desktop action sequence using only its recorded values and targets."),
        requires_research=False,
        nodes=nodes,
    )

def run_pipeline_reader(
    pipeline: Pipeline,
    sse_callback: Optional[Callable[[dict], None]] = None,
    model_profile_id: str | None = None,
    goal: str | None = None,
) -> tuple:
    """
    Run the Pipeline Reader Agent on a Pipeline.
    Returns (TaskTree, reasoning_trace).
    """
    captured_tree = _captured_action_task_tree(pipeline)
    if captured_tree is not None:
        _validate_task_tree_source(pipeline, captured_tree)
        return captured_tree, [{"stage": "capture_grounded_task_tree", "source_steps": sum(
            len(subtask.steps) for subtask in pipeline.subtasks)}]

    agent = BaseAgent(
        name="pipeline_reader",
        system_prompt=SYSTEM_PROMPT,
        tools=[],
        max_iterations=8,   # enough headroom for JSON retries + complex pipelines
        sse_callback=sse_callback,
        model_profile_id=model_profile_id,
    )

    # Build the user prompt from the pipeline
    subtask_summaries = []
    for st in pipeline.subtasks:
        subtask_summaries.append({
            "id": st.id,
            "name": st.name,
            "description": st.description,
            "is_deterministic": st.is_deterministic,
            "requires_llm": st.requires_llm,
            "requires_web_agent": st.requires_web_agent,
            "step_count": len(st.steps),
            "recorded_actions": [
                {
                    "action_type": step.action_type,
                    "target": step.target[:120],
                    "value": step.value[:120] if isinstance(step.value, str) else None,
                    "mouse_x": step.mouse_x,
                    "mouse_y": step.mouse_y,
                    "mouse_end_x": step.mouse_end_x,
                    "mouse_end_y": step.mouse_end_y,
                    "mouse_button": step.mouse_button,
                    "scroll_dx": step.scroll_dx,
                    "scroll_dy": step.scroll_dy,
                }
                for step in st.steps[:40]
            ],
        })

    user_prompt = f"""Pipeline to analyze:

Main task: {pipeline.main_task}
Intent: {pipeline.main_intent}
Confidence: {pipeline.confidence}

Subtasks and their recorded actions (ground every task name, description, input, and output in this evidence):
{json.dumps(subtask_summaries, indent=2)}

User-provided planning constraint (if any):
{goal or "None provided; infer the goal from the recorded pipeline."}

Produce the TaskTree JSON now."""

    result = agent.run(user_prompt)

    # Build TaskTree from result
    nodes = [TaskNode.from_dict(n) for n in result.get("nodes", [])]
    tree = TaskTree(
        pipeline_id=pipeline.id,
        main_task=result.get("main_task", pipeline.main_task),
        goal=result.get("goal", pipeline.main_intent),
        requires_research=bool(result.get("requires_research", False)),
        nodes=nodes,
    )
    _validate_task_tree_source(pipeline, tree)
    return tree, agent.reasoning_trace
