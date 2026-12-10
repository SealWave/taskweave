"""Published workflows embed immutable static typed-bot revisions."""

import pytest

from app.workflows.schema import WorkflowDocument


def _static_bot_definition():
    from app.bots.contracts import BotDefinition

    return BotDefinition.model_validate({
        "name": "Open profile", "description": "Open one profile page",
        "inputs": {}, "outputs": {}, "allowed_domains": ["example.com"],
        "provenance": {"author": "user"},
        "workflow": {"schema_version": 1, "name": "Open profile", "steps": [
            {"id": "open", "kind": "browser_action", "browser_action": {
                "operation": "navigate", "domain": "example.com", "url": "https://example.com/profile",
            }, "verifier_step_id": "check"},
            {"id": "check", "kind": "verification", "depends_on": ["open"],
             "verification": {"operation": "url_matches", "expected": "https://example.com/profile"}},
        ]},
    })


def test_publish_expands_static_bot_revision_and_keeps_revision_provenance(tmp_db):
    from app.bots.store import create_bot_draft, init_bot_tables, publish_bot_draft
    from app.workflows.store import create_draft, get_revision, init_workflow_tables, publish_draft

    init_bot_tables()
    init_workflow_tables()
    bot_draft = create_bot_draft(_static_bot_definition())
    bot_revision = publish_bot_draft(bot_draft["id"], bot_draft["version"])
    workflow = WorkflowDocument.model_validate({"schema_version": 1, "name": "Use bot", "steps": [
        {"id": "before", "kind": "stop"},
        {"id": "open_profile", "kind": "bot_call", "depends_on": ["before"],
         "bot_id": "open-profile", "bot_revision_id": bot_revision["id"]},
        {"id": "after", "kind": "stop", "depends_on": ["open_profile"]},
    ]})
    draft = create_draft(workflow, None)
    published = publish_draft(draft["id"], draft["version"])
    document = get_revision(published["id"])["document"]
    assert all(step["kind"] != "bot_call" for step in document["steps"])
    assert document["provenance"]["bot_call_open_profile_revision_id"] == bot_revision["id"]
    assert next(step for step in document["steps"] if step["id"] == "after")["depends_on"] == ["open_profile__check"]
    assert next(step for step in document["steps"] if step["id"] == "open_profile__open")["depends_on"] == ["before"]


def test_publish_rejects_parameterized_bot_until_runtime_bindings_exist(tmp_db):
    from app.bots.store import create_bot_draft, init_bot_tables, publish_bot_draft
    from app.workflows.store import create_draft, init_workflow_tables, publish_draft

    init_bot_tables()
    init_workflow_tables()
    from app.bots.contracts import BotDefinition

    raw_definition = _static_bot_definition().model_dump(mode="json")
    raw_definition["inputs"] = {"account": {"value_type": "string"}}
    definition = BotDefinition.model_validate(raw_definition)
    bot_draft = create_bot_draft(definition)
    bot_revision = publish_bot_draft(bot_draft["id"], bot_draft["version"])
    workflow = WorkflowDocument.model_validate({"schema_version": 1, "name": "Use bot", "steps": [
        {"id": "open_profile", "kind": "bot_call", "bot_id": "open-profile",
         "bot_revision_id": bot_revision["id"]},
    ]})
    draft = create_draft(workflow, None)
    with pytest.raises(ValueError, match="runtime-value bindings"):
        publish_draft(draft["id"], draft["version"])
