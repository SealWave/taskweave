"""Agent output contracts reject malformed multi-agent handoffs."""

from unittest.mock import MagicMock, patch

import pytest


def _response(content: str):
    client = MagicMock()
    client.chat.completions.create.return_value.choices[0].message.content = content
    return client


def test_structured_output_validates_required_property_types():
    from app.ai.structured_output import validate_structured_output

    schema = {"type": "object", "properties": {
        "answer": {"type": "string"}, "confidence": {"type": "number"},
    }, "required": ["answer"], "additionalProperties": False}
    validate_structured_output({"answer": "ready", "confidence": 0.9}, schema)
    with pytest.raises(ValueError, match="required"):
        validate_structured_output({}, schema)
    with pytest.raises(ValueError, match="must be string"):
        validate_structured_output({"answer": 2}, schema)
    with pytest.raises(ValueError, match="not declared"):
        validate_structured_output({"answer": "ready", "surprise": True}, schema)


def test_team_stops_when_agent_violates_its_output_contract(tmp_db):
    from app.ai.profiles import AgentDefinition, ModelProfile, init_ai_tables, save_agent_definition, save_model_profile
    from app.ai.team import TeamRunError, run_agent_team
    from app.workflows.ledger import init_ledger_table, list_events

    init_ai_tables()
    init_ledger_table()
    profile = save_model_profile(ModelProfile(name="local", provider="lm_studio",
                                              base_url="http://127.0.0.1:1234/v1", model="local"))
    contract = {"type": "object", "properties": {"answer": {"type": "string"}},
                "required": ["answer"], "additionalProperties": False}
    first = save_agent_definition(AgentDefinition(name="drafter", system_prompt="JSON",
                                                  model_profile_id=profile.id, output_schema=contract))
    second = save_agent_definition(AgentDefinition(name="reviewer", system_prompt="JSON",
                                                   model_profile_id=profile.id))
    with patch("app.ai.profiles.OpenAI", return_value=_response('{"result":{"wrong":true}}')):
        with pytest.raises(TeamRunError) as failure:
            run_agent_team([first.id, second.id], "Draft it")
    events = list_events("run", failure.value.run_id)
    assert [event["event_type"] for event in events] == ["message", "decision", "error"]


def test_single_saved_agent_rejects_invalid_structured_result(tmp_db):
    from fastapi.testclient import TestClient
    from app.ai.profiles import AgentDefinition, ModelProfile, init_ai_tables, save_agent_definition, save_model_profile
    from app.main import app
    from app.workflows.ledger import init_ledger_table, list_events

    init_ai_tables()
    init_ledger_table()
    profile = save_model_profile(ModelProfile(name="local", provider="lm_studio",
                                              base_url="http://127.0.0.1:1234/v1", model="local"))
    agent = save_agent_definition(AgentDefinition(
        name="contract-agent", system_prompt="JSON", model_profile_id=profile.id,
        output_schema={"type": "object", "properties": {"answer": {"type": "string"}},
                       "required": ["answer"], "additionalProperties": False},
    ))
    with patch("app.ai.profiles.OpenAI", return_value=_response('{"result":{"unexpected":true}}')):
        response = TestClient(app).post(f"/api/agent_definitions/{agent.id}/run", json={"prompt": "Answer"})
    assert response.status_code == 502
    run_id = response.json()["detail"].get("run_id")
    assert run_id
    assert [event["event_type"] for event in list_events("run", run_id)] == ["message", "decision", "error"]
