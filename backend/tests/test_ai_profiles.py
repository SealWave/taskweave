"""Several model profiles must be independent and keep keys out of storage."""

import json
from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError


def test_profile_validation_and_storage(tmp_db):
    from app.ai.profiles import ModelProfile, get_model_profile, init_ai_tables, save_model_profile

    init_ai_tables()
    local = ModelProfile(name="Local small", provider="lm_studio",
                         base_url="http://127.0.0.1:1234/v1", model="small")
    cloud = ModelProfile(name="Cloud large", provider="openai",
                         base_url="https://api.openai.com/v1", model="large",
                         credential_env="OPENAI_API_KEY")
    save_model_profile(local)
    save_model_profile(cloud)
    assert get_model_profile(local.id).model == "small"
    assert get_model_profile(cloud.id).model == "large"
    with pytest.raises(ValidationError):
        ModelProfile(name="unsafe", provider="custom", base_url="http://example.com/v1",
                     model="x", credential_env="PCOS_MODEL_UNSAFE")
    with pytest.raises(ValidationError):
        ModelProfile(name="internal", provider="custom", base_url="https://metadata.internal/v1",
                     model="x", credential_env="PCOS_MODEL_UNSAFE")
    with pytest.raises(ValidationError):
        ModelProfile(name="key leak", provider="custom", base_url="https://example.com/v1",
                     model="x", credential_env="OPENAI_API_KEY")

    from app.db import memory_store
    conn = memory_store.get_connection()
    rows = conn.execute("SELECT profile_json FROM model_profiles").fetchall()
    conn.close()
    assert len(rows) == 2
    assert all("api_key" not in row[0] and "secret" not in row[0] for row in rows)


def test_current_gemini_flash_lite_is_allowed_but_unlisted_models_are_rejected():
    from app.ai.profiles import ModelProfile

    profile = ModelProfile(name="Gemini fast", provider="gemini",
                           base_url="https://generativelanguage.googleapis.com/v1beta/openai",
                           model="gemini-3.5-flash-lite", credential_env="GEMINI_API_KEY",
                           context_length=1_048_576)
    assert profile.model == "gemini-3.5-flash-lite"
    with pytest.raises(ValidationError, match="free-tier models"):
        ModelProfile(name="Not free", provider="gemini",
                     base_url="https://generativelanguage.googleapis.com/v1beta/openai",
                     model="gemini-3.1-pro-preview", credential_env="GEMINI_API_KEY",
                     context_length=1_048_576)


def test_google_inventory_includes_current_free_agent_model_and_reads_its_limits(monkeypatch):
    from app.ai import providers

    providers._inventory_cache.clear()
    response = MagicMock()
    response.json.return_value = {"models": [
        {"name": "models/gemini-3.1-pro-preview", "inputTokenLimit": 2_000_000,
         "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/gemini-3.5-flash-lite", "inputTokenLimit": 1_048_576,
         "outputTokenLimit": 65_536, "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/gemini-3.8-flash", "inputTokenLimit": 1_048_576,
         "outputTokenLimit": 65_536, "supportedGenerationMethods": ["generateContent"]},
    ]}
    monkeypatch.setattr(providers.httpx, "get", lambda *args, **kwargs: response)

    models, details = providers.gemini_free_model_inventory("test-inventory-key")

    assert models == ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
    assert details[0]["context_length"] == 1_048_576
    assert details[0]["max_output_tokens"] == 65_536
    assert details[0]["tier"] == "free-tier"


def test_selected_profile_uses_its_model(tmp_db):
    from app.ai.profiles import ModelProfile, init_ai_tables, save_model_profile
    from app.agents.base_agent import BaseAgent

    init_ai_tables()
    first = ModelProfile(name="First", provider="lm_studio",
                         base_url="http://127.0.0.1:1234/v1", model="first-model")
    second = ModelProfile(name="Second", provider="ollama",
                          base_url="http://127.0.0.1:11434/v1", model="second-model")
    save_model_profile(first)
    save_model_profile(second)
    client = MagicMock()
    client.chat.completions.create.return_value.choices[0].message.content = '{"result":{"ok":true}}'
    with patch("app.ai.profiles.OpenAI", return_value=client):
        assert BaseAgent("one", "system", model_profile_id=first.id).run("go") == {"ok": True}
        assert BaseAgent("two", "system", model_profile_id=second.id).run("go") == {"ok": True}
    assert [call.kwargs["model"] for call in client.chat.completions.create.call_args_list] == [
        "first-model", "second-model",
    ]
    with pytest.raises(ValueError, match="profile"):
        BaseAgent("missing", "system", model_profile_id="unknown").run("go")


def test_gemini_free_model_inventory_endpoint_filters_unusable_entries(tmp_db, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.ai import providers

    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setattr(providers, "gemini_free_model_inventory", lambda _key: (["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"], [
        {"id": "gemini-3.5-flash-lite", "context_length": 1_048_576, "tier": "free-tier"},
        {"id": "gemini-3.1-flash-lite", "context_length": 1_048_576, "tier": "free-tier"},
        {"id": "gemini-3.8-flash", "context_length": None, "tier": "free-tier"},
    ]))
    response = TestClient(app).get("/api/gemini/free-models")

    assert response.status_code == 200
    assert response.json() == {"models": [
        {"id": "gemini-3.5-flash-lite", "context_length": 1_048_576, "tier": "free-tier"},
        {"id": "gemini-3.1-flash-lite", "context_length": 1_048_576, "tier": "free-tier"},
    ]}


def test_gemini_free_model_inventory_endpoint_requires_credential(tmp_db, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    response = TestClient(app).get("/api/gemini/free-models")

    assert response.status_code == 409
    assert response.json()["detail"] == "Save a Gemini API key in PCOS Settings first"


def test_profile_and_agent_http_routes_and_direct_call(tmp_db):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.ai.profiles import init_ai_tables
    from app.workflows.ledger import init_ledger_table, list_events

    init_ai_tables()
    init_ledger_table()
    http = TestClient(app)
    profile = {"name": "Local", "provider": "lm_studio",
               "base_url": "http://127.0.0.1:1234/v1", "model": "test-model"}
    created = http.post("/api/model_profiles", json=profile)
    assert created.status_code == 201
    profile_id = created.json()["id"]
    assert http.get("/api/model_profiles").json()["profiles"][0]["model"] == "test-model"
    agent = {"name": "Researcher", "system_prompt": "Answer in JSON",
             "model_profile_id": profile_id, "allowed_tools": []}
    created_agent = http.post("/api/agent_definitions", json=agent)
    assert created_agent.status_code == 201
    agent_id = created_agent.json()["id"]
    unsupported_agent = {**agent, "name": "Unsupported browser tool", "allowed_tools": ["browser_write"]}
    rejected_create = http.post("/api/agent_definitions", json=unsupported_agent)
    assert rejected_create.status_code == 422
    assert "Unsupported agent tools: browser_write" in rejected_create.json()["detail"]
    rejected_update = http.put(f"/api/agent_definitions/{agent_id}", json={
        **created_agent.json(), "allowed_tools": ["browser_write"],
    })
    assert rejected_update.status_code == 422
    assert "Unsupported agent tools: browser_write" in rejected_update.json()["detail"]
    assert http.get(f"/api/agent_definitions/{agent_id}").json()["name"] == "Researcher"

    client = MagicMock()
    client.chat.completions.create.return_value.choices[0].message.content = "Answer text"
    with patch("app.ai.profiles.OpenAI", return_value=client):
        response = http.post("/api/ai/calls", json={"model_profile_id": profile_id,
                                                    "prompt": "What is this?"})
    assert response.status_code == 200
    assert response.json()["text"] == "Answer text"
    events = list_events("run", response.json()["run_id"])
    assert [event["actor"] for event in events] == ["user", "runtime", "model"]
    assert events[1]["payload"]["model_profile"]["revision"] == 1
    assert "api_key" not in json.dumps(events)

    client.chat.completions.create.return_value.choices[0].message.content = '{"result":{"answer":42}}'
    with patch("app.ai.profiles.OpenAI", return_value=client):
        run = http.post(f"/api/agent_definitions/{agent_id}/run", json={"prompt": "Answer"})
    assert run.status_code == 200
    assert run.json()["result"] == {"answer": 42}
    agent_events = list_events("run", run.json()["run_id"])
    assert [event["actor"] for event in agent_events] == ["user", "runtime", "Researcher"]
    assert agent_events[1]["payload"]["execution"]["agent"]["revision"] == 1
    assert agent_events[1]["payload"]["execution"]["model_profile"]["revision"] == 1


def test_desktop_agent_creation_requires_pipeline_and_published_workflow(tmp_db):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.ai.profiles import AgentDefinition, init_ai_tables
    from app.db import memory_store
    from app.workflows.ledger import init_ledger_table

    init_ai_tables()
    init_ledger_table()
    http = TestClient(app)
    profile = http.post("/api/model_profiles", json={
        "name": "Local", "provider": "lm_studio",
        "base_url": "http://127.0.0.1:1234/v1", "model": "test-model",
    }).json()
    response = http.post("/api/agent_definitions", json={
        "name": "Unbound desktop agent", "system_prompt": "Use desktop control",
        "model_profile_id": profile["id"], "allowed_tools": ["desktop_control"],
        "source_pipeline_id": "pipeline-1",
    })
    assert response.status_code == 422
    assert "published typed workflow" in response.json()["detail"]

    # Older saved definitions are also denied at dispatch, even if present in storage.
    legacy = AgentDefinition(name="Legacy desktop agent", system_prompt="Use desktop control",
                             model_profile_id=profile["id"], allowed_tools=["desktop_control"])
    conn = memory_store.get_connection()
    try:
        conn.execute("INSERT INTO agent_definitions (id, definition_json) VALUES (?, ?)",
                     (legacy.id, legacy.model_dump_json()))
        conn.commit()
    finally:
        conn.close()
    run_response = http.post(f"/api/agent_definitions/{legacy.id}/run", json={"prompt": "Run"})
    assert run_response.status_code == 422
    assert "no published typed workflow" in run_response.json()["detail"]


def test_agent_task_scope_is_bound_to_pipeline_and_revision(tmp_db):
    from unittest.mock import patch
    from app.ai.profiles import AgentDefinition, ModelProfile, init_ai_tables, save_agent_definition, save_model_profile
    from app.models.pipeline import Pipeline, PipelineSubtask

    init_ai_tables()
    profile = save_model_profile(ModelProfile(
        name="Local", provider="lm_studio", base_url="http://127.0.0.1:1234/v1", model="task-model",
    ))
    pipeline_id, task_id = "pipeline-task-bound", "task-open-firefox"
    pipeline = Pipeline(id=pipeline_id, subtasks=[PipelineSubtask(id=task_id, name="Open Firefox")])
    revision = {"id": "revision-task", "draft_id": "draft-task", "document": {"provenance": {"task_node_id": task_id}}}
    with (patch("app.db.pipeline_store.get_pipeline_by_id", return_value=pipeline),
          patch("app.workflows.store.get_revision", return_value=revision),
          patch("app.workflows.store.get_draft", return_value={"pipeline_id": pipeline_id})):
        good = AgentDefinition(name="Firefox task agent", system_prompt="Use the recorded task",
                               model_profile_id=profile.id, source_pipeline_id=pipeline_id,
                               source_task_node_id=task_id, source_workflow_revision_id=revision["id"])
        saved = save_agent_definition(good)
        assert saved.source_task_node_id == task_id
        bad = good.model_copy(update={"source_task_node_id": "another-task", "id": "bad-agent"})
        with pytest.raises(ValueError, match="Source task is not part"):
            save_agent_definition(bad)
        wrong_revision = good.model_copy(update={"source_task_node_id": None, "id": "wrong-revision"})
        with pytest.raises(ValueError, match="does not match the published workflow"):
            save_agent_definition(wrong_revision)


def test_automation_create_accepts_per_role_profiles(tmp_db):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.ai.profiles import ModelProfile, init_ai_tables, save_model_profile
    from app.models.task_tree import AutomationPlan

    init_ai_tables()
    profile = save_model_profile(ModelProfile(name="planner", provider="lm_studio",
                                              base_url="http://127.0.0.1:1234/v1", model="planner-model"))
    with patch("app.executor.orchestrator.orchestrate_pipeline",
               return_value=AutomationPlan(id="plan", status="ready")) as orchestrate:
        response = TestClient(app).post("/api/automations/create/pipeline-1", json={
            "model_profiles": {"bot_planner": profile.id},
        })
    assert response.status_code == 200
    assert orchestrate.call_args.kwargs["model_profiles"] == {"bot_planner": profile.id}
    assert TestClient(app).post("/api/automations/create/pipeline-1", json={
        "model_profiles": {"bot_planner": "missing"},
    }).status_code == 422


def test_model_profile_connection_discovers_models_and_audits_result(tmp_db):
    from fastapi.testclient import TestClient
    from app.ai.profiles import ModelProfile, init_ai_tables, save_model_profile
    from app.main import app
    from app.workflows.ledger import init_ledger_table, list_events

    init_ai_tables(); init_ledger_table()
    profile = save_model_profile(ModelProfile(
        name="Local", provider="lm_studio", base_url="http://127.0.0.1:1234/v1",
        model="loaded-model",
    ))
    client = MagicMock()
    client.models.list.return_value.data = [
        MagicMock(id="other-model"), MagicMock(id="loaded-model"), MagicMock(id="loaded-model"),
    ]
    with patch("app.ai.routes.client_for_model_profile", return_value=(client, "loaded-model")) as factory:
        response = TestClient(app).post(f"/api/model_profiles/{profile.id}/test")

    assert response.status_code == 200
    assert response.json()["models"] == ["loaded-model", "other-model"]
    assert response.json()["model_available"] is True
    assert factory.call_args.kwargs == {"timeout_seconds": 5.0, "max_retries": 0}
    events = list_events("model_profile", profile.id)
    assert events[-1]["payload"]["operation"] == "connection_tested"


def test_model_profile_connection_reports_offline_without_fake_success(tmp_db):
    from fastapi.testclient import TestClient
    from app.ai.profiles import ModelProfile, init_ai_tables, save_model_profile
    from app.main import app

    init_ai_tables()
    profile = save_model_profile(ModelProfile(
        name="Offline", provider="lm_studio", base_url="http://127.0.0.1:1234/v1",
        model="missing-model",
    ))
    client = MagicMock()
    client.models.list.side_effect = ConnectionError("refused")
    with patch("app.ai.routes.client_for_model_profile", return_value=(client, "missing-model")):
        response = TestClient(app).post(f"/api/model_profiles/{profile.id}/test")

    assert response.status_code == 503
    assert response.json()["detail"] == {
        "message": "Could not connect to the configured model endpoint",
        "profile_id": profile.id,
        "provider": "lm_studio",
    }


def test_gemini_profile_test_requires_a_real_generation_and_reports_safe_limit_error(tmp_db):
    from fastapi.testclient import TestClient
    from app.ai.profiles import ModelProfile, init_ai_tables, save_model_profile
    from app.main import app
    from app.workflows.ledger import init_ledger_table, list_events

    init_ai_tables(); init_ledger_table()
    profile = save_model_profile(ModelProfile(
        name="Gemini", provider="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        model="gemini-3.8-flash", credential_env="GEMINI_API_KEY",
        context_length=1_048_576,
    ))
    error = RuntimeError("private provider response and secret must not be returned")
    error.status_code = 429
    client = MagicMock()
    client.chat.completions.create.side_effect = error
    details = [{"id": "gemini-3.8-flash", "context_length": 1_048_576,
                "max_output_tokens": 65_536, "tier": "free-tier"}]
    with patch.dict("os.environ", {"GEMINI_API_KEY": "test-key"}), \
            patch("app.ai.providers.gemini_free_model_inventory",
                  return_value=(["gemini-3.8-flash"], details)), \
            patch("app.ai.routes.client_for_model_profile",
                  return_value=(client, profile.model)):
        response = TestClient(app).post(f"/api/model_profiles/{profile.id}/test")

    assert response.status_code == 502
    detail = response.json()["detail"]
    assert detail["category"] == "rate_or_quota_limit"
    assert detail["upstream_status"] == 429
    assert "quota" in detail["message"]
    assert "private provider response" not in response.text
    assert "test-key" not in response.text
    error_event = list_events("model_profile", profile.id)[-1]
    assert error_event["event_type"] == "error"
    assert error_event["payload"]["category"] == "rate_or_quota_limit"


def test_gemini_profile_test_marks_generation_verified_and_reports_latency(tmp_db):
    from fastapi.testclient import TestClient
    from app.ai.profiles import ModelProfile, init_ai_tables, save_model_profile
    from app.main import app
    from app.workflows.ledger import init_ledger_table, list_events

    init_ai_tables(); init_ledger_table()
    profile = save_model_profile(ModelProfile(
        name="Gemini", provider="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        model="gemini-3.8-flash", credential_env="GEMINI_API_KEY",
        context_length=1_048_576,
    ))
    client = MagicMock()
    client.chat.completions.create.return_value.choices[0].message.content = "OK"
    details = [{"id": "gemini-3.8-flash", "context_length": 1_048_576,
                "max_output_tokens": 65_536, "tier": "free-tier"}]
    with patch.dict("os.environ", {"GEMINI_API_KEY": "test-key"}), \
            patch("app.ai.providers.gemini_free_model_inventory",
                  return_value=(["gemini-3.8-flash"], details)), \
            patch("app.ai.routes.client_for_model_profile",
                  return_value=(client, profile.model)):
        response = TestClient(app).post(f"/api/model_profiles/{profile.id}/test")

    assert response.status_code == 200
    assert response.json()["generation_verified"] is True
    assert isinstance(response.json()["generation_latency_ms"], int)
    assert response.json()["model_details"][0]["context_length"] == 1_048_576
    assert client.chat.completions.create.call_args.kwargs["reasoning_effort"] == "low"
    assert list_events("model_profile", profile.id)[-1]["payload"]["status"] == "generation_verified"
