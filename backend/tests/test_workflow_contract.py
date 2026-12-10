"""Versioned workflow contract tests."""

import pytest
from pydantic import ValidationError

from app.workflows.schema import WorkflowDocument, validate_graph


def test_cycle_is_rejected():
    doc = WorkflowDocument.model_validate({"schema_version": 1, "name": "cycle", "steps": [
        {"id": "a", "kind": "ai_call", "depends_on": ["b"], "prompt": "a"},
        {"id": "b", "kind": "ai_call", "depends_on": ["a"], "prompt": "b"},
    ]})
    with pytest.raises(ValueError, match="cycle"):
        validate_graph(doc)


def test_missing_dependency_and_duplicate_ids_are_rejected():
    missing = WorkflowDocument.model_validate({"schema_version": 1, "name": "missing", "steps": [
        {"id": "a", "kind": "ai_call", "depends_on": ["absent"], "prompt": "a"},
    ]})
    with pytest.raises(ValueError, match="unknown dependency"):
        validate_graph(missing)
    duplicate = WorkflowDocument.model_validate({"schema_version": 1, "name": "duplicate", "steps": [
        {"id": "a", "kind": "ai_call", "prompt": "a"},
        {"id": "a", "kind": "ai_call", "prompt": "b"},
    ]})
    with pytest.raises(ValueError, match="duplicate"):
        validate_graph(duplicate)


def test_unknown_fields_and_kinds_are_rejected():
    with pytest.raises(ValidationError):
        WorkflowDocument.model_validate({"schema_version": 1, "name": "x", "steps": [], "surprise": True})
    with pytest.raises(ValidationError):
        WorkflowDocument.model_validate({"schema_version": 1, "name": "x", "steps": [
            {"id": "a", "kind": "python_exec"},
        ]})


def test_browser_scope_rejects_private_ip_target():
    with pytest.raises(ValidationError, match="IP address"):
        WorkflowDocument.model_validate({"schema_version": 1, "name": "unsafe", "steps": [
            {"id": "open", "kind": "browser_action", "browser_action": {
                "operation": "navigate", "url": "https://127.0.0.1/", "domain": "127.0.0.1",
            }},
        ]})


def test_effectful_browser_step_requires_verifier_and_exact_domain():
    doc = WorkflowDocument.model_validate({"schema_version": 1, "name": "browser", "steps": [
        {"id": "open", "kind": "browser_action", "browser_action": {
            "operation": "navigate", "url": "https://example.com/page", "domain": "example.com",
        }, "verifier_step_id": "check"},
        {"id": "check", "kind": "verification", "depends_on": ["open"],
         "verification": {"operation": "url_matches", "expected": "https://example.com/page"}},
    ]})
    validate_graph(doc)
    doc.steps[0].verifier_step_id = None
    with pytest.raises(ValueError, match="verifier"):
        validate_graph(doc)


def test_browser_scroll_requires_direction_matched_scroll_verifier():
    from app.workflows.schema import BrowserAction

    with pytest.raises(ValidationError, match="requires a horizontal or vertical delta"):
        BrowserAction(operation="scroll", domain="example.com")
    document = WorkflowDocument.model_validate({"schema_version": 1, "name": "scroll", "steps": [
        {"id": "scroll", "kind": "browser_action", "browser_action": {
            "operation": "scroll", "domain": "example.com", "delta_y": 200,
        }, "verifier_step_id": "check"},
        {"id": "check", "kind": "verification", "depends_on": ["scroll"],
         "verification": {"operation": "scroll_position_changed", "expected": "up"}},
    ]})
    with pytest.raises(ValueError, match="does not match its direction"):
        validate_graph(document)


def test_desktop_launch_requires_approval_and_matching_independent_verifier():
    document = WorkflowDocument.model_validate({"schema_version": 1, "name": "launch", "steps": [
        {"id": "launch", "kind": "desktop_action", "approval_required": True,
         "verifier_step_id": "check",
         "desktop_action": {"operation": "launch_application", "application": "firefox"}},
        {"id": "check", "kind": "desktop_verification", "depends_on": ["launch"],
         "desktop_verification": {"operation": "application_process_present", "application": "firefox"}},
    ]})
    validate_graph(document)
    document.steps[0].approval_required = False
    with pytest.raises(ValueError, match="requires approval"):
        validate_graph(document)


def test_desktop_scroll_requires_ordered_approved_screenshots_and_direction_verifier():
    document = WorkflowDocument.model_validate({"schema_version": 1, "name": "scroll with evidence", "steps": [
        {"id": "before", "kind": "desktop_action", "approval_required": True,
         "desktop_action": {"operation": "take_screenshot"}},
        {"id": "scroll", "kind": "desktop_action", "depends_on": ["before"],
         "approval_required": True, "verifier_step_id": "check",
         "desktop_action": {"operation": "mouse_scroll", "delta_y": 240}},
        {"id": "after", "kind": "desktop_action", "depends_on": ["scroll"],
         "approval_required": True,
         "desktop_action": {"operation": "take_screenshot"}},
        {"id": "check", "kind": "desktop_verification", "depends_on": ["scroll", "after"],
         "desktop_verification": {"operation": "screen_scrolled", "direction": "down",
                                  "before_screenshot_step_id": "before",
                                  "after_screenshot_step_id": "after"}},
    ]})

    validate_graph(document)
    document.steps[3].desktop_verification.direction = "up"
    with pytest.raises(ValueError, match="direction does not match"):
        validate_graph(document)


def test_desktop_screenshot_cannot_bypass_verification_with_unused_contract_fields():
    document = WorkflowDocument.model_validate({"schema_version": 1, "name": "orphan screenshot", "steps": [
        {"id": "screenshot", "kind": "desktop_action", "approval_required": True,
         "verifier_step_id": "missing",
         "desktop_action": {"operation": "take_screenshot"}},
    ]})
    with pytest.raises(ValueError, match="cannot declare a verifier"):
        validate_graph(document)


def test_input_binding_requires_declared_dependency_and_matching_type():
    raw = {"schema_version": 1, "name": "typed", "steps": [
        {"id": "make", "kind": "ai_call", "prompt": "make a title",
         "outputs": {"title": {"value_type": "string"}}},
        {"id": "use", "kind": "ai_call", "prompt": "use the title", "depends_on": ["make"],
         "inputs": {"title": {"source_step_id": "make", "output_key": "title", "value_type": "string"}}},
    ]}
    validate_graph(WorkflowDocument.model_validate(raw))
    raw["steps"][1]["inputs"]["title"]["value_type"] = "number"
    with pytest.raises(ValueError, match="mismatched output type"):
        validate_graph(WorkflowDocument.model_validate(raw))


def test_draft_update_does_not_change_published_revision(tmp_db):
    from app.workflows.store import (
        create_draft, get_draft, get_revision, init_workflow_tables,
        publish_draft, update_draft,
    )

    init_workflow_tables()
    original = WorkflowDocument.model_validate({"schema_version": 1, "name": "open page", "steps": [
        {"id": "open", "kind": "browser_action", "browser_action": {
            "operation": "navigate", "url": "https://example.com/page", "domain": "example.com",
        }, "verifier_step_id": "check"},
        {"id": "check", "kind": "verification", "depends_on": ["open"],
         "verification": {"operation": "url_matches", "expected": "https://example.com/page"}},
    ]})
    created = create_draft(original, None)
    published = publish_draft(created["id"], created["version"])
    changed = original.model_copy(deep=True)
    changed.name = "open updated page"
    updated = update_draft(created["id"], changed, created["version"])
    assert updated["version"] == created["version"] + 1
    assert get_draft(created["id"])["document"]["name"] == "open updated page"
    assert get_revision(published["id"])["document"] == original.model_dump(mode="json")
    with pytest.raises(ValueError, match="version"):
        update_draft(created["id"], changed, created["version"])


def test_incomplete_draft_can_be_saved_but_not_published(tmp_db):
    from app.workflows.store import create_draft, init_workflow_tables, publish_draft

    init_workflow_tables()
    incomplete = WorkflowDocument.model_validate({"schema_version": 1, "name": "incomplete", "steps": []})
    created = create_draft(incomplete, None)
    with pytest.raises(ValueError, match="no steps"):
        publish_draft(created["id"], created["version"])


def test_workflow_http_create_publish_and_conflict(tmp_db):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.workflows.store import init_workflow_tables

    init_workflow_tables()
    client = TestClient(app)
    document = {"schema_version": 1, "name": "open page", "steps": [
        {"id": "open", "kind": "browser_action", "browser_action": {
            "operation": "navigate", "url": "https://example.com/page", "domain": "example.com",
        }, "verifier_step_id": "check"},
        {"id": "check", "kind": "verification", "depends_on": ["open"],
         "verification": {"operation": "url_matches", "expected": "https://example.com/page"}},
    ]}
    created = client.post("/api/workflows/drafts", json={"document": document})
    assert created.status_code == 201
    draft = created.json()
    assert client.get(f"/api/workflows/drafts/{draft['id']}").json()["version"] == 1
    published = client.post(f"/api/workflows/drafts/{draft['id']}/publish", json={"expected_version": 1})
    assert published.status_code == 201
    revision_id = published.json()["id"]
    assert client.get(f"/api/workflows/revisions/{revision_id}").json()["document"] == WorkflowDocument.model_validate(document).model_dump(mode="json")
    changed = {**document, "name": "updated page"}
    updated = client.put(f"/api/workflows/drafts/{draft['id']}", json={"expected_version": 1, "document": changed})
    assert updated.status_code == 200
    assert updated.json()["version"] == 2
    assert client.put(f"/api/workflows/drafts/{draft['id']}", json={"expected_version": 1, "document": changed}).status_code == 409
    assert client.get(f"/api/workflows/revisions/{revision_id}").json()["document"]["name"] == "open page"
