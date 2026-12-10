"""Captured pipelines compile into editable non-executable workflow proposals."""

import pytest

from app.models.pipeline import CaptureWindowGeometry, Pipeline, PipelineStep, PipelineSubtask


def _window(title, width, height, left=0, top=0):
    return CaptureWindowGeometry(title=title, left=left, top=top, width=width, height=height)


def _pipeline() -> Pipeline:
    return Pipeline(
        id="pipeline-123", main_task="Send weekly report", main_intent="report",
        confidence=0.9, status="ready", subtasks=[
            PipelineSubtask(id="prepare", name="Prepare report", steps=[
                PipelineStep(action_type="type", target="report editor", value="private draft"),
            ]),
            PipelineSubtask(id="send", name="Send report", steps=[
                PipelineStep(action_type="click", target="Send button"),
            ]),
        ],
    )


def test_compiler_creates_manual_review_steps_without_capture_values():
    from app.workflows.compiler import compile_pipeline_to_document

    document = compile_pipeline_to_document(_pipeline())
    assert document.provenance["pipeline_id"] == "pipeline-123"
    assert [step.kind for step in document.steps] == ["stop", "stop"]
    assert [step.name for step in document.steps] == ["Manual review: Prepare report", "Manual review: Send report"]
    assert "private draft" not in document.model_dump_json()
    assert document.steps[1].depends_on == [document.steps[0].id]


def test_scroll_capture_keeps_delta_in_pipeline_but_stops_before_execution():
    from app.workflows.compiler import compile_pipeline_to_document

    pipeline = Pipeline(id="pipeline-scroll", main_task="Scroll a page", status="ready",
                        subtasks=[PipelineSubtask(id="scroll", name="Scroll down", steps=[
                            PipelineStep(action_type="scroll", target="Browser @ (20,30)",
                                         scroll_dx=0.0, scroll_dy=-120.0),
                        ])])

    document = compile_pipeline_to_document(pipeline)

    assert [step.kind for step in document.steps] == ["stop"]
    assert document.steps[0].name == "Manual review: Scroll down"


def test_versioned_monitor_scroll_compiles_to_targeted_verified_desktop_workflow():
    import json
    from app.models.pipeline import CaptureScreenGeometry
    from app.workflows.compiler import compile_pipeline_to_document
    from app.workflows.schema import validate_graph

    pipeline = Pipeline(
        id="pipeline-scroll-v1", main_task="Scroll a page", status="ready",
        screen_geometry=CaptureScreenGeometry(width=1920, height=1080, pixel_ratio=1.0),
        subtasks=[PipelineSubtask(id="scroll", name="Scroll down", steps=[
            PipelineStep(action_type="scroll", target="Browser @ (960,540)",
                         mouse_x=960, mouse_y=540, scroll_dx=0.0, scroll_dy=240.0,
                         target_window_title="Browser",
                         target_window_geometry=_window("Browser", 1920, 1080)),
        ])],
    )

    document = compile_pipeline_to_document(pipeline)

    assert [step.desktop_action.operation if step.desktop_action else step.kind
            for step in document.steps] == [
                "take_screenshot", "desktop_verification", "mouse_scroll",
                "take_screenshot", "desktop_verification",
            ]
    action = next(step.desktop_action for step in document.steps
                  if step.desktop_action and step.desktop_action.operation == "mouse_scroll")
    assert (action.x_ratio, action.y_ratio, action.delta_y) == pytest.approx(
        (0.5, 0.5, 240.0), abs=0.001)
    assert json.loads(document.provenance["capture_screen_geometry"])["schema_version"] == 1
    validate_graph(document)


def test_recorded_drag_compiles_with_geometry_gate_and_visible_outcome_check():
    from app.models.pipeline import CaptureScreenGeometry
    from app.workflows.compiler import compile_pipeline_to_document
    from app.workflows.schema import validate_graph

    pipeline = Pipeline(
        id="pipeline-drag", main_task="Drag a window", status="ready",
        screen_geometry=CaptureScreenGeometry(width=1001, height=501, pixel_ratio=1.0),
        subtasks=[PipelineSubtask(id="drag", name="Drag", steps=[
            PipelineStep(action_type="drag", target="Window @ (100,100)",
                         mouse_x=100, mouse_y=100, mouse_end_x=900, mouse_end_y=400,
                         mouse_button="left", duration_ms=450, target_window_title="Window",
                         target_window_geometry=_window("Window", 1001, 501)),
        ])],
    )

    document = compile_pipeline_to_document(pipeline)
    validate_graph(document)
    action = next(step.desktop_action for step in document.steps
                  if step.desktop_action and step.desktop_action.operation == "mouse_drag")
    assert (action.x_ratio, action.y_ratio, action.end_x_ratio, action.end_y_ratio) == (0.1, 0.2, 0.9, 0.8)
    assert (action.button, action.duration_ms) == ("left", 450)
    assert any(step.desktop_verification and step.desktop_verification.operation == "screen_geometry_matches"
               for step in document.steps)
    assert any(step.desktop_verification and step.desktop_verification.operation == "screen_changed"
               for step in document.steps)


def test_execution_geometry_retargets_normalized_actions_without_rewriting_capture_provenance():
    import json
    from app.models.pipeline import CaptureScreenGeometry
    from app.workflows.compiler import compile_pipeline_to_document

    pipeline = Pipeline(
        id="pipeline-retarget", main_task="Drag a window", status="ready",
        screen_geometry=CaptureScreenGeometry(width=1001, height=501, pixel_ratio=1.0),
        subtasks=[PipelineSubtask(id="drag", name="Drag", steps=[
            PipelineStep(action_type="drag", target="Window @ (100,100)",
                         mouse_x=100, mouse_y=100, mouse_end_x=900, mouse_end_y=400,
                         mouse_button="left", duration_ms=450, target_window_title="Window",
                         target_window_geometry=_window("Window", 1001, 501)),
        ])],
    )
    target = {"schema_version": 1, "coordinate_space": "monitor_pixels",
              "width": 1920, "height": 1080, "pixel_ratio": 1.0}

    document = compile_pipeline_to_document(pipeline, target_screen_geometry=target)

    capture = json.loads(document.provenance["capture_screen_geometry"])
    execution = json.loads(document.provenance["execution_screen_geometry"])
    geometry_check = next(step.desktop_verification for step in document.steps
                          if step.desktop_verification
                          and step.desktop_verification.operation == "screen_geometry_matches")
    drag = next(step.desktop_action for step in document.steps
                if step.desktop_action and step.desktop_action.operation == "mouse_drag")
    assert (capture["width"], capture["height"]) == (1001, 501)
    assert (execution["width"], execution["height"]) == (1920, 1080)
    assert (geometry_check.expected_width, geometry_check.expected_height) == (1920, 1080)
    assert (drag.x_ratio, drag.y_ratio, drag.end_x_ratio, drag.end_y_ratio) == (0.1, 0.2, 0.9, 0.8)


def test_retargeted_draft_requires_visible_outcome_and_verifies_at_target_geometry(monkeypatch):
    import json
    import pytest
    import app.workflows.compiler as compiler
    from app.models.pipeline import CaptureScreenGeometry
    from app.workflows.schema import validate_graph

    pipeline = Pipeline(
        id="pipeline-retarget-outcome", main_task="Add a task", status="ready",
        screen_geometry=CaptureScreenGeometry(width=1280, height=800, pixel_ratio=1.0),
        subtasks=[PipelineSubtask(id="task", name="Add task", steps=[
            PipelineStep(action_type="drag", target="Task board", mouse_x=100, mouse_y=100,
                         mouse_end_x=900, mouse_end_y=400, mouse_button="left", duration_ms=250,
                         target_window_title="Task board",
                         target_window_geometry=_window("Task board", 1280, 800)),
        ])],
    )
    target = {"schema_version": 1, "coordinate_space": "monitor_pixels",
              "width": 1920, "height": 1080, "pixel_ratio": 1.0}
    monkeypatch.setattr(compiler, "get_pipeline_by_id", lambda _: pipeline)
    monkeypatch.setattr(compiler, "create_draft", lambda document, pipeline_id: {
        "id": "draft-retarget", "pipeline_id": pipeline_id,
        "version": 1, "document": document.model_dump(mode="json"),
    })
    monkeypatch.setattr(compiler, "append_event", lambda *args, **kwargs: None)

    with pytest.raises(ValueError, match="visible success phrase"):
        compiler.compile_pipeline_to_draft(pipeline.id, target_screen_geometry=target)
    draft = compiler.compile_pipeline_to_draft(
        pipeline.id, expected_result_text="Task added", target_screen_geometry=target)
    document = compiler.WorkflowDocument.model_validate(draft["document"])
    validate_graph(document)
    assert (document.desktop_outcome.expected_width, document.desktop_outcome.expected_height) == (1920, 1080)
    assert json.loads(document.provenance["capture_screen_geometry"])["width"] == 1280


def test_named_keyboard_capture_compiles_without_copying_typed_text():
    from app.workflows.compiler import compile_pipeline_to_document
    from app.workflows.schema import validate_graph

    pipeline = Pipeline(id="pipeline-keyboard", main_task="Move focus and submit", status="ready",
                        subtasks=[PipelineSubtask(id="keyboard", name="Keyboard navigation", steps=[
                            PipelineStep(action_type="key_press", target="Tab"),
                            PipelineStep(action_type="key_press", target="Enter"),
                        ])])

    document = compile_pipeline_to_document(pipeline)

    assert [step.desktop_action.operation if step.desktop_action else step.kind
            for step in document.steps] == [
                "take_screenshot", "key_press", "take_screenshot", "desktop_verification",
                "take_screenshot", "key_press", "take_screenshot", "desktop_verification",
            ]
    assert [step.desktop_action.key for step in document.steps
            if step.desktop_action and step.desktop_action.operation == "key_press"] == ["tab", "enter"]
    assert all(step.approval_required for step in document.steps
               if step.kind == "desktop_action")
    assert "secret text" not in document.model_dump_json()
    validate_graph(document)


def test_keyboard_compiler_keeps_modifier_and_unrecognized_keys_for_manual_review():
    from app.workflows.compiler import compile_pipeline_to_document

    for key in ("Ctrl", "Super", "a", "F1", "UnmappedKey"):
        pipeline = Pipeline(id="pipeline-key-review", status="ready",
                            subtasks=[PipelineSubtask(id="key", name="Key action", steps=[
                                PipelineStep(action_type="key_press", target=key),
                            ])])
        document = compile_pipeline_to_document(pipeline)
        assert [step.kind for step in document.steps] == ["stop"]


def test_compiler_preserves_order_for_mixed_scroll_and_navigation_key_actions():
    from app.models.pipeline import CaptureScreenGeometry
    from app.workflows.compiler import compile_pipeline_to_document
    from app.workflows.schema import validate_graph

    pipeline = Pipeline(
        id="pipeline-mixed-input", main_task="Scroll then continue", status="ready",
        screen_geometry=CaptureScreenGeometry(width=320, height=240),
        subtasks=[PipelineSubtask(id="mixed", name="Scroll then continue", steps=[
            PipelineStep(action_type="scroll", target="Firefox task window @ (160,120)",
                         mouse_x=160, mouse_y=120, scroll_dy=120,
                         target_window_title="Firefox task window",
                         target_window_geometry=_window("Firefox task window", 320, 240)),
            PipelineStep(action_type="key_press", target="Tab"),
            PipelineStep(action_type="scroll", target="Firefox task window @ (160,120)",
                         mouse_x=160, mouse_y=120, scroll_dy=-120,
                         target_window_title="Firefox task window",
                         target_window_geometry=_window("Firefox task window", 320, 240)),
        ])],
    )

    document = compile_pipeline_to_document(pipeline)
    action_steps = [step for step in document.steps if step.kind == "desktop_action"
                    and step.desktop_action.operation != "take_screenshot"]

    assert [step.desktop_action.operation for step in action_steps] == [
        "mouse_scroll", "key_press", "mouse_scroll",
    ]
    verifiers = [next(step for step in document.steps if step.id == action.verifier_step_id)
                 for action in action_steps]
    assert [step.desktop_verification.operation for step in verifiers] == [
        "screen_scrolled", "screen_changed", "screen_scrolled",
    ]
    step_by_id = {step.id: step for step in document.steps}
    key_before = step_by_id[action_steps[1].depends_on[0]]
    third_before = step_by_id[verifiers[2].desktop_verification.before_screenshot_step_id]
    assert key_before.depends_on == [verifiers[0].id]
    assert third_before.depends_on == [verifiers[1].id]
    validate_graph(document)


def test_scroll_compile_stops_for_unknown_high_dpi_or_out_of_bounds_coordinates():
    from app.models.pipeline import CaptureScreenGeometry
    from app.workflows.compiler import compile_pipeline_to_document

    scroll = PipelineSubtask(id="scroll", name="Scroll", steps=[
        PipelineStep(action_type="scroll", mouse_x=960, mouse_y=540, scroll_dy=120),
    ])
    for geometry in (
        None,
        CaptureScreenGeometry(width=1920, height=1080, pixel_ratio=2.0),
        CaptureScreenGeometry(width=1920, height=1080, coordinate_space="window_pixels"),
    ):
        pipeline = Pipeline(id="scroll-review", status="ready", screen_geometry=geometry,
                            subtasks=[scroll])
        assert compile_pipeline_to_document(pipeline).steps[0].kind == "stop"
    out_of_bounds = Pipeline(id="scroll-review", status="ready",
                             screen_geometry=CaptureScreenGeometry(width=1920, height=1080),
                             subtasks=[PipelineSubtask(id="scroll", name="Scroll", steps=[
                                 PipelineStep(action_type="scroll", mouse_x=1920, mouse_y=540,
                                              scroll_dy=120),
                             ])])
    assert compile_pipeline_to_document(out_of_bounds).steps[0].kind == "stop"


def test_compiler_can_scope_to_a_single_recorded_task():
    from app.workflows.compiler import compile_pipeline_to_document

    document = compile_pipeline_to_document(_pipeline(), task_node_id="send")

    assert document.provenance["task_node_id"] == "send"
    assert [step.name for step in document.steps] == ["Manual review: Send report"]
    assert document.steps[0].depends_on == []


def test_compiler_rejects_unknown_task_scope():
    import pytest
    from app.workflows.compiler import compile_pipeline_to_document

    with pytest.raises(ValueError, match="not found"):
        compile_pipeline_to_document(_pipeline(), task_node_id="forged")


def test_compiler_keeps_desktop_to_browser_transition_for_manual_review():
    from app.workflows.compiler import compile_pipeline_to_document
    from app.workflows.schema import validate_graph

    pipeline = Pipeline(id="pipeline-safe", main_task="Open YouTube", status="ready", subtasks=[
        PipelineSubtask(id="launch", name="Launch Firefox", steps=[
            PipelineStep(action_type="hotkey", target="Super key", value=""),
            PipelineStep(action_type="type", target="launcher", value="firefox"),
            PipelineStep(action_type="key", target="Enter", value=""),
        ]),
        PipelineSubtask(id="navigate", name="Navigate", steps=[
            PipelineStep(action_type="click", target="address bar", value=""),
            PipelineStep(action_type="type", target="address bar", value="https://www.youtube.com"),
            PipelineStep(action_type="key", target="Enter", value=""),
        ]),
    ])

    document = compile_pipeline_to_document(pipeline)

    assert document.provenance["compiler"] == "typed_capture_v2"
    assert [step.kind for step in document.steps] == [
        "desktop_action", "desktop_verification", "stop",
    ]
    assert document.steps[0].desktop_action.operation == "launch_application"
    assert document.steps[2].depends_on == ["desktop_check_1"]
    validate_graph(document)


def test_compiler_emits_standalone_browser_navigation_with_url_verifier():
    from app.workflows.compiler import compile_pipeline_to_document
    from app.workflows.schema import validate_graph

    pipeline = Pipeline(id="pipeline-browser", main_task="Open YouTube", status="ready", subtasks=[
        PipelineSubtask(id="navigate", name="Navigate", steps=[
            PipelineStep(action_type="click", target="address bar", value=""),
            PipelineStep(action_type="type", target="address bar", value="https://www.youtube.com"),
            PipelineStep(action_type="key", target="Enter", value=""),
        ]),
    ])

    document = compile_pipeline_to_document(pipeline)

    assert [step.kind for step in document.steps] == ["browser_action", "verification"]
    assert document.steps[0].browser_action.url == "https://www.youtube.com"
    validate_graph(document)


def test_openadapt_named_keys_compile_recorded_firefox_launch(tmp_path):
    import sqlite3
    from app.collectors.event_loader import load_events_from_db
    from app.processing.step_annotator import annotate_steps
    from app.workflows.compiler import compile_pipeline_to_document
    from app.workflows.schema import validate_graph

    capture_db = tmp_path / "recording.db"
    conn = sqlite3.connect(capture_db)
    conn.execute("""CREATE TABLE action_event (
        timestamp REAL, name TEXT, key_char TEXT, key_name TEXT,
        mouse_x INTEGER, mouse_y INTEGER, window_event_timestamp REAL)""")
    conn.execute("CREATE TABLE window_event (timestamp REAL, title TEXT)")
    conn.execute("INSERT INTO window_event VALUES (1.0, 'Desktop')")
    conn.executemany("INSERT INTO action_event VALUES (?, ?, ?, ?, NULL, NULL, 1.0)", [
        (1.0, "key", None, "Super_L"),
        (1.1, "type", "f", None), (1.2, "type", "i", None),
        (1.3, "type", "r", None), (1.4, "type", "e", None),
        (1.5, "type", "f", None), (1.6, "type", "o", None),
        (1.7, "type", "x", None), (1.8, "key", None, "Return"),
    ])
    conn.commit()
    conn.close()

    steps = annotate_steps(load_events_from_db(str(capture_db), privacy_filter=False))
    pipeline = Pipeline(id="openadapt-firefox", main_task="Launch Firefox", status="ready",
                        subtasks=[PipelineSubtask(id="launch", name="Launch Firefox", steps=steps)])

    document = compile_pipeline_to_document(pipeline)

    assert [step.kind for step in document.steps] == ["desktop_action", "desktop_verification"]
    assert document.provenance["desktop_1_source_subtask_id"] == "launch"
    validate_graph(document)


def test_compiler_does_not_infer_launch_or_navigation_from_descriptions():
    from app.workflows.compiler import compile_pipeline_to_document

    pipeline = Pipeline(id="pipeline-unsafe", main_task="Open YouTube", status="ready", subtasks=[
        PipelineSubtask(id="claimed", name="Launch Firefox and navigate", steps=[
            PipelineStep(action_type="type", target="terminal", value="firefox https://www.youtube.com"),
        ]),
    ])

    document = compile_pipeline_to_document(pipeline)

    assert [step.kind for step in document.steps] == ["stop"]
    assert "firefox https://www.youtube.com" not in document.model_dump_json()


def test_pipeline_compiler_persists_editable_draft_and_provenance_event(tmp_db):
    from app.db.pipeline_store import init_pipeline_tables, save_pipeline
    from app.workflows.compiler import compile_pipeline_to_draft
    from app.workflows.ledger import init_ledger_table, list_events
    from app.workflows.store import get_draft, init_workflow_tables

    init_pipeline_tables()
    init_workflow_tables()
    init_ledger_table()
    pipeline = _pipeline()
    save_pipeline(pipeline)
    draft = compile_pipeline_to_draft(pipeline.id)
    assert get_draft(draft["id"])["pipeline_id"] == pipeline.id
    events = list_events("pipeline", pipeline.id)
    assert events[-1]["event_type"] == "workflow_draft_compiled"
    assert events[-1]["payload"]["draft_id"] == draft["id"]


def test_pipeline_compiler_route_creates_manual_review_draft(tmp_db):
    from fastapi.testclient import TestClient
    from app.db.pipeline_store import init_pipeline_tables, save_pipeline
    from app.main import app
    from app.workflows.ledger import init_ledger_table
    from app.workflows.store import init_workflow_tables

    init_pipeline_tables()
    init_workflow_tables()
    init_ledger_table()
    pipeline = _pipeline()
    save_pipeline(pipeline)
    response = TestClient(app).post(f"/api/pipelines/{pipeline.id}/workflow-draft")
    assert response.status_code == 201
    assert response.json()["pipeline_id"] == pipeline.id
    assert response.json()["document"]["steps"][0]["kind"] == "stop"


def test_pipeline_compiler_route_scopes_task_agent_draft_and_rejects_forged_task(tmp_db):
    from fastapi.testclient import TestClient
    from app.db.pipeline_store import init_pipeline_tables, save_pipeline
    from app.main import app
    from app.workflows.ledger import init_ledger_table
    from app.workflows.store import init_workflow_tables

    init_pipeline_tables()
    init_workflow_tables()
    init_ledger_table()
    pipeline = _pipeline()
    save_pipeline(pipeline)
    client = TestClient(app)

    scoped = client.post(f"/api/pipelines/{pipeline.id}/workflow-draft?task_node_id=send")
    forged = client.post(f"/api/pipelines/{pipeline.id}/workflow-draft?task_node_id=forged")

    assert scoped.status_code == 201
    assert scoped.json()["document"]["provenance"]["task_node_id"] == "send"
    assert len(scoped.json()["document"]["steps"]) == 1
    assert forged.status_code == 422


def test_monitor_capture_mixed_click_and_type_compiles_to_reviewable_verified_actions():
    from app.models.pipeline import CaptureScreenGeometry
    from app.workflows.compiler import compile_pipeline_to_document
    from app.workflows.schema import validate_graph

    pipeline = Pipeline(
        id="local-task-board", main_task="Add task", status="ready",
        screen_geometry=CaptureScreenGeometry(width=1280, height=800),
        subtasks=[PipelineSubtask(id="add-task", name="Add task", steps=[
            PipelineStep(action_type="click", target="Task board @ (300,200)",
                         mouse_x=300, mouse_y=200, mouse_button="left",
                         target_window_title="Task board",
                         target_window_geometry=_window("Task board", 1280, 800)),
            PipelineStep(action_type="type", target="Task board", value="PCOS acceptance task"),
        ])],
    )

    document = compile_pipeline_to_document(pipeline)
    actions = [step for step in document.steps if step.kind == "desktop_action"]
    assert [step.desktop_action.operation for step in actions] == [
        "take_screenshot", "mouse_click", "take_screenshot",
        "take_screenshot", "keyboard_type", "take_screenshot",
    ]
    assert actions[1].desktop_action.button == "left"
    assert actions[1].target_window_title == "Task board"
    assert actions[4].desktop_action.text == "PCOS acceptance task"
    assert all(step.approval_required for step in actions)
    assert all(step.kind != "stop" for step in document.steps)
    validate_graph(document)


def _mixed_desktop_capture():
    from app.models.pipeline import CaptureScreenGeometry
    return Pipeline(
        id="mixed-recording", status="ready",
        screen_geometry=CaptureScreenGeometry(width=1280, height=800),
        subtasks=[PipelineSubtask(id="task", steps=[
            PipelineStep(action_type="mouse_move", target="Firefox — PCOS Local Task Board",
                         mouse_x=100, mouse_y=100, target_window_title="Firefox — PCOS Local Task Board",
                         target_window_geometry=_window("Firefox — PCOS Local Task Board", 1280, 800)),
            PipelineStep(action_type="click", target="Firefox — PCOS Local Task Board @ (300,200)",
                         mouse_x=300, mouse_y=200, mouse_button="left",
                         target_window_title="Firefox — PCOS Local Task Board",
                         target_window_geometry=_window("Firefox — PCOS Local Task Board", 1280, 800)),
            PipelineStep(action_type="type", value="PCOS acceptance task"),
            PipelineStep(action_type="scroll", target="Firefox — PCOS Local Task Board @ (300,200)",
                         mouse_x=300, mouse_y=200, scroll_dy=120,
                         target_window_title="Firefox — PCOS Local Task Board",
                         target_window_geometry=_window("Firefox — PCOS Local Task Board", 1280, 800)),
            PipelineStep(action_type="drag", target="Firefox — PCOS Local Task Board @ (100,100)",
                         mouse_x=100, mouse_y=100,
                         mouse_end_x=250, mouse_end_y=200, mouse_button="left", duration_ms=400,
                         target_window_title="Firefox — PCOS Local Task Board",
                         target_window_geometry=_window("Firefox — PCOS Local Task Board", 1280, 800)),
            PipelineStep(action_type="key_press", target="enter"),
        ])],
    )


def test_mixed_recording_keeps_action_order_and_verification_dependencies():
    from app.workflows.compiler import compile_pipeline_to_document
    from app.workflows.schema import validate_graph
    document = compile_pipeline_to_document(_mixed_desktop_capture())
    assert not any(step.kind == "stop" for step in document.steps)
    effects = [step for step in document.steps if step.desktop_action
               and step.desktop_action.operation != "take_screenshot"]
    assert [step.desktop_action.operation for step in effects] == [
        "mouse_click", "keyboard_type", "mouse_scroll", "mouse_drag", "key_press",
    ]
    assert effects[1].desktop_action.text == "PCOS acceptance task"
    assert all(step.target_window_title == "Firefox — PCOS Local Task Board"
               for step in effects if step.desktop_action.operation in {"mouse_click", "mouse_scroll", "mouse_drag"})
    assert all(step.approval_required and step.verifier_step_id for step in effects)
    # Every group starts after the previous action's independent verifier.
    for previous, effect in zip(effects, effects[1:]):
        pending = list(effect.depends_on)
        ancestors = set()
        by_id = {step.id: step for step in document.steps}
        while pending:
            dependency = pending.pop()
            if dependency not in ancestors:
                ancestors.add(dependency)
                pending.extend(by_id[dependency].depends_on)
        assert previous.verifier_step_id in ancestors
    assert all(document.provenance[f"{step.id}_source_subtask_id"] == "task"
               for step in document.steps)
    validate_graph(document)


def test_capture_without_recorded_window_identity_stops_before_pointer_compilation():
    from app.models.pipeline import CaptureScreenGeometry
    from app.workflows.compiler import compile_pipeline_to_document

    pipeline = Pipeline(
        id="unknown-window-capture", main_task="Add task", status="ready",
        screen_geometry=CaptureScreenGeometry(width=1280, height=800),
        subtasks=[PipelineSubtask(id="task", name="Add task", steps=[
            PipelineStep(action_type="click", target="Unknown Window @ (420,320)",
                         mouse_x=420, mouse_y=320, mouse_button="left"),
            PipelineStep(action_type="type", target="Unknown Window", value="Task"),
        ])],
    )

    document = compile_pipeline_to_document(pipeline)
    assert [step.kind for step in document.steps] == ["stop"]
    assert not any(step.desktop_action for step in document.steps)


def test_mixed_recording_does_not_execute_a_prefix_when_any_action_is_unsupported():
    from app.workflows.compiler import compile_pipeline_to_document
    for unsupported in [PipelineStep(action_type="unknown"),
                        PipelineStep(action_type="mouse_move", mouse_x=20, mouse_y=20),
                        PipelineStep(action_type="drag", mouse_x=20, mouse_y=20)]:
        pipeline = _mixed_desktop_capture()
        pipeline.subtasks[0].steps.append(unsupported)
        document = compile_pipeline_to_document(pipeline)
        assert [step.kind for step in document.steps] == ["stop"]
