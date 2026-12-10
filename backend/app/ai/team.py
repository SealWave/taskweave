"""Bounded sequential agent collaboration with explicit per-agent models."""

import json
import uuid
import time

from app.agents.base_agent import BaseAgent
from app.ai.profiles import execution_snapshot, get_agent_definition, get_model_profile
from app.ai.structured_output import validate_structured_output
from app.workflows.ledger import append_event, redact_public


class TeamRunError(RuntimeError):
    def __init__(self, run_id: str, message: str):
        super().__init__(message)
        self.run_id = run_id


def run_agent_team(agent_ids: list[str], prompt: str, max_model_calls: int = 40,
                   max_duration_seconds: float = 300) -> dict:
    if not 1 <= max_model_calls <= 100 or not 0 < max_duration_seconds <= 3600:
        raise ValueError("Invalid team execution budget")
    if not 2 <= len(agent_ids) <= 4 or len(agent_ids) != len(set(agent_ids)):
        raise ValueError("Team requires two to four distinct agents")
    if not prompt or len(prompt) > 20000:
        raise ValueError("Team prompt must contain 1 to 20000 characters")

    definitions = []
    for agent_id in agent_ids:
        definition = get_agent_definition(agent_id)
        if definition is None:
            raise ValueError(f"Agent {agent_id} not found")
        if definition.allowed_tools:
            raise ValueError("Team agents with tools require a broker and grants")
        profile = get_model_profile(definition.model_profile_id)
        if profile is None:
            raise ValueError("Model profile not found")
        definitions.append((definition, profile, execution_snapshot(definition, profile)))

    run_id = str(uuid.uuid4())
    append_event("run", run_id, "user", "message", {"content": prompt})
    append_event("run", run_id, "runtime", "decision",
                 {"team": [snapshot for _, _, snapshot in definitions]})
    previous_result = None
    started = time.monotonic()
    used_calls = 0
    for index, (definition, profile, snapshot) in enumerate(definitions):
        handoff = (f"Original user request:\n{prompt}\n\n"
                   f"Previous agent result:\n{json.dumps(previous_result, ensure_ascii=False)}\n\n"
                   "Return your own final JSON result.") if previous_result is not None else prompt
        try:
            remaining_time = max_duration_seconds - (time.monotonic() - started)
            remaining_calls = max_model_calls - used_calls
            if remaining_time <= 0 or remaining_calls <= 0:
                raise ValueError("Team execution budget exhausted")
            agent = BaseAgent(definition.name, definition.system_prompt,
                          max_iterations=min(definition.max_iterations, 5),
                          temperature=definition.temperature,
                          model_profile_id=definition.model_profile_id,
                          model_profile=profile,
                          max_model_calls=min(definition.max_model_calls, remaining_calls),
                          max_duration_seconds=min(definition.max_duration_seconds, remaining_time),
                          output_schema=definition.output_schema)
            result = agent.run(handoff)
            used_calls += agent.model_call_count
            validate_structured_output(result, definition.output_schema)
            encoded = json.dumps(result, ensure_ascii=False, allow_nan=False)
            if len(encoded) > 16000:
                raise ValueError("Agent result exceeds handoff limit")
            public_result, _redacted_fields = redact_public(result)
            append_event("run", run_id, definition.name, "message",
                         {"agent_id": definition.id, "position": index, "result": public_result,
                          "execution": snapshot, "model_calls": agent.model_call_count})
        except Exception as exc:
            append_event("run", run_id, definition.name, "error",
                         {"agent_id": definition.id, "position": index, "message": "Agent handoff failed"})
            raise TeamRunError(run_id, f"Agent {definition.name} failed") from exc
        previous_result = public_result
    public_result, redacted_fields = redact_public(previous_result)
    return {"run_id": run_id, "agent_ids": agent_ids, "result": public_result,
            "status": "completed", "model_calls": used_calls,
            "executions": [snapshot for _, _, snapshot in definitions],
            "redacted_fields": redacted_fields}
