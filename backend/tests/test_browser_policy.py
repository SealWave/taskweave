"""Browser requests must remain inside one exact public HTTPS origin."""

import pytest


def _public(_host: str):
    return ["93.184.215.14"]


def test_exact_https_host_is_allowed():
    from app.workflows.browser_policy import validate_browser_request

    validate_browser_request("https://example.com/path?q=1", "example.com", _public)


def test_local_fixture_hostname_requires_explicit_offline_mode():
    from app.workflows.browser_policy import validate_browser_request
    from app.workflows.fixture_constants import LOCAL_TASK_BOARD_DOMAIN

    url = f"https://{LOCAL_TASK_BOARD_DOMAIN}/"
    with pytest.raises(ValueError, match="offline adapter"):
        validate_browser_request(url, LOCAL_TASK_BOARD_DOMAIN, lambda _: pytest.fail("DNS lookup"))
    validate_browser_request(url, LOCAL_TASK_BOARD_DOMAIN, lambda _: pytest.fail("DNS lookup"),
                             allow_local_fixture=True)
    with pytest.raises(ValueError):
        validate_browser_request(f"https://other.invalid/", "other.invalid", _public,
                                 allow_local_fixture=True)


@pytest.mark.parametrize("url", [
    "http://example.com/path",
    "https://sub.example.com/path",
    "https://example.com.evil.test/path",
    "https://127.0.0.1/path",
    "https://user:pass@example.com/path",
    "file:///etc/passwd",
    "https://example.com:8443/path",
])
def test_out_of_scope_url_is_rejected(url):
    from app.workflows.browser_policy import validate_browser_request

    with pytest.raises(ValueError):
        validate_browser_request(url, "example.com", _public)


def test_private_or_mixed_dns_is_rejected():
    from app.workflows.browser_policy import validate_browser_request

    with pytest.raises(ValueError, match="public"):
        validate_browser_request("https://example.com/", "example.com", lambda _: ["127.0.0.1"])
    with pytest.raises(ValueError, match="public"):
        validate_browser_request("https://example.com/", "example.com",
                                 lambda _: ["93.184.215.14", "10.0.0.2"])
    with pytest.raises(ValueError, match="resolved"):
        validate_browser_request("https://example.com/", "example.com", lambda _: [])


def test_grant_is_bound_to_revision_step_and_digest(tmp_db):
    from datetime import datetime, timedelta, timezone
    from app.workflows.grants import (BrowserGrant, authorize_step, init_browser_grants,
                                      save_browser_grant, step_sha256)
    from app.workflows.schema import WorkflowDocument
    from app.workflows.store import create_draft, init_workflow_tables, publish_draft, update_draft

    init_workflow_tables()
    init_browser_grants()
    document = WorkflowDocument.model_validate({"schema_version": 1, "name": "open", "steps": [
        {"id": "open", "kind": "browser_action", "browser_action": {
            "operation": "navigate", "url": "https://example.com/", "domain": "example.com",
        }, "verifier_step_id": "check"},
        {"id": "check", "kind": "verification", "depends_on": ["open"],
         "verification": {"operation": "url_matches", "expected": "https://example.com/"}},
    ]})
    draft = create_draft(document, None)
    first_revision = publish_draft(draft["id"], draft["version"])
    grant = save_browser_grant(BrowserGrant(
        revision_id=first_revision["id"], step_id="open",
        step_sha256=step_sha256(document.steps[0]), operation="navigate",
        domain="example.com", approved_by="local-user",
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    ))
    authorize_step(first_revision["id"], "open", grant.id)
    with pytest.raises(ValueError, match="revision"):
        authorize_step("other-revision", "open", grant.id)
    changed = document.model_copy(deep=True)
    changed.steps[0].browser_action.url = "https://example.com/changed"
    edited = update_draft(draft["id"], changed, draft["version"])
    second_revision = publish_draft(draft["id"], edited["version"])
    with pytest.raises(ValueError, match="revision"):
        authorize_step(second_revision["id"], "open", grant.id)


def test_expired_grant_is_rejected(tmp_db):
    from datetime import datetime, timedelta, timezone
    from app.workflows.grants import BrowserGrant, authorize_step, init_browser_grants, save_browser_grant

    init_browser_grants()
    grant = save_browser_grant(BrowserGrant(
        revision_id="r", step_id="s", step_sha256="0" * 64,
        operation="navigate", domain="example.com", approved_by="local-user",
        expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
    ))
    with pytest.raises(ValueError, match="expired"):
        authorize_step("r", "s", grant.id)
