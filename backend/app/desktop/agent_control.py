"""The only desktop-control tool exposed to an AI agent runtime.

Agent text never becomes a shell command. Every invocation is parsed as a
DesktopAction and goes through the same grant-gated broker as the UI.
"""

from datetime import datetime, timedelta, timezone
import base64
import hashlib
import json
import threading
import time

from app.auth.local_identity import get_or_create_local_identity
from app.desktop.approvals import (approved_desktop_request, create_desktop_approval_request,
                                   get_desktop_approval_request)
from app.desktop.contracts import DesktopAction, desktop_action_sha256, required_capability


_MAX_AGENT_SCREENSHOT_BYTES = 8 * 1024 * 1024
_APPROVAL_POLL_SECONDS = 0.25


def _agent_screenshot_result(image: bytes, execution: dict, access_mode: str) -> dict:
    """Return a bounded, in-memory visual observation for a vision-capable agent.

    The special field is removed before the ordinary JSON tool transcript is
    persisted. It is only converted into an image content part for the next
    model call by ``BaseAgent``.
    """
    if not image or len(image) > _MAX_AGENT_SCREENSHOT_BYTES:
        raise ValueError("Desktop screenshot is empty or exceeds the 8 MiB agent observation limit")
    return {
        "status": "executed", "access_mode": access_mode, "execution": execution,
        "screenshot": {"mime_type": "image/png", "bytes": len(image)},
        "_agent_image_data_url": "data:image/png;base64," + base64.b64encode(image).decode("ascii"),
    }


def agent_workflow_revision(agent_id: str, agent_revision: int) -> str:
    return f"agent:{agent_id}:revision:{agent_revision}"


def _record_parent_permission_event(parent_run_id: str | None, event_type: str,
                                    payload: dict) -> None:
    """Keep the agent-run timeline useful without storing typed action contents."""
    if parent_run_id is None:
        return
    event = {"event": "permission", **payload}
    from app.ai.runs import add_agent_event
    from app.workflows.ledger import append_event
    add_agent_event(parent_run_id, event)
    append_event("run", parent_run_id, "permission", event_type, event)


def _executed_agent_action(workflow_revision_id: str, action: DesktopAction, grant_id: str,
                           access_mode: str, cancel_check=None, on_desktop_run=None,
                           parent_agent_run_id: str | None = None,
                           target_window_title: str | None = None) -> dict:
    from app.desktop.routes import desktop_broker
    if parent_agent_run_id is None:
        options = ({"target_window_title": target_window_title}
                   if target_window_title is not None else {})
        result = desktop_broker.execute(workflow_revision_id, action, grant_id, **options)
    else:
        options = ({"target_window_title": target_window_title}
                   if target_window_title is not None else {})
        result = desktop_broker.execute(workflow_revision_id, action, grant_id,
                                        parent_agent_run_id=parent_agent_run_id, **options)
    if on_desktop_run is not None:
        on_desktop_run(result["run_id"])
    if result.get("status") == "cancelled":
        return {"status": "cancelled", "access_mode": access_mode,
                "grant_id": grant_id, "execution": result}
    verification = None
    try:
        if action.operation == "launch_application":
            verifier = getattr(desktop_broker, "verify_application", None)
            if callable(verifier):
                # Application startup is asynchronous. Retry for a bounded window
                # so a healthy launch is not reported as failed merely because
                # Firefox needed a moment to create its process.
                for attempt in range(20):
                    if cancel_check is not None and cancel_check():
                        break
                    verification = verifier(result["run_id"])
                    if verification.get("verification", {}).get("passed") is True:
                        break
                    if attempt < 19:
                        time.sleep(0.25)
                if verification is None:
                    verification = {"run_id": result["run_id"], "status": "verification_failed",
                                    "verification": {"passed": False, "reason": "cancelled"}}
        if action.operation == "take_screenshot":
            image = desktop_broker.consume_screenshot(workflow_revision_id, result["run_id"], grant_id)
            return _agent_screenshot_result(image, result, access_mode)
        return {"status": verification["status"] if verification else "executed",
                "access_mode": access_mode, "grant_id": grant_id,
                "execution": result, **({"verification": verification} if verification else {})}
    finally:
        if on_desktop_run is not None:
            on_desktop_run(None)


def _wait_for_agent_approval(request_id: str, deadline: float, *, sleep=time.sleep,
                             monotonic=time.monotonic, cancel_check=None) -> str:
    """Wait only for the exact approval request created by this tool call."""
    while monotonic() < deadline:
        if cancel_check is not None and cancel_check():
            return "cancelled"
        found = get_desktop_approval_request(request_id)
        if found is None:
            return "missing"
        _, status = found
        if status != "pending":
            return status
        sleep(_APPROVAL_POLL_SECONDS)
    return "timed_out"


def request_or_execute_agent_desktop_action(agent_id: str, agent_revision: int,
                                            action_payload: dict,
                                            approval_timeout_seconds: float = 300,
                                            cancel_check=None,
                                            action_policy=None,
                                            workflow_revision_id: str | None = None,
                                            on_desktop_run=None,
                                            parent_agent_run_id: str | None = None,
                                            target_window_title: str | None = None) -> dict:
    """Execute under a live unrestricted grant or ask the owner for this action.

    A restricted agent never receives a grant ID and therefore cannot bypass the
    owner decision. Electron notices the resulting pending request and presents
    the owner with an OS notification.
    """
    action = DesktopAction.model_validate(action_payload)
    if action_policy is not None and not action_policy(action):
        raise ValueError("Desktop action is outside the agent's published workflow capabilities")
    workflow_revision_id = workflow_revision_id or agent_workflow_revision(agent_id, agent_revision)
    from app.desktop.agent_permissions import (get_agent_action_decision, get_agent_action_grant_id,
                                               record_agent_permission_use)
    saved_decision = get_agent_action_decision(agent_id, workflow_revision_id, action)
    action_hash = desktop_action_sha256(action)
    capability = required_capability(action)
    if saved_decision == "denied":
        _record_parent_permission_event(parent_agent_run_id, "decision", {
            "operation": "permission_check", "decision": "denied",
            "capability": capability, "action_sha256": action_hash,
        })
        return {"status": "not_executed", "access_mode": "restricted",
                "permission_status": "denied", "reason": "Agent permission was denied by the owner"}
    from app.desktop.agent_permissions import get_active_agent_session_grant_id
    session_grant_id = get_active_agent_session_grant_id(agent_id, workflow_revision_id)
    if session_grant_id is not None:
        _record_parent_permission_event(parent_agent_run_id, "decision", {
            "operation": "permission_check", "decision": "allowed",
            "access_mode": "unrestricted", "capability": capability,
            "action_sha256": action_hash,
        })
        from app.desktop.grants import authorize_persisted_desktop_action
        session_grant = authorize_persisted_desktop_action(
            workflow_revision_id, action, session_grant_id)
        result = _executed_agent_action(workflow_revision_id, action, session_grant.id,
                                        "unrestricted", cancel_check, on_desktop_run,
                                        parent_agent_run_id, target_window_title)
        if result.get("status") in {"executed", "verified"}:
            record_agent_permission_use(agent_id, workflow_revision_id, action)
        return result
    if saved_decision == "allowed":
        _record_parent_permission_event(parent_agent_run_id, "decision", {
            "operation": "permission_check", "decision": "allowed",
            "access_mode": "restricted", "capability": capability,
            "action_sha256": action_hash,
        })
        from app.desktop.grants import authorize_persisted_desktop_action
        saved_grant_id = get_agent_action_grant_id(agent_id, workflow_revision_id, action)
        if saved_grant_id is None:
            raise ValueError("Saved agent permission has no live exact-action grant; review permissions")
        saved_grant = authorize_persisted_desktop_action(workflow_revision_id, action, saved_grant_id)
        result = _executed_agent_action(workflow_revision_id, action, saved_grant.id,
                                       "restricted", cancel_check, on_desktop_run,
                                       parent_agent_run_id, target_window_title)
        if result.get("status") in {"executed", "verified"}:
            record_agent_permission_use(agent_id, workflow_revision_id, action)
        return result
    # Agent authority is keyed by the saved agent revision above. Do not reuse
    # a workflow-wide grant here: another agent built from the same pipeline
    # must not inherit its permissions.
    if not 1 <= approval_timeout_seconds <= 3600:
        raise ValueError("Desktop approval wait must be between 1 second and 1 hour")
    owner = get_or_create_local_identity("PCOS Desktop Owner")
    request = create_desktop_approval_request(
        workflow_revision_id, action, owner.id,
        datetime.now(timezone.utc) + timedelta(seconds=approval_timeout_seconds),
        requested_by_agent_id=agent_id, auto_execute_on_approval=False,
    )
    _record_parent_permission_event(parent_agent_run_id, "approval", {
        "operation": "approval_requested", "request_id": request.id,
        "decision": "pending", "capability": capability,
        "action_sha256": action_hash,
    })
    # The HTTP agent run deliberately stays alive during this bounded wait.
    # Electron independently receives the request notification and decides it.
    remaining_seconds = max(0.0, (request.expires_at - datetime.now(timezone.utc)).total_seconds())
    if cancel_check is None:
        # Preserve the narrow helper signature used by integrations that
        # replace the approval waiter in tests or host adapters.
        status = _wait_for_agent_approval(request.id, time.monotonic() + remaining_seconds)
    else:
        status = _wait_for_agent_approval(request.id, time.monotonic() + remaining_seconds,
                                          cancel_check=cancel_check)
    if status != "approved":
        _record_parent_permission_event(parent_agent_run_id, "approval", {
            "operation": "approval_decided", "request_id": request.id,
            "decision": status, "capability": capability,
            "action_sha256": action_hash,
        })
        if status == "denied":
            from app.desktop.agent_permissions import persist_agent_approval_decision
            persist_agent_approval_decision(agent_id, workflow_revision_id, action, status)
        return {"status": "not_executed", "access_mode": "restricted", "approval_request_id": request.id,
                "approval_status": status, "expires_at": request.expires_at.isoformat()}
    _, grant_id = approved_desktop_request(request.id)
    _record_parent_permission_event(parent_agent_run_id, "approval", {
        "operation": "approval_decided", "request_id": request.id,
        "decision": "approved", "capability": capability,
        "action_sha256": action_hash,
    })
    from app.desktop.agent_permissions import persist_agent_approval_decision
    persist_agent_approval_decision(agent_id, workflow_revision_id, action, "approved")
    saved_grant_id = get_agent_action_grant_id(agent_id, workflow_revision_id, action)
    if saved_grant_id is not None:
        grant_id = saved_grant_id
    result = _executed_agent_action(workflow_revision_id, action, grant_id, "restricted",
                                    cancel_check, on_desktop_run, parent_agent_run_id,
                                    target_window_title)
    if result.get("status") in {"executed", "verified"}:
        record_agent_permission_use(agent_id, workflow_revision_id, action)
    return result


def desktop_control_tool(agent_id: str, agent_revision: int, approval_timeout_seconds: float = 300,
                         cancel_check=None, action_policy=None,
                         workflow_revision_id: str | None = None, on_desktop_run=None,
                         parent_agent_run_id: str | None = None, workflow_sequence=None):
    """Construct the BaseAgent Tool without widening its authority."""
    from app.agents.base_agent import Tool
    completed_actions: dict[str, dict] = {}
    action_lock = threading.Lock()
    workflow_started = False

    def execute_published_workflow(args: dict) -> dict:
        nonlocal workflow_started
        if args != {"operation": "execute_published_workflow"}:
            raise ValueError("A capture-bound agent can only run its published workflow")
        if workflow_started:
            return {"status": "failed", "error": "Published workflow already started"}
        workflow_started = True
        action_results: list[dict] = []
        try:
            while workflow_sequence.position < len(workflow_sequence.steps):
                if cancel_check is not None and cancel_check():
                    sequence_error = "Agent run stopped by owner"
                    workflow_sequence.failure = sequence_error
                    return {"status": "cancelled", "error": sequence_error,
                            "_desktop_action_results": action_results}
                workflow_sequence._verify_ready_steps()
                if workflow_sequence.position >= len(workflow_sequence.steps):
                    break
                step = workflow_sequence.steps[workflow_sequence.position]
                if step.kind != "desktop_action" or step.desktop_action is None:
                    raise ValueError("Published workflow stopped at an unsupported step")
                action = step.desktop_action
                workflow_sequence.authorize(action)
                try:
                    result = request_or_execute_agent_desktop_action(
                        agent_id, agent_revision, action.model_dump(mode="json", exclude_none=True),
                        approval_timeout_seconds, cancel_check, action_policy,
                        workflow_revision_id, on_desktop_run, parent_agent_run_id,
                        target_window_title=step.target_window_title,
                    )
                except Exception as error:
                    action_error = type(error).__name__
                    if (type(error).__name__ == "RemoteDesktopPortalError"
                            and str(error).startswith("Timed out waiting for KDE's ")):
                        action_error = str(error)[:240]
                    action_results.append({
                        "action_sha256": desktop_action_sha256(action),
                        "status": "failed", "error": action_error,
                    })
                    raise
                action_result = ({"action_sha256": desktop_action_sha256(action), **result}
                                 if isinstance(result, dict) else
                                 {"action_sha256": desktop_action_sha256(action),
                                  "status": "invalid_result"})
                action_results.append(action_result)
                try:
                    workflow_sequence.record(action, result if isinstance(result, dict) else {})
                except Exception:
                    action_result["status"] = "failed"
                    action_result["verification"] = {"passed": False, "reason": "verification_failed"}
                    raise
                if action_result.get("status") not in {"executed", "verified"}:
                    return {"status": "failed", "error": workflow_sequence.failure or
                            "Published workflow action was not executed",
                            "_desktop_action_results": action_results}

            workflow_sequence.require_complete()
            verified = bool(workflow_sequence.outcome_result and
                            workflow_sequence.outcome_result.get("passed") is True)
            return {
                "status": "verified" if verified else "executed",
                "operation": "execute_published_workflow",
                "completed_actions": len(action_results),
                **({"goal_verification": workflow_sequence.outcome_result}
                   if workflow_sequence.outcome_result is not None else {}),
                "_desktop_action_results": action_results,
            }
        except Exception as error:
            message = workflow_sequence.failure or str(error)
            if workflow_sequence.failure is None:
                workflow_sequence.failure = message
            return {"status": "failed", "error": message,
                    "_desktop_action_results": action_results}

    def execute_once(args: dict) -> dict:
        if workflow_sequence is not None:
            return execute_published_workflow(args)
        action = DesktopAction.model_validate(args)
        normalized = action.model_dump(mode="json", exclude_none=True)
        action_key = hashlib.sha256(json.dumps(
            normalized, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
        cacheable = action.operation != "take_screenshot"
        with action_lock:
            if workflow_sequence is not None:
                workflow_sequence.authorize(action)
                # Identical actions in different published steps are intentional.
                # The sequence cursor, rather than an action hash, bounds repeats.
                cacheable = False
            cached = completed_actions.get(action_key) if cacheable else None
            if cached is not None:
                return {**cached, "duplicate_suppressed": True}
            result = request_or_execute_agent_desktop_action(
                agent_id, agent_revision, normalized, approval_timeout_seconds, cancel_check,
                action_policy, workflow_revision_id, on_desktop_run, parent_agent_run_id)
            if isinstance(result, dict):
                result = {"action_sha256": desktop_action_sha256(action), **result}
            if workflow_sequence is not None:
                workflow_sequence.record(action, result)
            # Cache all terminal decisions as well as successful actions. A model
            # retry must not open repeated approval dialogs or repeat side effects.
            if cacheable and result.get("status") != "pending":
                completed_actions[action_key] = result
            return result

    return Tool(
        name="desktop_control",
        description=("For a capture-bound agent, run the exact typed workflow once; the app "
                     "enforces each saved permission and verifier. For other agents, request "
                     "one typed desktop action under this agent's exact-action permission."),
        input_schema=(
            {"type": "object", "additionalProperties": False, "required": ["operation"],
             "properties": {"operation": {"enum": ["execute_published_workflow"]}}}
            if workflow_sequence is not None else
            {
                "type": "object", "additionalProperties": False, "required": ["operation"],
                "properties": {
                    "operation": {"enum": ["launch_application", "take_screenshot", "mouse_move", "mouse_click", "mouse_drag", "mouse_scroll", "keyboard_type", "key_press", "hotkey"]},
                    "application": {"enum": ["firefox"]},
                    "x_ratio": {"type": "number", "minimum": 0, "maximum": 1},
                    "y_ratio": {"type": "number", "minimum": 0, "maximum": 1},
                    "end_x_ratio": {"type": "number", "minimum": 0, "maximum": 1},
                    "end_y_ratio": {"type": "number", "minimum": 0, "maximum": 1},
                    "duration_ms": {"type": "integer", "minimum": 1, "maximum": 3000},
                    "button": {"enum": ["left", "middle", "right"]}, "text": {"type": "string"},
                    "delta_x": {"type": "number", "minimum": -5000, "maximum": 5000},
                    "delta_y": {"type": "number", "minimum": -5000, "maximum": 5000},
                    "key": {"type": "string"}, "keys": {"type": "array", "items": {"type": "string"}},
                },
            }
        ),
        execute=execute_once,
    )
