"""Safe, persisted plan simulation and API replay."""
import pytest
from fastapi.testclient import TestClient
import os
import subprocess
import sys
from pathlib import Path


def plan_with_steps(steps, plan_id="demo-plan", status="ready"):
    from app.db.automation_store import save_automation_plan
    from app.models.task_tree import AutomationPlan
    plan = AutomationPlan(id=plan_id, pipeline_id="demo-pipeline",
                          created_at="2026-01-01T00:00:00", status=status, steps=steps)
    save_automation_plan(plan)
    return plan


def step(step_id, dependencies=None, status="ready"):
    from app.models.task_tree import PlanStep
    return PlanStep(id=step_id, name=step_id, step_type="existing_bot",
                    bot_name="should_never_run", inputs={}, outputs=[],
                    depends_on=dependencies or [], status=status)


def test_simulation_round_trip_and_order(tmp_db, monkeypatch):
    from app.executor.simulation import simulate_plan
    from app.db.automation_store import get_automation_run, get_automation_runs_for_plan
    import app.executor.bot_runner as runner
    monkeypatch.setattr(runner, "run_bot", lambda *_: pytest.fail("bot executed"))
    plan_with_steps([step("last", ["first"]), step("first")])
    run = simulate_plan("demo-plan")
    assert run["mode"] == "simulation"
    assert run["status"] == "simulated"
    assert run["summary"]["verification"] == "not_performed"
    assert [e["step_id"] for e in run["events"] if e["event"] == "step_done"] == ["first", "last"]
    assert get_automation_run(run["id"]) == run
    assert get_automation_runs_for_plan("demo-plan")[0]["id"] == run["id"]


def test_failed_prerequisite_skips_dependent(tmp_db):
    from app.executor.simulation import simulate_plan
    plan_with_steps([step("failed", status="failed"), step("dependent", ["failed"])])
    run = simulate_plan("demo-plan")
    assert run["status"] == "simulation_incomplete"
    assert [e["event"] for e in run["events"]] == ["run_start", "step_failed", "step_skipped", "run_complete"]


def test_review_required_plan_is_not_reported_as_simulated(tmp_db):
    from app.executor.simulation import simulate_plan

    plan_with_steps([step("needs-review")], status="planned")
    run = simulate_plan("demo-plan")

    assert run["status"] == "simulation_incomplete"
    assert run["summary"]["plan_ready"] is False
    assert run["summary"]["simulated"] == 0
    skipped = next(event for event in run["events"] if event["event"] == "step_skipped")
    assert "requires review" in skipped["message"]


@pytest.mark.parametrize("steps", [
    [],
    [step("a", ["missing"])],
    [step("a", ["b"]), step("b", ["a"])],
    [step("a"), step("a")],
])
def test_invalid_dependencies_do_not_persist(tmp_db, steps):
    from app.executor.simulation import simulate_plan, InvalidPlanError
    from app.db.automation_store import get_automation_runs_for_plan
    plan_with_steps(steps)
    with pytest.raises(InvalidPlanError):
        simulate_plan("demo-plan")
    assert get_automation_runs_for_plan("demo-plan") == []


def test_api_replay_and_disabled_live_routes(tmp_db):
    from app.main import app
    plan_with_steps([step("one")])
    client = TestClient(app)
    start = client.post("/api/automations/demo-plan/simulate")
    assert start.status_code == 200
    run_id = start.json()["run_id"]
    detail = client.get(f"/api/automation_runs/{run_id}")
    assert detail.status_code == 200
    assert detail.json()["status"] == "simulated"
    stream = client.get(f"/api/automation_runs/{run_id}/events")
    assert stream.status_code == 200
    assert stream.text.count("data: ") == len(detail.json()["events"]) + 1
    assert "[DONE]" in stream.text
    assert client.get("/api/automations/demo-plan/simulation_runs").json()["runs"][0]["id"] == run_id
    assert client.post("/api/automations/demo-plan/execute").status_code == 403
    assert client.post("/api/bot_tools/should_never_run/run", json={}).status_code == 403
    assert client.post("/api/bots/1/dry_run").status_code == 403
    assert client.post("/api/bots/1/approve").status_code == 403
    assert client.post("/api/automations/missing/simulate").status_code == 404
    assert client.get("/api/automation_runs/missing").status_code == 404
    cors = client.options("/api/automations/demo-plan/simulate", headers={
        "Origin": "pcos://app", "Access-Control-Request-Method": "POST"})
    assert cors.headers["access-control-allow-origin"] == "pcos://app"
    local = client.options("/api/automations/demo-plan/simulate", headers={
        "Origin": "http://localhost:4200", "Access-Control-Request-Method": "POST"})
    assert local.headers["access-control-allow-origin"] == "http://localhost:4200"


def test_seed_is_idempotent_without_fabricating_ai_runs_or_executable_bots(tmp_path):
    backend_dir = Path(__file__).resolve().parents[1]
    script = backend_dir / "scripts" / "seed_youtube_demo.py"
    env = {**os.environ, "PCOS_DB_PATH": str(tmp_path / "demo.db")}
    for _ in range(2):
        completed = subprocess.run([sys.executable, str(script)], cwd=backend_dir, env=env,
                                   check=True, capture_output=True, text=True)
        assert "no agent or model runs were created" in completed.stdout
    import sqlite3
    with sqlite3.connect(env["PCOS_DB_PATH"]) as conn:
        assert conn.execute("SELECT COUNT(*) FROM pipelines WHERE session_id='demo_youtube_session'").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM automation_plans").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM agent_runs").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM bot_tools").fetchone()[0] == 0


def test_legacy_fabricated_demo_runs_are_hidden_from_user_facing_history(tmp_db):
    from app.db.automation_store import (DEMO_SEEDED_TRACE_RUN_IDS, finish_agent_run,
                                         get_agent_run, get_agent_run_trace, get_runs_for_plan,
                                         list_agent_runs, start_agent_run)
    from app.main import app

    run_id = DEMO_SEEDED_TRACE_RUN_IDS[0]
    start_agent_run(run_id, "pipeline_reader", "demo-plan", "synthetic input")
    finish_agent_run(run_id, "completed", "fabricated output", "[]", llm_call_count=2)

    assert all(run["id"] != run_id for run in list_agent_runs())
    assert all(run["id"] != run_id for run in get_runs_for_plan("demo-plan"))
    assert get_agent_run(run_id) is None
    assert get_agent_run_trace(run_id) is None

    client = TestClient(app)
    assert client.get(f"/api/agent_runs/{run_id}").status_code == 404
    assert client.get(f"/api/agent_runs/{run_id}/trace").status_code == 404
