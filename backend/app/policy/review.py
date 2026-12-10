"""Deny-by-default review of *claimed* plan capabilities.

The plan and bot metadata may be AI-generated. A review is informational only:
it cannot authorize generated Python or remove the live-execution guard.
"""
from urllib.parse import urlparse

from app.models.task_tree import AutomationPlan, PlanStep


KNOWN_CAPABILITIES = frozenset({
    "app_launch", "keyboard_type", "key_press", "mouse_move", "mouse_click",
    "mouse_drag", "mouse_scroll", "screenshot",
    "browser_navigate", "browser_read", "browser_write", "file_read",
    "file_write", "api_request", "model_call",
})
WRITE_CAPABILITIES = frozenset({
    "app_launch", "keyboard_type", "key_press", "mouse_move", "mouse_click", "mouse_drag", "mouse_scroll",
    "browser_navigate", "browser_write", "file_write", "api_request",
})
DESKTOP_CAPABILITIES = frozenset({
    "app_launch", "keyboard_type", "key_press", "mouse_move", "mouse_click",
    "mouse_drag", "mouse_scroll", "screenshot",
})
FILE_CAPABILITIES = frozenset({"file_read", "file_write"})


def review_step(step: PlanStep) -> dict:
    blockers: list[str] = []
    spec = step.bot_spec if isinstance(step.bot_spec, dict) else {}
    capabilities = spec.get("required_capabilities")
    if not isinstance(capabilities, list) or not capabilities or not all(
        isinstance(value, str) and value for value in capabilities
    ):
        capabilities = []
        blockers.append("missing_or_invalid_capability_manifest")
    capabilities = sorted(set(capabilities))
    unknown = sorted(set(capabilities) - KNOWN_CAPABILITIES)
    if unknown:
        blockers.append("unknown_capability")

    target_app = spec.get("target_app") if isinstance(spec.get("target_app"), str) else ""
    target_url = spec.get("target_url") if isinstance(spec.get("target_url"), str) else ""
    target_domain = ""
    if target_url:
        try:
            parsed = urlparse(target_url)
            valid = (parsed.scheme == "https" and bool(parsed.hostname)
                     and not parsed.username and not parsed.password)
        except ValueError:
            valid = False
        if not valid:
            blockers.append("invalid_or_non_https_target_url")
        else:
            target_domain = parsed.hostname.lower()
    if DESKTOP_CAPABILITIES.intersection(capabilities) and not target_app:
        blockers.append("missing_target_app")
    if {"browser_navigate", "browser_write", "api_request"}.intersection(capabilities) and not target_domain:
        blockers.append("missing_allowed_domain")
    if FILE_CAPABILITIES.intersection(capabilities):
        blockers.append("file_scope_not_declared")

    if step.step_type in ("new_bot", "existing_bot"):
        blockers.append("generated_python_not_isolated")
        if step.step_type == "existing_bot":
            blockers.append("existing_bot_manifest_not_attested")
    elif step.step_type == "web_agent":
        blockers.append("web_agent_not_isolated")
    elif step.step_type == "llm_inline":
        blockers.append("model_data_routing_not_approved")
    else:
        blockers.append("unknown_step_type")
    if step.status == "failed":
        blockers.append("step_marked_failed")

    return {
        "step_id": step.id,
        "step_name": step.name,
        "step_type": step.step_type,
        "declared_capabilities": capabilities,
        "target_app": target_app or None,
        "target_domain": target_domain or None,
        "approval_required": bool(WRITE_CAPABILITIES.intersection(capabilities)),
        "capture_consent_required": "screenshot" in capabilities,
        "blockers": blockers,
        "allowed": False,
    }


def review_plan_permissions(plan: AutomationPlan) -> dict:
    steps = [review_step(step) for step in plan.steps]
    return {
        "plan_id": plan.id,
        "status": "blocked",
        "execution_enabled": False,
        "metadata_trusted": False,
        "reason": "Capability declarations are untrusted; isolation, approvals and verification are not implemented",
        "plan_blockers": ["live_execution_disabled"] + (["plan_not_ready"] if plan.status != "ready" else []),
        "steps": steps,
    }
