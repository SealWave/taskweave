import sqlite3
import pytest
from unittest.mock import patch, MagicMock
from app.processing.pipeline_ingestion import ingest_session, _split_by_idle_gaps, _validate_pipeline
from app.models.pipeline import Pipeline, PipelineSubtask, PipelineStep

# Mock LLM annotation so tests don't need LM Studio running
MOCK_SUBTASK = {
    "name": "Test subtask",
    "description": "A test action",
    "is_deterministic": True,
    "requires_llm": False,
    "requires_web_agent": False,
}
MOCK_PIPELINE = {"main_task": "Test task", "main_intent": "Testing the system", "confidence": 0.85}


def _make_events(n=10, gap=0.5):
    return [
        {
            "timestamp": float(i) * gap,
            "action_name": "click",
            "key_char": None,
            "key_name": None,
            "mouse_x": i * 10,
            "mouse_y": i * 10,
            "window_title": "Chrome",
            "app_name": "Chrome",
        }
        for i in range(n)
    ]


def test_split_by_idle_gaps_no_gap():
    events = _make_events(5, gap=1.0)
    segments = _split_by_idle_gaps(events)
    assert len(segments) == 1
    assert len(segments[0]) == 5


def test_split_by_idle_gaps_with_gap():
    events = _make_events(3, gap=1.0)
    events.append(
        {
            "timestamp": 500.0,
            "action_name": "click",
            "key_char": None,
            "key_name": None,
            "mouse_x": 0,
            "mouse_y": 0,
            "window_title": "VSCode",
            "app_name": "VSCode",
        }
    )
    segments = _split_by_idle_gaps(events)
    assert len(segments) == 2


def test_pipeline_step_and_screen_geometry_round_trip_versioned_capture_coordinates(tmp_db):
    from app.db.pipeline_store import get_pipeline_by_id, save_pipeline
    from app.models.pipeline import CaptureScreenGeometry

    pipeline = Pipeline(
        screen_geometry=CaptureScreenGeometry(width=1920, height=1080, pixel_ratio=1.0),
        subtasks=[PipelineSubtask(id="scroll", steps=[PipelineStep(
            action_type="scroll", mouse_x=840.0, mouse_y=520.0, scroll_dy=180.0,
        )])],
    )

    restored = Pipeline.from_dict(pipeline.to_dict())

    assert restored.screen_geometry.to_dict() == pipeline.screen_geometry.to_dict()
    assert restored.subtasks[0].steps[0].mouse_x == 840.0
    assert restored.subtasks[0].steps[0].mouse_y == 520.0
    save_pipeline(restored)
    stored = get_pipeline_by_id(restored.id)
    assert stored.screen_geometry.to_dict() == restored.screen_geometry.to_dict()
    assert stored.subtasks[0].steps[0].scroll_dy == 180.0


def test_openadapt_loader_retains_monitor_geometry_and_scroll_target(tmp_path):
    from app.collectors.event_loader import load_events_from_db
    from app.processing.step_annotator import annotate_steps

    database = tmp_path / "recording.db"
    conn = sqlite3.connect(database)
    conn.execute("""CREATE TABLE recording (
        monitor_width INTEGER, monitor_height INTEGER, pixel_ratio REAL, config TEXT)""")
    conn.execute("INSERT INTO recording VALUES (1920, 1080, 1.0, '{}')")
    conn.execute("""CREATE TABLE action_event (
        timestamp REAL, name TEXT, key_char TEXT, key_name TEXT, mouse_x REAL,
        mouse_y REAL, mouse_dx REAL, mouse_dy REAL, window_event_timestamp REAL)""")
    conn.execute("CREATE TABLE window_event (timestamp REAL, title TEXT)")
    conn.execute("INSERT INTO window_event VALUES (1.0, 'Browser')")
    conn.execute("INSERT INTO action_event VALUES (1.0, 'scroll', NULL, NULL, 800, 500, 0, 240, 1.0)")
    conn.commit()
    conn.close()

    events = load_events_from_db(str(database), privacy_filter=False)

    assert len(events) == 1
    assert events[0]["screen_geometry"] == {
        "schema_version": 1, "width": 1920, "height": 1080,
        "pixel_ratio": 1.0, "coordinate_space": "monitor_pixels",
    }
    step = annotate_steps(events)[0]
    assert (step.mouse_x, step.mouse_y, step.scroll_dy) == (800.0, 500.0, 240.0)


def test_openadapt_loader_uses_config_pixel_ratio_when_recording_column_is_null(tmp_path):
    from app.collectors.event_loader import load_events_from_db

    database = tmp_path / "retina-recording.db"
    conn = sqlite3.connect(database)
    conn.execute("""CREATE TABLE recording (
        monitor_width INTEGER, monitor_height INTEGER, pixel_ratio REAL, config TEXT)""")
    conn.execute("INSERT INTO recording VALUES (2880, 1800, NULL, '{\"pixel_ratio\":2.0}')")
    conn.execute("""CREATE TABLE action_event (
        timestamp REAL, name TEXT, key_char TEXT, key_name TEXT, mouse_x REAL,
        mouse_y REAL, mouse_dx REAL, mouse_dy REAL, window_event_timestamp REAL)""")
    conn.execute("CREATE TABLE window_event (timestamp REAL, title TEXT)")
    conn.execute("INSERT INTO window_event VALUES (1.0, 'Editor')")
    conn.execute("INSERT INTO action_event VALUES (1.0, 'scroll', NULL, NULL, 800, 500, 0, 120, 1.0)")
    conn.commit()
    conn.close()

    events = load_events_from_db(str(database), privacy_filter=False)
    assert events[0]["screen_geometry"]["pixel_ratio"] == 2.0


def test_background_ingestion_skips_capture_owned_by_active_recorder(monkeypatch):
    from app.processing import pipeline_ingestion as ingestion

    monkeypatch.setattr(ingestion, "get_all_openadapt_dbs", lambda: ["/captures/session-live/recording.db"])
    monkeypatch.setattr("app.captures.store.is_recording_session", lambda session_id: True)
    monkeypatch.setattr(ingestion, "load_events_from_db", lambda _path: pytest.fail("must not read live DB"))
    monkeypatch.setattr("app.db.pipeline_store.get_processed_session_ids", lambda: set())
    monkeypatch.setattr("app.captures.store.session_operation", lambda _session: pytest.fail("must not lock active capture"))

    assert ingestion.process_all_unprocessed_sessions() == []


def test_manual_ingestion_returns_conflict_for_active_recording(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app

    monkeypatch.setattr("app.captures.store.safe_session_dir", lambda _session: tmp_path)
    monkeypatch.setattr("app.captures.store.is_recording_session", lambda _session: True)
    response = TestClient(app).post("/api/pipelines/process/session/live-session")

    assert response.status_code == 409
    assert response.json()["detail"] == "Stop the recording before processing this capture"


def test_openadapt_database_is_discovered_and_ingested_into_linked_pipeline(tmp_path, monkeypatch):
    import sqlite3
    import app.collectors.event_loader as loader
    from app.db.pipeline_store import get_processed_session_links, init_pipeline_tables
    from app.processing import pipeline_ingestion as ingestion

    root = tmp_path / "openadapt" / "captures"
    session_dir = root / "session-e2e"
    session_dir.mkdir(parents=True)
    database = session_dir / "recording.db"
    conn = sqlite3.connect(database)
    conn.execute("CREATE TABLE action_event (timestamp REAL, name TEXT, key_char TEXT, key_name TEXT, mouse_x INTEGER, mouse_y INTEGER, window_event_timestamp REAL)")
    conn.execute("CREATE TABLE window_event (timestamp REAL, title TEXT)")
    conn.execute("INSERT INTO window_event VALUES (1.0, 'Firefox')")
    conn.executemany("INSERT INTO action_event VALUES (?, 'click', NULL, NULL, ?, ?, 1.0)",
                     [(float(index), index * 10, index * 10) for index in range(1, 9)])
    conn.commit(); conn.close()
    monkeypatch.setattr(loader, "OPENADAPT_CAPTURES_DIR", str(root))
    from app.db.memory_store import init_db
    init_db()
    init_pipeline_tables()

    def annotate(pipeline):
        pipeline.main_task = "Recorded Firefox task"
        pipeline.main_intent = "Use recorded actions"
        pipeline.confidence = 0.9
        pipeline.status = "inferred"
        return pipeline
    monkeypatch.setattr(ingestion, "fully_annotate_pipeline", annotate)

    created = ingestion.process_all_unprocessed_sessions()

    assert len(created) == 1
    assert created[0].status == "ready"
    assert created[0].raw_event_count == 8
    assert get_processed_session_links() == {"session-e2e": created[0].id}


def test_ingestion_defers_session_when_lm_studio_annotation_fails(tmp_db, tmp_path, monkeypatch):
    from contextlib import nullcontext
    from app.ai.pipeline_annotator import PipelineAnnotationError
    from app.db.pipeline_store import get_capture_ingestion_statuses
    from app.processing import pipeline_ingestion as ingestion

    recording = tmp_path / "recording.db"
    recording.touch()
    db_path = str(recording)
    monkeypatch.setattr(ingestion, "get_all_openadapt_dbs", lambda: [db_path])
    monkeypatch.setattr(ingestion, "_session_id_from_path", lambda _path: "session-retry")
    monkeypatch.setattr(ingestion, "load_events_from_db", lambda _path: _make_events(10))
    monkeypatch.setattr("app.captures.store.is_recording_session", lambda _session: False)
    monkeypatch.setattr("app.captures.store.session_operation", lambda _session: nullcontext())
    monkeypatch.setattr(ingestion, "fully_annotate_pipeline",
                        lambda _pipeline: (_ for _ in ()).throw(PipelineAnnotationError("LM Studio offline")))
    mark_processed = MagicMock()
    monkeypatch.setattr(ingestion, "mark_session_processed", mark_processed)

    assert ingestion.process_all_unprocessed_sessions() == []
    mark_processed.assert_not_called()
    status = get_capture_ingestion_statuses()["session-retry"]
    assert status["status"] == "retrying"
    assert status["error_code"] == "annotation_failed"
    assert status["attempts"] == 1
    assert "LM Studio" in status["message"]

    # The next poll retries the same source and updates its attempt count.
    assert ingestion.process_all_unprocessed_sessions() == []
    assert get_capture_ingestion_statuses()["session-retry"]["attempts"] == 2


def test_manual_ingestion_exposes_safe_lm_studio_retry_status(tmp_path, tmp_db, monkeypatch):
    from fastapi.testclient import TestClient
    from app.ai.pipeline_annotator import PipelineAnnotationError
    from app.db.pipeline_store import get_capture_ingestion_statuses
    from app.main import app

    recording = tmp_path / "recording.db"
    recording.touch()
    monkeypatch.setattr("app.captures.store.safe_session_dir", lambda _session: tmp_path)
    monkeypatch.setattr("app.captures.store.is_recording_session", lambda _session: False)
    monkeypatch.setattr("app.collectors.event_loader.load_events_from_db", lambda *_args, **_kwargs: _make_events(10))
    monkeypatch.setattr("app.processing.pipeline_ingestion.ingest_session",
                        lambda *_args: (_ for _ in ()).throw(PipelineAnnotationError("secret endpoint detail")))

    response = TestClient(app).post("/api/pipelines/process/session/retry-session")

    assert response.status_code == 503
    assert response.json()["detail"] == "LM Studio annotation is unavailable or incomplete. Check the model connection and retry."
    assert "secret endpoint detail" not in response.text
    status = get_capture_ingestion_statuses()["retry-session"]
    assert status["status"] == "retrying"
    assert status["error_code"] == "annotation_failed"


def test_capture_list_api_returns_saved_retry_status(tmp_path, tmp_db, monkeypatch):
    from pathlib import Path
    from fastapi.testclient import TestClient
    from app.captures.store import capture_id_for_session
    from app.db.pipeline_store import record_capture_ingestion_retry
    from app.main import app

    root = tmp_path / ".openadapt" / "captures"
    capture_dir = root / "session-visible-error"
    capture_dir.mkdir(parents=True)
    (capture_dir / "recording.db").touch()
    monkeypatch.setattr(Path, "home", classmethod(lambda _cls: tmp_path))
    record_capture_ingestion_retry(
        "session-visible-error", "model_request_failed",
        "LM Studio annotation is unavailable. PCOS will retry automatically.",
    )

    response = TestClient(app).get("/api/captures")

    assert response.status_code == 200
    capture = response.json()["captures"][0]
    assert capture["capture_id"] == capture_id_for_session("session-visible-error")
    assert capture["ingestion_status"]["status"] == "retrying"
    assert capture["ingestion_status"]["attempts"] == 1


@patch("app.processing.pipeline_ingestion.fully_annotate_pipeline")
@patch("app.processing.pipeline_ingestion.save_pipeline")
@patch("app.processing.pipeline_ingestion.mark_session_processed")
def test_ingest_session_creates_pipeline(mock_mark, mock_save, mock_annotate, monkeypatch, tmp_path):
    import app.db.memory_store as ms
    import sqlite3 as sq

    db = str(tmp_path / "pcos.db")
    monkeypatch.setattr(ms, "get_connection", lambda: sq.connect(db))

    # Make annotate a no-op that sets status
    def fake_annotate(p):
        p.status = "inferred"
        p.main_task = "Mocked task"
        p.main_intent = "Mocked intent"
        p.confidence = 0.9
        return p

    mock_annotate.side_effect = fake_annotate
    events = _make_events(15)
    pipelines = ingest_session("test/session.db", "/tmp/test.db", events)
    assert len(pipelines) == 1
    assert pipelines[0].main_task == "Mocked task"
    mock_save.assert_called_once()


def test_validate_pipeline_rejects_empty_subtasks():
    p = Pipeline(subtasks=[], confidence=0.5, status="inferred")
    from app.processing.pipeline_ingestion import _validate_pipeline

    assert _validate_pipeline(p) is False


def test_validate_pipeline_rejects_out_of_order_timestamps():
    step1 = PipelineStep(timestamp=10.0, action_type="click", target="Chrome")
    step2 = PipelineStep(timestamp=5.0, action_type="click", target="Chrome")  # earlier than step1
    st = PipelineSubtask(name="test", steps=[step1, step2])
    p = Pipeline(subtasks=[st], confidence=0.8, status="inferred")
    assert _validate_pipeline(p) is False


def test_validate_pipeline_accepts_valid():
    step = PipelineStep(timestamp=1.0, action_type="click", target="Chrome")
    st = PipelineSubtask(name="test", steps=[step])
    p = Pipeline(subtasks=[st], confidence=0.8, status="inferred")
    assert _validate_pipeline(p) is True


# ---------------------------------------------------------------------------
# Parametrised _validate_pipeline tests (Req 7.2, 7.3, 7.4)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("confidence", [-0.1, -1.0, 1.1, 2.0, float("inf")])
def test_validate_pipeline_rejects_out_of_range_confidence(confidence):
    """Confidence outside [0.0, 1.0] must return False."""
    step = PipelineStep(timestamp=1.0, action_type="click", target="X")
    st = PipelineSubtask(name="t", steps=[step])
    p = Pipeline(subtasks=[st], confidence=confidence, status="inferred")
    assert _validate_pipeline(p) is False


def test_validate_pipeline_rejects_subtask_with_empty_steps():
    """A subtask with no steps must cause validation to fail."""
    st = PipelineSubtask(name="empty", steps=[])
    p = Pipeline(subtasks=[st], confidence=0.7, status="inferred")
    assert _validate_pipeline(p) is False


def test_validate_pipeline_accepts_confidence_boundary_values():
    """Confidence == 0.0 and == 1.0 are exactly on the boundary and must pass."""
    step = PipelineStep(timestamp=1.0, action_type="click", target="X")
    st = PipelineSubtask(name="t", steps=[step])
    for boundary in [0.0, 1.0]:
        p = Pipeline(subtasks=[st], confidence=boundary, status="inferred")
        assert _validate_pipeline(p) is True, f"Expected True for confidence={boundary}"


# ---------------------------------------------------------------------------
# Parametrised _split_by_idle_gaps tests (Req 8.1, 8.2, 8.3)
# ---------------------------------------------------------------------------

def test_split_by_idle_gaps_empty_input():
    """Empty event list must return empty list."""
    assert _split_by_idle_gaps([]) == []


def test_split_by_idle_gaps_single_event():
    """Single event produces exactly one segment."""
    events = _make_events(1)
    segments = _split_by_idle_gaps(events)
    assert len(segments) == 1
    assert len(segments[0]) == 1


def test_split_by_idle_gaps_all_events_in_one_segment():
    """Events with no idle gap must all end up in one segment."""
    events = _make_events(20, gap=0.1)
    segments = _split_by_idle_gaps(events)
    assert len(segments) == 1
    total = sum(len(s) for s in segments)
    assert total == 20


def test_split_by_idle_gaps_exact_two_segments():
    """Exactly one qualifying gap must produce exactly two segments."""
    from app.processing.pipeline_ingestion import IDLE_GAP_SECONDS

    events_a = _make_events(5, gap=0.5)  # 5 events close together
    # Create a gap well above threshold
    gap_event = {
        "timestamp": events_a[-1]["timestamp"] + IDLE_GAP_SECONDS + 10,
        "action_name": "click",
        "key_char": None,
        "key_name": None,
        "mouse_x": 0,
        "mouse_y": 0,
        "window_title": "New App",
        "app_name": "New App",
    }
    events_b = [
        {**gap_event, "timestamp": gap_event["timestamp"] + float(i) * 0.5}
        for i in range(5)
    ]
    all_events = events_a + events_b
    segments = _split_by_idle_gaps(all_events)
    assert len(segments) == 2
    # Union of all segment events must equal input
    all_from_segments = [e for seg in segments for e in seg]
    assert len(all_from_segments) == len(all_events)


# ---------------------------------------------------------------------------
# Segment error isolation (Req 7.1)
# ---------------------------------------------------------------------------

@patch("app.processing.pipeline_ingestion.fully_annotate_pipeline")
@patch("app.processing.pipeline_ingestion.save_pipeline")
@patch("app.processing.pipeline_ingestion.mark_session_processed")
def test_ingest_session_continues_after_one_segment_fails(mock_mark, mock_save, mock_annotate, monkeypatch, tmp_path):
    """If one segment raises during processing, sibling segments still complete."""
    import app.db.memory_store as ms
    import sqlite3 as sq
    from app.processing.pipeline_ingestion import IDLE_GAP_SECONDS

    db = str(tmp_path / "pcos_iso.db")
    monkeypatch.setattr(ms, "get_connection", lambda: sq.connect(db))

    call_count = [0]

    def fake_annotate(p):
        call_count[0] += 1
        if call_count[0] == 1:
            raise RuntimeError("Simulated segment failure")
        p.status = "inferred"
        p.main_task = "Segment 2 task"
        p.main_intent = "ok"
        p.confidence = 0.8
        return p

    mock_annotate.side_effect = fake_annotate

    # Build two segments separated by a large gap
    events_a = _make_events(10, gap=0.5)
    gap_ts = events_a[-1]["timestamp"] + IDLE_GAP_SECONDS + 10
    events_b = [
        {
            "timestamp": gap_ts + float(i) * 0.5,
            "action_name": "click",
            "key_char": None,
            "key_name": None,
            "mouse_x": i,
            "mouse_y": i,
            "window_title": "VSCode",
            "app_name": "VSCode",
        }
        for i in range(10)
    ]

    pipelines = ingest_session("iso_session", "/tmp/iso.db", events_a + events_b)
    # Segment 0 failed, segment 1 succeeded — so 1 pipeline saved
    assert len(pipelines) == 1
    assert mock_save.call_count == 1


@patch("app.processing.pipeline_ingestion.fully_annotate_pipeline")
@patch("app.processing.pipeline_ingestion.save_pipeline")
def test_lm_failure_in_later_segment_saves_no_partial_pipelines(mock_save, mock_annotate, tmp_path):
    """A capture retry must not duplicate a segment saved before a later model failure."""
    from app.ai.pipeline_annotator import PipelineAnnotationError
    from app.processing.pipeline_ingestion import IDLE_GAP_SECONDS

    first_segment = _make_events(10, gap=0.5)
    second_start = first_segment[-1]["timestamp"] + IDLE_GAP_SECONDS + 10
    second_segment = [
        {**event, "timestamp": second_start + index * 0.5}
        for index, event in enumerate(_make_events(10, gap=0.5))
    ]

    def annotate(pipeline):
        if mock_annotate.call_count == 1:
            pipeline.status = "inferred"
            pipeline.main_task = "First segment"
            pipeline.main_intent = "Complete first task"
            pipeline.confidence = 0.9
            return pipeline
        raise PipelineAnnotationError("LM Studio became unavailable")

    mock_annotate.side_effect = annotate

    with pytest.raises(PipelineAnnotationError):
        ingest_session("retry-after-partial", str(tmp_path / "recording.db"), first_segment + second_segment)

    assert mock_annotate.call_count == 2
    mock_save.assert_not_called()
