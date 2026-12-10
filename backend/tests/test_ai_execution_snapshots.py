"""Saved AI configuration history is immutable and runs retain its revision metadata."""

from unittest.mock import MagicMock, patch


def test_saved_profile_and_agent_keep_append_only_revision_history(tmp_db):
    from app.ai.profiles import (AgentDefinition, ModelProfile, execution_snapshot,
                                 init_ai_tables, save_agent_definition, save_model_profile)
    from app.db import memory_store

    init_ai_tables()
    profile = save_model_profile(ModelProfile(name="local", provider="lm_studio",
                                              base_url="http://127.0.0.1:1234/v1", model="first"))
    agent = save_agent_definition(AgentDefinition(name="writer", system_prompt="Return JSON",
                                                  model_profile_id=profile.id))
    changed_profile = save_model_profile(profile.model_copy(update={"model": "second"}))
    changed_agent = save_agent_definition(agent.model_copy(update={"temperature": 0.4}))

    assert (profile.revision, changed_profile.revision) == (1, 2)
    assert (agent.revision, changed_agent.revision) == (1, 2)
    conn = memory_store.get_connection()
    try:
        assert conn.execute("SELECT COUNT(*) FROM model_profile_revisions WHERE profile_id = ?", (profile.id,)).fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM agent_definition_revisions WHERE agent_id = ?", (agent.id,)).fetchone()[0] == 2
    finally:
        conn.close()


def test_running_agent_uses_profile_snapshot_and_records_non_secret_provenance(tmp_db):
    from fastapi.testclient import TestClient
    from app.ai.profiles import AgentDefinition, ModelProfile, init_ai_tables, save_agent_definition, save_model_profile
    from app.main import app
    from app.workflows.ledger import init_ledger_table, list_events

    init_ai_tables()
    init_ledger_table()
    profile = save_model_profile(ModelProfile(name="local", provider="lm_studio",
                                              base_url="http://127.0.0.1:1234/v1", model="snapshot-model"))
    agent = save_agent_definition(AgentDefinition(name="writer", system_prompt="Return JSON",
                                                  model_profile_id=profile.id))
    client = MagicMock()
    client.chat.completions.create.return_value.choices[0].message.content = '{"result":{"ok":true}}'
    with patch("app.ai.profiles.OpenAI", return_value=client):
        response = TestClient(app).post(f"/api/agent_definitions/{agent.id}/run", json={"prompt": "Go"})

    assert response.status_code == 200
    assert client.chat.completions.create.call_args.kwargs["model"] == "snapshot-model"
    events = list_events("run", response.json()["run_id"])
    snapshot = events[1]["payload"]["execution"]
    assert snapshot["agent"]["revision"] == 1
    assert snapshot["model_profile"] == {
        "id": profile.id, "revision": 1, "name": "local", "provider": "lm_studio",
        "base_url": "http://127.0.0.1:1234/v1", "model": "snapshot-model",
    }
    assert "credential" not in str(snapshot).lower()


def test_agent_execution_snapshot_carries_capture_session_from_saved_pipeline(tmp_db):
    from app.ai.profiles import AgentDefinition, ModelProfile, execution_snapshot
    from app.db.pipeline_store import init_pipeline_tables, save_pipeline
    from app.main import app
    from app.models.pipeline import Pipeline

    init_pipeline_tables()
    save_pipeline(Pipeline(id="pipeline-capture-1", session_id="openadapt-session-9",
                           source_db_path="/private/path/not-for-audit.db", status="ready"))
    profile = ModelProfile(name="local", provider="lm_studio",
                           base_url="http://127.0.0.1:1234/v1", model="snapshot-model")
    agent = AgentDefinition(name="desktop", system_prompt="Do the task",
                            model_profile_id=profile.id, source_pipeline_id="pipeline-capture-1")

    snapshot = execution_snapshot(agent, profile)

    assert snapshot["agent"]["source_pipeline_id"] == "pipeline-capture-1"
    assert snapshot["agent"]["source_capture_session_id"] == "openadapt-session-9"
    assert "/private/path" not in str(snapshot)


def test_agent_provenance_requires_matching_completed_pipeline_plan(tmp_db):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.ai.profiles import (AgentDefinition, ModelProfile, execution_snapshot,
                                 init_ai_tables, save_model_profile)
    from app.db.automation_store import init_automation_tables, save_automation_plan
    from app.db.pipeline_store import init_pipeline_tables, save_pipeline
    from app.models.pipeline import Pipeline
    from app.models.task_tree import AutomationPlan
    from app.workflows.conversations import create_conversation, init_conversations_table, update_conversation
    from app.workflows.ledger import init_ledger_table, list_events

    init_ai_tables(); init_pipeline_tables(); init_automation_tables(); init_conversations_table(); init_ledger_table()
    save_pipeline(Pipeline(id="pipeline-provenance", session_id="capture-provenance", status="ready"))
    profile = save_model_profile(ModelProfile(name="local", provider="lm_studio",
                                               base_url="http://127.0.0.1:1234/v1", model="local"))
    plan = AutomationPlan(id="plan-provenance", pipeline_id="pipeline-provenance", status="ready")
    save_automation_plan(plan)
    conversation = create_conversation("pipeline-provenance", goal="build the plan")
    update_conversation(conversation["id"], status="completed", plan_id=plan.id)

    response = TestClient(app).post("/api/agent_definitions", json={
        "name": "provenance agent", "system_prompt": "Follow the typed task",
        "model_profile_id": profile.id, "allowed_tools": [],
        "source_pipeline_id": "pipeline-provenance",
        "source_conversation_id": conversation["id"], "source_plan_id": plan.id,
    })
    assert response.status_code == 201
    saved = AgentDefinition.model_validate(response.json())
    snapshot = execution_snapshot(saved, profile)
    assert snapshot["agent"]["source_conversation_id"] == conversation["id"]
    assert snapshot["agent"]["source_plan_id"] == plan.id
    link_event = list_events("run", conversation["id"])[-1]
    assert link_event["payload"]["operation"] == "agent_created"
    assert link_event["payload"]["agent_id"] == saved.id

    mismatched = saved.model_copy(update={"source_plan_id": "another-plan"})
    rejected = TestClient(app).put(f"/api/agent_definitions/{saved.id}",
                                   json=mismatched.model_dump(mode="json"))
    assert rejected.status_code == 422
    assert "conversation is incomplete or does not match" in rejected.json()["detail"]


def test_profile_and_agent_edits_are_visible_as_append_only_control_events(tmp_db):
    from fastapi.testclient import TestClient
    from app.ai.profiles import init_ai_tables
    from app.main import app
    from app.workflows.ledger import init_ledger_table

    init_ai_tables()
    init_ledger_table()
    http = TestClient(app)
    profile = http.post("/api/model_profiles", json={
        "name": "local", "provider": "lm_studio", "base_url": "http://127.0.0.1:1234/v1", "model": "one",
    }).json()
    profile["model"] = "two"
    updated_profile = http.put(f"/api/model_profiles/{profile['id']}", json=profile)
    assert updated_profile.status_code == 200
    assert updated_profile.json()["revision"] == 2
    profile_events = http.get(f"/api/conversations/model_profile/{profile['id']}").json()["events"]
    assert [(event["payload"]["operation"], event["payload"]["profile"]["revision"])
            for event in profile_events] == [("created", 1), ("updated", 2)]

    agent = http.post("/api/agent_definitions", json={
        "name": "writer", "system_prompt": "Return JSON", "model_profile_id": profile["id"], "allowed_tools": [],
    }).json()
    agent["temperature"] = 0.5
    agent["system_prompt"] = "Return a concise JSON answer"
    updated_agent = http.put(f"/api/agent_definitions/{agent['id']}", json=agent)
    assert updated_agent.status_code == 200
    assert updated_agent.json()["revision"] == 2
    agent_events = http.get(f"/api/conversations/agent_definition/{agent['id']}").json()["events"]
    assert [(event["payload"]["operation"], event["payload"]["execution"]["agent"]["revision"])
            for event in agent_events] == [("created", 1), ("updated", 2)]


def test_direct_ai_response_redacts_bearer_values_before_returning_or_persisting(tmp_db):
    from fastapi.testclient import TestClient
    from app.ai.profiles import ModelProfile, init_ai_tables, save_model_profile
    from app.main import app
    from app.workflows.ledger import init_ledger_table, list_events

    init_ai_tables()
    init_ledger_table()
    profile = save_model_profile(ModelProfile(name="local", provider="lm_studio",
                                              base_url="http://127.0.0.1:1234/v1", model="local"))
    client = MagicMock()
    client.chat.completions.create.return_value.choices[0].message.content = "Bearer abcdefghijklmnop"
    with patch("app.ai.profiles.OpenAI", return_value=client):
        response = TestClient(app).post("/api/ai/calls", json={"model_profile_id": profile.id, "prompt": "Go"})

    assert response.status_code == 200
    assert response.json()["text"] == "[redacted bearer]"
    assert response.json()["redacted_fields"] == ["$"]
    assert "abcdefghijklmnop" not in str(list_events("run", response.json()["run_id"]))
