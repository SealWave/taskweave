"""Provider metadata and model-call telemetry contracts."""
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch


def test_agent_usage_event_contains_measured_latency_and_output_speed(monkeypatch):
    from app.agents.base_agent import BaseAgent

    response = MagicMock()
    response.choices[0].message.content = json.dumps({"result": {"ok": True}})
    response.usage = SimpleNamespace(prompt_tokens=10, completion_tokens=20, total_tokens=30)
    client = MagicMock()
    client.chat.completions.create.return_value = response
    events = []
    monkeypatch.setattr("app.agents.base_agent.get_client", lambda: client)
    monkeypatch.setattr("app.agents.base_agent.get_lm_model", lambda: "local")

    BaseAgent("telemetry", "Return JSON", sse_callback=events.append).run("go")

    usage = next(event for event in events if event["event"] == "agent_usage")
    assert usage["input_tokens"] == 10
    assert usage["output_tokens"] == 20
    assert usage["total_tokens"] == 30
    assert isinstance(usage["latency_ms"], int)
    assert usage["latency_ms"] >= 0
    # A zero-millisecond mocked call legitimately has no safe throughput value.
    assert usage["output_tokens_per_second"] is None or usage["output_tokens_per_second"] > 0


def test_agent_stops_before_model_call_when_estimated_context_is_full(monkeypatch):
    import pytest
    from app.agents.base_agent import AgentError, BaseAgent

    client = MagicMock()
    monkeypatch.setattr("app.agents.base_agent.get_client", lambda: client)
    monkeypatch.setattr("app.agents.base_agent.get_lm_model", lambda: "local")
    events = []
    agent = BaseAgent("context", "system " * 100, context_length=128,
                      sse_callback=events.append)

    with pytest.raises(AgentError, match="near or above the model context limit"):
        agent.run("go")

    client.chat.completions.create.assert_not_called()
    context_event = next(event for event in events if event["event"] == "agent_context")
    assert context_event["approximate"] is True


def test_agent_requests_low_reasoning_effort_from_gemini(monkeypatch):
    from app.agents.base_agent import BaseAgent

    client = MagicMock()
    client.base_url = "https://generativelanguage.googleapis.com/v1beta/openai/"
    client.chat.completions.create.return_value.choices[0].message.content = json.dumps({"ok": True})
    monkeypatch.setattr("app.agents.base_agent.get_client", lambda: client)
    monkeypatch.setattr("app.agents.base_agent.get_lm_model", lambda: "gemini-3.1-flash-lite")

    result = BaseAgent("gemini", "Return a short JSON object.").run("Return ok true.")

    assert result == {"ok": True}
    assert client.chat.completions.create.call_args.kwargs["reasoning_effort"] == "low"


def test_model_connection_returns_context_metadata(tmp_db):
    from fastapi.testclient import TestClient
    from app.ai.profiles import ModelProfile, init_ai_tables, save_model_profile
    from app.main import app
    from app.workflows.ledger import init_ledger_table

    init_ai_tables()
    init_ledger_table()
    profile = save_model_profile(ModelProfile(
        name="local", provider="lm_studio",
        base_url="http://127.0.0.1:1234/v1", model="qwen"))
    client = MagicMock()
    client.models.list.return_value = SimpleNamespace(data=[
        SimpleNamespace(id="qwen", context_length=8192),
        SimpleNamespace(id="small-model"),
    ])
    with patch("app.ai.profiles.OpenAI", return_value=client), \
            patch("app.ai.routes._lm_studio_model_metadata", return_value={}):
        response = TestClient(app).post(f"/api/model_profiles/{profile.id}/test")

    assert response.status_code == 200
    details = {item["id"]: item["context_length"] for item in response.json()["model_details"]}
    assert details == {"qwen": 8192, "small-model": None}


def test_lm_studio_native_api_exposes_loaded_state_and_active_context(tmp_db):
    from fastapi.testclient import TestClient
    from app.ai.profiles import ModelProfile, get_model_profile, init_ai_tables, save_model_profile
    from app.main import app
    from app.workflows.ledger import init_ledger_table

    init_ai_tables(); init_ledger_table()
    profile = save_model_profile(ModelProfile(
        name="local", provider="lm_studio", base_url="http://127.0.0.1:1234/v1", model="qwen"))
    client = MagicMock()
    client.models.list.return_value = SimpleNamespace(data=[
        SimpleNamespace(id="qwen"), SimpleNamespace(id="gemma4-coding"),
        SimpleNamespace(id="loaded-context-unknown"),
    ])
    native = {
        "qwen": {"state": "loaded", "loaded_context_length": 8192,
                 "max_context_length": 128000},
        "gemma4-coding": {"state": "not-loaded", "loaded_context_length": None,
                          "max_context_length": 262144},
        "loaded-context-unknown": {"state": "loaded", "loaded_context_length": None,
                                   "max_context_length": 64000},
    }
    with patch("app.ai.profiles.OpenAI", return_value=client), \
            patch("app.ai.routes._lm_studio_model_metadata", return_value=native):
        response = TestClient(app).post(f"/api/model_profiles/{profile.id}/test")

    assert response.status_code == 200
    payload = response.json()
    assert payload["model_available"] is True
    assert payload["model_loaded"] is True
    details = {item["id"]: item for item in payload["model_details"]}
    assert details["qwen"] == {
        "id": "qwen", "context_length": 8192, "state": "loaded",
        "loaded_context_length": 8192, "max_context_length": 128000,
    }
    assert details["gemma4-coding"]["context_length"] is None
    assert details["gemma4-coding"]["max_context_length"] == 262144
    assert details["gemma4-coding"]["state"] == "not-loaded"
    assert details["loaded-context-unknown"]["context_length"] is None
    assert details["loaded-context-unknown"]["max_context_length"] == 64000
    assert get_model_profile(profile.id).context_length == 8192


def test_unloaded_configured_lm_studio_model_clears_stale_active_context(tmp_db):
    from fastapi.testclient import TestClient
    from app.ai.profiles import ModelProfile, get_model_profile, init_ai_tables, save_model_profile
    from app.main import app
    from app.workflows.ledger import init_ledger_table

    init_ai_tables(); init_ledger_table()
    profile = save_model_profile(ModelProfile(
        name="local", provider="lm_studio", base_url="http://127.0.0.1:1234/v1",
        model="qwen", context_length=8192))
    client = MagicMock()
    client.models.list.return_value = SimpleNamespace(data=[SimpleNamespace(id="qwen")])
    with patch("app.ai.profiles.OpenAI", return_value=client), \
            patch("app.ai.routes._lm_studio_model_metadata", return_value={
                "qwen": {"state": "not-loaded", "loaded_context_length": None,
                         "max_context_length": 128000},
            }):
        response = TestClient(app).post(f"/api/model_profiles/{profile.id}/test")

    assert response.status_code == 200
    assert response.json()["model_loaded"] is False
    assert response.json()["model_details"][0]["max_context_length"] == 128000
    assert response.json()["model_details"][0]["context_length"] is None
    assert get_model_profile(profile.id).context_length is None


def test_agent_desktop_action_policy_rejects_actions_outside_published_workflow():
    import pytest
    from app.desktop.agent_control import request_or_execute_agent_desktop_action

    with pytest.raises(ValueError, match="outside the agent's published workflow"):
        request_or_execute_agent_desktop_action(
            "agent-1", 1, {"operation": "mouse_move", "x_ratio": 0.5, "y_ratio": 0.5},
            action_policy=lambda action: action.operation == "launch_application")


def test_agent_firefox_action_includes_independent_verification(monkeypatch):
    import app.desktop.agent_control as agent_control
    import app.desktop.routes as desktop_routes

    class Broker:
        def execute(self, revision_id, action, grant_id):
            return {"run_id": "desktop-run-1", "status": "started", "operation": action.operation}

        def verify_application(self, run_id):
            assert run_id == "desktop-run-1"
            return {"run_id": run_id, "status": "verified", "verification": {"passed": True}}

    monkeypatch.setattr(desktop_routes, "desktop_broker", Broker())
    result = agent_control._executed_agent_action(
        "agent:1", agent_control.DesktopAction(operation="launch_application", application="firefox"),
        "grant-1", "restricted")
    assert result["status"] == "verified"
    assert result["verification"]["verification"]["passed"] is True


def test_agent_firefox_verification_retries_startup(monkeypatch):
    import app.desktop.agent_control as agent_control
    import app.desktop.routes as desktop_routes

    class Broker:
        def __init__(self):
            self.attempts = 0

        def execute(self, revision_id, action, grant_id):
            return {"run_id": "desktop-run-2", "status": "started", "operation": action.operation}

        def verify_application(self, run_id):
            self.attempts += 1
            return {"run_id": run_id, "status": "verified" if self.attempts > 1 else "verification_failed",
                    "verification": {"passed": self.attempts > 1}}

    broker = Broker()
    monkeypatch.setattr(desktop_routes, "desktop_broker", broker)
    monkeypatch.setattr(agent_control.time, "sleep", lambda _: None)
    result = agent_control._executed_agent_action(
        "agent:1", agent_control.DesktopAction(operation="launch_application", application="firefox"),
        "grant-1", "restricted")
    assert broker.attempts == 2
    assert result["status"] == "verified"
