import pytest

from app.models.pipeline import Pipeline, PipelineStep, PipelineSubtask


def _pipeline(action_steps):
    return Pipeline(
        id="pipeline-source",
        session_id="recording-source",
        created_at="2026-12-02T00:00:00Z",
        main_task="Launch Firefox",
        main_intent="Open Firefox",
        confidence=1.0,
        subtasks=[PipelineSubtask(
            id="task-launch", name="launch_firefox", description="Open Firefox",
            steps=action_steps,
        )],
        raw_event_count=len(action_steps),
        status="ready",
    )


def test_capture_bot_builder_creates_provenanced_typed_firefox_draft(tmp_db):
    from app.bots.capture_builder import create_capture_bot_draft

    pipeline = _pipeline([
        PipelineStep(id="launcher", action_type="hotkey", target="Super"),
        PipelineStep(id="query", action_type="type", value="firefox"),
        PipelineStep(id="submit", action_type="key", target="Enter"),
    ])
    draft = create_capture_bot_draft(pipeline, "task-launch", "launch_firefox_bot", "Open Firefox")

    assert draft["source_pipeline_id"] == "pipeline-source"
    assert draft["source_task_node_id"] == "task-launch"
    assert draft["definition"]["provenance"]["pipeline_id"] == "pipeline-source"
    assert [step["kind"] for step in draft["definition"]["workflow"]["steps"]] == [
        "desktop_action", "desktop_verification",
    ]


def test_capture_bot_builder_turns_unsupported_capture_into_review_stop(tmp_db):
    from app.bots.capture_builder import create_capture_bot_draft

    pipeline = _pipeline([PipelineStep(id="unknown", action_type="drag", target="Unmapped UI")])
    draft = create_capture_bot_draft(pipeline, "task-launch", "manual_review", "Review capture")

    assert len(draft["definition"]["workflow"]["steps"]) == 1
    assert draft["definition"]["workflow"]["steps"][0]["kind"] == "stop"


def test_capture_bot_builder_rejects_task_outside_pipeline(tmp_db):
    from app.bots.capture_builder import create_capture_bot_draft

    with pytest.raises(ValueError, match="not present"):
        create_capture_bot_draft(_pipeline([]), "forged-task", "forged", "Forged")
