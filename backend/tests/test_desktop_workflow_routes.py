"""Exercise the trusted workflow boundary without touching the real desktop."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI, BackgroundTasks
from fastapi.testclient import TestClient

from app.desktop import routes
from app.desktop.contracts import DesktopAction, DesktopGrant, desktop_action_sha256
from app.desktop.grants import save_desktop_grant, authorize_persisted_desktop_action
from app.workflows.schema import WorkflowDocument
from app.workflows.store import create_draft, publish_draft
from app.workflows.runner import get_workflow_run


@pytest.fixture
def setup(tmp_db, monkeypatch):
    from app.db.memory_store import init_db
    init_db()
    monkeypatch.setenv("PCOS_ELECTRON_AUTHORITY_TOKEN", "test-authority")
    action = DesktopAction(operation="launch_application", application="firefox")
    document = WorkflowDocument.model_validate({"schema_version": 1, "name": "Firefox", "steps": [
        {"id": "launch", "kind": "desktop_action", "approval_required": True,
         "desktop_action": action.model_dump(), "verifier_step_id": "check"},
        {"id": "check", "kind": "desktop_verification", "depends_on": ["launch"],
         "desktop_verification": {"operation": "application_process_present", "application": "firefox"}},
    ]})
    draft = create_draft(document, None)
    revision = publish_draft(draft["id"], 1)
    app = FastAPI()
    app.include_router(routes.router)
    return TestClient(app), revision, action


def grant(revision, action):
    return save_desktop_grant(DesktopGrant(
        workflow_revision_id=revision["id"], approved_by="test-owner",
        capabilities=["launch_application"], allowed_applications=["firefox"],
        action_sha256=desktop_action_sha256(action),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    ))


PREFIX = "/api/internal/electron/desktop/workflow-runs"
HEADERS = {"x-pcos-electron-authority": "test-authority"}


def test_workflow_routes_require_electron_authority(setup):
    client, revision, _ = setup
    assert client.post(PREFIX, json={"revision_id": revision["id"]}).status_code == 403
    assert client.get(PREFIX + "/unknown").status_code == 403
    assert client.post(PREFIX + "/unknown/emergency-stop").status_code == 403
    assert client.post("/api/internal/electron/desktop/emergency-stop-all").status_code == 403


def test_global_emergency_stop_cancels_runs_and_preserves_owner_policy(setup):
    from app.ai.profiles import init_ai_tables
    from app.ai.runs import (create_agent_run, get_agent_run,
                             set_agent_active_desktop_run, set_agent_child_workflow)
    from app.desktop.grants import init_desktop_grants, save_desktop_grant
    from app.desktop.runs import create_desktop_run, append_desktop_run_event, get_desktop_run, init_desktop_runs
    from app.workflows.ledger import init_ledger_table, list_events
    from app.workflows.runner import get_workflow_run, init_workflow_runs, prepare_workflow_run

    client, revision, action = setup
    init_ai_tables(); init_desktop_grants(); init_desktop_runs(); init_workflow_runs(); init_ledger_table()
    agent = create_agent_run("agent-global-stop", {}, "do the task")
    workflow = prepare_workflow_run(revision["id"])
    set_agent_child_workflow(agent["run_id"], workflow["id"])
    temporary = grant(revision, action)
    persistent = save_desktop_grant(DesktopGrant(
        workflow_revision_id=revision["id"], approved_by="test-owner",
        capabilities=["launch_application"], allowed_applications=["firefox"],
        action_sha256=desktop_action_sha256(action), expires_at=None,
        grant_kind="agent_permission",
    ))
    desktop = create_desktop_run(revision["id"], temporary.id, "launch_application")
    set_agent_active_desktop_run(agent["run_id"], desktop["id"])
    append_desktop_run_event(desktop["id"], "started", {"application": "firefox"})

    class ActiveBrowser:
        cancelled = False
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def cancel(self): self.cancelled = True; return True
    active_browser = ActiveBrowser()
    from app.workflows.runner import _registered_browser_session
    with _registered_browser_session(workflow["id"], lambda _domain: active_browser, "example.com"):
        response = client.post("/api/internal/electron/desktop/emergency-stop-all", headers=HEADERS)
        assert active_browser.cancelled is True
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "stop_requested"
    assert result["counts"]["agents"] == 1
    assert result["counts"]["workflows"] == 1
    assert result["counts"]["desktop_runs"] == 1
    assert result["counts"]["grants_revoked"] == 1
    assert get_agent_run(agent["run_id"])["cancel_requested"] is True
    assert get_agent_run(agent["run_id"])["status"] == "running"
    assert get_workflow_run(workflow["id"])["status"] == "cancelled"
    assert get_desktop_run(desktop["id"])["status"] == "cancelled"
    from app.desktop.grants import authorize_persisted_desktop_action
    authorize_persisted_desktop_action(revision["id"], action, persistent.id)
    with pytest.raises(ValueError, match="revoked"):
        authorize_persisted_desktop_action(revision["id"], action, temporary.id)
    assert list_events("run", result["stop_id"])[0]["payload"]["operation"] == "emergency_stop_all"


def test_global_emergency_stop_waits_for_inflight_desktop_launch(setup, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from app.ai.profiles import init_ai_tables
    from app.desktop.broker import DesktopBroker
    from app.desktop.grants import init_desktop_grants
    from app.desktop.runs import get_desktop_run, init_desktop_runs
    from app.workflows.ledger import init_ledger_table
    from app.workflows.runner import init_workflow_runs

    client, revision, action = setup
    init_ai_tables(); init_desktop_grants(); init_desktop_runs()
    init_workflow_runs(); init_ledger_table()
    action_grant = grant(revision, action)
    launch_entered = Event()
    release_launch = Event()

    class Process:
        terminated = False
        def poll(self): return None
        def terminate(self): self.terminated = True
        def wait(self, timeout): return 0

    process = Process()
    def launcher(_argv):
        launch_entered.set()
        assert release_launch.wait(3), "test did not release the launcher"
        return process

    broker = DesktopBroker(launcher=launcher)
    monkeypatch.setattr(routes, "desktop_broker", broker)

    with ThreadPoolExecutor(max_workers=2) as pool:
        executing = pool.submit(broker.execute, revision["id"], action, action_grant.id)
        assert launch_entered.wait(2)
        stopping = pool.submit(
            client.post, "/api/internal/electron/desktop/emergency-stop-all", headers=HEADERS)
        release_launch.set()
        desktop_result = executing.result(timeout=3)
        stop_response = stopping.result(timeout=5)

    assert stop_response.status_code == 200
    assert stop_response.json()["counts"]["desktop_runs"] == 1
    assert process.terminated is True
    assert get_desktop_run(desktop_result["run_id"])["status"] == "cancelled"


def test_missing_grant_refuses_dispatch(setup):
    client, revision, _ = setup
    response = client.post(PREFIX, json={"revision_id": revision["id"]}, headers=HEADERS)
    assert response.status_code == 409
    assert "approval is missing" in response.json()["detail"]


def test_approved_revision_runs_and_independently_verifies(setup, monkeypatch):
    from app.desktop.broker import DesktopBroker
    client, revision, action = setup
    grant(revision, action)
    calls = []
    monkeypatch.setattr(routes, "desktop_broker", DesktopBroker(
        launcher=lambda argv: calls.append(argv),
        application_verifier=lambda app: {"passed": True},
    ))
    response = client.post(PREFIX, json={"revision_id": revision["id"]}, headers=HEADERS)
    assert response.status_code == 202
    run = client.get(PREFIX + "/" + response.json()["id"], headers=HEADERS).json()
    assert run["status"] == "completed"
    assert calls
    assert any(e["type"] == "verified" for e in run["events"])
    # Stopping a finished run may revoke its grant but must preserve verified history.
    assert client.post(PREFIX + "/" + run["id"] + "/emergency-stop", headers=HEADERS).status_code == 200


@pytest.mark.asyncio
async def test_stop_before_dispatch_revokes_original_grant_and_prevents_launch(setup, monkeypatch):
    client, revision, action = setup
    original = grant(revision, action)
    background = BackgroundTasks()
    run = routes.start_typed_workflow(
        routes.TypedWorkflowRunInput(revision_id=revision["id"]), background, "test-authority")
    replacement = grant(revision, action)
    response = client.post(PREFIX + "/" + run["id"] + "/emergency-stop", headers=HEADERS)
    assert response.status_code == 200
    with pytest.raises(ValueError, match="revoked"):
        authorize_persisted_desktop_action(revision["id"], action, original.id)
    assert authorize_persisted_desktop_action(revision["id"], action, replacement.id)
    await background()
    saved = get_workflow_run(run["id"])
    assert saved["status"] == "cancelled"
    assert not any(e["type"] == "action_started" for e in saved["events"])
