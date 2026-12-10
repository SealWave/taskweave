"""Typed bots are versioned workflow fragments, never generated Python."""

import pytest


def _definition(name="Save profile"):
    from app.bots.contracts import BotDefinition

    return BotDefinition.model_validate({
        "name": name,
        "description": "Fill and save one profile field",
        "inputs": {"name": {"value_type": "string"}},
        "outputs": {"saved": {"value_type": "boolean"}},
        "allowed_domains": ["example.com"],
        "provenance": {"author": "user"},
        "workflow": {"schema_version": 1, "name": "Save profile", "steps": [
            {"id": "open", "kind": "browser_action", "browser_action": {
                "operation": "navigate", "domain": "example.com", "url": "https://example.com/profile",
            }, "verifier_step_id": "open_check"},
            {"id": "open_check", "kind": "verification", "depends_on": ["open"],
             "verification": {"operation": "url_matches", "expected": "https://example.com/profile"}},
        ]},
    })


def test_bot_definition_rejects_undeclared_browser_domain():
    raw = _definition().model_dump(mode="json")
    raw["workflow"]["steps"][0]["browser_action"]["domain"] = "other.example"
    raw["workflow"]["steps"][0]["browser_action"]["url"] = "https://other.example/profile"
    from app.bots.contracts import BotDefinition

    with pytest.raises(ValueError, match="allowed domains"):
        BotDefinition.model_validate(raw)


def test_published_bot_revision_is_immutable_after_draft_edit(tmp_db):
    from app.bots.store import (
        create_bot_draft, get_bot_revision, init_bot_tables, publish_bot_draft,
        update_bot_draft,
    )

    init_bot_tables()
    original = _definition()
    draft = create_bot_draft(original)
    revision = publish_bot_draft(draft["id"], draft["version"])
    edited = original.model_copy(deep=True)
    edited.name = "Save changed profile"
    update_bot_draft(draft["id"], edited, draft["version"])
    assert get_bot_revision(revision["id"])["definition"]["name"] == "Save profile"


def test_bot_draft_store_migrates_legacy_schema_and_preserves_server_provenance(tmp_db):
    from app.db import memory_store
    from app.bots.store import create_bot_draft, get_bot_draft, init_bot_tables

    conn = memory_store.get_connection()
    conn.execute("""CREATE TABLE bot_drafts (
        id TEXT PRIMARY KEY, version INTEGER NOT NULL, definition_json TEXT NOT NULL,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL
    )""")
    conn.commit()
    conn.close()

    init_bot_tables()
    draft = create_bot_draft(_definition(), source_pipeline_id="trusted-pipeline",
                             source_task_node_id="trusted-task")

    loaded = get_bot_draft(draft["id"])
    assert loaded["source_pipeline_id"] == "trusted-pipeline"
    assert loaded["source_task_node_id"] == "trusted-task"


def test_typed_bot_draft_routes_publish_a_safe_revision(tmp_db):
    from fastapi.testclient import TestClient
    from app.bots.store import init_bot_tables
    from app.main import app

    init_bot_tables()
    client = TestClient(app)
    created = client.post("/api/typed-bots/drafts", json={"definition": _definition().model_dump(mode="json")})
    assert created.status_code == 201
    draft = created.json()
    published = client.post(f"/api/typed-bots/drafts/{draft['id']}/publish",
                            json={"expected_version": draft["version"]})
    assert published.status_code == 201
    assert published.json()["definition"]["workflow"]["steps"][0]["kind"] == "browser_action"
