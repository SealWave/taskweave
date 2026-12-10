from app.models.pipeline import Pipeline, PipelineSubtask, PipelineStep
from app.models.task_tree import AutomationPlan, PlanStep


def _make_ready_pipeline(session_id="s1"):
    step = PipelineStep(timestamp=1.0, action_type="click", target="Test")
    st = PipelineSubtask(name="Test subtask", steps=[step])
    return Pipeline(
        session_id=session_id,
        source_db_path="/tmp/x.db",
        created_at="2026-01-01T00:00:00",
        main_task="Test task",
        main_intent="Testing",
        confidence=0.8,
        subtasks=[st],
        raw_event_count=1,
        duration_s=5.0,
        status="ready",
    )


def test_save_and_retrieve_pipeline(tmp_db):
    from app.db.pipeline_store import init_pipeline_tables, save_pipeline, get_pipeline_by_id

    init_pipeline_tables()
    p = _make_ready_pipeline()
    save_pipeline(p)
    loaded = get_pipeline_by_id(p.id)
    assert loaded is not None
    assert loaded.main_task == p.main_task
    assert loaded.status == "ready"


def test_processed_session_idempotency(tmp_db):
    from app.db.pipeline_store import (
        init_pipeline_tables,
        mark_session_processed,
        get_processed_session_ids,
    )

    init_pipeline_tables()
    mark_session_processed("s1", "/tmp/x.db", "plan-id-1")
    mark_session_processed("s1", "/tmp/x.db", "plan-id-1")  # second call must not fail
    ids = get_processed_session_ids()
    assert "s1" in ids
    assert len([x for x in ids if x == "s1"]) == 1


def test_processed_session_exposes_trusted_pipeline_link(tmp_db):
    from app.db.pipeline_store import (
        get_processed_session_links,
        init_pipeline_tables,
        mark_session_processed,
    )

    init_pipeline_tables()
    mark_session_processed("capture/session-1", "/tmp/recording.db", "pipeline-1")

    links = get_processed_session_links()
    assert links["capture/session-1"] == "pipeline-1"


# ---------------------------------------------------------------------------
# AutomationStore — update_plan_status round-trip (Req 10.1, 10.2)
# ---------------------------------------------------------------------------

def test_update_plan_status_round_trip(tmp_db):
    """update_plan_status must persist and be readable back via get_automation_plan."""
    from app.db.pipeline_store import init_pipeline_tables
    from app.db.automation_store import init_automation_tables, save_automation_plan, get_automation_plan, update_plan_status

    init_pipeline_tables()
    init_automation_tables()

    plan = AutomationPlan(pipeline_id="p1", created_at="2026-01-01", steps=[])
    save_automation_plan(plan)

    update_plan_status(plan.id, "ready")
    loaded = get_automation_plan(plan.id)
    assert loaded is not None
    assert loaded.status == "ready"


def test_legacy_pointer_bot_without_window_binding_requires_review():
    from unittest.mock import patch
    from app.db.automation_store import _plan_requires_manual_review

    plan = AutomationPlan(status="ready", steps=[PlanStep(
        id="pointer-step", step_type="new_bot", typed_bot_draft_id="legacy-draft",
    )])
    legacy_draft = {"definition": {"workflow": {"steps": [{
        "kind": "desktop_action",
        "desktop_action": {"operation": "mouse_click", "coordinate_space": "screen_normalized"},
        "target_window_title": None,
        "target_window_geometry": None,
    }]}}}
    with patch("app.bots.store.get_bot_draft", return_value=legacy_draft):
        assert _plan_requires_manual_review(plan) is True


def test_update_plan_status_missing_id_is_noop(tmp_db):
    """update_plan_status on a non-existent plan_id must not raise."""
    from app.db.pipeline_store import init_pipeline_tables
    from app.db.automation_store import init_automation_tables, update_plan_status

    init_pipeline_tables()
    init_automation_tables()

    # Must not raise even though no such plan exists
    update_plan_status("nonexistent-id", "ready")


# ---------------------------------------------------------------------------
# MemoryStore — connection independence (Req 9.1, 9.2)
# ---------------------------------------------------------------------------

def test_get_connection_returns_independent_connections(tmp_path, monkeypatch):
    """Two calls to get_connection must return distinct, independent objects."""
    db = str(tmp_path / "conn_test.db")
    import app.db.memory_store as ms

    monkeypatch.setattr(ms, "DB_PATH", db)

    from app.db.memory_store import get_connection, init_db
    init_db()

    c1 = get_connection()
    c2 = get_connection()

    assert c1 is not c2, "get_connection must return a new object each call"

    # Closing c1 must not affect c2
    c1.close()
    try:
        c2.execute("SELECT 1")
    except Exception as exc:
        pytest.fail(f"c2 became unusable after c1 was closed: {exc}")
    finally:
        c2.close()

# ---------------------------------------------------------------------------
# Delete tests (Task 1 — TDD RED phase)
# ---------------------------------------------------------------------------

def test_delete_pipeline(tmp_db):
    from app.db.pipeline_store import save_pipeline, get_pipeline_by_id, delete_pipeline
    from app.models.pipeline import Pipeline
    from datetime import datetime
    p = Pipeline(id="del-test-1", session_id="s1", source_db_path="/tmp/x.db",
                 created_at=datetime.now().isoformat(), main_task="Delete me",
                 main_intent="test", confidence=0.9, raw_event_count=1,
                 duration_s=1.0, status="ready", subtasks=[])
    save_pipeline(p)
    assert get_pipeline_by_id("del-test-1") is not None
    delete_pipeline("del-test-1")
    assert get_pipeline_by_id("del-test-1") is None

def test_delete_automation_plan(tmp_db):
    from app.db.automation_store import save_automation_plan, get_automation_plan, delete_automation_plan
    from app.models.task_tree import AutomationPlan
    plan = AutomationPlan(id="del-plan-1", pipeline_id="p1",
                          created_at="2026-01-01T00:00:00", status="planned", steps=[])
    save_automation_plan(plan)
    assert get_automation_plan("del-plan-1") is not None
    delete_automation_plan("del-plan-1")
    assert get_automation_plan("del-plan-1") is None

def test_delete_nonexistent_is_noop(tmp_db):
    from app.db.pipeline_store import delete_pipeline
    from app.db.automation_store import delete_automation_plan
    delete_pipeline("does-not-exist")
    delete_automation_plan("does-not-exist")
