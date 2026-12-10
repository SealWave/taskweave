def test_agent_runtime_stop_is_durable_and_terminal_stop_is_not_recorded(tmp_db):
    from app.ai.profiles import init_ai_tables
    from app.ai.runs import (create_agent_run, finish_agent_run, get_agent_run,
                             list_active_agent_runs, request_cancel_agent_run)
    from app.workflows.ledger import init_ledger_table, list_events

    init_ai_tables()
    init_ledger_table()
    created = create_agent_run("agent-1", {"agent": {"revision": 1}}, "open Firefox")
    stopped = request_cancel_agent_run(created["run_id"])
    assert stopped["cancel_requested"] is True
    assert stopped["status"] == "cancelled"
    finish_agent_run(created["run_id"], "cancelled")
    request_cancel_agent_run(created["run_id"])
    decisions = [event for event in list_events("run", created["run_id"])
                 if event["event_type"] == "decision" and "operation" in event["payload"]]
    assert [event["payload"]["operation"] for event in decisions] == ["stop_requested"]

    verified = create_agent_run("agent-verified", {}, "open Firefox")
    finish_agent_run(verified["run_id"], "verified", result={"opened": True})
    assert get_agent_run(verified["run_id"])["status"] == "verified"
    assert verified["run_id"] not in {run["run_id"] for run in list_active_agent_runs()}
    assert request_cancel_agent_run(verified["run_id"])["cancel_requested"] is False


def test_stop_wins_if_requested_before_worker_terminal_write(tmp_db):
    """A late successful worker write cannot replace a Stop committed first."""
    from app.ai.profiles import init_ai_tables
    from app.ai.runs import (add_agent_event, claim_agent_run, create_agent_run,
                             finish_agent_run, get_agent_run, request_cancel_agent_run)
    from app.workflows.ledger import init_ledger_table

    init_ai_tables()
    init_ledger_table()
    run = create_agent_run("agent-stop-race", {}, "do task")
    assert claim_agent_run(run["run_id"]) is True

    stopped = request_cancel_agent_run(run["run_id"])
    assert stopped["status"] == "running"
    assert stopped["cancel_requested"] is True

    finished = finish_agent_run(run["run_id"], "completed", result={"done": True})
    assert finished["status"] == "cancelled"
    assert finished["result"] == {"done": True}

    # A stale streaming callback after terminalization cannot change the status.
    add_agent_event(run["run_id"], {"event": "late_progress"})
    final = get_agent_run(run["run_id"])
    assert final["status"] == "cancelled"
    assert not any(event.get("event") == "late_progress" for event in final["events"])


def test_agent_stop_endpoint_cancels_linked_workflow_and_active_desktop_child(tmp_db, monkeypatch):
    from fastapi.testclient import TestClient
    from app.ai.profiles import init_ai_tables
    from app.ai.runs import (create_agent_run, set_agent_active_desktop_run,
                             set_agent_child_workflow)
    from app.auth.local_identity import init_local_identity_tables
    from app.desktop.approvals import init_desktop_approval_tables
    from app.desktop.grants import init_desktop_grants
    from app.desktop.runs import init_desktop_runs
    from app.main import app
    from app.workflows.approvals import init_approval_tables
    from app.workflows.conversations import init_conversations_table
    from app.workflows.ledger import init_ledger_table
    from app.workflows.runner import init_workflow_runs
    from app.workflows.store import init_workflow_tables

    init_ai_tables(); init_local_identity_tables(); init_desktop_approval_tables()
    init_desktop_grants(); init_desktop_runs(); init_approval_tables()
    init_conversations_table(); init_ledger_table(); init_workflow_tables(); init_workflow_runs()
    run = create_agent_run("agent-1", {}, "start")
    conn = __import__("app.db.memory_store", fromlist=["get_connection"]).get_connection()
    conn.execute("INSERT INTO workflow_runs (id, revision_id, status, run_json, created_at, updated_at, cancel_requested, worker_claimed) VALUES (?, ?, 'running', ?, 'now', 'now', 0, 1)",
                 ("child-workflow", "revision", '{"id":"child-workflow","events":[]}'))
    conn.execute("INSERT INTO workflow_run_events (run_id, event_json) VALUES (?, ?)",
                 ("child-workflow", '{"type":"action_executed","child_run_id":"desktop-child"}'))
    conn.commit(); conn.close()
    set_agent_child_workflow(run["run_id"], "child-workflow")
    set_agent_active_desktop_run(run["run_id"], "desktop-active")
    from app.desktop.routes import desktop_broker
    called = []
    monkeypatch.setattr(desktop_broker, "cancel", lambda child_id: called.append(child_id) or True)
    import app.desktop.runs as desktop_runs
    monkeypatch.setattr(desktop_runs, "get_desktop_run", lambda desktop_id: {
        "id": desktop_id, "status": "running"} if desktop_id == "desktop-active" else None)

    response = TestClient(app).post(f"/api/agent_runtime_runs/{run['run_id']}/stop")

    assert response.status_code == 200
    assert response.json()["cancel_requested"] is True
    assert called == ["desktop-child", "desktop-active"]
    from app.workflows.runner import get_workflow_run
    assert get_workflow_run("child-workflow")["cancel_requested"] is True


def test_linked_agent_verifies_only_exact_published_firefox_goal(tmp_db, monkeypatch):
    from types import SimpleNamespace
    from app.ai.profiles import init_ai_tables
    from app.ai.runs import create_agent_run, get_agent_run
    from app.ai.routes import _run_defined_agent_background
    from app.workflows.ledger import init_ledger_table
    init_ai_tables(); init_ledger_table()
    from app.desktop.contracts import DesktopAction, desktop_action_sha256
    expected_action_hash = desktop_action_sha256(
        DesktopAction(operation="launch_application", application="firefox"))
    calls = {"action_status": "executed", "workflow_has_verifier": True}
    import app.workflows.store as workflow_store
    def get_revision(revision):
        action = {"id": "desktop_1", "kind": "desktop_action", "approval_required": True,
                  "desktop_action": {"operation": "launch_application", "application": "firefox"}}
        steps = [action]
        if calls["workflow_has_verifier"]:
            action["verifier_step_id"] = "verify_1"
            steps.append({"id": "verify_1", "kind": "desktop_verification", "depends_on": ["desktop_1"],
                          "desktop_verification": {
                              "operation": "application_process_present", "application": "firefox"}})
        return {"id": revision, "document": {
            "schema_version": 1, "name": "Launch Firefox",
            "provenance": {"pipeline_id": "pipe-1"}, "steps": steps}}
    monkeypatch.setattr(workflow_store, "get_revision", get_revision)

    def build_tool(agent_id, agent_revision, approval_timeout_seconds, cancel_check,
                   action_policy, workflow_revision_id, on_desktop_run,
                   parent_agent_run_id=None, workflow_sequence=None):
        calls["tool_binding"] = (agent_id, agent_revision, workflow_revision_id)
        calls["action_policy"] = action_policy
        calls["run_tracker"] = on_desktop_run
        calls["parent_agent_run_id"] = parent_agent_run_id
        def execute(payload):
            action = DesktopAction.model_validate(payload)
            if not action_policy(action):
                return {"allowed": False}
            workflow_sequence.authorize(action)
            result = {"status": calls["action_status"]}
            if calls["action_status"] == "verified":
                result["verification"] = {"verification": {"passed": True}}
            workflow_sequence.record(action, result)
            return {"allowed": True}
        return SimpleNamespace(execute=execute)

    import app.desktop.agent_control as agent_control
    monkeypatch.setattr(agent_control, "desktop_control_tool", build_tool)

    class FakeAgent:
        def __init__(self, name, prompt, tools, **kwargs):
            calls["system_prompt"] = prompt
            calls["tools"] = tools
            self.model_call_count = 1
            self.tool_call_counts = {"desktop_control": 1}
            result = {"status": calls["action_status"], "action_sha256": expected_action_hash}
            if calls["action_status"] == "verified":
                result["verification"] = {"verification": {"passed": True}}
            self.desktop_action_results = [result]

        def run(self, prompt):
            calls["user_prompt"] = prompt
            assert self.tools[0].execute({
                "operation": "launch_application", "application": "firefox"})["allowed"]
            assert not self.tools[0].execute({
                "operation": "keyboard_type", "text": "unpublished action"})["allowed"]
            return {"ok": True}

    # Capture the constructed tool in the fake agent as a real BaseAgent would.
    original_init = FakeAgent.__init__
    def init(self, name, prompt, tools, **kwargs):
        original_init(self, name, prompt, tools, **kwargs)
        self.tools = tools

    FakeAgent.__init__ = init
    import app.agents.base_agent as base_agent
    monkeypatch.setattr(base_agent, "BaseAgent", FakeAgent)
    definition = SimpleNamespace(name="agent", source_workflow_revision_id="rev-1", id="agent-1", revision=1,
                                 source_pipeline_id="pipe-1", allowed_tools=["desktop_control"],
                                 system_prompt="Use the published Firefox action only.",
                                 max_duration_seconds=20, max_iterations=4, temperature=0.1,
                                 model_profile_id="profile-1", max_model_calls=5, output_schema=None)
    run = create_agent_run("agent-1", {}, "execute")

    _run_defined_agent_background(run["run_id"], definition, SimpleNamespace(context_length=8192),
                                  "execute", {})

    stored = get_agent_run(run["run_id"])
    assert calls["tool_binding"] == ("agent-1", 1, "rev-1")
    assert calls["parent_agent_run_id"] == run["run_id"]
    assert calls["user_prompt"] == "execute"
    assert stored["status"] == "failed"
    assert stored["desktop_actions"] == [{"status": "executed", "action_sha256": expected_action_hash}]

    # The exact published workflow criterion can verify the run when the
    # matching action carries independent passing evidence.
    calls["action_status"] = "verified"
    verified_action_run = create_agent_run("agent-1", {}, "execute")
    _run_defined_agent_background(verified_action_run["run_id"], definition,
                                  SimpleNamespace(context_length=8192), "execute", {})
    stored_verified_action = get_agent_run(verified_action_run["run_id"])
    assert stored_verified_action["status"] == "verified"
    assert stored_verified_action["desktop_actions"][0]["action_sha256"] == expected_action_hash

    # An action's own passing check cannot substitute for a missing published goal verifier.
    calls["workflow_has_verifier"] = False
    unbound_verifier_run = create_agent_run("agent-1", {}, "execute")
    _run_defined_agent_background(unbound_verifier_run["run_id"], definition,
                                  SimpleNamespace(context_length=8192), "execute", {})
    assert get_agent_run(unbound_verifier_run["run_id"])["status"] == "failed"


def test_published_scroll_goal_uses_exact_screenshot_sequence_and_screen_evidence():
    import base64
    import json
    from io import BytesIO
    from types import SimpleNamespace
    from PIL import Image, ImageDraw
    from app.desktop.contracts import DesktopAction, desktop_action_sha256
    from app.ai.routes import _published_desktop_goal_verifier, _verify_published_desktop_goal

    def png(image):
        output = BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()

    before = Image.new("RGB", (320, 240), "#f8f8f8")
    draw = ImageDraw.Draw(before)
    draw.rectangle((0, 0, 319, 19), fill="#333333")
    for y in range(32, 240, 24):
        draw.rectangle((20, y, 280, y + 10), fill=(y % 255, (y * 3) % 255, (y * 7) % 255))
    after = Image.new("RGB", before.size, "#f8f8f8")
    after.paste(before.crop((0, 40, 320, 240)), (0, 20))
    after.paste(before.crop((0, 0, 320, 20)), (0, 0))
    before_png, after_png = png(before), png(after)

    before_action = DesktopAction(operation="take_screenshot")
    scroll_action = DesktopAction(operation="mouse_scroll", x_ratio=0.5, y_ratio=0.5, delta_y=120)
    geometry_action = {
        "schema_version": 1, "coordinate_space": "monitor_pixels",
        "pixel_ratio": 1.0, "width": 320, "height": 240,
    }
    revision = {"document": {
        "provenance": {"pipeline_id": "pipe-scroll", "task_node_id": "task-scroll",
                       "capture_screen_geometry": json.dumps(geometry_action)},
        "steps": [
            {"id": "before", "kind": "desktop_action", "approval_required": True,
             "desktop_action": {"operation": "take_screenshot"}},
            {"id": "geometry", "kind": "desktop_verification", "depends_on": ["before"],
             "desktop_verification": {"operation": "screen_geometry_matches",
                                      "screenshot_step_id": "before", "expected_width": 320,
                                      "expected_height": 240}},
            {"id": "scroll", "kind": "desktop_action", "approval_required": True,
             "depends_on": ["geometry"], "verifier_step_id": "direction",
             "desktop_action": {"operation": "mouse_scroll", "x_ratio": 0.5,
                                "y_ratio": 0.5, "delta_y": 120.0}},
            {"id": "after", "kind": "desktop_action", "approval_required": True,
             "depends_on": ["scroll"], "desktop_action": {"operation": "take_screenshot"}},
            {"id": "direction", "kind": "desktop_verification", "depends_on": ["scroll", "after"],
             "desktop_verification": {"operation": "screen_scrolled", "direction": "down",
                                      "before_screenshot_step_id": "before",
                                      "after_screenshot_step_id": "after"}},
        ],
    }}
    assert DesktopAction.model_validate(revision["document"]["steps"][2]["desktop_action"]).delta_y == 120.0
    definition = SimpleNamespace(source_pipeline_id="pipe-scroll", source_task_node_id="task-scroll")
    encode = lambda image: "data:image/png;base64," + base64.b64encode(image).decode("ascii")
    actions = [
        {"action_sha256": desktop_action_sha256(before_action), "status": "executed",
         "_agent_image_data_url": encode(before_png)},
        {"action_sha256": desktop_action_sha256(scroll_action), "status": "executed"},
        {"action_sha256": desktop_action_sha256(before_action), "status": "executed",
         "_agent_image_data_url": encode(after_png)},
    ]

    policy = _published_desktop_goal_verifier(definition, revision)
    assert policy is not None
    verified = _verify_published_desktop_goal(definition, revision, actions)

    assert verified["passed"] is True
    assert verified["operation"] == "screen_scrolled"
    assert verified["screen_geometry"]["passed"] is True
    assert verified["scroll_evidence"]["passed"] is True
    assert "_agent_image_data_url" not in json.dumps(verified)

    actions[1]["action_sha256"] = "wrong-action"
    rejected = _verify_published_desktop_goal(definition, revision, actions)
    assert rejected == {"passed": False, "operation": "screen_scrolled",
                        "reason": "action_sequence_mismatch"}
    actions[1]["action_sha256"] = desktop_action_sha256(scroll_action)

    after_second = Image.new("RGB", before.size, "#f8f8f8")
    after_second.paste(before.crop((0, 80, 320, 240)), (0, 20))
    after_second.paste(before.crop((0, 0, 320, 20)), (0, 0))
    from app.models.pipeline import (CaptureScreenGeometry, CaptureWindowGeometry,
                                     Pipeline, PipelineStep, PipelineSubtask)
    from app.workflows.compiler import compile_pipeline_to_document
    multi_pipeline = Pipeline(
        id="pipe-scroll", main_task="Scroll down twice", status="ready",
        screen_geometry=CaptureScreenGeometry(width=320, height=240),
        subtasks=[PipelineSubtask(id="task-scroll", name="Scroll down twice", steps=[
            PipelineStep(action_type="scroll", mouse_x=160, mouse_y=120, scroll_dy=120,
                         target_window_title="Fixture",
                         target_window_geometry=CaptureWindowGeometry(
                             title="Fixture", width=320, height=240)),
            PipelineStep(action_type="scroll", mouse_x=160, mouse_y=120, scroll_dy=120,
                         target_window_title="Fixture",
                         target_window_geometry=CaptureWindowGeometry(
                             title="Fixture", width=320, height=240)),
        ])],
    )
    multi_document = compile_pipeline_to_document(multi_pipeline, task_node_id="task-scroll")
    multi_revision = {"document": multi_document.model_dump(mode="json")}
    multi_scroll_actions = [step.desktop_action for step in multi_document.steps
                            if step.desktop_action and step.desktop_action.operation == "mouse_scroll"]
    multi_scroll_steps = [step for step in multi_document.steps
                          if step.desktop_action
                          and step.desktop_action.operation == "mouse_scroll"]
    screenshot_images = {
        "scroll_before_1001_1": before_png,
        "scroll_after_1001_1": after_png,
        "scroll_before_1002_1": after_png,
        "scroll_after_1002_1": png(after_second),
    }
    multi_action_steps = [step for step in multi_document.steps if step.desktop_action]
    multi_actions = []
    for step in multi_action_steps:
        evidence = {"action_sha256": desktop_action_sha256(step.desktop_action),
                    "status": "executed"}
        if step.desktop_action.operation == "take_screenshot":
            evidence["_agent_image_data_url"] = encode(screenshot_images[step.id])
        multi_actions.append(evidence)
    multi_policy = _published_desktop_goal_verifier(definition, multi_revision)
    assert multi_policy is not None and len(multi_policy["scroll_checks"]) == 2
    multi_verified = _verify_published_desktop_goal(definition, multi_revision, multi_actions)
    assert multi_verified["passed"] is True, multi_verified
    assert [item["passed"] for item in multi_verified["scroll_checks"]] == [True, True]
    assert "_agent_image_data_url" not in json.dumps(multi_verified)
    unchanged_second_scroll = [dict(item) for item in multi_actions]
    unchanged_second_scroll[-1]["_agent_image_data_url"] = encode(after_png)
    rejected_multi = _verify_published_desktop_goal(
        definition, multi_revision, unchanged_second_scroll)
    assert rejected_multi["passed"] is False
    assert [item["passed"] for item in rejected_multi["scroll_checks"]] == [True, False]
    second_scroll_index = next(index for index, step in enumerate(multi_action_steps)
                               if step.id == multi_scroll_steps[1].id)
    multi_actions[second_scroll_index]["action_sha256"] = "wrong-action"
    assert _verify_published_desktop_goal(definition, multi_revision, multi_actions)["reason"] == "action_sequence_mismatch"


def test_published_drag_goal_requires_matching_actions_geometry_and_visible_change():
    import base64
    import json
    from io import BytesIO
    from types import SimpleNamespace
    from PIL import Image
    from app.desktop.contracts import DesktopAction, desktop_action_sha256
    from app.ai.routes import _published_desktop_goal_verifier, _verify_published_desktop_goal
    from app.models.pipeline import (CaptureScreenGeometry, CaptureWindowGeometry,
                                     Pipeline, PipelineStep, PipelineSubtask)
    from app.workflows.compiler import compile_pipeline_to_document

    before = Image.new("RGB", (320, 240), "#eeeeee")
    after = Image.new("RGB", (320, 240), "#222222")
    def encode(image):
        output = BytesIO(); image.save(output, format="PNG")
        return "data:image/png;base64," + base64.b64encode(output.getvalue()).decode("ascii")

    pipeline = Pipeline(id="pipe-drag", main_task="Drag window", status="ready",
                        screen_geometry=CaptureScreenGeometry(width=320, height=240),
                        subtasks=[PipelineSubtask(id="task-drag", name="Drag window", steps=[
                            PipelineStep(action_type="drag", mouse_x=30, mouse_y=40,
                                         mouse_end_x=280, mouse_end_y=200,
                                         mouse_button="left", duration_ms=400,
                                         target_window_title="Fixture",
                                         target_window_geometry=CaptureWindowGeometry(
                                             title="Fixture", width=320, height=240)),
                        ])])
    document = compile_pipeline_to_document(pipeline, task_node_id="task-drag")
    revision = {"document": document.model_dump(mode="json")}
    definition = SimpleNamespace(source_pipeline_id="pipe-drag", source_task_node_id="task-drag")
    typed_actions = [step.desktop_action for step in document.steps if step.desktop_action]
    drag_action = next(action for action in typed_actions if action.operation == "mouse_drag")
    actions = [
        {"action_sha256": desktop_action_sha256(typed_actions[0]), "status": "executed",
         "_agent_image_data_url": encode(before)},
        {"action_sha256": desktop_action_sha256(drag_action), "status": "executed"},
        {"action_sha256": desktop_action_sha256(typed_actions[-1]), "status": "executed",
         "_agent_image_data_url": encode(after)},
    ]

    policy = _published_desktop_goal_verifier(definition, revision)
    assert policy is not None and policy["kind"] == "screen_dragged"
    result = _verify_published_desktop_goal(definition, revision, actions)
    assert result["passed"] is True
    assert result["drag_checks"][0]["screen_geometry"]["passed"] is True
    assert result["drag_checks"][0]["screen_change_evidence"]["passed"] is True
    assert "_agent_image_data_url" not in json.dumps(result)

    actions[1]["action_sha256"] = "wrong-action"
    assert _verify_published_desktop_goal(definition, revision, actions)["reason"] == "action_sequence_mismatch"


def test_desktop_agent_cannot_report_success_without_calling_desktop_tool(tmp_db, monkeypatch):
    from types import SimpleNamespace
    from app.ai.profiles import init_ai_tables
    from app.ai.runs import create_agent_run, get_agent_run
    from app.ai.routes import _run_defined_agent_background
    from app.workflows.ledger import init_ledger_table

    init_ai_tables(); init_ledger_table()
    import app.workflows.store as workflow_store
    monkeypatch.setattr(workflow_store, "get_revision", lambda _revision: {
        "document": {"schema_version": 1, "name": "Launch Firefox", "steps": [
            {"id": "launch", "kind": "desktop_action", "approval_required": True,
             "verifier_step_id": "check", "desktop_action": {
                 "operation": "launch_application", "application": "firefox"}},
            {"id": "check", "kind": "desktop_verification", "depends_on": ["launch"],
             "desktop_verification": {"operation": "application_process_present", "application": "firefox"}},
        ]},
    })

    class NoActionAgent:
        model_call_count = 1
        tool_call_counts = {}
        desktop_action_results = []

        def __init__(self, *_args, **_kwargs): pass
        def run(self, _prompt): return {"opened": True}

    import app.agents.base_agent as base_agent
    monkeypatch.setattr(base_agent, "BaseAgent", NoActionAgent)
    import app.desktop.agent_control as agent_control
    monkeypatch.setattr(agent_control, "desktop_control_tool", lambda *_args, **_kwargs: object())

    definition = SimpleNamespace(
        id="agent-no-action", revision=1, name="No action", system_prompt="Launch Firefox",
        source_pipeline_id="pipeline-1", source_workflow_revision_id="revision-1",
        allowed_tools=["desktop_control"], max_duration_seconds=20, max_iterations=2,
        temperature=0.1, model_profile_id="profile-1", max_model_calls=3, output_schema=None,
    )
    run = create_agent_run(definition.id, {}, "Launch Firefox")
    _run_defined_agent_background(run["run_id"], definition,
                                  SimpleNamespace(context_length=None), "Launch Firefox", {})

    stored = get_agent_run(run["run_id"])
    assert stored["status"] == "failed"
    assert "no desktop action was performed" in stored["error"]


def test_desktop_agent_rejects_nested_tool_call_as_final_result(tmp_db, monkeypatch):
    from types import SimpleNamespace
    from app.ai.profiles import init_ai_tables
    from app.ai.runs import create_agent_run, get_agent_run
    from app.ai.routes import _run_defined_agent_background
    from app.workflows.ledger import init_ledger_table

    init_ai_tables(); init_ledger_table()
    import app.workflows.store as workflow_store
    monkeypatch.setattr(workflow_store, "get_revision", lambda _revision: {
        "document": {"schema_version": 1, "name": "Launch Firefox", "steps": [
            {"id": "launch", "kind": "desktop_action", "approval_required": True,
             "verifier_step_id": "check", "desktop_action": {
                 "operation": "launch_application", "application": "firefox"}},
            {"id": "check", "kind": "desktop_verification", "depends_on": ["launch"],
             "desktop_verification": {"operation": "application_process_present", "application": "firefox"}},
        ]},
    })

    class InvalidFinalAgent:
        model_call_count = 2
        tool_call_counts = {"desktop_control": 1}
        desktop_action_results = [{"status": "verified", "execution": {"run_id": "verified-run"}}]
        def __init__(self, *_args, **_kwargs): pass
        def run(self, _prompt):
            return {"tool_call": {"name": "desktop_control", "args": {
                "operation": "launch_application", "application": "firefox"}}}

    import app.agents.base_agent as base_agent
    monkeypatch.setattr(base_agent, "BaseAgent", InvalidFinalAgent)
    import app.desktop.agent_control as agent_control
    monkeypatch.setattr(agent_control, "desktop_control_tool", lambda *_args, **_kwargs: object())
    definition = SimpleNamespace(
        id="agent-bad-final", revision=1, name="Bad final", system_prompt="Launch Firefox",
        source_pipeline_id="pipeline-1", source_workflow_revision_id="revision-1",
        allowed_tools=["desktop_control"], max_duration_seconds=20, max_iterations=2,
        temperature=0.1, model_profile_id="profile-1", max_model_calls=3, output_schema=None,
    )
    run = create_agent_run(definition.id, {}, "Launch Firefox")

    _run_defined_agent_background(run["run_id"], definition,
                                  SimpleNamespace(context_length=None), "Launch Firefox", {})

    stored = get_agent_run(run["run_id"])
    assert stored["status"] == "failed"
    assert "tool-call request as its final result" in stored["error"]
    assert stored["desktop_actions"][0]["status"] == "verified"


def test_expired_agent_desktop_run_recovers_as_unknown_outcome(tmp_db):
    from app.ai.profiles import init_ai_tables
    from app.ai.runs import (claim_agent_run, create_agent_run, get_agent_run,
                             recover_expired_agent_runs)
    from app.workflows.ledger import init_ledger_table

    init_ai_tables(); init_ledger_table()
    run = create_agent_run("agent-desktop", {}, "Launch Firefox", ["desktop_control"])
    assert claim_agent_run(run["run_id"])
    conn = __import__("app.db.memory_store", fromlist=["get_connection"]).get_connection()
    conn.execute("UPDATE agent_runtime_runs SET lease_expires_at = ? WHERE id = ?",
                 ("2026-10-28T00:00:01+00:00", run["run_id"]))
    conn.commit(); conn.close()

    assert recover_expired_agent_runs("2026-10-28T00:00:02+00:00") == [run["run_id"]]
    recovered = get_agent_run(run["run_id"])
    assert recovered["status"] == "unknown_outcome"
    assert recovered["lease_expires_at"] is None
    assert recovered["events"][-1]["reason"] == "worker_lease_expired"
    assert recover_expired_agent_runs("2026-10-28T00:00:03+00:00") == []


def test_expired_non_desktop_agent_run_recovers_as_failed(tmp_db):
    from app.ai.profiles import init_ai_tables
    from app.ai.runs import (claim_agent_run, create_agent_run, get_agent_run,
                             recover_expired_agent_runs)

    init_ai_tables()
    from app.workflows.ledger import init_ledger_table
    init_ledger_table()
    run = create_agent_run("agent-model-only", {}, "Summarize")
    assert claim_agent_run(run["run_id"])
    conn = __import__("app.db.memory_store", fromlist=["get_connection"]).get_connection()
    conn.execute("UPDATE agent_runtime_runs SET lease_expires_at = ? WHERE id = ?",
                 ("2026-10-28T00:00:01+00:00", run["run_id"]))
    conn.commit(); conn.close()

    assert recover_expired_agent_runs("2026-10-28T00:00:02+00:00") == [run["run_id"]]
    assert get_agent_run(run["run_id"])["status"] == "failed"


def test_agent_run_progress_renews_lease_and_terminal_state_clears_it(tmp_db):
    from app.ai.profiles import init_ai_tables
    from app.ai.runs import (add_agent_event, claim_agent_run, create_agent_run,
                             finish_agent_run, get_agent_run)

    init_ai_tables()
    from app.workflows.ledger import init_ledger_table
    init_ledger_table()
    run = create_agent_run("agent-lease", {}, "Summarize")
    assert claim_agent_run(run["run_id"])
    before = get_agent_run(run["run_id"])["lease_expires_at"]
    add_agent_event(run["run_id"], {"event": "progress"})
    assert get_agent_run(run["run_id"])["lease_expires_at"] >= before
    finish_agent_run(run["run_id"], "completed", result={"ok": True})
    assert get_agent_run(run["run_id"])["lease_expires_at"] is None


def test_agent_permission_events_are_visible_in_run_and_audit_timeline(tmp_db):
    from app.ai.profiles import init_ai_tables
    from app.ai.runs import create_agent_run, get_agent_run
    from app.desktop.agent_control import _record_parent_permission_event
    from app.workflows.ledger import init_ledger_table, list_events

    init_ai_tables()
    init_ledger_table()
    run = create_agent_run("agent-permission-events", {}, "open Firefox")

    _record_parent_permission_event(run["run_id"], "approval", {
        "operation": "approval_requested", "request_id": "approval-1",
        "decision": "pending", "capability": "launch_application",
        "action_sha256": "a" * 64,
    })

    saved = get_agent_run(run["run_id"])
    audit = list_events("run", run["run_id"])
    assert saved["events"][-1]["operation"] == "approval_requested"
    assert audit[-1]["event_type"] == "approval"
    assert audit[-1]["payload"]["action_sha256"] == "a" * 64


def test_agent_startup_backfills_lease_for_legacy_active_run(tmp_db):
    from app.ai.profiles import init_ai_tables
    from app.ai.runs import (create_agent_run, get_agent_run, init_agent_run_tables,
                             recover_expired_agent_runs)
    from app.workflows.ledger import init_ledger_table

    init_ai_tables(); init_ledger_table()
    run = create_agent_run("legacy-agent", {}, "Summarize")
    conn = __import__("app.db.memory_store", fromlist=["get_connection"]).get_connection()
    conn.execute("UPDATE agent_runtime_runs SET lease_expires_at = NULL, updated_at = ? WHERE id = ?",
                 ("2026-10-28T00:00:00+00:00", run["run_id"]))
    conn.commit(); conn.close()

    init_agent_run_tables()
    assert get_agent_run(run["run_id"])["lease_expires_at"] == "2026-10-28T00:01:30+00:00"
    assert recover_expired_agent_runs("2026-10-28T00:02:00+00:00") == [run["run_id"]]
