"""Approval decisions are revision-bound and can create browser grants."""

from datetime import datetime, timedelta, timezone

import pytest

from app.workflows.schema import WorkflowDocument


def _published_browser_revision():
    from app.workflows.store import create_draft, init_workflow_tables, publish_draft

    init_workflow_tables()
    document = WorkflowDocument.model_validate({"schema_version": 1, "name": "approve", "steps": [
        {"id": "fill", "kind": "browser_action", "approval_required": True,
         "browser_action": {"operation": "fill", "domain": "example.com",
                            "locator": "label:Name", "value": "Ada"},
         "verifier_step_id": "check"},
        {"id": "check", "kind": "verification", "depends_on": ["fill"],
         "verification": {"operation": "input_value_matches", "locator": "label:Name", "expected": "Ada"}},
    ]})
    draft = create_draft(document, None)
    return publish_draft(draft["id"], draft["version"])


def _identity(name):
    from app.auth.local_identity import create_local_identity, init_local_identity_tables

    init_local_identity_tables()
    return create_local_identity(name)


def test_owner_approval_creates_exact_browser_grant(tmp_db):
    from app.workflows.approvals import (
        create_approval_request, decide_approval, init_approval_tables,
    )
    from app.workflows.grants import authorize_step, init_browser_grants

    init_browser_grants()
    init_approval_tables()
    revision, owner = _published_browser_revision(), _identity("Owner")
    request = create_approval_request(revision["id"], "fill", owner.id,
                                      expires_at=datetime.now(timezone.utc) + timedelta(minutes=5))
    decision = decide_approval(request.id, owner.id, "approved")
    assert decision.decision == "approved"
    assert decision.grant_id is not None
    assert authorize_step(revision["id"], "fill", decision.grant_id).approved_by == owner.id


def test_only_request_owner_can_decide_and_decision_is_terminal(tmp_db):
    from app.workflows.approvals import (
        create_approval_request, decide_approval, init_approval_tables,
    )

    init_approval_tables()
    revision, owner, other = _published_browser_revision(), _identity("Owner"), _identity("Other")
    request = create_approval_request(revision["id"], "fill", owner.id,
                                      expires_at=datetime.now(timezone.utc) + timedelta(minutes=5))
    with pytest.raises(ValueError, match="owner"):
        decide_approval(request.id, other.id, "approved")
    assert decide_approval(request.id, owner.id, "denied").decision == "denied"
    with pytest.raises(ValueError, match="terminal"):
        decide_approval(request.id, owner.id, "approved")


def test_expired_approval_cannot_create_grant(tmp_db):
    from app.workflows.approvals import (
        create_approval_request, decide_approval, init_approval_tables,
    )

    init_approval_tables()
    revision, owner = _published_browser_revision(), _identity("Owner")
    request = create_approval_request(revision["id"], "fill", owner.id,
                                      expires_at=datetime.now(timezone.utc) - timedelta(seconds=1))
    with pytest.raises(ValueError, match="expired"):
        decide_approval(request.id, owner.id, "approved")
