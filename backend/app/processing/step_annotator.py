"""
StepAnnotator — converts raw OpenAdapt events into PipelineSteps.

Pure transformation, no LLM. Groups consecutive keystrokes into typing sequences.
Classifies action_type from action_name.
"""
import math

from app.models.pipeline import CaptureWindowGeometry, PipelineStep

# Typing actions — these will be coalesced into a single "type" step
_TYPING_ACTIONS = {"type", "key", "press"}
_KEY_PRESS_ACTIONS = {"key_press", "keypress"}

# Scrolling
_SCROLL_ACTIONS = {"scroll"}

# Navigation (app/window change events aren't in action_event, but browser URL bars are)
_NAV_INDICATORS = {"navigate"}

# Click variants
_CLICK_ACTIONS = {"click", "doubleclick", "rightclick", "mousedown", "mouseup"}
_MOUSE_DOWN_ACTIONS = {"mousedown", "mouse_down", "pointerdown", "press"}
_MOUSE_MOVE_ACTIONS = {"move", "mousemove", "mouse_move", "pointermove"}
_MOUSE_UP_ACTIONS = {"mouseup", "mouse_up", "pointerup", "release"}
_MOUSE_BUTTONS = {"left": "left", "leftbutton": "left", "button1": "left", "1": "left",
                  "middle": "middle", "middlebutton": "middle", "button2": "middle", "2": "middle",
                  "right": "right", "rightbutton": "right", "button3": "right", "3": "right"}


def _classify_action_type(action_name: str) -> str:
    name = (action_name or "").lower()
    if name in _KEY_PRESS_ACTIONS:
        return "key_press"
    if name in _CLICK_ACTIONS:
        return "click"
    if name in _MOUSE_MOVE_ACTIONS:
        return "mouse_move"
    if name in _TYPING_ACTIONS:
        return "type"
    if name in _SCROLL_ACTIONS:
        return "scroll"
    if name in _NAV_INDICATORS:
        return "navigate"
    if name == "wait" or name == "idle":
        return "wait"
    return "read"


def _normalized_key_name(value: object) -> str:
    """Normalize common X11/Wayland key names while preserving unknown names."""
    name = value.strip() if isinstance(value, str) else ""
    aliases = {
        "return": "Enter", "kp_enter": "Enter", "enter": "Enter",
        "backspace": "Backspace", "back_space": "Backspace",
        "delete": "Delete", "escape": "Escape", "esc": "Escape",
        "space": "Space", "tab": "Tab",
        "super_l": "Super", "super_r": "Super", "meta_l": "Super",
        "meta_r": "Super", "win": "Super", "windows": "Super",
        "control_l": "Ctrl", "control_r": "Ctrl", "ctrl": "Ctrl",
        "shift_l": "Shift", "shift_r": "Shift",
        "alt_l": "Alt", "alt_r": "Alt", "alt": "Alt",
    }
    return aliases.get(name.lower(), name)


def _scroll_delta(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _mouse_coordinate(value: object) -> float | None:
    return _scroll_delta(value)


def _mouse_button(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip().lower().replace("_", "").replace(" ", "")
    return _MOUSE_BUTTONS.get(normalized) or _MOUSE_BUTTONS.get(normalized.rsplit(".", 1)[-1])


def _captured_drag(events: list[dict], index: int) -> tuple[PipelineStep, int] | None:
    """Collapse only an explicit down/move/up sequence with button evidence."""
    first = events[index]
    name = str(first.get("action_name") or "").lower()
    if name not in _MOUSE_DOWN_ACTIONS:
        return None
    button = _mouse_button(first.get("mouse_button"))
    start_x, start_y = _mouse_coordinate(first.get("mouse_x")), _mouse_coordinate(first.get("mouse_y"))
    if button is None or start_x is None or start_y is None:
        return None
    last_x, last_y = start_x, start_y
    moved = False
    for end_index in range(index + 1, len(events)):
        event = events[end_index]
        event_name = str(event.get("action_name") or "").lower()
        if event_name in _MOUSE_MOVE_ACTIONS:
            x, y = _mouse_coordinate(event.get("mouse_x")), _mouse_coordinate(event.get("mouse_y"))
            if x is not None and y is not None:
                if event.get("window_title", "") != first.get("window_title", ""):
                    return None
                moved = moved or (x != start_x or y != start_y)
                last_x, last_y = x, y
            continue
        if event_name in _MOUSE_UP_ACTIONS:
            released_button = _mouse_button(event.get("mouse_button"))
            if released_button is not None and released_button != button:
                return None
            end_x = _mouse_coordinate(event.get("mouse_x"))
            end_y = _mouse_coordinate(event.get("mouse_y"))
            if end_x is None or end_y is None:
                end_x, end_y = last_x, last_y
            moved = moved or (end_x != start_x or end_y != start_y)
            if not moved or event.get("window_title", "") != first.get("window_title", ""):
                return None
            start_time = _scroll_delta(first.get("timestamp"))
            end_time = _scroll_delta(event.get("timestamp"))
            if start_time is None or end_time is None:
                return None
            duration_ms = round((end_time - start_time) * 1000)
            if not 1 <= duration_ms <= 3000:
                return None
            title, geometry = _window_metadata(first)
            return PipelineStep(
                timestamp=first["timestamp"], action_type="drag", target=_build_step_target(first),
                mouse_x=start_x, mouse_y=start_y, mouse_end_x=end_x, mouse_end_y=end_y,
                mouse_button=button, duration_ms=duration_ms,
                target_window_title=title, target_window_geometry=geometry,
            ), end_index + 1
        return None
    return None


def _build_step_target(event: dict) -> str:
    """Build a human-readable target description from window title and coords."""
    window = event.get("window_title", "")
    x = event.get("mouse_x")
    y = event.get("mouse_y")
    if x is not None and y is not None:
        return f"{window} @ ({x},{y})"
    return window


def _window_metadata(event: dict) -> tuple[str | None, CaptureWindowGeometry | None]:
    title = event.get("window_title")
    if (not isinstance(title, str) or not title.strip()
            or title.strip().casefold() in {"unknown window", "unknown", "n/a"}):
        return None, None
    raw = event.get("window_geometry")
    if not isinstance(raw, dict):
        return title.strip()[:256], None
    try:
        geometry = CaptureWindowGeometry.from_dict(raw)
        values = (geometry.left, geometry.top, geometry.width, geometry.height)
        if (geometry.schema_version != 1 or geometry.coordinate_space != "monitor_pixels"
                or geometry.title != title
                or any(not isinstance(value, (int, float)) or not math.isfinite(value) for value in values)
                or geometry.width <= 0 or geometry.height <= 0):
            geometry = None
    except (TypeError, ValueError):
        geometry = None
    return title.strip()[:256], geometry


def _is_keyboard_release(event: dict) -> bool:
    name = str(event.get("action_name") or "").lower()
    return (name in {"release", "keyup", "key_up"}
            and not event.get("mouse_button")
            and bool(event.get("key_char") or event.get("key_name")))


def annotate_steps(events: list[dict]) -> list[PipelineStep]:
    """
    Convert a flat list of raw events into PipelineSteps.
    Consecutive typing events targeting the same window are merged into one step.
    """
    steps: list[PipelineStep] = []
    i = 0
    shift_pending = False
    pending_text: list[str] = []
    pending_window = ""
    pending_timestamp = 0.0

    def flush_text() -> None:
        nonlocal pending_text
        if pending_text:
            title, _geometry = _window_metadata({"window_title": pending_window})
            steps.append(PipelineStep(timestamp=pending_timestamp, action_type="type",
                                      target=pending_window, value="".join(pending_text),
                                      target_window_title=title))
            pending_text = []

    while i < len(events):
        event = events[i]
        if _is_keyboard_release(event):
            i += 1
            continue
        captured_drag = _captured_drag(events, i)
        if captured_drag is not None:
            step, i = captured_drag
            steps.append(step)
            continue
        action_type = _classify_action_type(event.get("action_name", ""))

        # OpenAdapt can label named-key events as "type" or "key". Only
        # actual key_char values are text; never silently discard Enter or
        # modifier keys while coalescing a typing run.
        if action_type == "type":
            key_char = event.get("key_char")
            if isinstance(key_char, str) and key_char and shift_pending:
                key_char = key_char.upper()
                shift_pending = False
            if not isinstance(key_char, str) or not key_char:
                key_name = event.get("key_name")
                if isinstance(key_name, str) and key_name.strip():
                    if key_name.strip().lower() in {"shift", "shift_l", "shift_r"}:
                        shift_pending = True
                        i += 1
                        continue
                    normalized_key = _normalized_key_name(key_name)
                    if normalized_key != "Space":
                        flush_text()
                    # OpenAdapt records whitespace as a named "space" key.
                    # Preserve it as actual text while keeping other named keys typed.
                    if normalized_key == "Space":
                        if not pending_text:
                            pending_timestamp = event["timestamp"]
                            pending_window = event.get("window_title", "")
                        pending_text.append(" ")
                    else:
                        title, geometry = _window_metadata(event)
                        steps.append(PipelineStep(
                            timestamp=event["timestamp"], action_type="key_press",
                            target=normalized_key, target_window_title=title,
                            target_window_geometry=geometry,
                        ))
                else:
                    title, geometry = _window_metadata(event)
                    steps.append(PipelineStep(
                        timestamp=event["timestamp"], action_type="read",
                        target=_build_step_target(event), target_window_title=title,
                        target_window_geometry=geometry,
                    ))
                i += 1
                continue
            chars = []
            start_ts = event["timestamp"]
            window = event.get("window_title", "")
            if pending_text and pending_window != window:
                flush_text()
            if not pending_text:
                pending_timestamp = start_ts
                pending_window = window

            while i < len(events) and events[i].get("window_title", "") == window:
                next_event = events[i]
                if _is_keyboard_release(next_event):
                    i += 1
                    continue
                if _classify_action_type(next_event.get("action_name", "")) != "type":
                    break
                ch = next_event.get("key_char")
                if not isinstance(ch, str) or not ch:
                    break
                if shift_pending:
                    ch = ch.upper()
                    shift_pending = False
                chars.append(ch)
                i += 1

            typed_text = "".join(chars)
            if typed_text:
                if not pending_text:
                    pending_timestamp = start_ts
                    pending_window = window
                pending_text.append(typed_text)
            # If nothing meaningful typed (only modifier keys), skip
            continue

        # All other actions become individual steps
        flush_text()
        target = _build_step_target(event)
        if action_type == "key_press":
            target = _normalized_key_name(event.get("key_name") or event.get("key_char") or "")
        window_title, window_geometry = _window_metadata(event)
        step = PipelineStep(
            timestamp=event["timestamp"],
            action_type=action_type,
            target=target,
            value=None,
            scroll_dx=_scroll_delta(event.get("mouse_dx")) if action_type == "scroll" else None,
            scroll_dy=_scroll_delta(event.get("mouse_dy")) if action_type == "scroll" else None,
            mouse_x=_mouse_coordinate(event.get("mouse_x")),
            mouse_y=_mouse_coordinate(event.get("mouse_y")),
            mouse_button=_mouse_button(event.get("mouse_button")) if action_type == "click" else None,
            target_window_title=window_title,
            target_window_geometry=window_geometry,
        )
        steps.append(step)
        i += 1

    flush_text()
    return steps
