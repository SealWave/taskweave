"""
Tests for BaseAgent — ReAct loop, lifecycle events, per-call client.

Patches app.agents.base_agent.get_client (the factory function used inside
BaseAgent.run) instead of the old module-level _client attribute.
"""
import json
import threading
import time
import pytest
from types import SimpleNamespace
from unittest.mock import patch, MagicMock, call
from app.agents.base_agent import BaseAgent, Tool, AgentCancelled, AgentError


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _mock_llm_response(content: dict):
    """Build a minimal mock that looks like an OpenAI ChatCompletion response."""
    mock_resp = MagicMock()
    mock_resp.choices[0].message.content = json.dumps(content)
    return mock_resp


def _make_client_mock(side_effects):
    """
    Return a mock client whose .chat.completions.create() yields the given
    sequence of responses (either return values or exceptions).
    """
    client = MagicMock()
    if callable(side_effects):
        client.chat.completions.create.side_effect = side_effects
    else:
        client.chat.completions.create.side_effect = side_effects
    return client


# ---------------------------------------------------------------------------
# Basic behaviour
# ---------------------------------------------------------------------------

@patch("app.agents.base_agent.get_client")
@patch("app.agents.base_agent.get_lm_model", return_value="test-model")
def test_base_agent_returns_result(mock_model, mock_get_client):
    client = _make_client_mock(
        [_mock_llm_response({"thought": "Done", "result": {"answer": 42}})]
    )
    mock_get_client.return_value = client

    agent = BaseAgent("test", "You are a test agent.")
    result = agent.run("What is 6*7?")

    assert result == {"answer": 42}


@patch("app.agents.base_agent.get_client")
@patch("app.agents.base_agent.get_lm_model", return_value="test-model")
def test_base_agent_applies_optional_output_token_budget(mock_model, mock_get_client):
    client = _make_client_mock(
        [_mock_llm_response({"thought": "Done", "result": {"answer": 42}})]
    )
    mock_get_client.return_value = client

    agent = BaseAgent("bounded", "Return a short answer", max_output_tokens=256)
    assert agent.run("What is 6*7?") == {"answer": 42}
    assert client.chat.completions.create.call_args.kwargs["max_tokens"] == 256


def test_base_agent_rejects_invalid_output_token_budget():
    with pytest.raises(ValueError, match="Maximum output tokens"):
        BaseAgent("invalid-budget", "test", max_output_tokens=0)


@patch("app.agents.base_agent.get_client")
@patch("app.agents.base_agent.get_lm_model", return_value="test-model")
def test_base_agent_tool_call_then_result(mock_model, mock_get_client):
    responses = [
        _mock_llm_response(
            {"thought": "Need tool", "tool_call": {"name": "add", "args": {"a": 1, "b": 2}}}
        ),
        _mock_llm_response({"thought": "Got 3", "result": {"sum": 3}}),
    ]
    client = _make_client_mock(responses)
    mock_get_client.return_value = client

    tool = Tool(name="add", description="adds", execute=lambda args: args["a"] + args["b"])
    agent = BaseAgent("test", "You are a test agent.", tools=[tool])
    result = agent.run("Add 1 and 2")

    assert result == {"sum": 3}
    assert client.chat.completions.create.call_count == 2


@patch("app.agents.base_agent.get_client")
@patch("app.agents.base_agent.get_lm_model", return_value="test-model")
def test_base_agent_uses_native_tool_calls(mock_model, mock_get_client):
    native = _mock_llm_response({})
    native.choices[0].message.tool_calls = [{
        "id": "call-1",
        "type": "function",
        "function": {"name": "add", "arguments": '{"a": 2, "b": 3}'},
    }]
    done = _mock_llm_response({"result": {"sum": 5}})
    client = _make_client_mock([native, done])
    mock_get_client.return_value = client
    executed = []
    tool = Tool(
        name="add", description="adds numbers",
        execute=lambda args: executed.append(args) or args["a"] + args["b"],
        input_schema={"type": "object", "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}}},
    )

    agent = BaseAgent("test", "Use tools when needed", tools=[tool])
    assert agent.run("Add 2 and 3") == {"sum": 5}

    first_call = client.chat.completions.create.call_args_list[0].kwargs
    assert first_call["tools"][0]["function"]["name"] == "add"
    assert first_call["tool_choice"] == "auto"
    assert "response_format" not in first_call
    assert executed == [{"a": 2, "b": 3}]
    followup_messages = client.chat.completions.create.call_args_list[1].kwargs["messages"]
    assert followup_messages[-2]["tool_calls"][0]["id"] == "call-1"
    assert followup_messages[-1] == {"role": "tool", "tool_call_id": "call-1", "content": "Tool 'add' result: 5"}


@patch("app.agents.base_agent.get_client")
@patch("app.agents.base_agent.get_lm_model", return_value="test-model")
def test_base_agent_streams_native_tool_calls_when_cancellable(mock_model, mock_get_client):
    def chunk(content=None, tool_calls=None):
        return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(
            content=content, tool_calls=tool_calls or []))], usage=None)

    class Stream:
        def __init__(self, items): self.items = items
        def __iter__(self): return iter(self.items)
        def close(self): pass

    calls = []
    streams = [
        Stream([chunk(tool_calls=[SimpleNamespace(
            index=0, id="stream-call-1", type="function",
            function=SimpleNamespace(name="add", arguments='{"a":4,"b":6}'))])]),
        Stream([chunk(content='{"result":{"sum":10}}')]),
    ]
    client = MagicMock()
    client.chat.completions.create.side_effect = streams
    mock_get_client.return_value = client
    tool = Tool("add", "adds", lambda args: calls.append(args) or args["a"] + args["b"],
                {"type": "object", "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}}})
    agent = BaseAgent("stream-test", "Use add", tools=[tool], cancel_check=lambda: False)

    assert agent.run("Add four and six") == {"sum": 10}
    assert calls == [{"a": 4, "b": 6}]
    request = client.chat.completions.create.call_args_list[0].kwargs
    assert request["stream"] is True
    assert request["stream_options"] == {"include_usage": True}


@patch("app.agents.base_agent.get_client")
@patch("app.agents.base_agent.get_lm_model", return_value="test-model")
def test_agent_stop_closes_inflight_model_stream_before_tool_execution(mock_model, mock_get_client):
    entered = threading.Event()
    released = threading.Event()
    cancelled = threading.Event()
    executed = []
    delta = SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(
        content=None, tool_calls=[SimpleNamespace(
            index=0, id="pending-call", type="function",
            function=SimpleNamespace(name="desktop_control", arguments='{"operation":"launch_application"}'))]))], usage=None)

    class BlockingStream:
        closed = False
        def __iter__(self):
            yield delta
            entered.set()
            released.wait(5)
            if self.closed:
                raise RuntimeError("stream closed by stop")
            raise AssertionError("test stop did not interrupt the model stream")
        def close(self):
            self.closed = True
            released.set()

    stream = BlockingStream()
    client = MagicMock()
    client.chat.completions.create.return_value = stream
    mock_get_client.return_value = client
    agent = BaseAgent("stop-test", "Use desktop_control", tools=[Tool(
        "desktop_control", "launch application", lambda args: executed.append(args),
        {"type": "object", "properties": {"operation": {"type": "string"}}})],
        cancel_check=cancelled.is_set, max_duration_seconds=30)
    outcome = []

    def run():
        try:
            agent.run("Launch the requested application")
        except BaseException as exc:
            outcome.append(exc)

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    assert entered.wait(2)
    started = time.monotonic()
    cancelled.set()
    worker.join(2)

    assert not worker.is_alive()
    assert time.monotonic() - started < 2
    assert len(outcome) == 1 and isinstance(outcome[0], AgentCancelled)
    assert stream.closed is True
    assert executed == []


@patch("app.agents.base_agent.get_client")
@patch("app.agents.base_agent.get_lm_model", return_value="test-model")
def test_agent_stop_aborts_request_waiting_for_stream_headers(mock_model, mock_get_client):
    request_started = threading.Event()
    release_request = threading.Event()
    cancelled = threading.Event()
    client = MagicMock()

    def blocked_create(**_kwargs):
        request_started.set()
        release_request.wait(5)
        raise RuntimeError("connection closed before headers")

    def close_client():
        release_request.set()

    client.chat.completions.create.side_effect = blocked_create
    client.close.side_effect = close_client
    mock_get_client.return_value = client
    agent = BaseAgent("header-stop-test", "test", cancel_check=cancelled.is_set,
                      max_duration_seconds=30)
    outcome = []

    def run():
        try:
            agent.run("Wait for a slow response")
        except BaseException as exc:
            outcome.append(exc)

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    assert request_started.wait(2)
    started = time.monotonic()
    cancelled.set()
    worker.join(2)

    assert not worker.is_alive()
    assert time.monotonic() - started < 2
    assert len(outcome) == 1 and isinstance(outcome[0], AgentCancelled)
    client.close.assert_called_once()


@patch("app.agents.base_agent.get_client")
@patch("app.agents.base_agent.get_lm_model", return_value="test-model")
def test_agent_parses_arguments_alias_with_trailing_model_garbage(mock_model, mock_get_client):
    malformed = MagicMock()
    malformed.choices[0].message.content = (
        '{"thought":"launch","tool_call":{"name":"desktop_control",'
        '"arguments":{"operation":"launch_application","application":"firefox"}}}]')
    done = _mock_llm_response({"result": {"done": True}})
    client = _make_client_mock([malformed, done])
    mock_get_client.return_value = client
    executed = []
    tool = Tool(name="desktop_control", description="typed desktop action",
                execute=lambda args: executed.append(args) or {"status": "executed"})

    agent = BaseAgent("desktop", "Launch Firefox", tools=[tool])
    assert agent.run("Launch Firefox") == {"done": True}
    assert executed == [{"operation": "launch_application", "application": "firefox"}]
    assert agent.tool_call_counts == {"desktop_control": 1}
    assert agent.desktop_action_results == [{"status": "executed"}]


@patch("app.agents.base_agent.get_client")
@patch("app.agents.base_agent.get_lm_model", return_value="test-model")
def test_base_agent_raises_on_max_iterations(mock_model, mock_get_client):
    client = MagicMock()
    # Always return a tool_call for an unknown tool so the loop never exits
    client.chat.completions.create.return_value = _mock_llm_response(
        {"thought": "loop", "tool_call": {"name": "unknown", "args": {}}}
    )
    mock_get_client.return_value = client

    agent = BaseAgent("test", "test", max_iterations=3)
    with pytest.raises(AgentError):
        agent.run("loop forever")


@patch("app.agents.base_agent.get_client")
@patch("app.agents.base_agent.get_lm_model", return_value="test-model")
def test_reasoning_trace_populated(mock_model, mock_get_client):
    client = _make_client_mock(
        [_mock_llm_response({"thought": "Answer is yes", "result": {"ok": True}})]
    )
    mock_get_client.return_value = client

    agent = BaseAgent("test", "test")
    agent.run("test prompt")

    assert len(agent.reasoning_trace) == 1
    assert agent.reasoning_trace[0]["thought"] == "Answer is yes"


# ---------------------------------------------------------------------------
# Lifecycle events (Req 1.2, 1.3, 1.4)
# ---------------------------------------------------------------------------

@patch("app.agents.base_agent.get_client")
@patch("app.agents.base_agent.get_lm_model", return_value="test-model")
def test_sse_callback_receives_start_step_done(mock_model, mock_get_client):
    """Lifecycle and usage events must all be emitted in order."""
    client = _make_client_mock(
        [_mock_llm_response({"thought": "Thinking", "result": {"x": 1}})]
    )
    mock_get_client.return_value = client

    events = []
    agent = BaseAgent("tester", "sys", sse_callback=events.append)
    agent.run("go")

    event_types = [e["event"] for e in events]
    assert event_types == ["agent_start", "agent_context", "agent_usage",
                           "agent_step", "agent_done"]


@patch("app.agents.base_agent.get_client")
@patch("app.agents.base_agent.get_lm_model", return_value="test-model")
def test_agent_start_event_fields(mock_model, mock_get_client):
    """agent_start must carry the agent name."""
    client = _make_client_mock(
        [_mock_llm_response({"thought": "ok", "result": {"v": 0}})]
    )
    mock_get_client.return_value = client

    events = []
    agent = BaseAgent("my-agent", "sys", sse_callback=events.append)
    agent.run("hi")

    start = next(e for e in events if e["event"] == "agent_start")
    assert start["agent"] == "my-agent"


@patch("app.agents.base_agent.get_client")
@patch("app.agents.base_agent.get_lm_model", return_value="test-model")
def test_agent_step_event_fields(mock_model, mock_get_client):
    """agent_step must carry agent, iteration, thought, and action."""
    client = _make_client_mock(
        [_mock_llm_response({"thought": "my thought", "result": {"r": True}})]
    )
    mock_get_client.return_value = client

    events = []
    agent = BaseAgent("stepper", "sys", sse_callback=events.append)
    agent.run("step me")

    step = next(e for e in events if e["event"] == "agent_step")
    assert step["agent"] == "stepper"
    assert step["iteration"] == 0
    assert step["thought"] == "my thought"
    assert step["action"] == {"r": True}


@patch("app.agents.base_agent.get_client")
@patch("app.agents.base_agent.get_lm_model", return_value="test-model")
def test_agent_done_event_fields(mock_model, mock_get_client):
    """agent_done must carry agent, status, llm_calls, and duration_ms."""
    client = _make_client_mock(
        [_mock_llm_response({"thought": "done", "result": {}})]
    )
    mock_get_client.return_value = client

    events = []
    agent = BaseAgent("finisher", "sys", sse_callback=events.append)
    agent.run("finish")

    done = next(e for e in events if e["event"] == "agent_done")
    assert done["agent"] == "finisher"
    assert done["status"] == "completed"
    assert done["llm_calls"] == 1
    assert isinstance(done["duration_ms"], int)
    assert done["duration_ms"] >= 0


@patch("app.agents.base_agent.get_client")
@patch("app.agents.base_agent.get_lm_model", return_value="test-model")
def test_no_sse_callback_runs_silently(mock_model, mock_get_client):
    """Agent without sse_callback must not raise."""
    client = _make_client_mock(
        [_mock_llm_response({"thought": "silent", "result": {"ok": True}})]
    )
    mock_get_client.return_value = client

    agent = BaseAgent("quiet", "sys")
    result = agent.run("run")
    assert result == {"ok": True}


@patch("app.agents.base_agent.get_client")
@patch("app.agents.base_agent.get_lm_model", return_value="test-model")
def test_sse_callback_exception_does_not_crash_agent(mock_model, mock_get_client):
    """Errors in sse_callback must be swallowed, not propagated."""
    client = _make_client_mock(
        [_mock_llm_response({"thought": "ok", "result": {"z": 9}})]
    )
    mock_get_client.return_value = client

    def bad_callback(evt):
        raise RuntimeError("callback blew up")

    agent = BaseAgent("crashy", "sys", sse_callback=bad_callback)
    result = agent.run("go")  # must not raise
    assert result == {"z": 9}


# ---------------------------------------------------------------------------
# Per-call client (Req 3.1, 3.4)
# ---------------------------------------------------------------------------

@patch("app.agents.base_agent.get_client")
@patch("app.agents.base_agent.get_lm_model", return_value="test-model")
def test_get_client_called_once_per_run(mock_model, mock_get_client):
    """get_client() must be called exactly once per run() invocation."""
    client = _make_client_mock(
        [_mock_llm_response({"thought": "t", "result": {"v": 1}})]
    )
    mock_get_client.return_value = client

    agent = BaseAgent("perrun", "sys")
    agent.run("first")

    assert mock_get_client.call_count == 1


@patch("app.agents.base_agent.get_client")
@patch("app.agents.base_agent.get_lm_model", return_value="test-model")
def test_reasoning_trace_reset_on_each_run(mock_model, mock_get_client):
    """reasoning_trace must be reset at the start of every run() call (Req 3.2)."""
    def make_responses():
        return [_mock_llm_response({"thought": "ok", "result": {"n": 1}})]

    mock_get_client.side_effect = lambda: _make_client_mock(make_responses())

    agent = BaseAgent("reset-test", "sys")
    agent.run("first")
    assert len(agent.reasoning_trace) == 1

    mock_get_client.side_effect = lambda: _make_client_mock(make_responses())
    agent.run("second")
    # Trace must reflect only the second run
    assert len(agent.reasoning_trace) == 1
