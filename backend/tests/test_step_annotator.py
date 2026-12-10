from app.processing.step_annotator import annotate_steps
from app.models.pipeline import PipelineStep


def _evt(ts, name, key_char=None, key_name=None, x=None, y=None, window="Chrome",
         dx=None, dy=None):
    return {
        "timestamp": ts,
        "action_name": name,
        "key_char": key_char,
        "key_name": key_name,
        "mouse_x": x,
        "mouse_y": y,
        "mouse_dx": dx,
        "mouse_dy": dy,
        "window_title": window,
        "app_name": "Chrome",
    }


def test_click_becomes_click_step():
    events = [_evt(1.0, "click", x=100, y=200)]
    steps = annotate_steps(events)
    assert len(steps) == 1
    assert steps[0].action_type == "click"


def test_click_keeps_recorded_window_title_and_bounds():
    event = _evt(1.0, "click", x=740, y=350, window="Task board — Firefox")
    event["window_geometry"] = {
        "schema_version": 1, "coordinate_space": "monitor_pixels",
        "title": "Task board — Firefox", "left": 320, "top": 33,
        "width": 1280, "height": 800,
    }

    step = annotate_steps([event])[0]
    restored = PipelineStep.from_dict(step.to_dict())

    assert restored.target_window_title == "Task board — Firefox"
    assert restored.target_window_geometry.to_dict() == event["window_geometry"]


def test_keystrokes_coalesced_into_type():
    events = [
        _evt(1.0, "type", key_char="H"),
        _evt(1.1, "type", key_char="e"),
        _evt(1.2, "type", key_char="l"),
        _evt(1.3, "type", key_char="l"),
        _evt(1.4, "type", key_char="o"),
    ]
    steps = annotate_steps(events)
    assert len(steps) == 1
    assert steps[0].action_type == "type"
    assert steps[0].value == "Hello"


def test_openadapt_key_up_rows_do_not_split_typed_text_or_become_read_steps():
    events = [
        _evt(1.0, "press", key_char="O"), _evt(1.01, "release", key_char="O"),
        _evt(1.1, "press", key_char="K"), _evt(1.11, "release", key_char="K"),
        _evt(1.2, "press", key_name="Return"), _evt(1.21, "release", key_name="Return"),
    ]

    steps = annotate_steps(events)

    assert [(step.action_type, step.target, step.value) for step in steps] == [
        ("type", "Chrome", "OK"), ("key_press", "Enter", None),
    ]


def test_named_keys_are_preserved_as_key_press_steps():
    steps = annotate_steps([
        _evt(1.0, "key", key_name="Super_L"),
        _evt(1.1, "key", key_name="Return"),
        _evt(1.2, "key", key_name="Control_L"),
    ])

    assert [(step.action_type, step.target) for step in steps] == [
        ("key_press", "Super"), ("key_press", "Enter"), ("key_press", "Ctrl"),
    ]


def test_typed_text_is_split_around_named_enter_key():
    steps = annotate_steps([
        _evt(1.0, "type", key_char="f"),
        _evt(1.1, "type", key_char="i"),
        _evt(1.2, "type", key_name="Return"),
        _evt(1.3, "type", key_char="x"),
    ])

    assert [(step.action_type, step.target, step.value) for step in steps] == [
        ("type", "Chrome", "fi"),
        ("key_press", "Enter", None),
        ("type", "Chrome", "x"),
    ]


def test_typing_split_by_window():
    events = [
        _evt(1.0, "type", key_char="A", window="Chrome"),
        _evt(1.1, "type", key_char="B", window="VSCode"),
    ]
    steps = annotate_steps(events)
    assert len(steps) == 2


def test_empty_events_returns_empty():
    assert annotate_steps([]) == []


def test_scroll_action_type():
    events = [_evt(1.0, "scroll", x=300, y=400)]
    steps = annotate_steps(events)
    assert steps[0].action_type == "scroll"


def test_scroll_deltas_are_preserved_in_pipeline_step():
    step = annotate_steps([_evt(1.0, "scroll", x=300, y=400, dx=0, dy=-120)])[0]

    assert step.action_type == "scroll"
    assert (step.scroll_dx, step.scroll_dy) == (0.0, -120.0)
    assert PipelineStep.from_dict(step.to_dict()).scroll_dy == -120.0


def test_explicit_mouse_down_move_up_compiles_as_bounded_drag_capture():
    events = [
        {**_evt(1.0, "mousedown", x=100, y=200), "mouse_button": "left"},
        _evt(1.1, "mousemove", x=130, y=230),
        _evt(1.2, "mousemove", x=180, y=250),
        {**_evt(1.3, "mouseup", x=180, y=250), "mouse_button": "left"},
    ]

    steps = annotate_steps(events)
    assert len(steps) == 1
    drag = steps[0]
    assert (drag.action_type, drag.mouse_x, drag.mouse_y) == ("drag", 100.0, 200.0)
    assert (drag.mouse_end_x, drag.mouse_end_y, drag.mouse_button) == (180.0, 250.0, "left")
    assert drag.duration_ms == 300
    assert PipelineStep.from_dict(drag.to_dict()).mouse_end_x == 180.0


def test_mouse_down_without_button_evidence_is_not_inferred_as_drag():
    steps = annotate_steps([
        _evt(1.0, "mousedown", x=100, y=200),
        _evt(1.1, "mousemove", x=180, y=250),
        _evt(1.2, "mouseup", x=180, y=250),
    ])
    assert not any(step.action_type == "drag" for step in steps)


def test_invalid_scroll_deltas_remain_missing():
    step = annotate_steps([_evt(1.0, "scroll", dx="bad", dy=float("nan"))])[0]

    assert (step.scroll_dx, step.scroll_dy) == (None, None)


def test_timestamps_preserved():
    events = [_evt(999.5, "click", x=1, y=1)]
    steps = annotate_steps(events)
    assert steps[0].timestamp == 999.5


def test_openadapt_space_and_shifted_letters_are_preserved_as_text():
    events = [
        _evt(1.0, "press", key_name="shift"),
        _evt(1.01, "press", key_char="P"),
        _evt(1.02, "release", key_name="shift"),
        _evt(1.03, "release", key_char="p"),
        _evt(1.1, "press", key_name="space"),
        _evt(1.11, "release", key_name="space"),
        _evt(1.2, "press", key_char="c"),
        _evt(1.21, "release", key_char="c"),
    ]

    steps = annotate_steps(events)

    assert [(step.action_type, step.value) for step in steps] == [("type", "P c")]


def test_openadapt_pointer_move_is_not_misclassified_as_navigation():
    step = annotate_steps([_evt(1.0, "move", x=300, y=200)])[0]

    assert step.action_type == "mouse_move"
    assert (step.mouse_x, step.mouse_y) == (300.0, 200.0)
