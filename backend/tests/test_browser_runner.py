"""Published browser workflows run only with matching grants and independent checks."""

from datetime import datetime, timedelta, timezone
from threading import Event, Thread
from functools import partial

from app.workflows.schema import WorkflowDocument


def _document():
    return WorkflowDocument.model_validate({"schema_version": 1, "name": "Fill a form", "steps": [
        {"id": "open", "kind": "browser_action", "browser_action": {
            "operation": "navigate", "url": "https://example.com/form", "domain": "example.com",
        }, "verifier_step_id": "open_check"},
        {"id": "open_check", "kind": "verification", "depends_on": ["open"],
         "verification": {"operation": "url_matches", "expected": "https://example.com/form"}},
        {"id": "fill", "kind": "browser_action", "depends_on": ["open_check"],
         "browser_action": {"operation": "fill", "domain": "example.com",
                            "locator": "label:Name", "value": "Ada"},
         "approval_required": True, "verifier_step_id": "fill_check"},
        {"id": "fill_check", "kind": "verification", "depends_on": ["fill"],
         "verification": {"operation": "input_value_matches", "locator": "label:Name", "expected": "Ada"}},
        {"id": "click", "kind": "browser_action", "depends_on": ["fill_check"],
         "browser_action": {"operation": "click", "domain": "example.com",
                            "locator": "role:button:Save"},
         "approval_required": True, "verifier_step_id": "click_check"},
        {"id": "click_check", "kind": "verification", "depends_on": ["click"],
         "verification": {"operation": "text_visible", "expected": "Ada"}},
    ]})


def _scroll_document():
    return WorkflowDocument.model_validate({"schema_version": 1, "name": "Scroll a page", "steps": [
        {"id": "open", "kind": "browser_action", "browser_action": {
            "operation": "navigate", "url": "https://example.com/long", "domain": "example.com",
        }, "verifier_step_id": "open_check"},
        {"id": "open_check", "kind": "verification", "depends_on": ["open"],
         "verification": {"operation": "url_matches", "expected": "https://example.com/long"}},
        {"id": "scroll", "kind": "browser_action", "depends_on": ["open_check"],
         "browser_action": {"operation": "scroll", "domain": "example.com", "delta_y": 320},
         "verifier_step_id": "scroll_check"},
        {"id": "scroll_check", "kind": "verification", "depends_on": ["scroll"],
         "verification": {"operation": "scroll_position_changed", "expected": "down"}},
    ]})


def _local_task_board_document():
    from app.workflows.fixture_constants import LOCAL_TASK_BOARD_DOMAIN
    url = f"https://{LOCAL_TASK_BOARD_DOMAIN}/"
    return WorkflowDocument.model_validate({"schema_version": 1, "name": "Add a local task", "steps": [
        {"id": "open", "kind": "browser_action", "browser_action": {
            "operation": "navigate", "url": url, "domain": LOCAL_TASK_BOARD_DOMAIN,
        }, "verifier_step_id": "open_check"},
        {"id": "open_check", "kind": "verification", "depends_on": ["open"],
         "verification": {"operation": "url_matches", "expected": url}},
        {"id": "fill", "kind": "browser_action", "depends_on": ["open_check"],
         "browser_action": {"operation": "fill", "domain": LOCAL_TASK_BOARD_DOMAIN,
                            "locator": "label:Task name", "value": "Acceptance task"},
         "approval_required": True, "verifier_step_id": "fill_check"},
        {"id": "fill_check", "kind": "verification", "depends_on": ["fill"],
         "verification": {"operation": "input_value_matches", "locator": "label:Task name",
                          "expected": "Acceptance task"}},
        {"id": "click", "kind": "browser_action", "depends_on": ["fill_check"],
         "browser_action": {"operation": "click", "domain": LOCAL_TASK_BOARD_DOMAIN,
                            "locator": "role:button:Add task"},
         "approval_required": True, "verifier_step_id": "click_check"},
        {"id": "click_check", "kind": "verification", "depends_on": ["click"],
         "verification": {"operation": "text_visible", "expected": "Task added"}},
    ]})


def _fixture(url: str):
    if url == "https://example.com/form":
        return {"status": 200, "content_type": "text/html", "body": """
            <html><body><label for="name">Name</label><input id="name">
            <button onclick="document.querySelector('#out').textContent =
              document.querySelector('#name').value">Save</button><p id="out"></p></body></html>
        """}
    return None


def _scroll_fixture(url: str):
    if url == "https://example.com/long":
        return {"status": 200, "content_type": "text/html",
                "body": '<html><body style="height:3000px">Long page</body></html>'}
    return None


def _public(_host):
    return ["93.184.215.14"]


def _setup(tmp_db):
    return _setup_document(tmp_db, _document())


def _setup_document(tmp_db, document):
    from app.workflows.grants import BrowserGrant, init_browser_grants, save_browser_grant, step_sha256
    from app.workflows.runner import init_workflow_runs
    from app.workflows.store import create_draft, init_workflow_tables, publish_draft

    init_workflow_tables()
    init_browser_grants()
    init_workflow_runs()
    draft = create_draft(document, None)
    revision = publish_draft(draft["id"], draft["version"])
    grants = {}
    for step in document.steps:
        if step.kind == "browser_action":
            grant = save_browser_grant(BrowserGrant(
                revision_id=revision["id"], step_id=step.id,
                step_sha256=step_sha256(step), operation=step.browser_action.operation,
                domain=step.browser_action.domain, approved_by="local-user",
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
            ))
            grants[step.id] = grant.id
    return revision, grants


def test_published_browser_workflow_runs_and_verifies(tmp_db):
    from app.workflows.browser_adapter import BrowserSession
    from app.workflows.browser_process import BrowserProcessSession
    from app.workflows.runner import get_workflow_run, run_published_browser_workflow

    revision, grants = _setup(tmp_db)
    run = run_published_browser_workflow(revision["id"], grants,
        browser_factory=partial(BrowserProcessSession, factory=partial(
            BrowserSession, resolver=_public, response_provider=_fixture)))
    assert run["status"] == "completed"
    assert [event["step_id"] for event in run["events"] if event["type"] == "verified"] == [
        "open_check", "fill_check", "click_check",
    ]
    assert get_workflow_run(run["id"])["status"] == "completed"


def test_published_browser_scroll_workflow_runs_and_verifies(tmp_db):
    from app.workflows.browser_adapter import BrowserSession
    from app.workflows.browser_process import BrowserProcessSession
    from app.workflows.runner import run_published_browser_workflow

    revision, grants = _setup_document(tmp_db, _scroll_document())
    run = run_published_browser_workflow(revision["id"], grants,
        browser_factory=partial(BrowserProcessSession, factory=partial(
            BrowserSession, resolver=_public, response_provider=_scroll_fixture)))

    assert run["status"] == "completed"
    assert any(event["type"] == "verified" and event["step_id"] == "scroll_check"
               for event in run["events"])


def test_default_browser_runner_executes_only_bundled_local_task_board(tmp_db):
    from app.workflows.runner import run_published_browser_workflow

    revision, grants = _setup_document(tmp_db, _local_task_board_document())
    run = run_published_browser_workflow(revision["id"], grants)

    assert run["status"] == "completed", run["events"]
    assert [event["step_id"] for event in run["events"] if event["type"] == "verified"] == [
        "open_check", "fill_check", "click_check",
    ]


def test_missing_grant_stops_before_browser_launch(tmp_db):
    from app.workflows.runner import run_published_browser_workflow

    revision, grants = _setup(tmp_db)
    grants.pop("click")
    launched = []
    run = run_published_browser_workflow(revision["id"], grants,
        browser_factory=lambda domain: launched.append(domain))
    assert run["status"] == "blocked"
    assert launched == []


def test_revoked_grant_stops_before_browser_launch(tmp_db):
    from app.workflows.grants import revoke_browser_grant
    from app.workflows.runner import run_published_browser_workflow

    revision, grants = _setup(tmp_db)
    revoke_browser_grant(grants["fill"])
    launched = []
    run = run_published_browser_workflow(revision["id"], grants,
        browser_factory=lambda domain: launched.append(domain))
    assert run["status"] == "blocked"
    assert run["events"][-1]["reason"] == "invalid_grant"
    assert launched == []


def test_failed_verification_stops_before_next_write(tmp_db):
    from app.workflows.browser_adapter import BrowserSession
    from app.workflows.runner import run_published_browser_workflow

    revision, grants = _setup(tmp_db)

    def wrong_form(url):
        if url == "https://example.com/form":
            return {"status": 200, "content_type": "text/html",
                    "body": """<html><body><label for="name">Name</label>
                    <input id="name" oninput="this.value='Changed'">
                    <button>Save</button></body></html>"""}
        return None

    run = run_published_browser_workflow(revision["id"], grants,
        browser_factory=lambda domain: BrowserSession(
            domain, resolver=lambda _: ["93.184.215.14"], response_provider=wrong_form))
    assert run["status"] == "failed"
    assert run["events"][-1]["step_id"] == "fill_check"
    assert run["events"][-1]["reason"] == "verification_failed"
    assert all(event["step_id"] != "click" for event in run["events"])


def test_cancel_request_during_action_stops_remaining_steps(tmp_db):
    from app.db import memory_store
    from app.workflows.runner import (get_workflow_run, request_cancel_workflow_run,
                                      run_published_browser_workflow)

    revision, grants = _setup(tmp_db)
    started, release = Event(), Event()
    executed = []
    result = []

    class WaitingBrowser:
        def __init__(self, domain):
            self.domain = domain
            self.cancelled = Event()

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def execute(self, action, timeout_seconds):
            executed.append(action.operation)
            started.set()
            assert release.wait(5)

        def cancel(self):
            self.cancelled.set()
            release.set()
            return True

    browser_sessions = []
    def browser_factory(domain):
        session = WaitingBrowser(domain)
        browser_sessions.append(session)
        return session

    worker = Thread(target=lambda: result.append(run_published_browser_workflow(
        revision["id"], grants, browser_factory=browser_factory)))
    worker.start()
    assert started.wait(5)
    conn = memory_store.get_connection()
    try:
        run_id = conn.execute("SELECT id FROM workflow_runs WHERE revision_id = ?",
                              (revision["id"],)).fetchone()[0]
    finally:
        conn.close()
    assert request_cancel_workflow_run(run_id) is True
    from app.workflows.runner import cancel_active_browser_session
    assert cancel_active_browser_session(run_id) is True
    assert browser_sessions[0].cancelled.is_set()
    worker.join(5)
    assert not worker.is_alive()
    assert result[0]["status"] == "cancelled"
    assert executed == ["navigate"]
    assert get_workflow_run(run_id)["status"] == "cancelled"


def test_workflow_run_events_are_persisted_in_append_only_order(tmp_db):
    import json

    from app.db import memory_store
    from app.workflows.browser_adapter import BrowserSession
    from app.workflows.runner import get_workflow_run, run_published_browser_workflow

    revision, grants = _setup(tmp_db)
    run = run_published_browser_workflow(revision["id"], grants,
        browser_factory=lambda domain: BrowserSession(
            domain, resolver=lambda _: ["93.184.215.14"], response_provider=_fixture))
    conn = memory_store.get_connection()
    try:
        rows = conn.execute("""SELECT seq, event_json FROM workflow_run_events
            WHERE run_id = ? ORDER BY seq""", (run["id"],)).fetchall()
    finally:
        conn.close()
    assert [row[0] for row in rows] == sorted(row[0] for row in rows)
    assert [json.loads(row[1])["type"] for row in rows] == [event["type"] for event in run["events"]]
    assert [json.loads(row[1])["type"] for row in rows][:2] == ["pending", "running"]
    assert get_workflow_run(run["id"])["events"] == run["events"]


def test_interrupted_write_records_unknown_outcome_and_never_retries(tmp_db):
    from app.workflows.browser_process import BrowserInterrupted
    from app.workflows.runner import run_published_browser_workflow

    revision, grants = _setup(tmp_db)
    calls = []

    class InterruptedWrite:
        def __init__(self, domain):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def verify(self, check, timeout):
            return {"passed": True}

        def execute(self, action, timeout_seconds):
            calls.append(action.operation)
            if action.operation == "fill":
                raise BrowserInterrupted("cancelled after dispatch")

    run = run_published_browser_workflow(revision["id"], grants, browser_factory=InterruptedWrite)
    assert run["status"] == "unknown_outcome"
    assert calls == ["navigate", "fill"]
    assert run["events"][-2]["type"] == "action_started"
    assert run["events"][-1]["reason"] == "user_requested"
