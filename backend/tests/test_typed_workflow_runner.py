"""Mixed typed workflows execute only through exact grants and verifiers."""

from datetime import datetime, timedelta, timezone

import pytest

from app.models.pipeline import CaptureWindowGeometry, Pipeline, PipelineStep, PipelineSubtask


def _pipeline():
    return Pipeline(id="pipeline-safe", main_task="Open YouTube", status="ready", subtasks=[
        PipelineSubtask(id="navigate", name="Navigate", steps=[
            PipelineStep(action_type="click", target="address bar", value=""),
            PipelineStep(action_type="type", target="address bar", value="https://www.youtube.com"),
            PipelineStep(action_type="key", target="Enter", value=""),
        ]),
    ])


def _setup(tmp_db):
    from app.desktop.contracts import DesktopGrant, desktop_action_sha256
    from app.desktop.grants import init_desktop_grants, save_desktop_grant
    from app.workflows.compiler import compile_pipeline_to_document
    from app.workflows.grants import BrowserGrant, init_browser_grants, save_browser_grant, step_sha256
    from app.workflows.runner import init_workflow_runs
    from app.workflows.store import create_draft, init_workflow_tables, publish_draft

    init_workflow_tables(); init_workflow_runs(); init_desktop_grants(); init_browser_grants()
    document = compile_pipeline_to_document(_pipeline())
    draft = create_draft(document, _pipeline().id)
    revision = publish_draft(draft["id"], draft["version"])
    browser_step = next(step for step in document.steps if step.kind == "browser_action")
    expires = datetime.now(timezone.utc) + timedelta(minutes=5)
    browser_grant = save_browser_grant(BrowserGrant(
        revision_id=revision["id"], step_id=browser_step.id,
        step_sha256=step_sha256(browser_step), operation=browser_step.browser_action.operation,
        domain=browser_step.browser_action.domain, approved_by="owner", expires_at=expires,
    ))
    return revision, {}, {browser_step.id: browser_grant.id}


class DesktopBroker:
    def __init__(self, verification="verified"):
        self.calls = []
        self.verification = verification

    def execute(self, revision_id, action, grant_id, target_window_title=None):
        self.calls.append(("execute", revision_id, action.operation, grant_id))
        return {"run_id": "desktop-child", "status": "started"}

    def verify_application(self, run_id):
        self.calls.append(("verify", run_id))
        return {"run_id": run_id, "status": self.verification}

    def cancel(self, run_id):
        self.calls.append(("cancel", run_id))
        return True


class Browser:
    def __init__(self, domain, calls):
        self.domain, self.calls = domain, calls

    def __enter__(self):
        self.calls.append(("open", self.domain)); return self

    def __exit__(self, *_args):
        self.calls.append(("close", self.domain))

    def execute(self, action, timeout_seconds):
        self.calls.append(("execute", action.operation, action.url, timeout_seconds))

    def verify(self, verification, timeout_seconds):
        self.calls.append(("verify", verification.operation, timeout_seconds))
        return {"passed": True}


def test_typed_browser_workflow_executes_and_verifies_in_order(tmp_db):
    from app.workflows.runner import run_published_typed_workflow

    revision, desktop_grants, browser_grants = _setup(tmp_db)
    desktop = DesktopBroker(); browser_calls = []
    run = run_published_typed_workflow(
        revision["id"], desktop_grants, browser_grants, desktop_broker=desktop,
        browser_factory=lambda domain: Browser(domain, browser_calls),
    )

    assert run["status"] == "completed", run
    assert [event["step_id"] for event in run["events"] if event["type"] == "verified"] == [
        "browser_check_1",
    ]
    assert desktop.calls == []
    assert browser_calls[0] == ("open", "www.youtube.com")
    assert browser_calls[-1] == ("close", "www.youtube.com")


def test_missing_browser_grant_blocks_before_any_surface_opens(tmp_db):
    from app.workflows.runner import run_published_typed_workflow

    revision, desktop_grants, _browser_grants = _setup(tmp_db)
    desktop = DesktopBroker(); browser_calls = []
    run = run_published_typed_workflow(
        revision["id"], desktop_grants, {}, desktop_broker=desktop,
        browser_factory=lambda domain: Browser(domain, browser_calls),
    )

    assert run["status"] == "blocked"
    assert run["events"][-1]["reason"] == "missing_browser_grant"
    assert desktop.calls == [] and browser_calls == []


def test_typed_desktop_workflow_requires_and_uses_exact_launch_grant(tmp_db):
    from app.desktop.contracts import DesktopGrant, desktop_action_sha256
    from app.desktop.grants import init_desktop_grants, save_desktop_grant
    from app.workflows.compiler import compile_pipeline_to_document
    from app.workflows.runner import init_workflow_runs, run_published_typed_workflow
    from app.workflows.store import create_draft, init_workflow_tables, publish_draft

    init_workflow_tables(); init_workflow_runs(); init_desktop_grants()

    pipeline = Pipeline(id="desktop-only", main_task="Open Firefox", status="ready", subtasks=[
        PipelineSubtask(id="launch", name="Launch Firefox", steps=[
            PipelineStep(action_type="hotkey", target="Super key", value=""),
            PipelineStep(action_type="type", target="launcher", value="firefox"),
            PipelineStep(action_type="key", target="Enter", value=""),
        ]),
    ])
    document = compile_pipeline_to_document(pipeline)
    draft = create_draft(document, pipeline.id)
    revision = publish_draft(draft["id"], draft["version"])
    action = document.steps[0].desktop_action
    grant = save_desktop_grant(DesktopGrant(
        workflow_revision_id=revision["id"], approved_by="owner",
        capabilities=["launch_application"], allowed_applications=["firefox"],
        action_sha256=desktop_action_sha256(action),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    ))
    desktop = DesktopBroker()

    run = run_published_typed_workflow(
        revision["id"], {"desktop_1": grant.id}, {}, desktop_broker=desktop,
        browser_factory=lambda _domain: (_ for _ in ()).throw(AssertionError("browser opened")),
    )

    assert run["status"] == "completed"
    assert [call[0] for call in desktop.calls] == ["execute", "verify"]


@pytest.mark.parametrize(("moves_screen", "expected_status"), [
    (True, "completed"),
    (False, "failed"),
])
def test_typed_desktop_scroll_requires_visible_screen_movement(
        tmp_db, moves_screen, expected_status):
    from io import BytesIO
    from PIL import Image, ImageDraw
    from app.desktop.broker import DesktopBroker as TrustedDesktopBroker
    from app.desktop.contracts import DesktopAction, DesktopGrant, desktop_action_sha256
    from app.desktop.grants import init_desktop_grants, save_desktop_grant
    from app.desktop.runs import init_desktop_runs
    from app.workflows.runner import init_workflow_runs, run_published_typed_workflow
    from app.workflows.schema import WorkflowDocument
    from app.workflows.store import create_draft, init_workflow_tables, publish_draft

    def png(image):
        output = BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()

    before_image = Image.new("RGB", (320, 240), "#f8f8f8")
    draw = ImageDraw.Draw(before_image)
    draw.rectangle((0, 0, 319, 19), fill="#333333")
    for y in range(32, 240, 24):
        draw.rectangle((20, y, 280, y + 10), fill=(y % 255, (y * 3) % 255, (y * 7) % 255))
    after_image = Image.new("RGB", before_image.size, "#f8f8f8")
    after_image.paste(before_image.crop((0, 40, 320, 240)), (0, 20))
    after_image.paste(before_image.crop((0, 0, 320, 20)), (0, 0))
    screen = [png(before_image)]
    screenshot = DesktopAction(operation="take_screenshot")
    scroll = DesktopAction(operation="mouse_scroll", delta_y=240)
    document = WorkflowDocument.model_validate({"schema_version": 1, "name": "Verify desktop scroll", "steps": [
        {"id": "before", "kind": "desktop_action", "approval_required": True,
         "desktop_action": screenshot.model_dump(mode="json", exclude_none=True)},
        {"id": "scroll", "kind": "desktop_action", "depends_on": ["before"],
         "approval_required": True, "verifier_step_id": "check",
         "desktop_action": scroll.model_dump(mode="json", exclude_none=True)},
        {"id": "after", "kind": "desktop_action", "depends_on": ["scroll"],
         "approval_required": True,
         "desktop_action": screenshot.model_dump(mode="json", exclude_none=True)},
        {"id": "check", "kind": "desktop_verification", "depends_on": ["scroll", "after"],
         "desktop_verification": {"operation": "screen_scrolled", "direction": "down",
                                  "before_screenshot_step_id": "before",
                                  "after_screenshot_step_id": "after"}},
    ]})
    init_workflow_tables(); init_workflow_runs(); init_desktop_grants(); init_desktop_runs()
    revision = publish_draft(create_draft(document, "pipeline-scroll-evidence")["id"], 1)
    expires = datetime.now(timezone.utc) + timedelta(minutes=5)
    screenshot_grant = save_desktop_grant(DesktopGrant(
        workflow_revision_id=revision["id"], approved_by="owner", capabilities=["screen_read"],
        allowed_applications=["firefox"], action_sha256=desktop_action_sha256(screenshot),
        expires_at=expires))
    scroll_grant = save_desktop_grant(DesktopGrant(
        workflow_revision_id=revision["id"], approved_by="owner", capabilities=["mouse_input"],
        allowed_applications=["firefox"], action_sha256=desktop_action_sha256(scroll),
        expires_at=expires))

    def perform(action):
        if action.operation == "mouse_scroll":
            screen[0] = png(after_image if moves_screen else before_image)

    broker = TrustedDesktopBroker(input_executor=perform,
                                  screenshotter=lambda: screen[0])
    run = run_published_typed_workflow(
        revision["id"], {"before": screenshot_grant.id, "scroll": scroll_grant.id,
                         "after": screenshot_grant.id}, {}, desktop_broker=broker,
        browser_factory=lambda _domain: (_ for _ in ()).throw(AssertionError("browser opened")))

    assert run["status"] == expected_status, [
        {key: value for key, value in event.items() if key not in {"at"}}
        for event in run["events"]]
    if moves_screen:
        evidence = next(event for event in run["events"]
                        if event.get("type") == "verified" and event.get("step_id") == "check")
        assert evidence["operation"] == "screen_scrolled"
        assert evidence["evidence"]["estimated_content_shift"] < 0
    else:
        failure = next(event for event in run["events"]
                       if event.get("type") == "failed" and event.get("step_id") == "check")
        assert failure["reason"] == "verification_failed"
        assert not any(event.get("type") == "verified" and event.get("step_id") == "check"
                       for event in run["events"])
    assert "base64" not in str(run)


@pytest.mark.parametrize(("changes_screen", "expected_status"), [(True, "completed"), (False, "failed")])
def test_compiled_keyboard_action_requires_visible_screen_change(tmp_db, changes_screen, expected_status):
    from io import BytesIO
    from PIL import Image, ImageDraw
    from app.desktop.broker import DesktopBroker as TrustedDesktopBroker
    from app.desktop.contracts import DesktopAction, DesktopGrant, desktop_action_sha256
    from app.desktop.grants import init_desktop_grants, save_desktop_grant
    from app.desktop.runs import init_desktop_runs
    from app.workflows.compiler import compile_pipeline_to_document
    from app.workflows.runner import init_workflow_runs, run_published_typed_workflow
    from app.workflows.store import create_draft, init_workflow_tables, publish_draft

    def png(image):
        output = BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()

    before = Image.new("RGB", (320, 240), "#f8f8f8")
    after = before.copy()
    ImageDraw.Draw(after).rectangle((40, 80, 180, 112), fill="#e0e0e0")
    screen = [png(before)]
    pipeline = Pipeline(id="pipeline-keyboard-run", main_task="Submit with Enter", status="ready",
                        subtasks=[PipelineSubtask(id="submit", name="Submit", steps=[
                            PipelineStep(action_type="key_press", target="Enter"),
                        ])])
    document = compile_pipeline_to_document(pipeline)
    init_workflow_tables(); init_workflow_runs(); init_desktop_grants(); init_desktop_runs()
    revision = publish_draft(create_draft(document, pipeline.id)["id"], 1)
    screenshot = DesktopAction(operation="take_screenshot")
    key = DesktopAction(operation="key_press", key="enter")
    expires = datetime.now(timezone.utc) + timedelta(minutes=5)
    screenshot_grant = save_desktop_grant(DesktopGrant(
        workflow_revision_id=revision["id"], approved_by="owner", capabilities=["screen_read"],
        allowed_applications=["firefox"], action_sha256=desktop_action_sha256(screenshot),
        expires_at=expires))
    key_grant = save_desktop_grant(DesktopGrant(
        workflow_revision_id=revision["id"], approved_by="owner", capabilities=["keyboard_input"],
        allowed_applications=["firefox"], action_sha256=desktop_action_sha256(key),
        expires_at=expires))

    def perform(action):
        if action.operation == "key_press":
            screen[0] = png(after if changes_screen else before)

    broker = TrustedDesktopBroker(input_executor=perform, screenshotter=lambda: screen[0])
    action_grants = {step.id: (screenshot_grant.id if step.desktop_action.operation == "take_screenshot"
                               else key_grant.id)
                     for step in document.steps if step.kind == "desktop_action"}
    run = run_published_typed_workflow(
        revision["id"], action_grants, {}, desktop_broker=broker,
        browser_factory=lambda _domain: (_ for _ in ()).throw(AssertionError("browser opened")),
    )

    assert run["status"] == expected_status, run["events"]
    if changes_screen:
        evidence = next(event for event in run["events"]
                        if event.get("type") == "verified" and event.get("operation") == "screen_changed")
        assert evidence["evidence"]["changed_pixel_ratio"] > 0
    else:
        assert any(event.get("type") == "failed" and event.get("reason") == "verification_failed"
                   for event in run["events"])
    assert "base64" not in str(run)


def test_mixed_captured_scroll_and_keyboard_run_verifies_each_action_in_order(tmp_db, monkeypatch):
    from io import BytesIO
    from PIL import Image, ImageDraw
    from app.desktop.broker import DesktopBroker as TrustedDesktopBroker
    from app.desktop.contracts import DesktopAction, DesktopGrant, desktop_action_sha256
    from app.desktop.grants import init_desktop_grants, save_desktop_grant
    from app.desktop.runs import init_desktop_runs
    from app.desktop.coordinates import Rectangle
    from app.desktop.kde_window import ActiveWindowGeometry
    from app.models.pipeline import CaptureScreenGeometry
    from app.workflows.compiler import compile_pipeline_to_document
    from app.workflows.runner import init_workflow_runs, run_published_typed_workflow
    from app.workflows.store import create_draft, init_workflow_tables, publish_draft

    def png(image):
        output = BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()

    def translate(image, shift):
        moved = Image.new("RGB", image.size, "#f8f8f8")
        moved.paste(image.crop((0, 0, 320, 20)), (0, 0))
        if shift < 0:
            moved.paste(image.crop((0, 20 - shift, 320, 240)), (0, 20))
        else:
            moved.paste(image.crop((0, 20, 320, 240 - shift)), (0, 20 + shift))
        return moved

    first = Image.new("RGB", (320, 240), "#f8f8f8")
    draw = ImageDraw.Draw(first)
    draw.rectangle((0, 0, 319, 19), fill="#333333")
    for y in range(20, 240, 10):
        draw.rectangle((0, y, 319, y + 9), fill=((y * 7) % 255, (y * 13) % 255, (y * 23) % 255))
    after_first_scroll = translate(first, -20)
    after_key = after_first_scroll.copy()
    ImageDraw.Draw(after_key).rectangle((40, 70, 190, 105), fill="#e0e0e0")
    after_second_scroll = translate(after_key, 20)
    screen = [png(first)]

    pipeline = Pipeline(
        id="pipeline-mixed-run", main_task="Scroll, move focus, then scroll up", status="ready",
        screen_geometry=CaptureScreenGeometry(width=320, height=240),
        subtasks=[PipelineSubtask(id="mixed", name="Mixed input", steps=[
            PipelineStep(action_type="scroll", mouse_x=160, mouse_y=120, scroll_dy=120,
                         target_window_title="Fixture",
                         target_window_geometry=CaptureWindowGeometry(
                             title="Fixture", width=320, height=240)),
            PipelineStep(action_type="key_press", target="Tab"),
            PipelineStep(action_type="scroll", mouse_x=160, mouse_y=120, scroll_dy=-120,
                         target_window_title="Fixture",
                         target_window_geometry=CaptureWindowGeometry(
                             title="Fixture", width=320, height=240)),
        ])],
    )
    document = compile_pipeline_to_document(pipeline, task_node_id="mixed")
    target_geometry = ActiveWindowGeometry(
        title="Fixture", window=Rectangle(0, 0, 320, 240),
        screen=Rectangle(0, 0, 320, 240), screen_count=1, window_id="fixture-window",
    )
    monkeypatch.setattr("app.desktop.kde_window.require_active_target_window",
                        lambda _title: target_geometry)
    init_workflow_tables(); init_workflow_runs(); init_desktop_grants(); init_desktop_runs()
    revision = publish_draft(create_draft(document, pipeline.id)["id"], 1)
    expiry = datetime.now(timezone.utc) + timedelta(minutes=5)
    screenshot = DesktopAction(operation="take_screenshot")
    screenshot_grant = save_desktop_grant(DesktopGrant(
        workflow_revision_id=revision["id"], approved_by="owner", capabilities=["screen_read"],
        allowed_applications=["firefox"], action_sha256=desktop_action_sha256(screenshot),
        expires_at=expiry))
    actions = [step for step in document.steps if step.kind == "desktop_action"
               and step.desktop_action.operation != "take_screenshot"]
    action_grants = {}
    expected_operation_order = []
    for index, step in enumerate(actions):
        action = step.desktop_action
        capability = "mouse_input" if action.operation == "mouse_scroll" else "keyboard_input"
        grant = save_desktop_grant(DesktopGrant(
            workflow_revision_id=revision["id"], approved_by="owner", capabilities=[capability],
            allowed_applications=["firefox"], action_sha256=desktop_action_sha256(action),
            expires_at=expiry))
        action_grants[step.id] = grant.id
        expected_operation_order.append(action.operation)
    for step in document.steps:
        if (step.kind == "desktop_action"
                and step.desktop_action.operation == "take_screenshot"):
            action_grants[step.id] = screenshot_grant.id

    def perform(action):
        if action.operation != "mouse_scroll" and action.operation != "key_press":
            raise AssertionError(f"Unexpected action: {action.operation}")
        if action.operation == "key_press":
            screen[0] = png(after_key)
        elif action.delta_y > 0:
            screen[0] = png(after_first_scroll)
        else:
            screen[0] = png(after_second_scroll)

    broker = TrustedDesktopBroker(input_executor=perform, screenshotter=lambda: screen[0])
    monkeypatch.setattr("app.desktop.routes.desktop_broker", broker)
    run = run_published_typed_workflow(
        revision["id"], action_grants, {}, desktop_broker=broker,
        browser_factory=lambda _domain: (_ for _ in ()).throw(AssertionError("browser opened")),
    )

    assert run["status"] == "completed", [
        {key: value for key, value in event.items() if key != "at"} for event in run["events"]]
    starts = [event["operation"] for event in run["events"] if event["type"] == "action_started"
              and event.get("operation") != "take_screenshot"]
    verifications = [event["operation"] for event in run["events"] if event["type"] == "verified"
                     and event.get("surface") == "desktop"]
    assert starts == expected_operation_order == ["mouse_scroll", "key_press", "mouse_scroll"]
    assert verifications == ["screen_geometry_matches", "screen_scrolled", "screen_changed",
                             "screen_geometry_matches", "screen_scrolled"]
    assert "base64" not in str(run)


def test_targeted_capture_scroll_stops_before_input_when_screen_geometry_changed(tmp_db):
    from io import BytesIO
    from PIL import Image
    from app.desktop.broker import DesktopBroker as TrustedDesktopBroker
    from app.desktop.contracts import DesktopAction, DesktopGrant, desktop_action_sha256
    from app.desktop.grants import init_desktop_grants, save_desktop_grant
    from app.desktop.runs import init_desktop_runs
    from app.models.pipeline import (CaptureScreenGeometry, CaptureWindowGeometry,
                                     Pipeline, PipelineStep, PipelineSubtask)
    from app.workflows.compiler import compile_pipeline_to_document
    from app.workflows.runner import init_workflow_runs, run_published_typed_workflow
    from app.workflows.store import create_draft, init_workflow_tables, publish_draft

    pipeline = Pipeline(
        id="pipeline-preflight", main_task="Scroll a page", status="ready",
        screen_geometry=CaptureScreenGeometry(width=1920, height=1080),
        subtasks=[PipelineSubtask(id="scroll", name="Scroll", steps=[
            PipelineStep(action_type="scroll", mouse_x=960, mouse_y=540, scroll_dy=120,
                         target_window_title="Fixture",
                         target_window_geometry=CaptureWindowGeometry(
                             title="Fixture", width=1920, height=1080)),
        ])],
    )
    document = compile_pipeline_to_document(pipeline)
    init_workflow_tables(); init_workflow_runs(); init_desktop_grants(); init_desktop_runs()
    draft = create_draft(document, pipeline.id)
    revision = publish_draft(draft["id"], draft["version"])
    expires = datetime.now(timezone.utc) + timedelta(minutes=5)
    screenshot = DesktopAction(operation="take_screenshot")
    screenshot_grant = save_desktop_grant(DesktopGrant(
        workflow_revision_id=revision["id"], approved_by="owner",
        capabilities=["screen_read"], allowed_applications=["firefox"],
        action_sha256=desktop_action_sha256(screenshot), expires_at=expires,
    ))
    scroll_step = next(step for step in document.steps
                       if step.desktop_action and step.desktop_action.operation == "mouse_scroll")
    scroll_grant = save_desktop_grant(DesktopGrant(
        workflow_revision_id=revision["id"], approved_by="owner",
        capabilities=["mouse_input"], allowed_applications=["firefox"],
        action_sha256=desktop_action_sha256(scroll_step.desktop_action), expires_at=expires,
    ))
    screenshot_steps = [step for step in document.steps
                        if step.desktop_action and step.desktop_action.operation == "take_screenshot"]
    grants = {step.id: screenshot_grant.id for step in screenshot_steps}
    grants[scroll_step.id] = scroll_grant.id
    def screenshot():
        output = BytesIO()
        Image.new("RGB", (1280, 720), "#222222").save(output, format="PNG")
        return output.getvalue()

    broker = TrustedDesktopBroker(input_executor=lambda _action: None, screenshotter=screenshot)

    run = run_published_typed_workflow(
        revision["id"], grants, {}, desktop_broker=broker,
        browser_factory=lambda _domain: (_ for _ in ()).throw(AssertionError("browser opened")),
    )

    assert run["status"] == "failed"
    assert not any(event.get("operation") == "mouse_scroll" for event in run["events"])
    failure = next(event for event in run["events"] if event.get("type") == "failed")
    assert failure["reason"] == "verification_failed"

