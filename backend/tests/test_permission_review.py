"""Review metadata cannot grant permission or unlock live execution."""
from fastapi.testclient import TestClient

from app.models.task_tree import AutomationPlan, PlanStep
from app.policy.review import review_plan_permissions


def new_bot(spec: dict, status: str = "built") -> PlanStep:
    return PlanStep(id="step-1", name="navigate", step_type="new_bot",
                    bot_name="untrusted_bot", bot_spec=spec, status=status)


def test_declared_demo_capabilities_remain_blocked():
    plan = AutomationPlan(id="plan", status="ready", steps=[new_bot({
        "required_capabilities": ["keyboard_type", "screenshot", "browser_navigate"],
        "target_app": "Firefox", "target_url": "https://www.youtube.com/watch?v=1",
    })])
    review = review_plan_permissions(plan)
    item = review["steps"][0]
    assert review["execution_enabled"] is False
    assert review["metadata_trusted"] is False
    assert item["allowed"] is False
    assert item["target_domain"] == "www.youtube.com"
    assert item["approval_required"] is True
    assert item["capture_consent_required"] is True
    assert "generated_python_not_isolated" in item["blockers"]


def test_missing_or_unknown_manifest_is_denied():
    plan = AutomationPlan(id="plan", status="ready", steps=[
        new_bot({"required_capabilities": ["root_shell"], "target_url": "http://example.org"}),
        PlanStep(id="existing", step_type="existing_bot", bot_name="legacy", status="ready"),
    ])
    review = review_plan_permissions(plan)
    first, second = review["steps"]
    assert "unknown_capability" in first["blockers"]
    assert "invalid_or_non_https_target_url" in first["blockers"]
    assert "missing_or_invalid_capability_manifest" in second["blockers"]
    assert "existing_bot_manifest_not_attested" in second["blockers"]
    assert all(not item["allowed"] for item in review["steps"])


def test_file_scope_and_failed_step_are_denied():
    review = review_plan_permissions(AutomationPlan(id="plan", status="planned", steps=[
        new_bot({"required_capabilities": ["file_write"]}, status="failed"),
    ]))
    assert "plan_not_ready" in review["plan_blockers"]
    assert "file_scope_not_declared" in review["steps"][0]["blockers"]
    assert "step_marked_failed" in review["steps"][0]["blockers"]


def test_malformed_ai_target_url_cannot_crash_review():
    review = review_plan_permissions(AutomationPlan(id="plan", status="ready", steps=[
        new_bot({"required_capabilities": ["browser_navigate"],
                 "target_url": "https://[broken-host"}),
    ]))
    assert "invalid_or_non_https_target_url" in review["steps"][0]["blockers"]
    assert review["steps"][0]["allowed"] is False


def test_review_api_is_read_only_and_live_route_stays_disabled(tmp_db):
    from app.db.automation_store import save_automation_plan
    from app.main import app
    save_automation_plan(AutomationPlan(id="review-plan", pipeline_id="pipeline",
                                        created_at="2026-10-27T00:00:00Z", status="ready",
                                        steps=[new_bot({"required_capabilities": ["keyboard_type"],
                                                        "target_app": "Firefox"})]))
    client = TestClient(app)
    result = client.get("/api/automations/review-plan/permission_review")
    assert result.status_code == 200
    assert result.json()["status"] == "blocked"
    assert client.get("/api/automations/missing/permission_review").status_code == 404
    assert client.post("/api/automations/review-plan/execute").status_code == 403
