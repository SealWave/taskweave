"""Desktop actions remain typed data, never model-produced programs."""

import pytest
from pydantic import ValidationError


def test_firefox_launch_action_is_exactly_scoped():
    from app.desktop.contracts import DesktopAction

    action = DesktopAction.model_validate({"operation": "launch_application", "application": "firefox"})

    assert action.operation == "launch_application"
    assert action.application == "firefox"


@pytest.mark.parametrize("payload", [
    {"operation": "launch_application", "application": "sh"},
    {"operation": "launch_application", "application": "firefox", "arguments": ["--profile", "/tmp/x"]},
    {"operation": "shell", "command": "firefox"},
    {"operation": "keyboard_type", "text": "x", "extra": "untrusted"},
    {"operation": "keyboard_type", "text": "x", "delta_y": 100},
    {"operation": "key_press", "key": "escape", "delta_y": 100},
    {"operation": "mouse_click", "x": -1, "y": 2},
])
def test_desktop_contract_rejects_unscoped_or_unknown_actions(payload):
    from app.desktop.contracts import DesktopAction

    with pytest.raises(ValidationError):
        DesktopAction.model_validate(payload)


def test_mouse_actions_require_normalized_coordinates():
    from app.desktop.contracts import DesktopAction

    action = DesktopAction(operation="mouse_click", x_ratio=0.5, y_ratio=1.0,
                           button="left")

    assert (action.x_ratio, action.y_ratio) == (0.5, 1.0)


def test_mouse_scroll_is_bounded_typed_input_and_uses_mouse_permission():
    from app.desktop.contracts import DesktopAction, required_capability

    action = DesktopAction(operation="mouse_scroll", delta_x=-120, delta_y=240)

    assert action.model_dump(exclude_none=True) == {
        "operation": "mouse_scroll", "delta_x": -120.0, "delta_y": 240.0,
    }
    targeted = DesktopAction(operation="mouse_scroll", delta_y=240,
                             x_ratio=0.4, y_ratio=0.7)
    assert (targeted.x_ratio, targeted.y_ratio) == (0.4, 0.7)
    assert required_capability(action) == "mouse_input"


def test_mouse_drag_requires_two_normalized_points_button_and_mouse_permission():
    from app.desktop.contracts import DesktopAction, required_capability

    action = DesktopAction(operation="mouse_drag", x_ratio=0.1, y_ratio=0.2,
                           end_x_ratio=0.8, end_y_ratio=0.9,
                           button="left", duration_ms=700)
    assert required_capability(action) == "mouse_input"
    assert action.model_dump(exclude_none=True)["duration_ms"] == 700


@pytest.mark.parametrize("payload", [
    {"operation": "mouse_scroll"},
    {"operation": "mouse_scroll", "delta_x": 0, "delta_y": 0},
    {"operation": "mouse_scroll", "delta_y": 5000.1},
    {"operation": "mouse_scroll", "delta_y": 100, "text": "escape scope"},
    {"operation": "mouse_scroll", "delta_y": 100, "x_ratio": 0.5},
    {"operation": "mouse_drag", "x_ratio": 0.1, "y_ratio": 0.2,
     "end_x_ratio": 0.8, "button": "left"},
    {"operation": "mouse_drag", "x_ratio": 0.1, "y_ratio": 0.2,
     "end_x_ratio": 0.8, "end_y_ratio": 0.9, "button": "left", "duration_ms": 3001},
    {"operation": "mouse_drag", "x_ratio": 0.1, "y_ratio": 0.2,
     "end_x_ratio": 0.8, "end_y_ratio": 0.9, "button": "left", "text": "extra"},
])
def test_mouse_scroll_rejects_empty_out_of_range_or_extra_fields(payload):
    from app.desktop.contracts import DesktopAction

    with pytest.raises(ValidationError):
        DesktopAction.model_validate(payload)


@pytest.mark.parametrize("payload", [
    {"operation": "mouse_move", "x": 960, "y": 540},
    {"operation": "mouse_move", "x_ratio": -0.01, "y_ratio": 0.5},
    {"operation": "mouse_click", "x_ratio": 0.5, "y_ratio": 1.01, "button": "left"},
    {"operation": "mouse_click", "x_ratio": 0.5, "y_ratio": 0.5},
])
def test_mouse_contract_rejects_pixels_invalid_ratios_or_missing_button(payload):
    from app.desktop.contracts import DesktopAction

    with pytest.raises(ValidationError):
        DesktopAction.model_validate(payload)


def test_desktop_agent_tool_publishes_only_bounded_normalized_pointer_coordinates():
    from app.desktop.agent_control import desktop_control_tool

    properties = desktop_control_tool("agent-1", 1).input_schema["properties"]

    assert properties["x_ratio"] == {"type": "number", "minimum": 0, "maximum": 1}
    assert properties["y_ratio"] == {"type": "number", "minimum": 0, "maximum": 1}
    assert "x" not in properties
    assert "y" not in properties
    assert properties["delta_x"] == {"type": "number", "minimum": -5000, "maximum": 5000}
    assert properties["delta_y"] == {"type": "number", "minimum": -5000, "maximum": 5000}
    assert "mouse_drag" in properties["operation"]["enum"]
    assert properties["end_x_ratio"] == {"type": "number", "minimum": 0, "maximum": 1}
    assert "mouse_scroll" in properties["operation"]["enum"]


def test_wayland_adapter_rejects_legacy_mouse_adapters_without_shell():
    from app.desktop.contracts import DesktopAction
    from app.desktop.wayland import ydotool_commands

    with pytest.raises(ValueError, match="ydotool is not a supported production pointer adapter"):
        ydotool_commands(DesktopAction(operation="mouse_click", x_ratio=0.5, y_ratio=0.5,
                                       button="left"))
    assert ydotool_commands(DesktopAction(operation="keyboard_type", text="hello world")) == [
        ["type", "--", "hello world"],
    ]


def test_wayland_adapter_never_executes_mouse_via_ydotool():
    from app.desktop.contracts import DesktopAction
    from app.desktop.wayland import execute_wayland_input

    calls = []

    with pytest.raises(ValueError, match="ydotool is not a supported production pointer adapter"):
        execute_wayland_input(
            DesktopAction(operation="mouse_click", x_ratio=0.5, y_ratio=0.5, button="left"),
            runner=lambda argv, **kwargs: calls.append((argv, kwargs)),
        )

    assert calls == []


def test_wayland_adapter_never_routes_scroll_through_ydotool():
    from app.desktop.contracts import DesktopAction
    from app.desktop.wayland import execute_wayland_input, ydotool_commands

    calls = []
    action = DesktopAction(operation="mouse_scroll", delta_y=240)
    with pytest.raises(ValueError, match="ydotool is not a supported production pointer adapter"):
        ydotool_commands(action)
    with pytest.raises(ValueError, match="ydotool is not a supported production pointer adapter"):
        execute_wayland_input(action, runner=lambda argv, **kwargs: calls.append(argv))
    assert calls == []


def test_desktop_grant_must_cover_action_capability_and_application():
    from datetime import datetime, timedelta, timezone
    from app.desktop.contracts import (DesktopAction, DesktopGrant, authorize_desktop_action,
                                       desktop_action_sha256)

    approved_action = DesktopAction(operation="launch_application", application="firefox")
    grant = DesktopGrant(
        workflow_revision_id="revision-1",
        approved_by="person-1",
        capabilities=["launch_application", "keyboard_input"],
        allowed_applications=["firefox"],
        action_sha256=desktop_action_sha256(approved_action),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    )
    authorize_desktop_action("revision-1", approved_action, grant)
    with pytest.raises(ValueError, match="capability"):
        authorize_desktop_action("revision-1", DesktopAction(operation="take_screenshot"), grant)
    with pytest.raises(ValueError, match="approved action"):
        authorize_desktop_action(
            "revision-1", DesktopAction(operation="keyboard_type", text="different"), grant)


def test_persisted_desktop_grant_can_be_revoked(tmp_db):
    from datetime import datetime, timedelta, timezone
    from app.desktop.contracts import DesktopAction, DesktopGrant, desktop_action_sha256
    from app.desktop.grants import (authorize_persisted_desktop_action, init_desktop_grants,
                                    revoke_desktop_grant, save_desktop_grant)

    init_desktop_grants()
    action = DesktopAction(operation="launch_application", application="firefox")
    grant = save_desktop_grant(DesktopGrant(
        workflow_revision_id="revision-1", approved_by="person-1",
        capabilities=["launch_application"], allowed_applications=["firefox"],
        action_sha256=desktop_action_sha256(action),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    ))
    assert authorize_persisted_desktop_action("revision-1", action, grant.id).id == grant.id
    revoke_desktop_grant(grant.id)
    with pytest.raises(ValueError, match="revoked"):
        authorize_persisted_desktop_action("revision-1", action, grant.id)


def test_owner_approval_issues_a_desktop_grant_for_exact_action(tmp_db):
    from datetime import datetime, timedelta, timezone
    from app.auth.local_identity import create_local_identity, init_local_identity_tables
    from app.desktop.approvals import (create_desktop_approval_request, decide_desktop_approval,
                                       init_desktop_approval_tables)
    from app.desktop.contracts import DesktopAction
    from app.desktop.grants import authorize_persisted_desktop_action

    init_local_identity_tables()
    init_desktop_approval_tables()
    identity = create_local_identity("Owner")
    action = DesktopAction(operation="launch_application", application="firefox")
    request = create_desktop_approval_request("revision-1", action, identity.id,
                                              datetime.now(timezone.utc) + timedelta(minutes=5))
    decision = decide_desktop_approval(request.id, identity.id, "approved")

    assert decision.grant_id
    assert authorize_persisted_desktop_action("revision-1", action, decision.grant_id).approved_by == identity.id


def test_mouse_scroll_approval_is_bound_to_its_exact_deltas(tmp_db):
    from datetime import datetime, timedelta, timezone
    from app.auth.local_identity import create_local_identity, init_local_identity_tables
    from app.desktop.approvals import (create_desktop_approval_request, decide_desktop_approval,
                                       init_desktop_approval_tables)
    from app.desktop.contracts import DesktopAction
    from app.desktop.grants import authorize_persisted_desktop_action

    init_local_identity_tables()
    init_desktop_approval_tables()
    identity = create_local_identity("Scroll Owner")
    approved = DesktopAction(operation="mouse_scroll", delta_y=240)
    request = create_desktop_approval_request(
        "revision-scroll", approved, identity.id,
        datetime.now(timezone.utc) + timedelta(minutes=5))
    decision = decide_desktop_approval(request.id, identity.id, "approved")

    assert authorize_persisted_desktop_action(
        "revision-scroll", approved, decision.grant_id).action_sha256
    with pytest.raises(ValueError, match="approved action"):
        authorize_persisted_desktop_action(
            "revision-scroll", DesktopAction(operation="mouse_scroll", delta_y=-240),
            decision.grant_id)


def test_desktop_broker_executes_mouse_scroll_only_after_exact_grant(tmp_db):
    from datetime import datetime, timedelta, timezone
    from app.desktop.broker import DesktopBroker
    from app.desktop.contracts import DesktopAction, DesktopGrant, desktop_action_sha256
    from app.desktop.grants import init_desktop_grants, save_desktop_grant
    from app.desktop.runs import get_desktop_run, init_desktop_runs

    init_desktop_grants()
    init_desktop_runs()
    action = DesktopAction(operation="mouse_scroll", delta_y=360)
    grant = save_desktop_grant(DesktopGrant(
        workflow_revision_id="revision-scroll-run", approved_by="owner",
        capabilities=["mouse_input"], allowed_applications=["firefox"],
        action_sha256=desktop_action_sha256(action),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    ))
    effects = []
    broker = DesktopBroker(input_executor=effects.append)

    result = broker.execute("revision-scroll-run", action, grant.id)

    assert result["status"] == "completed"
    assert effects == [action]
    assert [event["type"] for event in get_desktop_run(result["run_id"])["events"]] == [
        "pending", "started", "completed",
    ]


def test_desktop_broker_stop_signals_running_drag_before_waiting_for_execution_lock(tmp_db):
    import time
    from concurrent.futures import ThreadPoolExecutor
    from datetime import datetime, timedelta, timezone
    from threading import Event
    from app.desktop.broker import DesktopBroker
    from app.desktop.contracts import DesktopAction, DesktopGrant, desktop_action_sha256
    from app.desktop.grants import init_desktop_grants, save_desktop_grant
    from app.desktop.runs import get_desktop_run, init_desktop_runs, list_active_desktop_runs

    init_desktop_grants(); init_desktop_runs()
    action = DesktopAction(operation="mouse_drag", x_ratio=0.1, y_ratio=0.2,
                           end_x_ratio=0.9, end_y_ratio=0.8, button="left", duration_ms=3000)
    grant = save_desktop_grant(DesktopGrant(
        workflow_revision_id="revision-drag-stop", approved_by="owner",
        capabilities=["mouse_input"], allowed_applications=["firefox"],
        action_sha256=desktop_action_sha256(action),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    ))
    started = Event()
    def cancellable_executor(_action, cancel_check=None):
        started.set()
        while not cancel_check():
            time.sleep(0.002)

    broker = DesktopBroker(input_executor=cancellable_executor)
    broker._native_input_executor = True  # exercise the native adapter cancellation contract
    with ThreadPoolExecutor(max_workers=2) as pool:
        execution = pool.submit(broker.execute, "revision-drag-stop", action, grant.id)
        assert started.wait(2)
        run = list_active_desktop_runs()[0]
        cancellation = pool.submit(broker.cancel, run["id"])
        result = execution.result(timeout=2)
        cancellation.result(timeout=2)

    assert result["status"] == "cancelled"
    assert [event["type"] for event in get_desktop_run(result["run_id"])["events"]][-1] == "cancelled"


def test_desktop_run_retains_parent_agent_run_id(tmp_db):
    from datetime import datetime, timedelta, timezone
    from app.desktop.broker import DesktopBroker
    from app.desktop.contracts import DesktopAction, DesktopGrant, desktop_action_sha256
    from app.desktop.grants import init_desktop_grants, save_desktop_grant
    from app.desktop.runs import get_desktop_run, init_desktop_runs

    init_desktop_grants()
    init_desktop_runs()
    action = DesktopAction(operation="mouse_scroll", delta_y=120)
    grant = save_desktop_grant(DesktopGrant(
        workflow_revision_id="agent-workflow-1", approved_by="owner",
        capabilities=["mouse_input"], allowed_applications=["firefox"],
        action_sha256=desktop_action_sha256(action),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    ))

    result = DesktopBroker(input_executor=lambda _: None).execute(
        "agent-workflow-1", action, grant.id, parent_agent_run_id="agent-run-42")

    saved = get_desktop_run(result["run_id"])
    assert saved["parent_agent_run_id"] == "agent-run-42"
    assert saved["events"][0]["parent_agent_run_id"] == "agent-run-42"


def test_unrestricted_session_approval_issues_all_supported_capabilities(tmp_db):
    from datetime import datetime, timedelta, timezone
    from app.auth.local_identity import create_local_identity, init_local_identity_tables
    from app.desktop.approvals import (create_unrestricted_desktop_approval_request,
                                       decide_desktop_approval, init_desktop_approval_tables)
    from app.desktop.contracts import DesktopAction
    from app.desktop.grants import authorize_persisted_desktop_action

    init_local_identity_tables()
    init_desktop_approval_tables()
    identity = create_local_identity("Owner")
    request = create_unrestricted_desktop_approval_request(
        "revision-unrestricted", identity.id, datetime.now(timezone.utc) + timedelta(minutes=5))
    decision = decide_desktop_approval(request.id, identity.id, "approved")

    grant = authorize_persisted_desktop_action(
        "revision-unrestricted", DesktopAction(operation="keyboard_type", text="hello"), decision.grant_id)
    assert request.access_mode == "unrestricted"
    assert grant.access_mode == "unrestricted"
    assert set(grant.capabilities) == {"launch_application", "screen_read", "mouse_input", "keyboard_input"}


def test_desktop_broker_launches_only_after_persisted_grant_validation(tmp_db):
    from datetime import datetime, timedelta, timezone
    from app.desktop.broker import DesktopBroker
    from app.desktop.contracts import DesktopAction, DesktopGrant, desktop_action_sha256
    from app.desktop.grants import init_desktop_grants, save_desktop_grant
    from app.desktop.runs import get_desktop_run, init_desktop_runs

    init_desktop_grants()
    init_desktop_runs()
    action = DesktopAction(operation="launch_application", application="firefox")
    grant = save_desktop_grant(DesktopGrant(
        workflow_revision_id="revision-1", approved_by="person-1",
        capabilities=["launch_application"], allowed_applications=["firefox"],
        action_sha256=desktop_action_sha256(action),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    ))
    launched = []
    broker = DesktopBroker(launcher=lambda argv: launched.append(argv))

    result = broker.execute("revision-1", action, grant.id)

    assert result["status"] == "started"
    assert launched and launched[0][0] in {"firefox", "firefox.exe", "open"}
    saved = get_desktop_run(result["run_id"])
    assert saved["status"] == "running"
    assert [event["type"] for event in saved["events"]] == ["pending", "started"]


def test_desktop_broker_cancels_only_its_own_launched_process(tmp_db):
    from datetime import datetime, timedelta, timezone
    from app.desktop.broker import DesktopBroker
    from app.desktop.contracts import DesktopAction, DesktopGrant, desktop_action_sha256
    from app.desktop.grants import init_desktop_grants, save_desktop_grant
    from app.desktop.runs import get_desktop_run, init_desktop_runs

    class Process:
        def __init__(self):
            self.terminated = False
        def poll(self):
            return None
        def terminate(self):
            self.terminated = True
        def wait(self, timeout):
            return 0

    init_desktop_grants()
    init_desktop_runs()
    action = DesktopAction(operation="launch_application", application="firefox")
    grant = save_desktop_grant(DesktopGrant(
        workflow_revision_id="revision-1", approved_by="person-1",
        capabilities=["launch_application"], allowed_applications=["firefox"],
        action_sha256=desktop_action_sha256(action),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    ))
    process = Process()
    broker = DesktopBroker(launcher=lambda _argv: process)
    result = broker.execute("revision-1", action, grant.id)

    assert broker.cancel(result["run_id"])
    assert process.terminated
    saved = get_desktop_run(result["run_id"])
    assert saved["status"] == "cancelled"
    assert [event["type"] for event in saved["events"]] == ["pending", "started", "cancelled"]
    assert broker.cancel(result["run_id"]) is False
    from app.desktop.grants import authorize_persisted_desktop_action
    with pytest.raises(ValueError, match="revoked"):
        authorize_persisted_desktop_action(
            "revision-1", DesktopAction(operation="launch_application", application="firefox"), grant.id)


def test_broker_stop_waits_for_launch_registration_then_terminates_process(tmp_db):
    from concurrent.futures import ThreadPoolExecutor
    from datetime import datetime, timedelta, timezone
    from threading import Event
    from app.desktop.broker import DesktopBroker
    from app.desktop.contracts import DesktopAction, DesktopGrant, desktop_action_sha256
    from app.desktop.grants import init_desktop_grants, save_desktop_grant
    from app.desktop.runs import get_desktop_run, init_desktop_runs, list_active_desktop_runs

    class Process:
        terminated = False
        def poll(self): return None
        def terminate(self): self.terminated = True
        def wait(self, timeout): return 0

    launch_entered = Event()
    allow_launch_to_return = Event()
    process = Process()

    def launcher(_argv):
        launch_entered.set()
        assert allow_launch_to_return.wait(3), "test did not release the launcher"
        return process

    init_desktop_grants()
    init_desktop_runs()
    action = DesktopAction(operation="launch_application", application="firefox")
    grant = save_desktop_grant(DesktopGrant(
        workflow_revision_id="revision-race", approved_by="test-owner",
        capabilities=["launch_application"], allowed_applications=["firefox"],
        action_sha256=desktop_action_sha256(action),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    ))
    broker = DesktopBroker(launcher=launcher)

    with ThreadPoolExecutor(max_workers=2) as pool:
        executing = pool.submit(broker.execute, "revision-race", action, grant.id)
        assert launch_entered.wait(2)
        run_id = list_active_desktop_runs()[0]["id"]
        stopping = pool.submit(broker.cancel, run_id)
        allow_launch_to_return.set()
        result = executing.result(timeout=3)
        assert result["run_id"] == run_id
        assert stopping.result(timeout=3) is True

    assert process.terminated is True
    assert get_desktop_run(run_id)["status"] == "cancelled"


def test_global_stop_barrier_rejects_a_desktop_action_queued_before_stop(tmp_db):
    from concurrent.futures import ThreadPoolExecutor
    from datetime import datetime, timedelta, timezone
    from threading import Event
    from app.desktop.broker import DesktopBroker
    from app.desktop.contracts import DesktopAction, DesktopGrant, desktop_action_sha256
    from app.desktop.grants import init_desktop_grants, save_desktop_grant
    from app.desktop.runs import init_desktop_runs

    init_desktop_grants()
    init_desktop_runs()
    action = DesktopAction(operation="launch_application", application="firefox")
    grant = save_desktop_grant(DesktopGrant(
        workflow_revision_id="revision-queued", approved_by="test-owner",
        capabilities=["launch_application"], allowed_applications=["firefox"],
        action_sha256=desktop_action_sha256(action),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    ))
    broker = DesktopBroker(launcher=lambda _argv: pytest.fail("queued action must not launch"))
    epoch_observed = Event()
    observe_epoch = broker._observe_stop_epoch
    def observe_and_signal():
        epoch = observe_epoch()
        epoch_observed.set()
        return epoch
    broker._observe_stop_epoch = observe_and_signal

    broker._execution_lock.acquire()
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            queued = pool.submit(broker.execute, "revision-queued", action, grant.id)
            assert epoch_observed.wait(2)
            with broker.emergency_stop_barrier():
                pass
            broker._execution_lock.release()
            with pytest.raises(ValueError, match="interrupted by emergency stop"):
                queued.result(timeout=3)
    finally:
        # The worker releases only its own acquisition after seeing the new epoch.
        if broker._execution_lock._is_owned():
            broker._execution_lock.release()


def test_desktop_broker_records_a_completed_mouse_action_after_grant(tmp_db):
    from datetime import datetime, timedelta, timezone
    from app.desktop.broker import DesktopBroker
    from app.desktop.contracts import DesktopAction, DesktopGrant, desktop_action_sha256
    from app.desktop.grants import init_desktop_grants, save_desktop_grant
    from app.desktop.runs import get_desktop_run, init_desktop_runs

    init_desktop_grants()
    init_desktop_runs()
    action = DesktopAction(operation="mouse_click", x_ratio=0.5, y_ratio=0.5, button="left")
    grant = save_desktop_grant(DesktopGrant(
        workflow_revision_id="revision-1", approved_by="person-1",
        capabilities=["mouse_input"], allowed_applications=["firefox"],
        action_sha256=desktop_action_sha256(action),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    ))
    executed = []
    broker = DesktopBroker(input_executor=lambda action: executed.append(action))

    result = broker.execute("revision-1", action, grant.id)

    assert result["status"] == "completed"
    assert executed == [action]
    saved = get_desktop_run(result["run_id"])
    assert saved["status"] == "completed"
    assert [event["type"] for event in saved["events"]] == ["pending", "started", "completed"]


def test_desktop_broker_requires_independent_application_evidence(tmp_db):
    from datetime import datetime, timedelta, timezone
    from app.desktop.broker import DesktopBroker
    from app.desktop.contracts import DesktopAction, DesktopGrant, desktop_action_sha256
    from app.desktop.grants import init_desktop_grants, save_desktop_grant
    from app.desktop.runs import get_desktop_run, init_desktop_runs

    init_desktop_grants(); init_desktop_runs()
    action = DesktopAction(operation="launch_application", application="firefox")
    grant = save_desktop_grant(DesktopGrant(
        workflow_revision_id="revision-verify", approved_by="person-1",
        capabilities=["launch_application"], allowed_applications=["firefox"],
        action_sha256=desktop_action_sha256(action),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    ))
    observations = iter([{"passed": False}, {"passed": True}])
    broker = DesktopBroker(launcher=lambda _argv: object(),
                           application_verifier=lambda _app: next(observations))
    launched = broker.execute(
        "revision-verify", action, grant.id)

    first = broker.verify_application(launched["run_id"])
    assert first["status"] == "verification_failed"
    assert get_desktop_run(launched["run_id"])["status"] == "running"
    second = broker.verify_application(launched["run_id"])
    assert second["status"] == "verified"
    saved = get_desktop_run(launched["run_id"])
    assert saved["status"] == "verified"
    assert [event["type"] for event in saved["events"]] == [
        "pending", "started", "verification_failed", "verified",
    ]


def test_desktop_broker_allows_one_grant_checked_in_memory_screen_read(tmp_db):
    from datetime import datetime, timedelta, timezone
    from app.desktop.broker import DesktopBroker
    from app.desktop.contracts import DesktopAction, DesktopGrant, desktop_action_sha256
    from app.desktop.grants import init_desktop_grants, save_desktop_grant
    from app.desktop.runs import init_desktop_runs

    init_desktop_grants()
    init_desktop_runs()
    action = DesktopAction(operation="take_screenshot")
    grant = save_desktop_grant(DesktopGrant(
        workflow_revision_id="revision-1", approved_by="person-1",
        capabilities=["screen_read"], allowed_applications=["firefox"],
        action_sha256=desktop_action_sha256(action),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    ))
    broker = DesktopBroker(screenshotter=lambda: b"PNG data")

    result = broker.execute("revision-1", action, grant.id)

    assert broker.consume_screenshot("revision-1", result["run_id"], grant.id) == b"PNG data"
    with pytest.raises(ValueError, match="not available"):
        broker.consume_screenshot("revision-1", result["run_id"], grant.id)


def test_agent_screenshot_observation_is_bounded_and_not_an_executable_payload():
    from app.desktop.agent_control import _agent_screenshot_result

    observation = _agent_screenshot_result(
        b"PNG data", {"run_id": "run-1", "status": "completed"}, "restricted")

    assert observation["screenshot"] == {"mime_type": "image/png", "bytes": 8}
    assert observation["access_mode"] == "restricted"
    assert observation["_agent_image_data_url"].startswith("data:image/png;base64,")
    with pytest.raises(ValueError, match="8 MiB"):
        _agent_screenshot_result(b"x" * (8 * 1024 * 1024 + 1), {}, "restricted")


def test_restricted_agent_wait_returns_terminal_approval_state(monkeypatch):
    from app.desktop import agent_control

    states = iter(["pending", "pending", "approved"])
    monkeypatch.setattr(agent_control, "get_desktop_approval_request",
                        lambda _request_id: (object(), next(states)))
    sleeps = []

    assert agent_control._wait_for_agent_approval(
        "request-1", 10, sleep=sleeps.append, monotonic=iter([0, 1, 2]).__next__) == "approved"
    assert sleeps == [0.25, 0.25]


def test_restricted_agent_wait_reports_timeout_without_executing(monkeypatch):
    from app.desktop import agent_control

    monkeypatch.setattr(agent_control, "get_desktop_approval_request", lambda _request_id: (object(), "pending"))

    assert agent_control._wait_for_agent_approval(
        "request-1", 1, sleep=lambda _seconds: None, monotonic=iter([0, 1]).__next__) == "timed_out"


def test_electron_desktop_approval_route_fails_closed_without_main_authority(tmp_db, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app

    monkeypatch.delenv("PCOS_ELECTRON_AUTHORITY_TOKEN", raising=False)
    response = TestClient(app).post("/api/internal/electron/desktop/approval-requests/nope/decision",
                                    json={"identity_id": "owner", "decision": "approved"})

    assert response.status_code == 403


def test_electron_desktop_request_list_requires_authority_and_returns_review_metadata(tmp_db, monkeypatch):
    from fastapi.testclient import TestClient
    from app.auth.local_identity import create_local_identity, init_local_identity_tables
    from app.desktop.approvals import create_desktop_approval_request, init_desktop_approval_tables
    from app.desktop.contracts import DesktopAction
    from app.main import app
    from datetime import datetime, timedelta, timezone

    init_local_identity_tables(); init_desktop_approval_tables()
    owner = create_local_identity("Owner")
    create_desktop_approval_request("revision-1", DesktopAction(operation="take_screenshot"), owner.id,
                                    datetime.now(timezone.utc) + timedelta(minutes=5))
    monkeypatch.setenv("PCOS_ELECTRON_AUTHORITY_TOKEN", "test-token")
    client = TestClient(app)
    assert client.get("/api/internal/electron/desktop/approval-requests").status_code == 403
    response = client.get("/api/internal/electron/desktop/approval-requests",
                          headers={"x-pcos-electron-authority": "test-token"})
    assert response.status_code == 200
    assert response.json()["requests"][0]["action"]["operation"] == "take_screenshot"


def test_legacy_pixel_approval_is_visible_but_cannot_be_approved(tmp_db, monkeypatch):
    import json
    from datetime import datetime, timedelta, timezone
    from fastapi.testclient import TestClient
    from app.auth.local_identity import create_local_identity, init_local_identity_tables
    from app.db import memory_store
    from app.desktop.approvals import init_desktop_approval_tables
    from app.main import app

    init_local_identity_tables(); init_desktop_approval_tables()
    owner = create_local_identity("Owner")
    request_id = "legacy-pixel-request"
    encoded = json.dumps({
        "id": request_id,
        "workflow_revision_id": "legacy-pointer-v1",
        "action": {"operation": "mouse_move", "x": 960, "y": 540},
        "action_sha256": "0" * 64,
        "requested_for_identity_id": owner.id,
        "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "access_mode": "scoped",
        "auto_execute_on_approval": False,
    })
    conn = memory_store.get_connection()
    try:
        conn.execute("""INSERT INTO desktop_approval_requests
            (id, request_json, status, revoked_at) VALUES (?, ?, 'pending', NULL)""",
                     (request_id, encoded))
        conn.commit()
    finally:
        conn.close()

    monkeypatch.setenv("PCOS_ELECTRON_AUTHORITY_TOKEN", "test-token")
    client = TestClient(app)
    listed = client.get("/api/internal/electron/desktop/approval-requests",
                        headers={"x-pcos-electron-authority": "test-token"})
    assert listed.status_code == 200
    legacy = listed.json()["requests"][0]
    assert legacy["status"] == "invalid_schema"
    assert legacy["action"] == {"operation": "mouse_move"}
    assert set(legacy["action"]) == {"operation"}

    decided = client.post(
        f"/api/internal/electron/desktop/approval-requests/{request_id}/decision",
        headers={"x-pcos-electron-authority": "test-token"},
        json={"identity_id": owner.id, "decision": "approved"},
    )
    assert decided.status_code == 400
    assert "unsupported legacy action schema" in decided.json()["detail"]


def test_electron_desktop_request_accepts_json_iso_expiry(tmp_db, monkeypatch):
    from fastapi.testclient import TestClient
    from app.auth.local_identity import create_local_identity, init_local_identity_tables
    from app.desktop.approvals import init_desktop_approval_tables
    from app.main import app

    init_local_identity_tables(); init_desktop_approval_tables()
    owner = create_local_identity("Owner")
    monkeypatch.setenv("PCOS_ELECTRON_AUTHORITY_TOKEN", "test-token")
    response = TestClient(app).post(
        "/api/internal/electron/desktop/approval-requests",
        headers={"x-pcos-electron-authority": "test-token"},
        json={"workflow_revision_id": "revision-1", "identity_id": owner.id,
              "action": {"operation": "launch_application", "application": "firefox"},
              "expires_at": "2030-01-01T00:00:00Z"},
    )

    assert response.status_code == 200
    assert response.json()["action"]["application"] == "firefox"


def test_agent_desktop_tool_requests_and_waits_for_approval_without_unrestricted_grant(tmp_db, monkeypatch):
    from app.auth.local_identity import init_local_identity_tables
    from app.ai.profiles import init_ai_tables
    import app.desktop.agent_control as agent_control
    from app.desktop.approvals import init_desktop_approval_tables, list_desktop_approval_requests

    init_local_identity_tables(); init_desktop_approval_tables(); init_ai_tables()
    monkeypatch.setattr(agent_control, "_wait_for_agent_approval", lambda *_args, **_kwargs: "timed_out")
    active_runs = []
    result = agent_control.request_or_execute_agent_desktop_action(
        "agent-1", 3, {"operation": "launch_application", "application": "firefox"},
        on_desktop_run=active_runs.append)

    assert result["status"] == "not_executed"
    assert result["approval_status"] == "timed_out"
    request = list_desktop_approval_requests()[0]
    assert request["requested_by_agent_id"] == "agent-1"
    assert request["auto_execute_on_approval"] is False
    assert request["workflow_revision_id"] == "agent:agent-1:revision:3"


def test_restricted_agent_continues_with_the_exact_approved_action(tmp_db, monkeypatch):
    from app.auth.local_identity import init_local_identity_tables
    from app.ai.profiles import init_ai_tables
    import app.desktop.agent_control as agent_control
    from app.desktop.approvals import (decide_desktop_approval, init_desktop_approval_tables,
                                       list_desktop_approval_requests)
    import app.desktop.routes as desktop_routes

    init_local_identity_tables(); init_desktop_approval_tables(); init_ai_tables()
    calls = []

    class Broker:
        def execute(self, workflow_revision_id, action, grant_id):
            calls.append((workflow_revision_id, action, grant_id))
            return {"run_id": "run-1", "status": "completed"}

    def approve_created_request(request_id, _deadline):
        request = list_desktop_approval_requests()[0]
        assert request["id"] == request_id
        decide_desktop_approval(request_id, request["requested_for_identity_id"], "approved")
        return "approved"

    monkeypatch.setattr(desktop_routes, "desktop_broker", Broker())
    monkeypatch.setattr(agent_control, "_wait_for_agent_approval", approve_created_request)

    active_runs = []
    result = agent_control.request_or_execute_agent_desktop_action(
        "agent-1", 3, {"operation": "launch_application", "application": "firefox"},
        on_desktop_run=active_runs.append)

    assert result["status"] == "executed"
    assert result["access_mode"] == "restricted"
    assert calls[0][0] == "agent:agent-1:revision:3"
    assert active_runs == ["run-1", None]


def test_published_agent_does_not_inherit_workflow_wide_exact_grant(tmp_db, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from app.auth.local_identity import create_local_identity, init_local_identity_tables
    from app.ai.profiles import init_ai_tables
    import app.desktop.agent_control as agent_control
    from app.desktop.approvals import (create_desktop_approval_request, decide_desktop_approval,
                                       init_desktop_approval_tables)
    from app.desktop.contracts import DesktopAction
    import app.desktop.routes as desktop_routes

    init_local_identity_tables(); init_desktop_approval_tables(); init_ai_tables()
    owner = create_local_identity("Owner")
    revision = "published-revision-1"
    action = DesktopAction(operation="launch_application", application="firefox")
    approval = create_desktop_approval_request(
        revision, action, owner.id, datetime.now(timezone.utc) + timedelta(minutes=5))
    decide_desktop_approval(approval.id, owner.id, "approved")
    calls = []

    class Broker:
        def execute(self, workflow_revision_id, executed_action, grant_id):
            calls.append((workflow_revision_id, executed_action, grant_id))
            return {"run_id": "run-scoped", "status": "started"}

    monkeypatch.setattr(desktop_routes, "desktop_broker", Broker())
    monkeypatch.setattr(agent_control, "_wait_for_agent_approval", lambda *_args, **_kwargs: "timed_out")
    result = agent_control.request_or_execute_agent_desktop_action(
        "agent-1", 1, action.model_dump(exclude_none=True), workflow_revision_id=revision)

    assert result["status"] == "not_executed"
    assert result["approval_status"] == "timed_out"
    assert calls == []


def test_agent_desktop_tool_runs_automatically_with_unrestricted_grant(tmp_db, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from app.auth.local_identity import create_local_identity, init_local_identity_tables
    from app.ai.profiles import init_ai_tables
    from app.desktop.agent_control import request_or_execute_agent_desktop_action
    from app.desktop.approvals import (create_unrestricted_desktop_approval_request,
                                       decide_desktop_approval, init_desktop_approval_tables)
    import app.desktop.routes as desktop_routes

    init_local_identity_tables(); init_desktop_approval_tables(); init_ai_tables()
    owner = create_local_identity("Owner")
    revision = "published-workflow-revision"
    approval = create_unrestricted_desktop_approval_request(
        revision, owner.id, datetime.now(timezone.utc) + timedelta(minutes=5))
    decide_desktop_approval(approval.id, owner.id, "approved")

    calls = []
    class Broker:
        def execute(self, workflow_revision_id, action, grant_id):
            calls.append((workflow_revision_id, action, grant_id))
            return {"run_id": "run-1", "status": "started"}
    monkeypatch.setattr(desktop_routes, "desktop_broker", Broker())
    import app.desktop.agent_control as agent_control
    monkeypatch.setattr(agent_control, "_wait_for_agent_approval", lambda *_args, **_kwargs: "timed_out")

    result = request_or_execute_agent_desktop_action(
        "agent-2", 1, {"operation": "launch_application", "application": "firefox"},
        workflow_revision_id=revision)

    assert result["status"] == "not_executed"
    assert result["approval_status"] == "timed_out"
    assert calls == []


def test_desktop_agent_tool_suppresses_duplicate_action_in_same_run(monkeypatch):
    import app.desktop.agent_control as agent_control

    calls = []
    def execute(*args):
        calls.append(args[2])
        return {"status": "verified", "execution": {"run_id": "run-once"}}
    monkeypatch.setattr(agent_control, "request_or_execute_agent_desktop_action", execute)
    tool = agent_control.desktop_control_tool("agent-1", 2, workflow_revision_id="revision-1")
    action = {"operation": "launch_application", "application": "firefox"}

    first = tool.execute(action)
    second = tool.execute(action)

    assert len(calls) == 1
    assert first["status"] == second["status"] == "verified"
    assert second["duplicate_suppressed"] is True


def test_desktop_agent_tool_takes_fresh_screenshot_for_each_read(monkeypatch):
    import app.desktop.agent_control as agent_control

    captures = []
    def capture(*_args):
        captures.append(len(captures) + 1)
        return {"status": "executed", "execution": {"run_id": f"screen-{captures[-1]}",
                "status": "completed"}, "screenshot": {"bytes": 4},
                "_agent_image_data_url": f"data:image/png;base64,UE5H{captures[-1]}"}
    monkeypatch.setattr(agent_control, "request_or_execute_agent_desktop_action", capture)
    tool = agent_control.desktop_control_tool("agent-1", 2, workflow_revision_id="revision-1")
    action = {"operation": "take_screenshot"}

    before = tool.execute(action)
    after = tool.execute(action)

    assert len(captures) == 2
    assert before["execution"]["run_id"] == "screen-1"
    assert after["execution"]["run_id"] == "screen-2"
    assert "duplicate_suppressed" not in after
