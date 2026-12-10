from types import SimpleNamespace

from app.desktop.contracts import DesktopAction


def _permission_setup(tmp_db, monkeypatch):
    from app.auth.local_identity import init_local_identity_tables
    from app.desktop.agent_permissions import init_agent_permission_tables
    from app.desktop.grants import init_desktop_grants
    from app.workflows.ledger import init_ledger_table
    init_local_identity_tables()
    init_desktop_grants()
    init_agent_permission_tables()
    init_ledger_table()
    action = DesktopAction(operation="launch_application", application="firefox")
    definition = {
        "id": "agent-one", "revision": 1,
        "source_workflow_revision_id": "workflow-one",
        "allowed_tools": ["desktop_control"],
    }
    monkeypatch.setattr("app.desktop.agent_permissions._agent_and_actions",
                        lambda _agent_id: (definition, [action]))
    monkeypatch.setattr("app.ai.profiles.get_agent_definition",
                        lambda _agent_id: SimpleNamespace(revision=1,
                            source_workflow_revision_id="workflow-one",
                            allowed_tools=["desktop_control"]))
    return action, definition


def test_agent_permission_accept_persists_exact_non_expiring_grant(tmp_db, monkeypatch):
    from app.desktop.agent_permissions import (get_agent_action_decision,
                                                get_agent_action_grant_id,
                                                set_agent_permission)
    from app.desktop.contracts import authorize_desktop_action
    from app.desktop.grants import authorize_persisted_desktop_action
    from app.desktop.contracts import desktop_action_sha256

    action, _ = _permission_setup(tmp_db, monkeypatch)
    response = set_agent_permission("agent-one", desktop_action_sha256(action), "allowed", 1)
    grant_id = get_agent_action_grant_id("agent-one", "workflow-one", action)
    assert response["permissions"][0]["decision"] == "allowed"
    assert get_agent_action_decision("agent-one", "workflow-one", action) == "allowed"
    grant = authorize_persisted_desktop_action("workflow-one", action, grant_id)
    assert grant.expires_at is None
    assert grant.grant_kind == "agent_permission"
    authorize_desktop_action("workflow-one", action, grant)


def test_agent_permission_deny_revokes_saved_grant(tmp_db, monkeypatch):
    from app.desktop.agent_permissions import (get_agent_action_grant_id,
                                                set_agent_permission)
    from app.desktop.contracts import desktop_action_sha256
    from app.desktop.grants import authorize_persisted_desktop_action

    action, _ = _permission_setup(tmp_db, monkeypatch)
    digest = desktop_action_sha256(action)
    set_agent_permission("agent-one", digest, "allowed", 1)
    grant_id = get_agent_action_grant_id("agent-one", "workflow-one", action)
    result = set_agent_permission("agent-one", digest, "denied", 1)
    assert result["permissions"][0]["decision"] == "denied"
    assert result["permissions"][0]["grant_id"] is None
    try:
        authorize_persisted_desktop_action("workflow-one", action, grant_id)
    except ValueError as error:
        assert "revoked" in str(error)
    else:
        raise AssertionError("denied permission kept an executable grant")


def test_agent_permission_grant_is_not_a_workflow_wide_grant(tmp_db, monkeypatch):
    from app.desktop.agent_permissions import set_agent_permission
    from app.desktop.contracts import desktop_action_sha256
    from app.desktop.grants import find_authorized_desktop_grant

    action, _ = _permission_setup(tmp_db, monkeypatch)
    set_agent_permission("agent-one", desktop_action_sha256(action), "allowed", 1)
    assert find_authorized_desktop_grant("workflow-one", action) is None


def test_emergency_stop_preserves_durable_agent_permission(tmp_db, monkeypatch):
    from app.desktop.agent_permissions import set_agent_permission
    from app.desktop.broker import DesktopBroker
    from app.desktop.contracts import desktop_action_sha256
    from app.desktop.grants import is_persistent_agent_grant

    action, _ = _permission_setup(tmp_db, monkeypatch)
    set_agent_permission("agent-one", desktop_action_sha256(action), "allowed", 1)
    from app.desktop.agent_permissions import get_agent_action_grant_id
    grant_id = get_agent_action_grant_id("agent-one", "workflow-one", action)
    events = []
    monkeypatch.setattr("app.desktop.broker.get_desktop_run",
                        lambda _run_id: {"id": "run-one", "grant_id": grant_id, "status": "running"})
    monkeypatch.setattr("app.desktop.broker.append_desktop_run_event",
                        lambda *args: events.append(args))
    broker = DesktopBroker()
    assert broker.cancel("run-one") is True
    assert is_persistent_agent_grant(grant_id)
    assert events[-1][1] == "cancelled"


def test_agent_permission_api_requires_electron_authority(tmp_db, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app

    monkeypatch.setenv("PCOS_ELECTRON_AUTHORITY_TOKEN", "permission-test-token")
    client = TestClient(app)
    denied = client.get("/api/internal/electron/desktop/agents/agent-one/permissions")
    assert denied.status_code == 403


def test_agent_permission_api_lists_and_updates_under_electron_authority(tmp_db, monkeypatch):
    from fastapi.testclient import TestClient
    from app.ai.profiles import init_ai_tables
    from app.auth.local_identity import init_local_identity_tables
    from app.desktop.agent_permissions import init_agent_permission_tables
    from app.desktop.grants import init_desktop_grants
    from app.workflows.ledger import init_ledger_table
    from app.main import app
    from app.desktop.contracts import desktop_action_sha256

    action = DesktopAction(operation="launch_application", application="firefox")
    definition = {"id": "agent-one", "revision": 1,
                  "source_workflow_revision_id": "workflow-one",
                  "allowed_tools": ["desktop_control"]}
    import app.desktop.agent_permissions as permission_store
    monkeypatch.setattr(permission_store, "_agent_and_actions",
                        lambda _agent_id: (definition, [action]))
    init_local_identity_tables(); init_desktop_grants(); init_agent_permission_tables(); init_ledger_table(); init_ai_tables()
    monkeypatch.setenv("PCOS_ELECTRON_AUTHORITY_TOKEN", "permission-test-token")
    headers = {"x-pcos-electron-authority": "permission-test-token"}
    client = TestClient(app)

    listed = client.get("/api/internal/electron/desktop/agents/agent-one/permissions", headers=headers)
    assert listed.status_code == 200
    item = listed.json()["permissions"][0]
    assert item["decision"] == "not_configured"

    updated = client.put("/api/internal/electron/desktop/agents/agent-one/permissions", headers=headers,
                         json={"action_sha256": desktop_action_sha256(action),
                               "decision": "allowed", "expected_agent_revision": 1})
    assert updated.status_code == 200
    assert updated.json()["permissions"][0]["decision"] == "allowed"


def test_unrestricted_agent_session_is_revision_scoped_and_time_limited(tmp_db, monkeypatch):
    from app.desktop.agent_permissions import (get_active_agent_session_grant_id,
                                                set_agent_unrestricted_session)
    from app.desktop.grants import authorize_persisted_desktop_action

    action, _ = _permission_setup(tmp_db, monkeypatch)
    result = set_agent_unrestricted_session("agent-one", True, 1, 300)
    grant_id = get_active_agent_session_grant_id("agent-one", "workflow-one")
    grant = authorize_persisted_desktop_action("workflow-one", action, grant_id)
    assert result["unrestricted_session"]["status"] == "active"
    assert grant.access_mode == "unrestricted"
    assert grant.grant_kind == "agent_session"
    assert grant.expires_at is not None
    assert get_active_agent_session_grant_id("different-agent", "workflow-one") is None


def test_agent_session_can_be_revoked_from_agent_permissions(tmp_db, monkeypatch):
    from app.desktop.agent_permissions import (get_active_agent_session_grant_id,
                                                set_agent_unrestricted_session)

    _permission_setup(tmp_db, monkeypatch)
    set_agent_unrestricted_session("agent-one", True, 1, 300)
    result = set_agent_unrestricted_session("agent-one", False, 1, 300)
    assert result["unrestricted_session"]["status"] == "inactive"
    assert get_active_agent_session_grant_id("agent-one", "workflow-one") is None


def test_denied_action_stays_denied_during_unrestricted_agent_session(tmp_db, monkeypatch):
    from app.desktop.agent_control import request_or_execute_agent_desktop_action
    from app.desktop.agent_permissions import set_agent_permission, set_agent_unrestricted_session
    from app.desktop.contracts import desktop_action_sha256

    action, _ = _permission_setup(tmp_db, monkeypatch)
    set_agent_permission("agent-one", desktop_action_sha256(action), "denied", 1)
    set_agent_unrestricted_session("agent-one", True, 1, 300)
    result = request_or_execute_agent_desktop_action(
        "agent-one", 1, action.model_dump(exclude_none=True),
        workflow_revision_id="workflow-one")
    assert result["status"] == "not_executed"
    assert result["permission_status"] == "denied"
