"""Safe conversion of captured pipelines into editable typed workflow drafts."""

import json
import math
from types import SimpleNamespace
from urllib.parse import urlparse

from app.db.pipeline_store import get_pipeline_by_id
from app.desktop.contracts import DesktopAction
from app.desktop.coordinates import Rectangle, capture_point_to_window_ratio
from app.models.pipeline import Pipeline
from app.workflows.ledger import append_event
from app.workflows.schema import (BrowserAction, DesktopVerification, DesktopTextOutcome, Verification,
                                  WorkflowDocument, WorkflowStep)
from app.workflows.store import create_draft


def _is_enter(step) -> bool:
    return step.action_type.lower() in {"key", "key_press"} and (step.target or "").strip().lower() in {"enter", "return"}


def _captured_window_title(target: str | None) -> str | None:
    """Return the recorded window name, excluding the coordinate suffix."""
    if not isinstance(target, str):
        return None
    title = target.strip().split(" @ (", 1)[0].strip()
    if title.casefold() in {"", "unknown window", "unknown", "n/a", "none"}:
        return None
    return title[:256]


def _captured_window_metadata(step) -> tuple[str | None, dict | None]:
    title = (step.target_window_title or _captured_window_title(step.target))
    geometry = step.target_window_geometry
    if title is None or geometry is None:
        return None, None
    rectangle = (geometry.left, geometry.top, geometry.width, geometry.height)
    if (geometry.schema_version != 1 or geometry.coordinate_space != "monitor_pixels"
            or geometry.title != title or any(not isinstance(value, (int, float))
                                               or not math.isfinite(value) for value in rectangle)
            or geometry.width <= 0 or geometry.height <= 0):
        return None, None
    return title, geometry.to_dict()


def _captured_window_point(x: float, y: float, geometry: dict) -> tuple[float, float] | None:
    """Represent a captured monitor point inside its recorded window."""
    try:
        return capture_point_to_window_ratio(
            x, y, Rectangle(geometry["left"], geometry["top"],
                            geometry["width"], geometry["height"]),
        )
    except (KeyError, TypeError, ValueError):
        return None


def _compile_firefox_launch(subtask, number: int, dependency: str | None) -> list[WorkflowStep] | None:
    steps = subtask.steps
    if len(steps) != 3:
        return None
    launcher, typed, enter = steps
    launcher_action = launcher.action_type.lower()
    launcher_key = (launcher.target or "").strip().lower()
    is_launcher_key = (
        launcher_action == "hotkey" and any(key in launcher_key for key in ("super", "meta", "win"))
    ) or (
        launcher_action in {"key", "key_press"} and launcher_key in {"super", "meta", "win", "windows"}
    )
    if (not is_launcher_key
            or typed.action_type.lower() != "type"
            or (typed.value or "").strip().lower() != "firefox"
            or not _is_enter(enter)):
        return None
    action_id, verifier_id = f"desktop_{number}", f"desktop_check_{number}"
    return [
        WorkflowStep(
            id=action_id, kind="desktop_action", name="Launch Firefox",
            depends_on=[dependency] if dependency else [], approval_required=True,
            verifier_step_id=verifier_id,
            desktop_action=DesktopAction(operation="launch_application", application="firefox"),
        ),
        WorkflowStep(
            id=verifier_id, kind="desktop_verification", name="Verify Firefox is running",
            depends_on=[action_id],
            desktop_verification=DesktopVerification(
                operation="application_process_present", application="firefox"),
        ),
    ]


def _compile_https_navigation(subtask, number: int, dependency: str | None) -> list[WorkflowStep] | None:
    steps = subtask.steps
    if len(steps) != 3:
        return None
    focus, typed, enter = steps
    url = (typed.value or "").strip()
    parsed = urlparse(url)
    if (focus.action_type.lower() != "click"
            or "address" not in (focus.target or "").lower()
            or typed.action_type.lower() != "type"
            or parsed.scheme != "https" or not parsed.hostname
            or not _is_enter(enter)):
        return None
    action_id, verifier_id = f"browser_{number}", f"browser_check_{number}"
    try:
        action = BrowserAction(operation="navigate", domain=parsed.hostname, url=url)
    except ValueError:
        return None
    return [
        WorkflowStep(
            id=action_id, kind="browser_action", name=f"Navigate to {parsed.hostname}",
            depends_on=[dependency] if dependency else [], approval_required=True,
            verifier_step_id=verifier_id, browser_action=action,
        ),
        WorkflowStep(
            id=verifier_id, kind="verification", name="Verify browser URL",
            depends_on=[action_id], verification=Verification(operation="url_matches", expected=url),
        ),
    ]


def _compile_desktop_scroll(pipeline: Pipeline, subtask, number: int,
                            dependency: str | None) -> list[WorkflowStep] | None:
    geometry = pipeline.screen_geometry
    if (geometry is None or geometry.schema_version != 1
            or geometry.coordinate_space != "monitor_pixels"
            or geometry.pixel_ratio != 1.0):
        return None
    compiled: list[WorkflowStep] = []
    previous_id = dependency
    for index, captured in enumerate(subtask.steps, start=1):
        if captured.action_type.lower() != "scroll":
            return None
        target_window_title, target_window_geometry = _captured_window_metadata(captured)
        if target_window_title is None or target_window_geometry is None:
            return None
        x, y = captured.mouse_x, captured.mouse_y
        if (x is None or y is None or not (0 <= x < geometry.width)
                or not (0 <= y < geometry.height)):
            return None
        if ((captured.scroll_dx is None or captured.scroll_dx == 0)
                and (captured.scroll_dy is None or captured.scroll_dy == 0)):
            return None
        window_point = _captured_window_point(x, y, target_window_geometry)
        if window_point is None:
            return None
        before_id = f"scroll_before_{number}_{index}"
        geometry_check_id = f"scroll_geometry_{number}_{index}"
        action_id = f"scroll_action_{number}_{index}"
        after_id = f"scroll_after_{number}_{index}"
        verifier_id = f"scroll_check_{number}_{index}"
        dx = captured.scroll_dx if captured.scroll_dx not in (None, 0) else None
        dy = captured.scroll_dy if captured.scroll_dy not in (None, 0) else None
        direction = ("down" if dy > 0 else "up") if dy is not None else ("right" if dx > 0 else "left")
        compiled.extend([
            WorkflowStep(
                id=before_id, kind="desktop_action", name="Capture screen before scroll",
                depends_on=[previous_id] if previous_id else [], approval_required=True,
                desktop_action=DesktopAction(operation="take_screenshot"),
            ),
            WorkflowStep(
                id=geometry_check_id, kind="desktop_verification", name="Check recorded screen size",
                depends_on=[before_id],
                desktop_verification=DesktopVerification(
                    operation="screen_geometry_matches", screenshot_step_id=before_id,
                    expected_width=geometry.width, expected_height=geometry.height,
                ),
            ),
            WorkflowStep(
                id=action_id, kind="desktop_action", name="Scroll at recorded target",
                depends_on=[geometry_check_id], approval_required=True, verifier_step_id=verifier_id,
                desktop_action=DesktopAction(
                    operation="mouse_scroll", coordinate_space="window_normalized",
                    x_ratio=window_point[0], y_ratio=window_point[1], delta_x=dx, delta_y=dy,
                ),
                target_window_title=target_window_title,
                target_window_geometry=target_window_geometry,
            ),
            WorkflowStep(
                id=after_id, kind="desktop_action", name="Capture screen after scroll",
                depends_on=[action_id], approval_required=True,
                desktop_action=DesktopAction(operation="take_screenshot"),
            ),
            WorkflowStep(
                id=verifier_id, kind="desktop_verification", name="Verify scroll movement",
                depends_on=[action_id, after_id],
                desktop_verification=DesktopVerification(
                    operation="screen_scrolled", direction=direction,
                    before_screenshot_step_id=before_id, after_screenshot_step_id=after_id,
                ),
            ),
        ])
        previous_id = verifier_id
    return compiled or None


def _compile_desktop_drag(pipeline: Pipeline, captured, number: int,
                          dependency: str | None) -> list[WorkflowStep] | None:
    """Compile a captured drag only with a complete, bounded gesture and geometry."""
    geometry = pipeline.screen_geometry
    if (geometry is None or geometry.width < 2 or geometry.height < 2
            or geometry.pixel_ratio != 1.0 or captured.action_type.lower() != "drag"
            or captured.mouse_button not in {"left", "middle", "right"}
            or captured.duration_ms is None or not 1 <= captured.duration_ms <= 3000):
        return None
    points = (captured.mouse_x, captured.mouse_y, captured.mouse_end_x, captured.mouse_end_y)
    if any(value is None for value in points):
        return None
    start_x, start_y, end_x, end_y = points
    if any(value < 0 for value in points) or start_x >= geometry.width or end_x >= geometry.width \
            or start_y >= geometry.height or end_y >= geometry.height:
        return None
    before_id = f"drag_before_{number}"
    geometry_id = f"drag_geometry_{number}"
    action_id = f"drag_action_{number}"
    after_id = f"drag_after_{number}"
    verifier_id = f"drag_check_{number}"
    target_window_title, target_window_geometry = _captured_window_metadata(captured)
    if target_window_title is None or target_window_geometry is None:
        return None
    start_point = _captured_window_point(start_x, start_y, target_window_geometry)
    end_point = _captured_window_point(end_x, end_y, target_window_geometry)
    if start_point is None or end_point is None:
        return None
    compiled = [
        WorkflowStep(
            id=before_id, kind="desktop_action", name="Capture screen before drag",
            depends_on=[dependency] if dependency else [], approval_required=True,
            desktop_action=DesktopAction(operation="take_screenshot"),
        ),
        WorkflowStep(
            id=geometry_id, kind="desktop_verification", name="Check recorded screen size",
            depends_on=[before_id],
            desktop_verification=DesktopVerification(
                operation="screen_geometry_matches", screenshot_step_id=before_id,
                expected_width=geometry.width, expected_height=geometry.height,
            ),
        ),
        WorkflowStep(
            id=action_id, kind="desktop_action", name="Drag at recorded coordinates",
            depends_on=[geometry_id], approval_required=True, verifier_step_id=verifier_id,
            desktop_action=DesktopAction(
                operation="mouse_drag", coordinate_space="window_normalized",
                x_ratio=start_point[0], y_ratio=start_point[1],
                end_x_ratio=end_point[0], end_y_ratio=end_point[1],
                button=captured.mouse_button, duration_ms=captured.duration_ms,
            ),
            target_window_title=target_window_title,
            target_window_geometry=target_window_geometry,
        ),
        WorkflowStep(
            id=after_id, kind="desktop_action", name="Capture screen after drag",
            depends_on=[action_id], approval_required=True,
            desktop_action=DesktopAction(operation="take_screenshot"),
        ),
        WorkflowStep(
            id=verifier_id, kind="desktop_verification", name="Verify visible drag result",
            depends_on=[action_id, after_id],
            desktop_verification=DesktopVerification(
                operation="screen_changed", before_screenshot_step_id=before_id,
                after_screenshot_step_id=after_id,
            ),
        ),
    ]
    return compiled


_CAPTURED_KEYS = {
    "enter": "enter", "return": "enter", "tab": "tab", "escape": "escape",
    "esc": "escape", "backspace": "backspace", "delete": "delete", "space": "space",
    "left": "left", "arrowleft": "left", "right": "right", "arrowright": "right",
    "up": "up", "arrowup": "up", "down": "down", "arrowdown": "down",
    "home": "home", "end": "end", "pageup": "pageup", "pagedown": "pagedown",
}


def _compile_desktop_key_presses(subtask, number: int,
                                 dependency: str | None) -> list[WorkflowStep] | None:
    """Compile named navigation keys only; never copy captured text into an executable action."""
    compiled: list[WorkflowStep] = []
    previous_id = dependency
    for index, captured in enumerate(subtask.steps, start=1):
        if captured.action_type.lower() != "key_press":
            return None
        key = _CAPTURED_KEYS.get((captured.target or "").strip().lower())
        if key is None:
            return None
        before_id = f"key_before_{number}_{index}"
        action_id = f"key_action_{number}_{index}"
        after_id = f"key_after_{number}_{index}"
        verifier_id = f"key_check_{number}_{index}"
        compiled.extend([
            WorkflowStep(
                id=before_id, kind="desktop_action", name="Capture screen before key press",
                depends_on=[previous_id] if previous_id else [], approval_required=True,
                desktop_action=DesktopAction(operation="take_screenshot"),
            ),
            WorkflowStep(
                id=action_id, kind="desktop_action", name=f"Press {key.title()}",
                depends_on=[before_id], approval_required=True, verifier_step_id=verifier_id,
                desktop_action=DesktopAction(operation="key_press", key=key),
            ),
            WorkflowStep(
                id=after_id, kind="desktop_action", name="Capture screen after key press",
                depends_on=[action_id], approval_required=True,
                desktop_action=DesktopAction(operation="take_screenshot"),
            ),
            WorkflowStep(
                id=verifier_id, kind="desktop_verification", name="Check visible keyboard result",
                depends_on=[action_id, after_id],
                desktop_verification=DesktopVerification(
                    operation="screen_changed", before_screenshot_step_id=before_id,
                    after_screenshot_step_id=after_id,
                ),
            ),
        ])
        previous_id = verifier_id
    return compiled or None



def _compile_captured_click_and_type(pipeline: Pipeline, subtask, number: int,
                                     dependency: str | None) -> list[WorkflowStep] | None:
    """Compile explicit clicks and literal typing with geometry and visible checks."""
    geometry = pipeline.screen_geometry
    if (geometry is None or geometry.schema_version != 1
            or geometry.coordinate_space != "monitor_pixels" or geometry.pixel_ratio != 1.0
            or geometry.width < 2 or geometry.height < 2):
        return None
    if not subtask.steps:
        return None
    replay_steps = []
    index = 0
    while index < len(subtask.steps):
        captured = subtask.steps[index]
        if captured.action_type.lower() == "mouse_move":
            end = index
            while end < len(subtask.steps) and subtask.steps[end].action_type.lower() == "mouse_move":
                end += 1
            if end >= len(subtask.steps) or subtask.steps[end].action_type.lower() != "click":
                return None  # cursor motion without a click remains a review stop
            index = end
            continue  # the following absolute click reproduces this cursor movement
        if captured.action_type.lower() not in {"click", "type", "key_press"}:
            return None
        if captured.action_type.lower() == "key_press" and (
                (captured.target or "").strip().lower() not in _CAPTURED_KEYS):
            return None
        replay_steps.append(captured)
        index += 1
    if not replay_steps:
        return None
    compiled: list[WorkflowStep] = []
    previous_id = dependency
    for index, captured in enumerate(replay_steps, start=1):
        before_id = f"capture_before_{number}_{index}"
        geometry_id = f"capture_geometry_{number}_{index}"
        action_id = f"capture_action_{number}_{index}"
        after_id = f"capture_after_{number}_{index}"
        verifier_id = f"capture_check_{number}_{index}"
        if captured.action_type.lower() == "click":
            x, y = captured.mouse_x, captured.mouse_y
            target_window_title, target_window_geometry = _captured_window_metadata(captured)
            if (x is None or y is None or not (0 <= x < geometry.width)
                    or not (0 <= y < geometry.height)
                    or captured.mouse_button not in {"left", "middle", "right"}
                    or target_window_title is None or target_window_geometry is None):
                return None
            window_point = _captured_window_point(x, y, target_window_geometry)
            if window_point is None:
                return None
            action = DesktopAction(operation="mouse_click",
                                   coordinate_space="window_normalized",
                                   x_ratio=window_point[0], y_ratio=window_point[1],
                                   button=captured.mouse_button)
            action_name = "Click recorded target"
        elif captured.action_type.lower() == "type":
            if not isinstance(captured.value, str) or not captured.value or len(captured.value) > 4096:
                return None
            action = DesktopAction(operation="keyboard_type", text=captured.value)
            action_name = "Type captured text"
        else:
            key = _CAPTURED_KEYS.get((captured.target or "").strip().lower())
            if key is None:
                return None
            action = DesktopAction(operation="key_press", key=key)
            action_name = f"Press {key.title()}"
        compiled.extend([
            WorkflowStep(
                id=before_id, kind="desktop_action", name="Capture screen before action",
                depends_on=[previous_id] if previous_id else [], approval_required=True,
                desktop_action=DesktopAction(operation="take_screenshot"),
            ),
            WorkflowStep(
                id=geometry_id, kind="desktop_verification", name="Check recorded screen size",
                depends_on=[before_id],
                desktop_verification=DesktopVerification(
                    operation="screen_geometry_matches", screenshot_step_id=before_id,
                    expected_width=geometry.width, expected_height=geometry.height,
                ),
            ),
            WorkflowStep(
                id=action_id, kind="desktop_action", name=action_name,
                depends_on=[geometry_id], approval_required=True, verifier_step_id=verifier_id,
                desktop_action=action,
                **({"target_window_title": target_window_title}
                   if captured.action_type.lower() == "click" else {}),
                **({"target_window_geometry": target_window_geometry}
                   if captured.action_type.lower() == "click" else {}),
            ),
            WorkflowStep(
                id=after_id, kind="desktop_action", name="Capture screen after action",
                depends_on=[action_id], approval_required=True,
                desktop_action=DesktopAction(operation="take_screenshot"),
            ),
            WorkflowStep(
                id=verifier_id, kind="desktop_verification", name="Verify visible screen change",
                depends_on=[action_id, after_id],
                desktop_verification=DesktopVerification(
                    operation="screen_changed", before_screenshot_step_id=before_id,
                    after_screenshot_step_id=after_id,
                ),
            ),
        ])
        previous_id = verifier_id
    return compiled

def _compile_desktop_input_sequence(pipeline: Pipeline, subtask, number: int,
                                   dependency: str | None) -> list[WorkflowStep] | None:
    """Compose supported input groups in captured order; reject the whole task on gaps."""
    pointer_steps = [step for step in subtask.steps
                    if step.action_type.lower() in {"click", "drag", "scroll", "mouse_move"}]
    pointer_windows = {_captured_window_metadata(step)[0] for step in pointer_steps}
    if pointer_steps and (None in pointer_windows or len(pointer_windows) != 1 or any(
            _captured_window_metadata(step)[1] is None for step in pointer_steps)):
        return None
    compiled: list[WorkflowStep] = []
    previous_id = dependency
    index = 0
    while index < len(subtask.steps):
        captured = subtask.steps[index]
        unique_number = number * 1000 + index + 1
        # A move chain is reproducible only as the positioning portion of its
        # immediately following absolute click. Never discard standalone motion.
        group_end = index + 1
        if captured.action_type.lower() == "mouse_move":
            while (group_end < len(subtask.steps)
                   and subtask.steps[group_end].action_type.lower() == "mouse_move"):
                group_end += 1
            if (group_end >= len(subtask.steps)
                    or subtask.steps[group_end].action_type.lower() != "click"):
                return None
            group_end += 1
        one_step = SimpleNamespace(steps=subtask.steps[index:group_end])
        if captured.action_type.lower() == "drag":
            group = _compile_desktop_drag(pipeline, captured, unique_number, previous_id)
        elif captured.action_type.lower() == "scroll":
            group = _compile_desktop_scroll(pipeline, one_step, unique_number, previous_id)
        elif captured.action_type.lower() == "key_press":
            group = _compile_desktop_key_presses(one_step, unique_number, previous_id)
        elif captured.action_type.lower() in {"click", "type", "mouse_move"}:
            group = _compile_captured_click_and_type(pipeline, one_step, unique_number, previous_id)
        else:
            return None
        if group is None:
            return None
        compiled.extend(group)
        previous_id = group[-1].id
        index = group_end
    return compiled or None


def compile_pipeline_to_document(pipeline: Pipeline,
                                 task_node_id: str | None = None,
                                 target_screen_geometry: dict | None = None) -> WorkflowDocument:
    """Compile the full capture or one named task; stop on unsupported patterns."""
    steps: list[WorkflowStep] = []
    previous_id = None
    subtasks = pipeline.subtasks
    if task_node_id is not None:
        subtasks = [item for item in subtasks if item.id == task_node_id]
        if not subtasks:
            raise ValueError("Selected task was not found in the source pipeline")
    provenance = {"pipeline_id": pipeline.id, "compiler": "typed_capture_v2"}
    if pipeline.screen_geometry is not None:
        provenance["capture_screen_geometry"] = json.dumps(
            pipeline.screen_geometry.to_dict(), sort_keys=True, separators=(",", ":"))
    if task_node_id is not None:
        provenance["task_node_id"] = task_node_id
    for number, subtask in enumerate(subtasks, start=1):
        compiled = _compile_firefox_launch(subtask, number, previous_id)
        if compiled is None:
            compiled = _compile_captured_click_and_type(pipeline, subtask, number, previous_id)
        if compiled is None:
            compiled = _compile_desktop_input_sequence(pipeline, subtask, number, previous_id)
        if compiled is None:
            browser_candidate = _compile_https_navigation(subtask, number, previous_id)
            # A browser adapter owns a fresh isolated browser context. It must
            # never be presented as continuation inside a separately launched
            # desktop Firefox window.
            has_desktop_surface = any(step.kind == "desktop_action" for step in steps)
            compiled = None if has_desktop_surface else browser_candidate
        if compiled is None:
            step_id = f"review_{number}"
            compiled = [WorkflowStep(
                id=step_id, kind="stop",
                name=f"Manual review: {subtask.name or 'captured subtask'}",
                depends_on=[previous_id] if previous_id else [],
            )]
        for item in compiled:
            provenance[f"{item.id}_source_subtask_id"] = subtask.id
        steps.extend(compiled)
        previous_id = compiled[-1].id
    document = WorkflowDocument(
        schema_version=1,
        name=pipeline.main_task or "Captured workflow proposal",
        description=("Exact supported capture patterns are compiled to typed actions; "
                     "all other actions stop for manual review."),
        provenance=provenance,
        steps=steps,
    )
    if target_screen_geometry is not None:
        width = target_screen_geometry.get("width")
        height = target_screen_geometry.get("height")
        if (not isinstance(width, int) or isinstance(width, bool) or not 1 <= width <= 32768
                or not isinstance(height, int) or isinstance(height, bool) or not 1 <= height <= 32768
                or target_screen_geometry.get("schema_version") != 1
                or target_screen_geometry.get("coordinate_space") != "monitor_pixels"):
            raise ValueError("Target screen geometry must be a supported monitor-pixel frame")
        for step in document.steps:
            check = step.desktop_verification
            if check is not None and check.operation == "screen_geometry_matches":
                check.expected_width = width
                check.expected_height = height
        document.provenance["execution_screen_geometry"] = json.dumps(
            target_screen_geometry, sort_keys=True, separators=(",", ":"))
    return document


def compile_pipeline_to_draft(pipeline_id: str, task_node_id: str | None = None,
                              expected_result_text: str | None = None,
                              target_screen_geometry: dict | None = None) -> dict:
    pipeline = get_pipeline_by_id(pipeline_id)
    if pipeline is None:
        raise KeyError("Pipeline not found")
    if target_screen_geometry is not None and pipeline.screen_geometry is None:
        raise ValueError("Cannot retarget a desktop workflow without captured screen geometry")
    if target_screen_geometry is not None and pipeline.screen_geometry is not None:
        capture = pipeline.screen_geometry
        target_differs = any((
            target_screen_geometry.get("width") != capture.width,
            target_screen_geometry.get("height") != capture.height,
            target_screen_geometry.get("pixel_ratio", 1.0) != capture.pixel_ratio,
        ))
        if target_differs and not (expected_result_text and expected_result_text.strip()):
            raise ValueError(
                "This display differs from the capture. Add a visible success phrase so PCOS can verify the task after scaling its recorded coordinates."
            )
    document = compile_pipeline_to_document(pipeline, task_node_id, target_screen_geometry)
    target_width = (target_screen_geometry or {}).get("width") or (
        pipeline.screen_geometry.width if pipeline.screen_geometry else None)
    target_height = (target_screen_geometry or {}).get("height") or (
        pipeline.screen_geometry.height if pipeline.screen_geometry else None)
    if expected_result_text is not None:
        if (not expected_result_text.strip() or target_width is None or target_height is None
                or not document.steps or any(step.kind not in {"desktop_action", "desktop_verification"}
                                              for step in document.steps)):
            raise ValueError("Visible result checks require a fully supported desktop capture with screen dimensions")
        roots = [step for step in document.steps if not step.depends_on]
        baseline = WorkflowStep(id="baseline_result_screen", kind="desktop_action",
                                name="Check result is not already present", approval_required=True,
                                desktop_action=DesktopAction(operation="take_screenshot"))
        document.steps.insert(0, baseline)
        for root in roots:
            root.depends_on = [baseline.id]
        document.steps.append(WorkflowStep(
            id="final_result_screen", kind="desktop_action", name="Read final task result",
            approval_required=True, depends_on=[step.id for step in document.steps],
            desktop_action=DesktopAction(operation="take_screenshot")))
        document.desktop_outcome = DesktopTextOutcome(
            baseline_screenshot_step_id=baseline.id, screenshot_step_id="final_result_screen",
            expected_text=expected_result_text.strip(),
            expected_width=target_width, expected_height=target_height)
    draft = create_draft(document, pipeline.id)
    append_event("pipeline", pipeline.id, "workflow_compiler", "workflow_draft_compiled", {
        "draft_id": draft["id"],
        "step_count": len(document.steps),
        "compiler": document.provenance["compiler"],
        "task_node_id": task_node_id,
    })
    return draft
