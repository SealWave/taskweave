"""
Bot Planner Agent — maps each TaskTree node to a plan step.

Checks existing bot registry first. Creates BotSpecs for new bots.
Identifies llm_inline and web_agent steps.
"""
import json
from typing import Callable, Optional
from urllib.parse import urlparse

from app.agents.base_agent import BaseAgent
from app.db.automation_store import get_all_bot_tool_names
from app.models.task_tree import TaskTree, AutomationPlan, PlanStep, BotSpec
from datetime import datetime
import uuid

_KNOWN_CAPABILITIES = {
    "app_launch", "keyboard_type", "key_press", "mouse_move", "mouse_click",
    "mouse_drag", "mouse_scroll", "screenshot",
    "browser_navigate", "browser_read", "browser_write", "file_read",
    "file_write", "api_request", "model_call",
}


def _validate_plan_coverage(task_tree: TaskTree, steps: list[PlanStep],
                            existing_bots: list[str] | None = None) -> None:
    """Reject a plausible-looking plan that silently drops captured tasks."""
    if not task_tree.nodes:
        raise ValueError("The source pipeline produced no tasks for planning")
    by_task = {node.id: node for node in task_tree.nodes}
    if len(by_task) != len(task_tree.nodes):
        raise ValueError("The source task tree contains duplicate task IDs")
    source_seen: set[str] = set()
    for node in task_tree.nodes:
        if (not isinstance(node.depends_on, list)
                or any(not isinstance(value, str) or not value for value in node.depends_on)):
            raise ValueError(f"Source task {node.id} has invalid dependencies")
        if len(node.depends_on) != len(set(node.depends_on)):
            raise ValueError(f"Source task {node.id} contains duplicate dependencies")
        unknown_dependencies = set(node.depends_on) - set(by_task)
        if unknown_dependencies:
            raise ValueError(
                f"Source task {node.id} has unknown dependencies: "
                f"{', '.join(sorted(unknown_dependencies))}")
        if any(dependency not in source_seen for dependency in node.depends_on):
            raise ValueError(f"Source task tree is not in dependency order at {node.id}")
        for label, values in (("inputs", node.inputs), ("outputs", node.outputs)):
            if (not isinstance(values, list)
                    or any(not isinstance(value, str) or not value for value in values)
                    or len(values) != len(set(values))):
                raise ValueError(f"Source task {node.id} has invalid {label}")
        source_seen.add(node.id)
    step_ids = [step.id for step in steps]
    if len(step_ids) != len(set(step_ids)):
        raise ValueError("The planner returned duplicate task steps")
    returned = set(step_ids)
    missing = set(by_task) - returned
    unknown = returned - set(by_task)
    if missing or unknown:
        details = []
        if missing:
            details.append(f"missing task IDs: {', '.join(sorted(missing))}")
        if unknown:
            details.append(f"unknown task IDs: {', '.join(sorted(unknown))}")
        raise ValueError("The planner did not cover the source task tree (" + "; ".join(details) + ")")
    seen: set[str] = set()
    for step in steps:
        node = by_task[step.id]
        if step.depends_on != node.depends_on:
            raise ValueError(f"Planned dependencies do not match source task {step.id}")
        if any(dep not in seen for dep in step.depends_on):
            raise ValueError(f"Planner returned tasks out of dependency order at {step.id}")
        if step.step_type not in {"existing_bot", "new_bot", "llm_inline", "web_agent"}:
            raise ValueError(f"Planner returned an unsupported step type for {step.id}")
        if node.estimated_type == "deterministic" and step.step_type in {"llm_inline", "web_agent"}:
            raise ValueError(
                f"Deterministic source task {step.id} must use a typed computer bot, not {step.step_type}")
        if step.step_type == "existing_bot" and not step.bot_name:
            raise ValueError(f"Existing-bot task {step.id} has no bot name")
        if (step.step_type == "existing_bot" and existing_bots is not None
                and step.bot_name not in existing_bots):
            raise ValueError(f"Existing-bot task {step.id} names an unavailable bot")
        if step.step_type == "new_bot" and not isinstance(step.bot_spec, dict):
            raise ValueError(f"New-bot task {step.id} has no bot specification")
        if step.step_type == "llm_inline" and not step.llm_prompt:
            raise ValueError(f"Inline AI task {step.id} has no prompt")
        if step.step_type == "web_agent" and not isinstance(step.web_action, dict):
            raise ValueError(f"Browser task {step.id} has no action specification")
        if step.step_type == "new_bot":
            if step.bot_name is not None or step.llm_prompt is not None or step.web_action is not None:
                raise ValueError(f"New-bot task {step.id} contains fields for another step type")
            spec = step.bot_spec
            required = {"name", "description", "input_params", "output_keys",
                        "required_capabilities", "target_app", "target_url"}
            if set(spec) != required:
                raise ValueError(f"New-bot task {step.id} has an invalid bot specification shape")
            if not isinstance(spec["name"], str) or not spec["name"].strip():
                raise ValueError(f"New-bot task {step.id} has no bot name")
            if not isinstance(spec["description"], str) or not spec["description"].strip():
                raise ValueError(f"New-bot task {step.id} has no bot description")
            for field in ("input_params", "output_keys"):
                mapping = spec[field]
                def valid_descriptor(value):
                    if isinstance(value, str):
                        return bool(value.strip())
                    if not isinstance(value, dict) or set(value) - {"type", "description"}:
                        return False
                    return (isinstance(value.get("type"), str)
                            and value["type"] in {"string", "number", "integer", "boolean", "object", "array"}
                            and ("description" not in value
                                 or isinstance(value["description"], str)))

                if (not isinstance(mapping, dict)
                        or any(not isinstance(key, str) or not key or not valid_descriptor(value)
                               for key, value in mapping.items())):
                    raise ValueError(f"New-bot task {step.id} has invalid {field}")
            if set(spec["input_params"]) != set(node.inputs):
                raise ValueError(f"New-bot task {step.id} input parameters do not match source inputs")
            if set(spec["output_keys"]) != set(node.outputs):
                raise ValueError(f"New-bot task {step.id} outputs do not match source outputs")
            capabilities = spec["required_capabilities"]
            if (not isinstance(capabilities, list) or not capabilities
                    or any(not isinstance(value, str) for value in capabilities)
                    or len(capabilities) != len(set(capabilities))
                    or set(capabilities) - _KNOWN_CAPABILITIES):
                raise ValueError(f"New-bot task {step.id} has invalid or unsupported capabilities")
            target_app = spec["target_app"]
            if not isinstance(target_app, str) or not target_app.strip():
                raise ValueError(f"New-bot task {step.id} has no target application")
            target_url = spec["target_url"]
            if target_url is not None:
                if not isinstance(target_url, str):
                    raise ValueError(f"New-bot task {step.id} has invalid target URL")
                parsed = urlparse(target_url)
                if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
                    raise ValueError(f"New-bot task {step.id} has invalid target URL")
        elif step.step_type == "web_agent":
            if step.bot_name is not None or step.bot_spec is not None or step.llm_prompt is not None:
                raise ValueError(f"Browser task {step.id} contains fields for another step type")
            action = step.web_action
            if set(action) != {"url", "goal", "input_keys", "output_keys"}:
                raise ValueError(f"Browser task {step.id} has an invalid action shape")
            url = action["url"]
            if not isinstance(url, str):
                raise ValueError(f"Browser task {step.id} has an invalid URL")
            parsed = urlparse(url)
            if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError(f"Browser task {step.id} has an invalid URL")
            if not isinstance(action["goal"], str) or not action["goal"].strip():
                raise ValueError(f"Browser task {step.id} has no goal")
            if action["input_keys"] != list(node.inputs) or action["output_keys"] != list(node.outputs):
                raise ValueError(f"Browser task {step.id} keys do not match source task")
        elif step.step_type == "llm_inline":
            if step.bot_name is not None or step.bot_spec is not None or step.web_action is not None:
                raise ValueError(f"Inline AI task {step.id} contains fields for another step type")
        elif step.step_type == "existing_bot":
            if step.bot_spec is not None or step.llm_prompt is not None or step.web_action is not None:
                raise ValueError(f"Existing-bot task {step.id} contains fields for another step type")
        if (not isinstance(step.outputs, list)
                or any(not isinstance(value, str) or not value for value in step.outputs)
                or len(step.outputs) != len(set(step.outputs))):
            raise ValueError(f"Planned task {step.id} has invalid outputs")
        if set(step.outputs) != set(node.outputs):
            raise ValueError(f"Planned outputs do not match source task {step.id}")
        if (not isinstance(step.inputs, dict)
                or any(not isinstance(key, str) or not key or not isinstance(value, str) or not value
                       for key, value in step.inputs.items())):
            raise ValueError(f"Planned task {step.id} has invalid inputs")
        if set(step.inputs) != set(node.inputs):
            raise ValueError(f"Planned inputs do not match source task {step.id}")
        ancestor_ids: set[str] = set()
        pending = list(node.depends_on)
        while pending:
            ancestor_id = pending.pop()
            if ancestor_id in ancestor_ids:
                continue
            ancestor_ids.add(ancestor_id)
            pending.extend(by_task[ancestor_id].depends_on)
        input_producers: dict[str, list[str]] = {}
        for ancestor_id in ancestor_ids:
            for output in by_task[ancestor_id].outputs:
                input_producers.setdefault(output, []).append(ancestor_id)
        unavailable = set(step.inputs.values()) - set(input_producers)
        if unavailable:
            raise ValueError(
                f"Planned task {step.id} maps inputs to unavailable source outputs: "
                f"{', '.join(sorted(unavailable))}")
        ambiguous = sorted(key for key in step.inputs.values()
                           if len(input_producers[key]) > 1)
        if ambiguous:
            raise ValueError(
                f"Planned task {step.id} maps inputs to ambiguous source outputs: "
                f"{', '.join(ambiguous)}")
        seen.add(step.id)

SYSTEM_PROMPT = """
Do not call tools. Return the final answer in the agent envelope
{"thought":"plan","result":{"steps":[]}}. Put every plan step inside result.steps.
Create one plan step per task node. Each step has id,
name, step_type, bot_name, bot_spec, llm_prompt, web_action, inputs, outputs, and depends_on.
Preserve source IDs, dependency order and lists, and output keys exactly. Match all input keys;
map values only to outputs from a dependency or ancestor. Use existing_bot only for a listed bot,
new_bot for deterministic recorded computer actions, llm_inline only for a source task explicitly
requiring generated text, and web_agent only for a source task explicitly requiring live browser
interaction. Do not reinterpret recorded keyboard, mouse, or application actions as text generation. Never invent task IDs, bot names, dependencies, inputs, or outputs. Set unused
optional fields to null. Keep descriptions short. A new_bot bot_spec has exactly name, description,
input_params, output_keys, required_capabilities, target_app, and target_url. input_params and
output_keys are objects mapping the source key names to short types or JSON Schema descriptors
such as {"type":"string"}; they must match the task's declared input/output keys. Capabilities must be chosen only from app_launch,
keyboard_type, key_press, mouse_move, mouse_click, mouse_drag, mouse_scroll, screenshot, browser_navigate, browser_read, browser_write,
file_read, file_write, api_request, and model_call. A web_action has exactly url, goal,
input_keys, and output_keys; both key arrays match the source task exactly. Never mix fields
between step types.
"""



def _deterministic_capture_fallback(task_tree: TaskTree) -> tuple[AutomationPlan, list] | None:
    """Create a typed replay plan only for capture-grounded deterministic nodes."""
    if (not task_tree.nodes
            or any(node.name != "replay_recorded_actions"
                   or node.estimated_type != "deterministic" for node in task_tree.nodes)):
        return None
    capability_by_action = {
        "click": "mouse_click", "type": "keyboard_type", "key_press": "key_press",
        "drag": "mouse_drag", "scroll": "mouse_scroll",
    }
    import re
    steps = []
    for node in task_tree.nodes:
        match = re.search(r"\(([^()]*)\)", node.description)
        action_types = [value.strip() for value in match.group(1).split(",")] if match else []
        capabilities = sorted({capability_by_action[value] for value in action_types
                               if value in capability_by_action})
        if not capabilities:
            return None
        step = PlanStep(
            id=node.id, name=node.name, step_type="new_bot",
            bot_spec={
                "name": node.name, "description": node.description,
                "input_params": {key: {"type": "string"} for key in node.inputs},
                "output_keys": {key: {"type": "string"} for key in node.outputs},
                "required_capabilities": capabilities,
                "target_app": "unknown.desktop", "target_url": None,
            },
            inputs={}, outputs=list(node.outputs), depends_on=list(node.depends_on), status="built",
        )
        steps.append(step)
    _validate_plan_coverage(task_tree, steps, existing_bots=[])
    plan = AutomationPlan(id=str(uuid.uuid4()), pipeline_id=task_tree.pipeline_id,
                          created_at=datetime.now().isoformat(), status="planned", steps=steps)
    return plan, [{"stage": "typed_capture_plan_fallback",
                   "reason": "local model output failed task-plan validation",
                   "source": "capture_grounded_task_tree"}]

def run_bot_planner(
    task_tree: TaskTree,
    sse_callback: Optional[Callable[[dict], None]] = None,
    model_profile_id: str | None = None,
) -> tuple[AutomationPlan, list]:
    """
    Run the Bot Planner Agent.
    Returns (AutomationPlan, reasoning_trace).
    """
    # Fetch existing bot names so agent can reuse them
    existing_bots = get_all_bot_tool_names()

    request = {
        "main_task": task_tree.main_task,
        "goal": task_tree.goal,
        "existing_bots": existing_bots,
        "tasks": [node.to_dict() for node in task_tree.nodes],
        "output_shape": {"steps": [{"id": "source task id", "name": "short name",
            "step_type": "existing_bot|new_bot|llm_inline|web_agent", "bot_name": None,
            "bot_spec": None, "llm_prompt": None, "web_action": None,
            "inputs": {}, "outputs": [], "depends_on": []}]},
    }

    correction = None
    for attempt in range(2):
        capture_only = bool(task_tree.nodes) and all(
            node.name == "replay_recorded_actions" and node.estimated_type == "deterministic"
            for node in task_tree.nodes
        )
        planner_prompt = SYSTEM_PROMPT
        if capture_only:
            planner_prompt += (
                "\n\nSTRICT CAPTURE PLAN RULE: This source tree contains only deterministic "
                "replay_recorded_actions nodes. If existing_bots is empty or does not contain an "
                "exact bot for a task, existing_bot is forbidden. Use step_type new_bot for each "
                "deterministic node. Never invent a bot name. Every new_bot must include a complete "
                "bot_spec and copy the exact source task ID, inputs, outputs, and dependencies. "
                "Do not repeat an unavailable existing bot choice when correcting a response."
            )
        agent = BaseAgent(
            name="bot_planner",
            system_prompt=planner_prompt,
            tools=[],
            max_iterations=2,
            max_duration_seconds=180,
            sse_callback=sse_callback,
            model_profile_id=model_profile_id,
            # Plans should fit in the UI and finish on small local models; leaving
            # generation unbounded can consume the entire model-call timeout.
            max_output_tokens=512,
        )
        user_prompt = json.dumps(request, separators=(",", ":"), ensure_ascii=False)
        if capture_only:
            user_prompt = (
                "The available bot list is empty. Your plan must use new_bot, never existing_bot. "
                "Produce exactly one step for this captured desktop task. Use this exact shape and "
                "copy task ID, name, inputs, outputs, and dependencies from the source JSON below:\n"
                '{"steps":[{"id":"SOURCE_ID","name":"replay_recorded_actions",'
                '"step_type":"new_bot","bot_name":null,"bot_spec":{"name":"replay_recorded_actions",'
                '"description":"Replay the reviewed captured desktop task", "input_params":{},'
                '"output_keys":{},"required_capabilities":["keyboard_type","key_press","mouse_click"],'
                '"target_app":"unknown.desktop","target_url":null},"llm_prompt":null,"web_action":null,'
                '"inputs":{},"outputs":[],"depends_on":[]}]}'
                "\nSource task tree and allowed bots: " + user_prompt
            )
        if correction:
            user_prompt = ("The previous draft failed validation: " + correction
                           + " Return a corrected complete plan. Source tasks and constraints: "
                           + user_prompt)
        result = agent.run(user_prompt)
        try:
            if not isinstance(result, dict) or not isinstance(result.get("steps"), list):
                raise ValueError("Planner result must contain a steps array")
            steps = []
            for index, item in enumerate(result["steps"]):
                if not isinstance(item, dict):
                    raise ValueError(f"Planned step {index + 1} must be an object")
                step_type = item.get("step_type", "")
                # The model returns a union-shaped object even though the step
                # schema is a discriminated union. Keep only fields belonging to
                # the selected variant; validators still enforce that variant.
                variant_fields = {
                    "existing_bot": {"bot_name"},
                    "new_bot": {"bot_spec"},
                    "llm_inline": {"llm_prompt"},
                    "web_agent": {"web_action"},
                }.get(step_type, set())

                def optional_field(key):
                    value = item.get(key) if key in variant_fields else None
                    return None if value == "" else value

                steps.append(PlanStep(
                    id=item.get("id", ""),
                    name=item.get("name", ""),
                    step_type=step_type,
                    bot_name=optional_field("bot_name"),
                    bot_spec=optional_field("bot_spec"),
                    llm_prompt=optional_field("llm_prompt"),
                    web_action=optional_field("web_action"),
                    inputs=item.get("inputs", {}),
                    outputs=item.get("outputs", []),
                    depends_on=item.get("depends_on", []),
                    status="pending",
                ))
            plan = AutomationPlan(
                id=str(uuid.uuid4()), pipeline_id=task_tree.pipeline_id,
                created_at=datetime.now().isoformat(), status="planned", steps=steps,
            )
            _validate_plan_coverage(task_tree, plan.steps, existing_bots)
            return plan, agent.reasoning_trace
        except (TypeError, ValueError, AttributeError) as exc:
            capture_fallback = _deterministic_capture_fallback(task_tree)
            if capture_fallback is not None:
                fallback_plan, fallback_trace = capture_fallback
                fallback_trace[0]["model_validation_error"] = str(exc)[:300]
                return fallback_plan, agent.reasoning_trace + fallback_trace
            if attempt:
                raise ValueError(f"Planner returned an invalid plan after one correction attempt: {exc}") from exc
            correction = str(exc)[:1000]

    raise ValueError("Planner could not produce a validated plan")
