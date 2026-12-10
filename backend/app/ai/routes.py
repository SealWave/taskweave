"""Model profile, agent definition, and explicit AI-call HTTP APIs."""

import base64
import json
import time
import uuid

from fastapi import APIRouter, BackgroundTasks, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.ai.profiles import (
    AgentDefinition, ModelProfile, client_for_model_profile, execution_snapshot, get_agent_definition,
    get_model_profile, list_agent_definitions, list_model_profiles,
    public_profile_snapshot, save_agent_definition, save_model_profile,
)
from app.workflows.ledger import append_event, redact_public
from app.ai.structured_output import validate_structured_output


router = APIRouter(prefix="/api")
_MAX_AGENT_SCREENSHOT_BYTES = 8 * 1024 * 1024
_SUPPORTED_AGENT_TOOLS = {"desktop_control"}


@router.get("/gemini/free-models")
def list_gemini_free_models():
    """Return only API-confirmed free-tier Gemini models and their input limits."""
    import os
    from app.ai.providers import gemini_free_model_inventory
    try:
        _, details = gemini_free_model_inventory(os.environ.get("GEMINI_API_KEY", ""))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail="Save a Gemini API key in PCOS Settings first") from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not read Gemini free-tier model metadata") from exc
    return {"models": [item for item in details
                       if item.get("tier") == "free-tier"
                       and isinstance(item.get("context_length"), int)]}


def _reject_unsupported_agent_tools(definition: AgentDefinition) -> None:
    unsupported = sorted(set(definition.allowed_tools) - _SUPPORTED_AGENT_TOOLS)
    if unsupported:
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported agent tools: {', '.join(unsupported)}. Remove them or choose a supported tool.",
        )


class DirectCallRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    model_profile_id: str
    prompt: str = Field(min_length=1, max_length=20000)
    system_prompt: str = Field(default="You are a helpful assistant.", max_length=20000)


class AgentRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    prompt: str = Field(min_length=1, max_length=20000)


class ModelConnectionResult(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    status: str
    profile_id: str
    provider: str
    endpoint: str
    configured_model: str
    model_available: bool
    model_loaded: bool | None = None
    models: list[str]
    model_details: list[dict[str, int | str | bool | None]] = Field(default_factory=list)
    generation_verified: bool | None = None
    generation_latency_ms: int | None = None


def _safe_generation_failure(exc: Exception, provider: str) -> dict:
    """Classify model failures without returning provider bodies or credentials."""
    from openai import APIConnectionError, APITimeoutError

    upstream_status = getattr(exc, "status_code", None)
    if upstream_status == 429:
        category = "rate_or_quota_limit"
        message = "The model is listed, but its provider rejected generation due to a rate or quota limit."
    elif upstream_status == 503:
        category = "provider_unavailable"
        message = "The model is listed, but its provider is temporarily unavailable."
    elif upstream_status in {401, 403}:
        category = "credential_or_access_rejected"
        message = "The model is listed, but the provider rejected generation credentials or access."
    elif upstream_status == 400:
        category = "request_rejected"
        message = "The model is listed, but the provider rejected the generation request."
    elif isinstance(exc, APITimeoutError):
        category = "generation_timeout"
        message = "The model endpoint did not finish the generation check before the timeout."
    elif isinstance(exc, APIConnectionError):
        category = "provider_connection_failed"
        message = "The model endpoint could not complete a generation request."
    else:
        category = "generation_failed"
        message = "The model is listed, but a short generation check failed."
    result = {"message": message, "provider": provider, "category": category}
    if isinstance(upstream_status, int) and not isinstance(upstream_status, bool):
        result["upstream_status"] = upstream_status
    return result


def _lm_studio_model_metadata(base_url: str) -> dict[str, dict[str, int | str | None]]:
    """Read LM Studio's native loaded/context metadata when the API is available."""
    import httpx

    endpoint = base_url.removesuffix("/v1") + "/api/v0/models"
    try:
        response = httpx.get(endpoint, timeout=3.0)
        response.raise_for_status()
        payload = response.json()
    except Exception:
        # The OpenAI-compatible endpoint can still be used when native metadata
        # is unavailable; callers will show context/state as not reported.
        return {}
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return {}

    def positive_int(value) -> int | None:
        return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None

    result = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            continue
        result[row["id"]] = {
            "state": row.get("state") if isinstance(row.get("state"), str) else None,
            "max_context_length": positive_int(row.get("max_context_length")),
            "loaded_context_length": positive_int(row.get("loaded_context_length")),
        }
    return result


class AgentTeamRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    agent_ids: list[str] = Field(min_length=2, max_length=4)
    prompt: str = Field(min_length=1, max_length=20000)
    max_model_calls: int = Field(default=40, ge=1, le=100)
    max_duration_seconds: float = Field(default=300, gt=0, le=3600)


def _published_desktop_goal_verifier(definition: AgentDefinition, revision: dict | None) -> dict | None:
    """Describe only narrowly supported verifier graphs bound to this agent's source."""
    if not isinstance(revision, dict):
        return None
    document = revision.get("document")
    if not isinstance(document, dict):
        return None
    provenance = document.get("provenance")
    steps = document.get("steps")
    if (not isinstance(provenance, dict) or not isinstance(steps, list)
            or provenance.get("pipeline_id") != definition.source_pipeline_id
            or provenance.get("task_node_id") != getattr(definition, "source_task_node_id", None)):
        return None
    by_id = {step.get("id"): step for step in steps if isinstance(step, dict)}
    if len(by_id) != len(steps) or None in by_id:
        return None
    desktop_actions = [step for step in steps if step.get("kind") == "desktop_action"]
    desktop_checks = [step for step in steps if step.get("kind") == "desktop_verification"]
    if len(desktop_actions) + len(desktop_checks) != len(steps):
        return None
    try:
        from app.desktop.contracts import DesktopAction, desktop_action_sha256
        typed_actions = [(step, DesktopAction.model_validate(step.get("desktop_action")))
                         for step in desktop_actions]
    except (TypeError, ValueError):
        return None

    if len(steps) == 2 and len(typed_actions) == 1 and len(desktop_checks) == 1:
        action_step, action = typed_actions[0]
        verifier_step = desktop_checks[0]
        dependencies = verifier_step.get("depends_on")
        check = verifier_step.get("desktop_verification")
        if (action.operation == "launch_application" and action.application == "firefox"
                and action_step.get("approval_required") is True
                and action_step.get("verifier_step_id") == verifier_step.get("id")
                and isinstance(check, dict)
                and check.get("operation") == "application_process_present"
                and check.get("application") == action.application
                and isinstance(dependencies, list) and action_step.get("id") in dependencies):
            return {"kind": "application_process_present",
                    "action_hashes": [desktop_action_sha256(action)],
                    "application": action.application}

    drags = [(step, action) for step, action in typed_actions
             if action.operation == "mouse_drag"]
    if drags:
        screenshots = [(step, action) for step, action in typed_actions
                       if action.operation == "take_screenshot"]
        geometry_checks = [step for step in desktop_checks
                           if (step.get("desktop_verification") or {}).get("operation") == "screen_geometry_matches"]
        change_checks = [step for step in desktop_checks
                         if (step.get("desktop_verification") or {}).get("operation") == "screen_changed"]
        if (len(steps) != 5 * len(drags) or len(desktop_actions) != 3 * len(drags)
                or len(desktop_checks) != 2 * len(drags) or len(screenshots) != 2 * len(drags)
                or len(geometry_checks) != len(drags) or len(change_checks) != len(drags)
                or not all(step.get("approval_required") is True for step in desktop_actions)):
            return None
        capture_geometry = provenance.get("capture_screen_geometry")
        try:
            capture_geometry = json.loads(capture_geometry) if isinstance(capture_geometry, str) else None
        except (TypeError, json.JSONDecodeError):
            return None
        if (not isinstance(capture_geometry, dict)
                or capture_geometry.get("schema_version") != 1
                or capture_geometry.get("coordinate_space") != "monitor_pixels"
                or capture_geometry.get("pixel_ratio") != 1.0):
            return None
        screenshots_by_id = {step.get("id"): (step, action) for step, action in screenshots}
        geometry_by_id = {step.get("id"): step for step in geometry_checks}
        changes_by_id = {step.get("id"): step for step in change_checks}
        action_positions = {step.get("id"): index for index, (step, _) in enumerate(typed_actions)}
        used_screenshots: set[str] = set()
        used_geometry: set[str] = set()
        used_changes: set[str] = set()
        evidence_checks = []
        for drag_step, _drag_action in drags:
            drag_id = drag_step.get("id")
            dependencies = drag_step.get("depends_on")
            check_step = changes_by_id.get(drag_step.get("verifier_step_id"))
            check = (check_step or {}).get("desktop_verification") or {}
            candidates = [item for item in geometry_checks if item.get("id") in (dependencies or [])]
            if (not isinstance(dependencies, list) or len(candidates) != 1 or check_step is None
                    or not isinstance(check_step.get("depends_on"), list)
                    or drag_id not in check_step["depends_on"]
                    or check.get("operation") != "screen_changed"
                    or check_step.get("id") in used_changes):
                return None
            geometry_step = candidates[0]
            geometry = geometry_step.get("desktop_verification") or {}
            before_id = geometry.get("screenshot_step_id")
            before_pair = screenshots_by_id.get(before_id)
            after_pairs = [(step, action) for step, action in screenshots
                           if drag_id in (step.get("depends_on") or [])]
            if before_pair is None or len(after_pairs) != 1:
                return None
            after_step, after_action = after_pairs[0]
            after_id = after_step.get("id")
            check_dependencies = check_step["depends_on"]
            width, height = geometry.get("expected_width"), geometry.get("expected_height")
            if (before_pair[1].operation != "take_screenshot" or after_action.operation != "take_screenshot"
                    or before_id not in (geometry_step.get("depends_on") or [])
                    or geometry_step.get("id") not in dependencies
                    or check.get("before_screenshot_step_id") != before_id
                    or check.get("after_screenshot_step_id") != after_id
                    or after_id not in check_dependencies
                    or not isinstance(width, int) or not isinstance(height, int)
                    or width < 2 or height < 2
                    or capture_geometry.get("width") != width
                    or capture_geometry.get("height") != height
                    or not action_positions[before_id] < action_positions[drag_id] < action_positions[after_id]
                    or before_id in used_screenshots or after_id in used_screenshots
                    or geometry_step.get("id") in used_geometry):
                return None
            used_screenshots.update((before_id, after_id))
            used_geometry.add(geometry_step.get("id"))
            used_changes.add(check_step.get("id"))
            evidence_checks.append({
                "before_action_index": action_positions[before_id],
                "drag_action_index": action_positions[drag_id],
                "after_action_index": action_positions[after_id],
                "before_screenshot_step_id": before_id,
                "after_screenshot_step_id": after_id,
                "expected_width": width, "expected_height": height,
            })
        if (len(used_screenshots) != len(screenshots)
                or len(used_geometry) != len(geometry_checks)
                or len(used_changes) != len(change_checks)):
            return None
        return {"kind": "screen_dragged",
                "action_hashes": [desktop_action_sha256(action) for _, action in typed_actions],
                "drag_checks": evidence_checks}

    # Accept only the compiler's repeated captured-scroll graph:
    # screenshot → geometry precondition → targeted scroll → screenshot → verifier.
    screenshots = [(step, action) for step, action in typed_actions
                   if action.operation == "take_screenshot"]
    scrolls = [(step, action) for step, action in typed_actions
               if action.operation == "mouse_scroll"]
    geometry_checks = [step for step in desktop_checks
                       if (step.get("desktop_verification") or {}).get("operation") == "screen_geometry_matches"]
    scroll_checks = [step for step in desktop_checks
                     if (step.get("desktop_verification") or {}).get("operation") == "screen_scrolled"]
    scroll_count = len(scrolls)
    if (scroll_count < 1 or len(steps) != 5 * scroll_count
            or len(desktop_actions) != 3 * scroll_count
            or len(desktop_checks) != 2 * scroll_count
            or len(screenshots) != 2 * scroll_count
            or len(geometry_checks) != scroll_count or len(scroll_checks) != scroll_count
            or not all(step.get("approval_required") is True for step in desktop_actions)):
        return None
    capture_geometry = provenance.get("capture_screen_geometry")
    try:
        capture_geometry = json.loads(capture_geometry) if isinstance(capture_geometry, str) else None
    except (TypeError, json.JSONDecodeError):
        return None
    if (not isinstance(capture_geometry, dict)
            or capture_geometry.get("schema_version") != 1
            or capture_geometry.get("coordinate_space") != "monitor_pixels"
            or capture_geometry.get("pixel_ratio") != 1.0):
        return None
    screenshots_by_id = {step.get("id"): (step, action) for step, action in screenshots}
    scroll_checks_by_id = {step.get("id"): step for step in scroll_checks}
    action_positions = {step.get("id"): index for index, (step, _) in enumerate(typed_actions)}
    used_screenshots: set[str] = set()
    used_geometry: set[str] = set()
    used_scroll_checks: set[str] = set()
    evidence_checks = []
    for scroll_step, scroll_action in scrolls:
        scroll_id = scroll_step.get("id")
        verifier_id = scroll_step.get("verifier_step_id")
        scroll_check_step = scroll_checks_by_id.get(verifier_id)
        scroll_check = (scroll_check_step or {}).get("desktop_verification") or {}
        scroll_dependencies = scroll_step.get("depends_on")
        check_dependencies = (scroll_check_step or {}).get("depends_on")
        matching_geometry = [item for item in geometry_checks
                             if item.get("id") in (scroll_dependencies or [])]
        if (scroll_check_step is None or not isinstance(scroll_check, dict)
                or not isinstance(scroll_dependencies, list)
                or not isinstance(check_dependencies, list)
                or len(matching_geometry) != 1
                or scroll_check_step.get("id") in used_scroll_checks):
            return None
        geometry_step = matching_geometry[0]
        geometry = geometry_step.get("desktop_verification") or {}
        geometry_id = geometry_step.get("id")
        geometry_dependencies = geometry_step.get("depends_on")
        if not isinstance(geometry, dict) or not isinstance(geometry_dependencies, list):
            return None
        before_id = geometry.get("screenshot_step_id")
        before_pair = screenshots_by_id.get(before_id)
        after_pairs = [(step, action) for step, action in screenshots
                       if scroll_id in (step.get("depends_on") or [])]
        if before_pair is None or len(after_pairs) != 1:
            return None
        after_step, after_action = after_pairs[0]
        after_id = after_step.get("id")
        _, before_action = before_pair
        width, height = geometry.get("expected_width"), geometry.get("expected_height")
        direction = (("down" if scroll_action.delta_y > 0 else "up")
                     if scroll_action.delta_y not in (None, 0)
                     else ("right" if scroll_action.delta_x > 0 else "left"))
        if (before_action.operation != "take_screenshot"
                or after_action.operation != "take_screenshot"
                or before_id not in geometry_dependencies
                or geometry_id not in scroll_dependencies
                or scroll_step.get("verifier_step_id") != scroll_check_step.get("id")
                or scroll_id not in check_dependencies or after_id not in check_dependencies
                or scroll_check.get("operation") != "screen_scrolled"
                or scroll_check.get("before_screenshot_step_id") != before_id
                or scroll_check.get("after_screenshot_step_id") != after_id
                or scroll_check.get("direction") != direction
                or not isinstance(width, int) or not isinstance(height, int)
                or width < 1 or height < 1
                or capture_geometry.get("width") != width
                or capture_geometry.get("height") != height
                or not action_positions[before_id] < action_positions[scroll_id] < action_positions[after_id]
                or before_id in used_screenshots or after_id in used_screenshots
                or geometry_id in used_geometry):
            return None
        used_screenshots.update((before_id, after_id))
        used_geometry.add(geometry_id)
        used_scroll_checks.add(scroll_check_step.get("id"))
        evidence_checks.append({
            "before_action_index": action_positions[before_id],
            "scroll_action_index": action_positions[scroll_id],
            "after_action_index": action_positions[after_id],
            "before_screenshot_step_id": before_id,
            "after_screenshot_step_id": after_id,
            "direction": direction,
            "expected_width": width,
            "expected_height": height,
        })
    if (len(used_screenshots) != len(screenshots)
            or len(used_geometry) != len(geometry_checks)
            or len(used_scroll_checks) != len(scroll_checks)):
        return None
    return {"kind": "screen_scrolled",
            "action_hashes": [desktop_action_sha256(action) for _, action in typed_actions],
            "scroll_checks": evidence_checks}


def _verify_published_desktop_goal(definition: AgentDefinition, revision: dict | None,
                                   action_results: list) -> dict | None:
    """Check a supported final condition from actual action evidence, never model prose."""
    policy = _published_desktop_goal_verifier(definition, revision)
    if policy is None:
        return None
    hashes = policy["action_hashes"]
    if (len(action_results) != len(hashes)
            or any(not isinstance(item, dict) or item.get("action_sha256") != expected
                   for item, expected in zip(action_results, hashes, strict=True))):
        return {"passed": False, "operation": policy["kind"], "reason": "action_sequence_mismatch"}
    if policy["kind"] == "application_process_present":
        result = action_results[0]
        passed = (result.get("status") == "verified"
                  and isinstance(result.get("verification"), dict)
                  and result["verification"].get("verification", {}).get("passed") is True)
        return {"passed": passed, "operation": policy["kind"],
                "application": policy["application"],
                "reason": None if passed else "application_process_not_verified"}

    def screenshot_bytes(result: dict) -> bytes | None:
        value = result.get("_agent_image_data_url")
        prefix = "data:image/png;base64,"
        if not isinstance(value, str) or not value.startswith(prefix):
            return None
        try:
            image = base64.b64decode(value[len(prefix):], validate=True)
        except (ValueError, TypeError):
            return None
        return image if 0 < len(image) <= _MAX_AGENT_SCREENSHOT_BYTES else None

    if any(result.get("status") != "executed" for result in action_results):
        return {"passed": False, "operation": policy["kind"], "reason": "required_action_not_executed"}
    from app.desktop.screen_verification import (verify_screen_changed, verify_screen_geometry,
                                                 verify_screen_scroll)
    if policy["kind"] == "screen_dragged":
        checks = []
        for check in policy["drag_checks"]:
            before = action_results[check["before_action_index"]]
            after = action_results[check["after_action_index"]]
            before_png, after_png = screenshot_bytes(before), screenshot_bytes(after)
            if before_png is None or after_png is None:
                return {"passed": False, "operation": policy["kind"],
                        "reason": "screenshot_evidence_missing"}
            geometry_result = verify_screen_geometry(
                before_png, check["expected_width"], check["expected_height"])
            change_result = verify_screen_changed(before_png, after_png)
            checks.append({
                "before_screenshot_step_id": check["before_screenshot_step_id"],
                "after_screenshot_step_id": check["after_screenshot_step_id"],
                "screen_geometry": geometry_result,
                "screen_change_evidence": change_result,
                "passed": geometry_result["passed"] is True and change_result["passed"] is True,
            })
        passed = bool(checks) and all(item["passed"] for item in checks)
        return {"passed": passed, "operation": policy["kind"], "drag_checks": checks,
                "reason": None if passed else "screen_drag_outcome_not_verified"}
    checks = []
    for check in policy["scroll_checks"]:
        before = action_results[check["before_action_index"]]
        after = action_results[check["after_action_index"]]
        before_png, after_png = screenshot_bytes(before), screenshot_bytes(after)
        if before_png is None or after_png is None:
            return {"passed": False, "operation": policy["kind"],
                    "reason": "screenshot_evidence_missing"}
        geometry_result = verify_screen_geometry(
            before_png, check["expected_width"], check["expected_height"])
        scroll_result = verify_screen_scroll(before_png, after_png, check["direction"])
        checks.append({
            "before_screenshot_step_id": check["before_screenshot_step_id"],
            "after_screenshot_step_id": check["after_screenshot_step_id"],
            "direction": check["direction"],
            "screen_geometry": geometry_result,
            "scroll_evidence": scroll_result,
            "passed": geometry_result["passed"] is True and scroll_result["passed"] is True,
        })
    passed = bool(checks) and all(item["passed"] for item in checks)
    result = {"passed": passed, "operation": policy["kind"],
              "scroll_checks": checks,
              "reason": None if passed else "screen_scroll_goal_not_verified"}
    if len(checks) == 1:
        result.update({"direction": checks[0]["direction"],
                       "screen_geometry": checks[0]["screen_geometry"],
                       "scroll_evidence": checks[0]["scroll_evidence"]})
    return result


@router.post("/model_profiles", status_code=201)
def create_model_profile(profile: ModelProfile):
    if profile.provider == "gemini":
        import os
        from app.ai.providers import gemini_free_model_inventory
        try:
            models, details = gemini_free_model_inventory(os.environ.get("GEMINI_API_KEY", ""))
        except ValueError as exc:
            raise HTTPException(status_code=409, detail="Save a Gemini API key in PCOS Settings first") from exc
        except Exception as exc:
            raise HTTPException(status_code=503, detail="Could not read free-tier Gemini model metadata") from exc
        selected = next((item for item in details if item["id"] == profile.model), None)
        if (profile.model not in models or selected is None
                or not isinstance(selected.get("context_length"), int)):
            raise HTTPException(status_code=422, detail="Selected free-tier Gemini model is unavailable")
        profile = profile.model_copy(update={"context_length": selected.get("context_length")})
    if get_model_profile(profile.id) is not None:
        raise HTTPException(status_code=409, detail="Model profile already exists")
    saved = save_model_profile(profile)
    append_event("model_profile", saved.id, "user", "decision",
                 {"operation": "created", "profile": public_profile_snapshot(saved)})
    return saved


@router.get("/model_profiles")
def read_model_profiles():
    return {"profiles": list_model_profiles()}


@router.get("/model_profiles/{profile_id}")
def read_model_profile(profile_id: str):
    profile = get_model_profile(profile_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Model profile not found")
    return profile


@router.post("/model_profiles/{profile_id}/test", response_model=ModelConnectionResult)
def test_model_profile_connection(profile_id: str):
    """Check model discovery and complete one tiny real generation request."""
    profile = get_model_profile(profile_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Model profile not found")
    try:
        configured_model = profile.model
        if profile.provider == "gemini":
            import os
            from app.ai.providers import gemini_free_model_inventory
            model_ids, model_details = gemini_free_model_inventory(
                os.environ.get("GEMINI_API_KEY", ""))
        else:
            client, configured_model = client_for_model_profile(
                profile, timeout_seconds=5.0, max_retries=0)
            response = client.models.list()
            model_items = [item for item in response.data
                           if isinstance(getattr(item, "id", None), str)
                           and 0 < len(item.id) <= 200][:200]
            model_ids = sorted({
                item.id for item in response.data
                if isinstance(getattr(item, "id", None), str) and 0 < len(item.id) <= 200
            })[:200]
            model_details: list[dict[str, int | str | bool | None]] = []
            for item in model_items:
                context_length = next((getattr(item, key, None) for key in
                                       ("context_length", "max_context_length", "context_window", "max_model_len")
                                       if isinstance(getattr(item, key, None), int)
                                       and not isinstance(getattr(item, key, None), bool)
                                       and getattr(item, key) > 0), None)
                model_details.append({"id": item.id, "context_length": context_length})
        lm_studio_details = (_lm_studio_model_metadata(profile.base_url)
                             if profile.provider == "lm_studio" else {})
        for detail in model_details:
            native = lm_studio_details.get(detail["id"])
            if native is None:
                continue
            state = native.get("state")
            loaded_context = native.get("loaded_context_length")
            detail.update(native)
            # The active context may be lower than the model's theoretical
            # maximum. Never use that maximum as a runtime token budget.
            detail["context_length"] = loaded_context if state == "loaded" else None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail={
            "message": "Could not connect to the configured model endpoint",
            "profile_id": profile.id,
            "provider": profile.provider,
        }) from exc
    if configured_model not in model_ids:
        raise HTTPException(status_code=422, detail={
            "message": "The configured model is not available from this endpoint.",
            "provider": profile.provider,
            "category": "model_unavailable",
        })
    generation_verified = None
    generation_latency_ms = None
    if profile.provider == "gemini":
        client = None
        try:
            client, _ = client_for_model_profile(profile, timeout_seconds=45.0, max_retries=0)
            generation_started = time.perf_counter()
            generation = client.chat.completions.create(
                model=configured_model,
                messages=[{"role": "user", "content": "Reply with OK."}],
                max_tokens=8,
                temperature=0,
                reasoning_effort="low",
            )
            content = generation.choices[0].message.content
            if not isinstance(content, str) or not content.strip():
                raise ValueError("The provider returned no text")
            generation_latency_ms = int((time.perf_counter() - generation_started) * 1000)
            generation_verified = True
        except Exception as exc:
            failure = _safe_generation_failure(exc, profile.provider)
            append_event("model_profile", profile.id, "runtime", "error", {
                "operation": "generation_tested", "status": "failed",
                "category": failure["category"],
                "upstream_status": failure.get("upstream_status"),
            })
            raise HTTPException(status_code=502, detail=failure) from exc
        finally:
            close = getattr(client, "close", None)
            if callable(close):
                close()
    append_event("model_profile", profile.id, "runtime", "decision", {
        "operation": "connection_tested",
        "status": "generation_verified" if generation_verified else "connected",
        "model_count": len(model_ids),
        "configured_model_available": configured_model in model_ids,
        "generation_latency_ms": generation_latency_ms,
    })
    configured_detail = next((item for item in model_details if item["id"] == configured_model), None)
    model_loaded = (
        configured_detail.get("state") == "loaded"
        if profile.provider == "lm_studio" and configured_detail
        and isinstance(configured_detail.get("state"), str)
        else None
    )
    context_length = configured_detail.get("context_length") if configured_detail else None
    if configured_detail and profile.context_length != context_length:
        profile = save_model_profile(profile.model_copy(update={"context_length": context_length}))
    return ModelConnectionResult(
        status="connected", profile_id=profile.id, provider=profile.provider,
        endpoint=profile.base_url, configured_model=configured_model,
        model_available=configured_model in model_ids, models=model_ids,
        model_loaded=model_loaded, model_details=model_details,
        generation_verified=True, generation_latency_ms=generation_latency_ms,
    )


@router.put("/model_profiles/{profile_id}")
def update_model_profile(profile_id: str, profile: ModelProfile):
    if profile.id != profile_id:
        raise HTTPException(status_code=409, detail="Profile ID mismatch")
    if get_model_profile(profile_id) is None:
        raise HTTPException(status_code=404, detail="Model profile not found")
    if profile.provider == "gemini":
        import os
        from app.ai.providers import gemini_free_model_inventory
        try:
            models, details = gemini_free_model_inventory(os.environ.get("GEMINI_API_KEY", ""))
        except ValueError as exc:
            raise HTTPException(status_code=409, detail="Save a Gemini API key in PCOS Settings first") from exc
        except Exception as exc:
            raise HTTPException(status_code=503, detail="Could not read free-tier Gemini model metadata") from exc
        selected = next((item for item in details if item["id"] == profile.model), None)
        if (profile.model not in models or selected is None
                or not isinstance(selected.get("context_length"), int)):
            raise HTTPException(status_code=422, detail="Selected free-tier Gemini model is unavailable")
        profile = profile.model_copy(update={"context_length": selected.get("context_length")})
    saved = save_model_profile(profile)
    append_event("model_profile", saved.id, "user", "decision",
                 {"operation": "updated", "profile": public_profile_snapshot(saved)})
    return saved


@router.post("/agent_definitions", status_code=201)
def create_agent_definition(definition: AgentDefinition):
    if get_agent_definition(definition.id) is not None:
        raise HTTPException(status_code=409, detail="Agent definition already exists")
    _reject_unsupported_agent_tools(definition)
    try:
        saved = save_agent_definition(definition)
        append_event("agent_definition", saved.id, "user", "decision",
                     {"operation": "created", "execution": execution_snapshot(saved)})
        if saved.source_conversation_id:
            append_event("run", saved.source_conversation_id, "agent_definition", "decision",
                         {"operation": "agent_created", "agent_id": saved.id,
                          "pipeline_id": saved.source_pipeline_id, "plan_id": saved.source_plan_id})
        return saved
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/agent_definitions")
def read_agent_definitions():
    return {"agents": list_agent_definitions()}


@router.get("/agent_definitions/{agent_id}")
def read_agent_definition(agent_id: str):
    definition = get_agent_definition(agent_id)
    if definition is None:
        raise HTTPException(status_code=404, detail="Agent definition not found")
    return definition


@router.put("/agent_definitions/{agent_id}")
def update_agent_definition(agent_id: str, definition: AgentDefinition):
    if definition.id != agent_id:
        raise HTTPException(status_code=409, detail="Agent ID mismatch")
    if get_agent_definition(agent_id) is None:
        raise HTTPException(status_code=404, detail="Agent definition not found")
    _reject_unsupported_agent_tools(definition)
    try:
        saved = save_agent_definition(definition)
        append_event("agent_definition", saved.id, "user", "decision",
                     {"operation": "updated", "execution": execution_snapshot(saved)})
        return saved
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/ai/calls")
def make_direct_ai_call(body: DirectCallRequest):
    profile = get_model_profile(body.model_profile_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Model profile not found")
    try:
        client, model = client_for_model_profile(profile)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    run_id = str(uuid.uuid4())
    append_event("run", run_id, "user", "message", {"content": body.prompt})
    profile_snapshot = public_profile_snapshot(profile)
    append_event("run", run_id, "runtime", "decision", {"model_profile": profile_snapshot})
    try:
        request_kwargs = {
            "model": model,
            "messages": [{"role": "system", "content": body.system_prompt},
                         {"role": "user", "content": body.prompt}],
            "temperature": 0.1,
        }
        if profile.provider == "gemini":
            request_kwargs["reasoning_effort"] = "low"
        response = client.chat.completions.create(**request_kwargs)
        text = response.choices[0].message.content or ""
    except Exception as exc:
        failure = _safe_generation_failure(exc, profile.provider)
        append_event("run", run_id, "model", "error", {
            "message": failure["message"], "provider": profile.provider,
            "category": failure["category"],
            "upstream_status": failure.get("upstream_status"),
        })
        raise HTTPException(status_code=502, detail=failure) from exc
    text, redacted_fields = redact_public(text)
    event = append_event("run", run_id, "model", "message",
                         {"content": text, "model_profile": profile_snapshot})
    return {"run_id": run_id, "event_id": event["seq"], "model_profile_id": body.model_profile_id,
            "model": model, "text": text, "redacted_fields": redacted_fields}


def _run_defined_agent_background(run_id: str, definition: AgentDefinition, profile,
                                  prompt: str, snapshot: dict) -> None:
    from app.ai.runs import claim_agent_run, start_agent_run_heartbeat
    if not claim_agent_run(run_id):
        return
    heartbeat_stop, heartbeat_thread = start_agent_run_heartbeat(run_id)
    try:
        _run_claimed_defined_agent(run_id, definition, profile, prompt, snapshot)
    finally:
        heartbeat_stop.set()
        heartbeat_thread.join(timeout=1)


def _run_claimed_defined_agent(run_id: str, definition: AgentDefinition, profile,
                               prompt: str, snapshot: dict) -> None:
    from app.agents.base_agent import AgentCancelled, AgentError, BaseAgent
    from app.ai.runs import (add_agent_event, finish_agent_run, is_cancel_requested,
                             set_agent_active_desktop_run)

    def track_agent_desktop_run(desktop_run_id: str | None) -> None:
        set_agent_active_desktop_run(run_id, desktop_run_id)
        # Close the race where Stop lands after broker dispatch but before the
        # desktop run ID has been persisted for the Stop endpoint to find.
        if desktop_run_id and is_cancel_requested(run_id):
            from app.desktop.routes import desktop_broker
            try:
                desktop_broker.cancel(desktop_run_id)
            except ValueError:
                pass

    tools = []
    source_revision = None
    workflow_sequence = None
    if "desktop_control" in definition.allowed_tools:
        from app.desktop.agent_control import desktop_control_tool
        action_policy = None
        if definition.source_workflow_revision_id:
            from app.workflows.store import get_revision
            from app.desktop.contracts import DesktopAction
            revision = get_revision(definition.source_workflow_revision_id)
            source_revision = revision
            from app.workflows.agent_sequence import DesktopAgentSequence
            try:
                workflow_sequence = DesktopAgentSequence((revision or {}).get("document", {}))
            except ValueError:
                finish_agent_run(run_id, "failed", error="Published desktop workflow is invalid or requires review")
                append_event("run", run_id, definition.name, "error",
                             {"message": "Published desktop workflow is invalid or requires review"})
                return
            allowed_actions = tuple(
                step.get("desktop_action")
                for step in (revision or {}).get("document", {}).get("steps", [])
                if isinstance(step, dict) and isinstance(step.get("desktop_action"), dict)
            )

            def action_policy(action) -> bool:
                for declared in allowed_actions:
                    try:
                        if DesktopAction.model_validate(declared) == action:
                            return True
                    except ValueError:
                        continue
                return False

        tools.append(desktop_control_tool(
            definition.id, definition.revision, max(1, definition.max_duration_seconds - 5),
            cancel_check=lambda: is_cancel_requested(run_id), action_policy=action_policy,
            workflow_revision_id=definition.source_workflow_revision_id,
            on_desktop_run=track_agent_desktop_run, parent_agent_run_id=run_id,
            workflow_sequence=workflow_sequence))

    def on_event(event: dict) -> None:
        # Keep live UI events bounded and avoid persisting model thoughts/prompts.
        public = {key: value for key, value in event.items()
                  if key in {"event", "agent", "iteration", "call_index", "model",
                             "input_tokens", "output_tokens", "total_tokens",
                             "usage_available", "latency_ms", "output_tokens_per_second",
                             "estimated_tokens", "context_length", "usage", "approximate",
                             "status", "llm_calls", "duration_ms"}}
        add_agent_event(run_id, public)

    execution_prompt = definition.system_prompt + (workflow_sequence.instructions() if workflow_sequence else "")
    if workflow_sequence is not None:
        action_count = sum(step.desktop_action is not None for step in workflow_sequence.steps)
        iteration_budget = min(100, max(definition.max_iterations, action_count * 2 + 1))
        model_call_budget = min(100, max(definition.max_model_calls, action_count * 3 + 2))
    else:
        iteration_budget, model_call_budget = definition.max_iterations, definition.max_model_calls
    agent = BaseAgent(definition.name, execution_prompt, tools=tools,
                      max_iterations=iteration_budget,
                      temperature=definition.temperature,
                      model_profile_id=definition.model_profile_id,
                      model_profile=profile,
                      max_model_calls=model_call_budget,
                      max_duration_seconds=definition.max_duration_seconds,
                      output_schema=definition.output_schema,
                      sse_callback=on_event,
                      cancel_check=lambda: is_cancel_requested(run_id),
                      context_length=profile.context_length)
    try:
        result = agent.run(prompt)
        if "desktop_control" in definition.allowed_tools:
            action_results = agent.desktop_action_results
            if not agent.tool_call_counts.get("desktop_control"):
                message = "Agent returned without invoking a desktop action; no desktop action was performed."
                finish_agent_run(run_id, "failed", error=message,
                                 model_calls=agent.model_call_count, desktop_actions=[])
                append_event("run", run_id, definition.name, "error", {"message": message})
                return
            if any(not isinstance(action, dict) or action.get("status") not in {"executed", "verified"}
                   for action in action_results):
                message = "A requested desktop action was not executed or did not pass its action verifier."
                finish_agent_run(run_id, "failed", error=message,
                                 model_calls=agent.model_call_count,
                                 desktop_actions=_public_desktop_action_results(action_results))
                append_event("run", run_id, definition.name, "error", {"message": message})
                return
            if _contains_unexecuted_tool_call(result):
                message = "The model returned a tool-call request as its final result; no verified task outcome was produced."
                finish_agent_run(run_id, "failed", error=message,
                                 model_calls=agent.model_call_count,
                                 desktop_actions=_public_desktop_action_results(action_results))
                append_event("run", run_id, definition.name, "error", {"message": message})
                return
        if workflow_sequence is not None:
            workflow_sequence.require_complete()
        validate_structured_output(result, definition.output_schema)
        if is_cancel_requested(run_id):
            finish_agent_run(run_id, "cancelled", model_calls=agent.model_call_count,
                             desktop_actions=_public_desktop_action_results(
                                 getattr(agent, "desktop_action_results", [])))
            return
        result, redacted_fields = redact_public(result)
        # The agent's action result describes dispatch (or an action-level
        # verifier), not whether its free-form goal was achieved. Until a
        # pipeline-bound final verifier runs, preserve the useful model result
        # and action evidence while keeping the overall outcome explicitly
        # unknown.
        has_desktop_actions = "desktop_control" in definition.allowed_tools
        goal_verification = (_verify_published_desktop_goal(
            definition, source_revision, action_results) if has_desktop_actions else None)
        if workflow_sequence is not None and workflow_sequence.outcome_result is not None:
            goal_verification = workflow_sequence.outcome_result
        goal_verified = bool(goal_verification and goal_verification.get("passed") is True)
        final_status = ("verified" if goal_verified else "unknown_outcome") if has_desktop_actions else "completed"
        outcome_error = (
            "Desktop actions were recorded, but no independent verifier checked whether the agent goal was achieved."
            if has_desktop_actions and not goal_verified else None
        )
        finish_agent_run(run_id, final_status, result=result, error=outcome_error,
                         model_calls=agent.model_call_count,
                         goal_verification=goal_verification,
                         desktop_actions=_public_desktop_action_results(
                             getattr(agent, "desktop_action_results", [])))
        append_event("run", run_id, definition.name,
                     "decision" if has_desktop_actions else "message",
                     {"result": result, "execution": snapshot,
                      "model_calls": agent.model_call_count,
                      "status": final_status,
                      **({"goal_verification": goal_verification} if goal_verification else {}),
                      **({"reason": outcome_error} if outcome_error else {}),
                      "redacted_fields": redacted_fields})
    except AgentCancelled:
        finish_agent_run(run_id, "cancelled", model_calls=agent.model_call_count,
                         desktop_actions=_public_desktop_action_results(
                             getattr(agent, "desktop_action_results", [])))
        append_event("run", run_id, definition.name, "decision", {"operation": "cancelled"})
    except (AgentError, ValueError) as exc:
        failure_message = (workflow_sequence.failure if workflow_sequence else None) or "Agent run failed"
        if is_cancel_requested(run_id):
            finish_agent_run(run_id, "cancelled", model_calls=agent.model_call_count)
        else:
            finish_agent_run(run_id, "failed", error=failure_message,
                             model_calls=agent.model_call_count,
                             desktop_actions=_public_desktop_action_results(
                                 getattr(agent, "desktop_action_results", [])))
        append_event("run", run_id, definition.name, "error", {"message": failure_message})
    except Exception:
        finish_agent_run(run_id, "failed", error="Agent run failed",
                         model_calls=agent.model_call_count,
                         desktop_actions=_public_desktop_action_results(
                             getattr(agent, "desktop_action_results", [])))
        append_event("run", run_id, definition.name, "error", {"message": "Agent run failed"})


def _contains_unexecuted_tool_call(value) -> bool:
    if isinstance(value, dict):
        if isinstance(value.get("tool_call"), dict):
            return True
        return any(_contains_unexecuted_tool_call(item) for item in value.values())
    if isinstance(value, list):
        return any(_contains_unexecuted_tool_call(item) for item in value)
    return False


def _public_desktop_action_results(results: list) -> list[dict]:
    """Persist bounded action evidence without screenshot bytes or private data URLs."""
    output = []
    for result in results:
        if not isinstance(result, dict):
            output.append({"status": "invalid_result"})
            continue
        public = {key: value for key, value in result.items() if key != "_agent_image_data_url"}
        output.append(public)
    return output


@router.post("/agent_definitions/{agent_id}/run")
def run_defined_agent(agent_id: str, body: AgentRunRequest, background_tasks: BackgroundTasks):
    definition = get_agent_definition(agent_id)
    if definition is None:
        raise HTTPException(status_code=404, detail="Agent definition not found")
    unsupported_tools = set(definition.allowed_tools) - {"desktop_control"}
    if unsupported_tools:
        raise HTTPException(status_code=422, detail="Agent contains unsupported tools")
    if "desktop_control" in definition.allowed_tools and (
            not definition.source_pipeline_id or not definition.source_workflow_revision_id):
        raise HTTPException(status_code=422,
                            detail="Desktop agent has no published typed workflow. Rebuild it from a reviewed pipeline before running.")
    if "desktop_control" in definition.allowed_tools:
        try:
            from app.desktop.agent_permissions import list_agent_permissions
            list_agent_permissions(agent_id)  # Enforce pipeline/task/revision binding at dispatch.
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    profile = get_model_profile(definition.model_profile_id)
    if profile is None:
        raise HTTPException(status_code=422, detail="Model profile not found")
    snapshot = execution_snapshot(definition, profile)
    # Non-desktop agents retain the small, synchronous API contract used by
    # existing integrations. Desktop agents are always asynchronous because
    # they may wait for an owner approval for several minutes.
    if "desktop_control" not in definition.allowed_tools:
        from app.agents.base_agent import AgentError, BaseAgent
        run_id = str(uuid.uuid4())
        append_event("run", run_id, "user", "message", {"content": body.prompt})
        append_event("run", run_id, "runtime", "decision", {"execution": snapshot})
        agent = BaseAgent(definition.name, definition.system_prompt,
                          max_iterations=definition.max_iterations,
                          temperature=definition.temperature,
                          model_profile_id=definition.model_profile_id,
                          model_profile=profile,
                          max_model_calls=definition.max_model_calls,
                          max_duration_seconds=definition.max_duration_seconds,
                          output_schema=definition.output_schema,
                          context_length=profile.context_length)
        try:
            result = agent.run(body.prompt)
            validate_structured_output(result, definition.output_schema)
        except (AgentError, ValueError) as exc:
            append_event("run", run_id, definition.name, "error", {"message": "Agent run failed"})
            raise HTTPException(status_code=502,
                                detail={"message": "Agent run failed", "run_id": run_id}) from exc
        result, redacted_fields = redact_public(result)
        append_event("run", run_id, definition.name, "message",
                     {"result": result, "execution": snapshot,
                      "model_calls": agent.model_call_count})
        return {"run_id": run_id, "agent_id": agent_id, "result": result,
                "execution": snapshot, "model_calls": agent.model_call_count,
                "redacted_fields": redacted_fields}
    from app.ai.runs import create_agent_run
    run = create_agent_run(agent_id, snapshot, body.prompt, definition.allowed_tools)
    run_id = run["run_id"]
    append_event("run", run_id, "user", "message", {"content": body.prompt})
    append_event("run", run_id, "runtime", "decision", {"execution": snapshot})
    background_tasks.add_task(_run_defined_agent_background, run_id, definition, profile,
                              body.prompt, snapshot)
    return JSONResponse(status_code=202, content={"run_id": run_id, "agent_id": agent_id,
                                                  "status": "pending", "execution": snapshot})


@router.get("/agent_runtime_runs/{run_id}")
def read_agent_runtime_run(run_id: str):
    from app.ai.runs import get_agent_run
    run = get_agent_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Agent run not found")
    return run


@router.post("/agent_runtime_runs/{run_id}/stop")
def stop_agent_runtime_run(run_id: str):
    from app.ai.runs import get_agent_run, request_cancel_agent_run
    run = request_cancel_agent_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Agent run not found")
    child_id = run.get("child_workflow_run_id")
    if child_id and run.get("cancel_requested"):
        from app.workflows.runner import get_workflow_run, request_cancel_workflow_run
        child = get_workflow_run(child_id)
        if child and request_cancel_workflow_run(child_id):
            from app.workflows.runner import cancel_active_browser_session
            cancel_active_browser_session(child_id)
            from app.desktop.routes import desktop_broker
            stopped = set()
            for event in child.get("events", []):
                child_desktop_id = event.get("child_run_id")
                if child_desktop_id and child_desktop_id not in stopped:
                    stopped.add(child_desktop_id)
                    try:
                        desktop_broker.cancel(child_desktop_id)
                    except ValueError:
                        pass
    desktop_run_id = run.get("active_desktop_run_id")
    if desktop_run_id and run.get("cancel_requested"):
        from app.desktop.runs import get_desktop_run
        desktop_run = get_desktop_run(desktop_run_id)
        if desktop_run and desktop_run.get("status") in {"pending", "running"}:
            from app.desktop.routes import desktop_broker
            try:
                desktop_broker.cancel(desktop_run_id)
            except ValueError:
                pass
    return get_agent_run(run_id)


@router.post("/agent_teams/run")
def run_agent_team_endpoint(body: AgentTeamRequest):
    from app.ai.team import TeamRunError, run_agent_team
    try:
        return run_agent_team(body.agent_ids, body.prompt, body.max_model_calls,
                              body.max_duration_seconds)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except TeamRunError as exc:
        raise HTTPException(status_code=502,
                            detail={"message": str(exc), "run_id": exc.run_id}) from exc
