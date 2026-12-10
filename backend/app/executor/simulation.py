"""Deterministic plan preview. This module never calls executable adapters."""
from datetime import datetime, timezone
import uuid

from app.db.automation_store import get_automation_plan, save_automation_run


class InvalidPlanError(ValueError):
    pass


def simulate_plan(plan_id: str) -> dict:
    plan = get_automation_plan(plan_id)
    if plan is None:
        raise InvalidPlanError("Automation plan not found")

    steps = plan.steps
    plan_ready = plan.status == "ready"
    if not steps:
        raise InvalidPlanError("Plan has no steps to simulate")
    by_id = {step.id: step for step in steps}
    if len(by_id) != len(steps):
        raise InvalidPlanError("Plan contains duplicate step IDs")
    for step in steps:
        missing = [dep for dep in step.depends_on if dep not in by_id]
        if missing:
            raise InvalidPlanError(f"Step '{step.name}' has unknown dependencies: {missing}")

    started_at = datetime.now(timezone.utc).isoformat()
    run_id = str(uuid.uuid4())
    events: list[dict] = []

    def emit(event: str, step=None, message: str = ""):
        events.append({"event": event, "run_id": run_id,
                       "step_id": step.id if step else None,
                       "step_name": step.name if step else None,
                       "status": ("simulated" if event == "step_done" else
                                  (summary["result"] if event == "run_complete" else event)),
                       "message": message,
                       "timestamp": datetime.now(timezone.utc).isoformat(),
                       "mode": "simulation"})

    emit("run_start", message="Simulation only — no actions will execute")
    remaining = list(steps)
    outcomes: dict[str, str] = {}
    while remaining:
        progress = False
        for step in list(remaining):
            if any(dep not in outcomes for dep in step.depends_on):
                continue
            remaining.remove(step)
            progress = True
            if any(outcomes[dep] != "simulated" for dep in step.depends_on):
                outcomes[step.id] = "skipped"
                emit("step_skipped", step, "Prerequisite did not complete")
            elif step.status == "failed":
                outcomes[step.id] = "failed"
                emit("step_failed", step, "Plan step is marked failed")
            elif not plan_ready:
                outcomes[step.id] = "skipped"
                emit("step_skipped", step,
                     "Plan requires review; no action was simulated")
            else:
                emit("step_start", step, f"Preview {step.step_type} step")
                outcomes[step.id] = "simulated"
                emit("step_done", step, "Would run; no action executed")
        if not progress:
            raise InvalidPlanError("Plan has a dependency cycle")

    counts = {state: sum(value == state for value in outcomes.values())
              for state in ("simulated", "failed", "skipped")}
    summary = {"step_count": len(steps), "plan_ready": plan_ready, **counts,
               "result": "simulated" if counts["failed"] == counts["skipped"] == 0
               else "simulation_incomplete",
               "verification": "not_performed"}
    emit("run_complete", message=summary["result"])
    run = {"id": run_id, "plan_id": plan_id, "mode": "simulation",
           "status": summary["result"], "started_at": started_at,
           "finished_at": datetime.now(timezone.utc).isoformat(),
           "events": events, "summary": summary}
    save_automation_run(run)
    return run
