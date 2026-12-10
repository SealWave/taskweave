from unittest.mock import MagicMock, patch

import httpx
import pytest
from openai import APITimeoutError, BadRequestError

from app.agents.base_agent import AgentError, BaseAgent


def response(content):
    result = MagicMock()
    result.choices[0].message.content = content
    return result


def test_failed_provider_call_is_not_retried_or_exposed():
    client = MagicMock()
    client.chat.completions.create.side_effect = RuntimeError("private provider detail")
    with patch("app.agents.base_agent.get_client", return_value=client):
        with pytest.raises(AgentError, match="model call failed") as error:
            BaseAgent("test", "sys").run("go")
    assert client.chat.completions.create.call_count == 1
    assert "private provider detail" not in str(error.value)
    assert client.max_retries == 0


def test_provider_timeout_has_actionable_model_guidance():
    client = MagicMock()
    request = httpx.Request("POST", "http://127.0.0.1:1234/v1/chat/completions")
    client.chat.completions.create.side_effect = APITimeoutError(request=request)
    with patch("app.agents.base_agent.get_client", return_value=client):
        with pytest.raises(AgentError, match="timed out.*selected model is loaded") as error:
            BaseAgent("test", "sys").run("go")
    assert client.chat.completions.create.call_count == 1
    assert "context length" in str(error.value)


def test_format_fallback_consumes_call_budget():
    client = MagicMock()
    client.chat.completions.create.side_effect = BadRequestError(
        "format unsupported", response=httpx.Response(400, request=httpx.Request("POST", "https://example.com")),
        body={"param": "response_format", "code": "unsupported_parameter"})
    with patch("app.agents.base_agent.get_client", return_value=client):
        with pytest.raises(AgentError, match="model-call budget"):
            BaseAgent("test", "sys", max_model_calls=1).run("go")
    assert client.chat.completions.create.call_count == 1


def test_lm_studio_plain_string_format_error_retries_without_response_format():
    client = MagicMock()
    rejection = BadRequestError(
        "format unsupported",
        response=httpx.Response(400, request=httpx.Request("POST", "http://127.0.0.1:1234/v1/chat/completions")),
        body={"error": "'response_format.type' must be 'json_schema' or 'text'"},
    )
    client.chat.completions.create.side_effect = [
        rejection, response('{"result":{"answer":42}}'),
    ]
    with patch("app.agents.base_agent.get_client", return_value=client):
        result = BaseAgent("test", "sys", max_model_calls=2).run("go")

    assert result == {"answer": 42}
    assert client.chat.completions.create.call_count == 2
    assert client.chat.completions.create.call_args_list[0].kwargs["response_format"] == {"type": "json_object"}
    assert "response_format" not in client.chat.completions.create.call_args_list[1].kwargs


def test_lm_studio_string_exception_body_is_an_explicit_format_rejection():
    from app.ai.provider_compat import is_response_format_rejection

    rejection = BadRequestError(
        "format unsupported",
        response=httpx.Response(400, request=httpx.Request("POST", "http://127.0.0.1:1234/v1/chat/completions")),
        body="'response_format.type' must be 'json_schema' or 'text'",
    )

    assert is_response_format_rejection(rejection) is True


def test_invalid_json_attempts_count_towards_model_budget():
    client = MagicMock()
    client.chat.completions.create.return_value = response("not json")
    with patch("app.agents.base_agent.get_client", return_value=client):
        with pytest.raises(AgentError, match="model-call budget"):
            BaseAgent("test", "sys", max_model_calls=2).run("go")
    assert client.chat.completions.create.call_count == 2


def test_result_after_deadline_is_not_accepted():
    clock = [0.0]
    client = MagicMock()

    def slow_response(**kwargs):
        assert kwargs["timeout"] == 5
        clock[0] = 6
        return response('{"result":{"answer":42}}')

    client.chat.completions.create.side_effect = slow_response
    with patch("app.agents.base_agent.get_client", return_value=client), patch(
            "app.agents.base_agent._time.monotonic", side_effect=lambda: clock[0]):
        with pytest.raises(AgentError, match="elapsed-time budget"):
            BaseAgent("test", "sys", max_duration_seconds=5).run("go")
