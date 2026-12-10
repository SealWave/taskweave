"""Inference decisions should be inspectable without copying captured typing."""

import json
import pytest
from unittest.mock import patch

from app.models.pipeline import Pipeline, PipelineStep, PipelineSubtask
from app.workflows.ledger import init_ledger_table, list_events


def test_conversation_surfaces_safe_timeout_and_plan_validation_errors(tmp_db):
    from app.agents.base_agent import AgentError, MODEL_TIMEOUT_MESSAGE
    from app.workflows.conversations import (
        create_conversation, get_conversation, init_conversations_table,
    )
    from app.workflows.routes import _run_conversation

    init_conversations_table()
    init_ledger_table()

    wrapped_reader_timeout = RuntimeError("Pipeline Reader failed")
    wrapped_reader_timeout.__cause__ = AgentError(MODEL_TIMEOUT_MESSAGE)
    source_structure_error = ValueError("invented subtask id: sensitive-capture-detail")
    wrapped_plan_error = RuntimeError("planning failed")
    wrapped_plan_error.__cause__ = source_structure_error
    validation_message = (
        "The model response did not match the recorded task structure. "
        "No plan was saved. Review the capture or choose another model."
    )
    cases = [
        (AgentError(MODEL_TIMEOUT_MESSAGE), MODEL_TIMEOUT_MESSAGE),
        (wrapped_reader_timeout, MODEL_TIMEOUT_MESSAGE),
        (wrapped_plan_error, validation_message),
        (RuntimeError("private provider response with credential details"),
         "Planning could not be completed. Review pipeline readiness and model settings."),
    ]
    for index, (failure, expected_message) in enumerate(cases):
        conversation = create_conversation(f"pipeline-{index}")
        with patch("app.executor.orchestrator.orchestrate_pipeline", side_effect=failure):
            _run_conversation(conversation["pipeline_id"], conversation["id"], None)

        stored = get_conversation(conversation["id"])
        events = list_events("run", conversation["id"])
        assert stored["status"] == "failed"
        assert stored["error"] == expected_message
        assert "sensitive-capture-detail" not in stored["error"]
        assert events[-1]["event_type"] == "error"
        assert events[-1]["payload"]["message"] == expected_message


def test_inference_records_ordered_redacted_exchanges(tmp_db):
    from app.ai.pipeline_annotator import fully_annotate_pipeline

    init_ledger_table()
    pipeline = Pipeline(id="p1", subtasks=[
        PipelineSubtask(id="s1", steps=[PipelineStep(action_type="type", target="editor", value="private-password-123")]),
        PipelineSubtask(id="s2", steps=[PipelineStep(action_type="click", target="browser")]),
    ])
    answers = [
        {"name": "Enter private-password-123", "description": "User typed private-password-123",
         "is_deterministic": True, "requires_llm": False, "requires_web_agent": False},
        {"name": "Open browser", "description": "Opened a page", "is_deterministic": True,
         "requires_llm": False, "requires_web_agent": True},
        {"main_task": "Use private-password-123", "main_intent": "Complete task", "confidence": 0.9},
    ]
    with patch("app.ai.pipeline_annotator._call_llm", side_effect=answers):
        fully_annotate_pipeline(pipeline)
    assert "private-password-123" not in pipeline.subtasks[0].name
    assert "private-password-123" not in pipeline.main_task
    assert "[redacted capture]" in pipeline.subtasks[0].name
    events = list_events("pipeline", "p1")
    assert [event["actor"] for event in events] == [
        "pipeline_annotator", "pipeline_annotator", "intent_inference",
    ]
    assert all(event["event_type"] == "message" for event in events)
    assert "private-password-123" not in json.dumps(events)
    assert "[redacted capture]" in json.dumps(events)


def test_model_failure_and_incomplete_json_are_not_reported_as_inferred():
    from app.ai.pipeline_annotator import PipelineAnnotationError, fully_annotate_pipeline

    pipeline = Pipeline(id="offline-pipeline", subtasks=[
        PipelineSubtask(id="subtask", steps=[PipelineStep(action_type="click", target="Firefox")]),
    ])
    with patch("app.ai.pipeline_annotator._call_llm", side_effect=PipelineAnnotationError("LM Studio offline")):
        with pytest.raises(PipelineAnnotationError, match="LM Studio offline"):
            fully_annotate_pipeline(pipeline)
    assert pipeline.status == "raw"

    with patch("app.ai.pipeline_annotator._call_llm", return_value={}):
        with pytest.raises(PipelineAnnotationError, match="name"):
            fully_annotate_pipeline(pipeline)
    assert pipeline.status == "raw"


def test_captured_text_redaction_is_single_pass_and_bounded():
    from app.ai.pipeline_annotator import _redact_captured

    result = _redact_captured("Task: PCOS acceptance task", [
        "PCOS acceptance task", "P", "C", "O", "S", "a", "c", "e", "k", "n", "p", "s", "t",
    ])
    assert result == "T•••: [redacted capture]"
    assert len(_redact_captured("PCOS", ["P", "C", "O", "S"])) == len("PCOS")


def test_pipeline_annotation_rejects_oversized_model_text():
    from app.ai.pipeline_annotator import PipelineAnnotationError, _required_text

    with pytest.raises(PipelineAnnotationError, match="exceeded its length limit"):
        _required_text({"description": "x" * 1201}, "description", max_length=1200)


def test_pipeline_annotator_retries_once_without_explicitly_rejected_response_format():
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    import httpx
    from openai import BadRequestError
    from app.ai.pipeline_annotator import _call_llm

    client = MagicMock()
    client.chat.completions.create.side_effect = [
        BadRequestError(
            "unsupported response_format",
            response=httpx.Response(400, request=httpx.Request("POST", "http://127.0.0.1/v1/chat/completions")),
            body="'response_format.type' must be 'json_schema' or 'text'",
        ),
        SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok": true}'))]),
    ]
    with patch("app.ai.pipeline_annotator.get_client", return_value=client), \
         patch("app.ai.pipeline_annotator.get_lm_model", return_value="local-model"):
        assert _call_llm([{"role": "user", "content": "Return JSON"}]) == {"ok": True}

    assert client.chat.completions.create.call_count == 2
    assert client.chat.completions.create.call_args_list[0].kwargs["response_format"] == {"type": "json_object"}
    assert "response_format" not in client.chat.completions.create.call_args_list[1].kwargs
