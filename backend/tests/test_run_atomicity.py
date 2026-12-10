"""Fault injection proves run status and its journal cannot commit separately."""

import sqlite3
from datetime import datetime

import pytest

from app.db import memory_store
from app.workflows.runner import _save_run, get_workflow_run, init_workflow_runs


def _pending():
    run = {"id": "run", "revision_id": "revision", "status": "pending",
           "created_at": "2026-10-28T00:00:00+00:00", "events": []}
    _save_run(run, {"type": "pending"})
    return run


def test_failed_journal_insert_rolls_back_snapshot(tmp_db):
    init_workflow_runs()
    run = _pending()
    conn = memory_store.get_connection()
    try:
        conn.execute("""CREATE TRIGGER fail_event BEFORE INSERT ON workflow_run_events
            BEGIN SELECT RAISE(ABORT, 'simulated disk failure'); END""")
        conn.commit()
    finally:
        conn.close()
    run["status"] = "running"
    with pytest.raises(sqlite3.IntegrityError, match="simulated"):
        _save_run(run, {"type": "running"})
    saved = get_workflow_run("run")
    assert saved["status"] == "pending"
    assert saved["events"] == [{"type": "pending"}]


def test_terminal_run_cannot_be_resurrected(tmp_db):
    init_workflow_runs()
    run = _pending()
    run["status"] = "running"
    _save_run(run, {"type": "running"})
    run["status"] = "completed"
    _save_run(run, {"type": "completed"})
    run["status"] = "running"
    with pytest.raises(ValueError, match="transition"):
        _save_run(run, {"type": "running"})
    assert get_workflow_run("run")["status"] == "completed"


def test_cancel_wins_race_with_completion_and_is_recorded_once(tmp_db):
    from app.workflows.runner import request_cancel_workflow_run

    init_workflow_runs()
    run = _pending()
    run["status"] = "running"
    _save_run(run, {"type": "running"})
    assert request_cancel_workflow_run("run")
    assert request_cancel_workflow_run("run")
    # Simulate a writer holding a snapshot from before cancellation.
    run["status"] = "completed"
    _save_run(run, {"type": "completed"})
    saved = get_workflow_run("run")
    assert saved["status"] == "cancelled"
    assert [event["type"] for event in saved["events"]] == [
        "pending", "running", "cancel_requested", "cancelled"]
    assert request_cancel_workflow_run("run") is False


def test_expired_lease_recovers_unverified_write_as_unknown_outcome(tmp_db):
    from app.workflows.runner import recover_expired_workflow_runs

    init_workflow_runs()
    run = _pending()
    run["status"] = "running"
    _save_run(run, {"type": "running"})
    _save_run(run, {"type": "action_started", "step_id": "write",
                    "operation": "fill", "at": "2026-10-28T00:00:00+00:00"})
    conn = memory_store.get_connection()
    try:
        conn.execute("UPDATE workflow_runs SET lease_expires_at = ? WHERE id = ?",
                     ("2026-10-28T00:00:01+00:00", run["id"]))
        conn.commit()
    finally:
        conn.close()

    recovered = recover_expired_workflow_runs("2026-10-28T00:00:02+00:00")

    assert recovered == [run["id"]]
    saved = get_workflow_run(run["id"])
    assert saved["status"] == "unknown_outcome"
    assert saved["events"][-1]["type"] == "unknown_outcome"
    assert saved["events"][-1]["reason"] == "worker_lease_expired"


def test_running_workflow_renews_its_lease_and_terminal_run_releases_it(tmp_db):
    init_workflow_runs()
    run = _pending()

    run["status"] = "running"
    _save_run(run, {"type": "running"})
    running = get_workflow_run(run["id"])
    assert datetime.fromisoformat(running["lease_expires_at"]).tzinfo is not None

    run["status"] = "completed"
    _save_run(run, {"type": "completed"})
    assert get_workflow_run(run["id"])["lease_expires_at"] is None


def test_expired_pending_workflow_is_recovered_and_terminalized(tmp_db):
    from app.workflows.runner import recover_expired_workflow_runs

    init_workflow_runs()
    run = _pending()
    conn = memory_store.get_connection()
    try:
        conn.execute("UPDATE workflow_runs SET lease_expires_at = ? WHERE id = ?",
                     ("2026-10-28T00:00:01+00:00", run["id"]))
        conn.commit()
    finally:
        conn.close()

    assert recover_expired_workflow_runs("2026-10-28T00:00:02+00:00") == [run["id"]]
    recovered = get_workflow_run(run["id"])
    assert recovered["status"] == "failed"
    assert recovered["events"][-1]["reason"] == "worker_never_started"


def test_pending_workflow_has_lease_before_dispatch(tmp_db):
    init_workflow_runs()
    run = _pending()
    assert datetime.fromisoformat(get_workflow_run(run["id"])["lease_expires_at"]).tzinfo is not None


def test_workflow_startup_backfills_lease_for_legacy_active_run(tmp_db):
    from app.workflows.runner import recover_expired_workflow_runs

    init_workflow_runs()
    run = _pending()
    conn = memory_store.get_connection()
    try:
        conn.execute("UPDATE workflow_runs SET lease_expires_at = NULL, updated_at = ? WHERE id = ?",
                     ("2026-10-28T00:00:00+00:00", run["id"]))
        conn.commit()
    finally:
        conn.close()

    init_workflow_runs()
    assert get_workflow_run(run["id"])["lease_expires_at"] == "2026-10-28T00:01:30+00:00"
    assert recover_expired_workflow_runs("2026-10-28T00:02:00+00:00") == [run["id"]]
