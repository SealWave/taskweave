"""A bounded team can hand results between agents using different models."""

from unittest.mock import MagicMock, patch

import pytest


def _model_response(payload: str):
    client = MagicMock()
    client.chat.completions.create.return_value.choices[0].message.content = payload
    return client


def test_two_agent_handoff_uses_selected_models_and_records_events(tmp_db):
    from app.ai.profiles import AgentDefinition, ModelProfile, init_ai_tables, save_agent_definition, save_model_profile
    from app.ai.team import run_agent_team
    from app.workflows.ledger import init_ledger_table, list_events

    init_ai_tables()
    init_ledger_table()
    first_profile = save_model_profile(ModelProfile(name="local", provider="lm_studio",
                                                    base_url="http://127.0.0.1:1234/v1", model="local-model"))
    second_profile = save_model_profile(ModelProfile(name="other", provider="ollama",
                                                     base_url="http://127.0.0.1:11434/v1", model="other-model"))
    first = save_agent_definition(AgentDefinition(name="drafter", system_prompt="Draft JSON",
                                                  model_profile_id=first_profile.id))
    second = save_agent_definition(AgentDefinition(name="reviewer", system_prompt="Review JSON",
                                                   model_profile_id=second_profile.id))
    first_client = _model_response('{"result":{"draft":"hello"}}')
    second_client = _model_response('{"result":{"final":"approved"}}')
    with patch("app.ai.profiles.OpenAI", side_effect=[first_client, second_client]):
        run = run_agent_team([first.id, second.id], "Create a draft")
    assert run["result"] == {"final": "approved"}
    assert first_client.chat.completions.create.call_args.kwargs["model"] == "local-model"
    second_call = second_client.chat.completions.create.call_args.kwargs
    assert second_call["model"] == "other-model"
    assert "hello" in second_call["messages"][1]["content"]
    events = list_events("run", run["run_id"])
    assert [event["actor"] for event in events] == ["user", "runtime", "drafter", "reviewer"]
    assert events[1]["payload"]["team"][0]["agent"]["revision"] == 1


def test_team_rejects_tool_enabled_agent(tmp_db):
    from app.ai.profiles import AgentDefinition, ModelProfile, init_ai_tables, save_agent_definition, save_model_profile
    from app.ai.team import run_agent_team

    init_ai_tables()
    profile = save_model_profile(ModelProfile(name="local", provider="lm_studio",
                                              base_url="http://127.0.0.1:1234/v1", model="local-model"))
    allowed = save_agent_definition(AgentDefinition(name="plain", system_prompt="Plain",
                                                    model_profile_id=profile.id))
    tool_agent = save_agent_definition(AgentDefinition(name="tool", system_prompt="Tool",
                                                       model_profile_id=profile.id,
                                                       allowed_tools=["browser_write"]))
    with pytest.raises(ValueError, match="tool"):
        run_agent_team([allowed.id, tool_agent.id], "Go")
