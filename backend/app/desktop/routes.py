"""Private Electron-main routes for desktop approval decisions.

These are deliberately unusable when the backend was not started by Electron.
"""

import hmac
import os
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.desktop.approvals import (approved_desktop_request, create_desktop_approval_request,
                                   create_unrestricted_desktop_approval_request, decide_desktop_approval,
                                   list_desktop_approval_requests)
from app.desktop.broker import DesktopBroker
from app.desktop.contracts import DesktopAction
from app.desktop.grants import (find_authorized_desktop_grant, revoke_desktop_grant,
                                revoke_active_nonpersistent_desktop_grants)
from app.desktop.runs import list_active_desktop_runs, list_desktop_runs
from app.auth.local_identity import get_or_create_local_identity
from app.workflows.runner import (get_workflow_run, prepare_workflow_run,
                                  list_active_workflow_runs,
                                  request_cancel_workflow_run,
                                  run_published_typed_workflow)
from app.workflows.schema import WorkflowDocument
from app.workflows.store import get_revision


router = APIRouter(prefix="/api/internal/electron/desktop", tags=["desktop-internal"])
desktop_broker = DesktopBroker()


class ProviderCredentialPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    provider: str = Field(pattern="^gemini$")
    api_key: str = Field(max_length=1000)


@router.put("/model-provider-credential")
def update_model_provider_credential(
    payload: ProviderCredentialPayload,
    x_pcos_electron_authority: str | None = Header(default=None),
):
    """Update a cloud credential in backend memory through Electron's trusted channel."""
    _require_electron_authority(x_pcos_electron_authority)
    import os
    if payload.api_key:
        if len(payload.api_key) < 16 or any(character.isspace() for character in payload.api_key):
            raise HTTPException(status_code=422, detail="Gemini API key format is invalid")
        os.environ["GEMINI_API_KEY"] = payload.api_key
        return {"provider": "gemini", "credential_configured": True}
    os.environ.pop("GEMINI_API_KEY", None)
    return {"provider": "gemini", "credential_configured": False}


@router.post("/emergency-stop-all")
def emergency_stop_all(x_pcos_electron_authority: str | None = Header(default=None)):
    """Stop every active PCOS run and revoke temporary desktop capabilities."""
    _require_electron_authority(x_pcos_electron_authority)
    with desktop_broker.emergency_stop_barrier():
        return _stop_all_active_runs()


def _stop_all_active_runs():
    from app.ai.runs import list_active_agent_runs, request_cancel_agent_run
    from app.desktop.runs import list_active_desktop_runs
    from app.workflows.ledger import append_event

    agents = list_active_agent_runs()
    workflows = list_active_workflow_runs()
    desktops = list_active_desktop_runs()
    counts = {"agents": 0, "workflows": 0, "desktop_runs": 0, "grants_revoked": 0, "failures": 0}
    counts["grants_revoked"] = revoke_active_nonpersistent_desktop_grants()
    child_desktop_ids: set[str] = {run["id"] for run in desktops}
    cancelled_workflow_ids: set[str] = set()

    for run in agents:
        stopped = request_cancel_agent_run(run["run_id"])
        if stopped is not None and stopped.get("cancel_requested"):
            counts["agents"] += 1
        child_id = run.get("child_workflow_run_id")
        if child_id:
            from app.workflows.runner import (cancel_active_browser_session,
                                              get_workflow_run)
            child = get_workflow_run(child_id)
            if child is not None:
                if request_cancel_workflow_run(child_id):
                    cancelled_workflow_ids.add(child_id)
                    counts["workflows"] += 1
                try:
                    cancel_active_browser_session(child_id)
                except Exception:
                    counts["failures"] += 1
                child_desktop_ids.update(
                    event["child_run_id"] for event in child.get("events", [])
                    if isinstance(event.get("child_run_id"), str)
                )
        active_desktop_id = run.get("active_desktop_run_id")
        if isinstance(active_desktop_id, str):
            child_desktop_ids.add(active_desktop_id)

    for run in workflows:
        if run["id"] not in cancelled_workflow_ids and request_cancel_workflow_run(run["id"]):
            counts["workflows"] += 1
            cancelled_workflow_ids.add(run["id"])
        from app.workflows.runner import cancel_active_browser_session
        try:
            cancel_active_browser_session(run["id"])
        except Exception:
            counts["failures"] += 1
        child_desktop_ids.update(
            event["child_run_id"] for event in run.get("events", [])
            if isinstance(event.get("child_run_id"), str)
        )
        for grant_id in set(run.get("desktop_grant_ids", {}).values()):
            if isinstance(grant_id, str):
                revoke_desktop_grant(grant_id)
        from app.workflows.grants import revoke_browser_grant
        for grant_id in set(run.get("browser_grant_ids", {}).values()):
            if isinstance(grant_id, str):
                revoke_browser_grant(grant_id)

    for desktop_run_id in child_desktop_ids:
        try:
            if desktop_broker.cancel(desktop_run_id):
                counts["desktop_runs"] += 1
        except ValueError:
            # A concurrent worker may have completed or removed the child.
            continue
        except Exception:
            counts["failures"] += 1

    stop_id = str(uuid.uuid4())
    append_event("run", stop_id, "user", "decision", {
        "operation": "emergency_stop_all", "counts": counts,
    })
    return {"stop_id": stop_id, "status": "stop_requested", "counts": counts}


class DesktopDecisionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    identity_id: str
    decision: str


class DesktopRequestInput(BaseModel):
    # JSON transports represent datetimes as ISO strings; action validation stays strict.
    model_config = ConfigDict(extra="forbid")
    workflow_revision_id: str
    identity_id: str
    action: DesktopAction
    expires_at: datetime


class UnrestrictedDesktopRequestInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workflow_revision_id: str
    identity_id: str
    expires_at: datetime


class TypedWorkflowRunInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    revision_id: str = Field(pattern=r"^[0-9a-f-]{36}$")


class BrowserWorkflowDecisionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    revision_id: str = Field(pattern=r"^[0-9a-f-]{36}$")
    step_id: str = Field(min_length=1, max_length=64)
    decision: str = Field(pattern=r"^(approved|denied)$")


class AgentPermissionDecisionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    decision: str = Field(pattern=r"^(allowed|denied|not_configured)$")
    expected_agent_revision: int = Field(ge=0)


class AgentAccessSessionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool
    expected_agent_revision: int = Field(ge=1)
    duration_seconds: int = Field(default=300, ge=60, le=1800)


@router.get("/agents/{agent_id}/permissions")
def read_agent_permissions(agent_id: str,
                           x_pcos_electron_authority: str | None = Header(default=None)):
    _require_electron_authority(x_pcos_electron_authority)
    from app.desktop.agent_permissions import list_agent_permissions
    try:
        return list_agent_permissions(agent_id)
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.put("/agents/{agent_id}/permissions")
def decide_agent_permission(agent_id: str, payload: AgentPermissionDecisionInput,
                            x_pcos_electron_authority: str | None = Header(default=None)):
    _require_electron_authority(x_pcos_electron_authority)
    from app.desktop.agent_permissions import set_agent_permission
    try:
        return set_agent_permission(agent_id, payload.action_sha256, payload.decision,
                                    payload.expected_agent_revision)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.put("/agents/{agent_id}/access-session")
def update_agent_access_session(agent_id: str, payload: AgentAccessSessionInput,
                                x_pcos_electron_authority: str | None = Header(default=None)):
    _require_electron_authority(x_pcos_electron_authority)
    from app.desktop.agent_permissions import set_agent_unrestricted_session
    try:
        return set_agent_unrestricted_session(agent_id, payload.enabled,
                                              payload.expected_agent_revision,
                                              payload.duration_seconds)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


def _require_electron_authority(token: str | None) -> None:
    expected = os.environ.get("PCOS_ELECTRON_AUTHORITY_TOKEN")
    if not expected or not token or not hmac.compare_digest(expected, token):
        raise HTTPException(status_code=403, detail="Electron desktop authority required")


def _desktop_grants_for_revision(revision_id: str) -> dict[str, str]:
    revision = get_revision(revision_id)
    if revision is None:
        raise ValueError("Workflow revision not found")
    document = WorkflowDocument.model_validate(revision["document"])
    unsupported = [step.id for step in document.steps
                   if step.kind not in {"desktop_action", "desktop_verification", "browser_action", "verification"}]
    if unsupported:
        raise ValueError("Workflow contains an unsupported step")
    grants: dict[str, str] = {}
    for step in document.steps:
        if step.kind != "desktop_action":
            continue
        grant = find_authorized_desktop_grant(revision_id, step.desktop_action)
        if grant is None:
            raise ValueError(f"Exact desktop approval is missing for step {step.id}")
        grants[step.id] = grant.id
    return grants


def _browser_grants_for_revision(revision_id: str) -> dict[str, str]:
    from app.workflows.grants import find_authorized_browser_grant
    revision = get_revision(revision_id)
    if revision is None:
        raise ValueError("Workflow revision not found")
    document = WorkflowDocument.model_validate(revision["document"])
    grants = {}
    for step in document.steps:
        if step.kind != "browser_action":
            continue
        grant = find_authorized_browser_grant(revision_id, step.id)
        if grant is None:
            raise ValueError(f"Browser approval is missing or expired for step {step.id}")
        grants[step.id] = grant.id
    return grants


@router.post("/approval-requests/{request_id}/decision")
def decide(request_id: str, payload: DesktopDecisionInput,
           x_pcos_electron_authority: str | None = Header(default=None)):
    _require_electron_authority(x_pcos_electron_authority)
    try:
        result = decide_desktop_approval(request_id, payload.identity_id, payload.decision)
        response = result.model_dump(mode="json")
        if result.decision == "approved":
            request, grant_id = approved_desktop_request(request_id)
            if request.auto_execute_on_approval:
                if request.action is None:
                    raise ValueError("Automatic desktop execution requires an exact action")
                response["execution"] = desktop_broker.execute(request.workflow_revision_id, request.action, grant_id)
        return response
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get("/approval-requests")
def list_requests(x_pcos_electron_authority: str | None = Header(default=None)):
    _require_electron_authority(x_pcos_electron_authority)
    return {"requests": list_desktop_approval_requests()}


@router.post("/approval-requests")
def create_request(payload: DesktopRequestInput,
                   x_pcos_electron_authority: str | None = Header(default=None)):
    _require_electron_authority(x_pcos_electron_authority)
    try:
        return create_desktop_approval_request(payload.workflow_revision_id, payload.action,
                                               payload.identity_id, payload.expires_at).model_dump(mode="json")
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post("/unrestricted-approval-requests")
def create_unrestricted_request(payload: UnrestrictedDesktopRequestInput,
                                x_pcos_electron_authority: str | None = Header(default=None)):
    _require_electron_authority(x_pcos_electron_authority)
    try:
        return create_unrestricted_desktop_approval_request(
            payload.workflow_revision_id, payload.identity_id, payload.expires_at).model_dump(mode="json")
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post("/owner")
def desktop_owner(x_pcos_electron_authority: str | None = Header(default=None)):
    _require_electron_authority(x_pcos_electron_authority)
    owner = get_or_create_local_identity("PCOS Desktop Owner")
    return {"id": owner.id, "display_name": owner.display_name}


@router.get("/runs")
def list_runs(x_pcos_electron_authority: str | None = Header(default=None)):
    _require_electron_authority(x_pcos_electron_authority)
    return {"runs": list_desktop_runs()}


@router.post("/approval-requests/{request_id}/execute")
def execute_approved_request(request_id: str,
                             x_pcos_electron_authority: str | None = Header(default=None)):
    _require_electron_authority(x_pcos_electron_authority)
    try:
        request, grant_id = approved_desktop_request(request_id)
        if request.action is None:
            raise ValueError("Unrestricted grants are used by approved agent workflows, not this one-action control")
        return desktop_broker.execute(request.workflow_revision_id, request.action, grant_id)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post("/runs/{run_id}/emergency-stop")
def emergency_stop(run_id: str, x_pcos_electron_authority: str | None = Header(default=None)):
    _require_electron_authority(x_pcos_electron_authority)
    try:
        stopped = desktop_broker.cancel(run_id)
        return {"run_id": run_id, "stopped": stopped}
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post("/runs/{run_id}/verify-application")
def verify_application(run_id: str,
                       x_pcos_electron_authority: str | None = Header(default=None)):
    _require_electron_authority(x_pcos_electron_authority)
    try:
        return desktop_broker.verify_application(run_id)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post("/workflow-runs", status_code=202)
def start_typed_workflow(payload: TypedWorkflowRunInput, background_tasks: BackgroundTasks,
                         x_pcos_electron_authority: str | None = Header(default=None)):
    """Dispatch one immutable typed workflow with separate desktop and browser grants."""
    _require_electron_authority(x_pcos_electron_authority)
    try:
        grants = _desktop_grants_for_revision(payload.revision_id)
        browser_grants = _browser_grants_for_revision(payload.revision_id)
        if not grants and not browser_grants:
            raise ValueError("Workflow revision has no typed actions")
        run = prepare_workflow_run(payload.revision_id, desktop_grant_ids=grants,
                                   browser_grant_ids=browser_grants)
        background_tasks.add_task(
            run_published_typed_workflow,
            payload.revision_id,
            grants,
            browser_grants,
            desktop_broker=desktop_broker,
            prepared_run_id=run["id"],
        )
        return run
    except (KeyError, ValueError) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.get("/workflow-runs/{revision_id}/browser-steps")
def list_typed_workflow_browser_steps(revision_id: str,
                                      x_pcos_electron_authority: str | None = Header(default=None)):
    """Expose exact immutable browser actions for review in the trusted app."""
    _require_electron_authority(x_pcos_electron_authority)
    revision = get_revision(revision_id)
    if revision is None:
        raise HTTPException(status_code=404, detail="Workflow revision not found")
    document = WorkflowDocument.model_validate(revision["document"])
    from app.workflows.grants import find_authorized_browser_grant
    steps = []
    for step in document.steps:
        if step.kind != "browser_action":
            continue
        grant = find_authorized_browser_grant(revision_id, step.id)
        steps.append({"id": step.id, "action": step.browser_action.model_dump(mode="json"),
                      "approved": grant is not None,
                      "expires_at": grant.expires_at.isoformat() if grant else None})
    return {"revision_id": revision_id, "steps": steps}


@router.post("/browser-approval-decisions")
def decide_browser_workflow_step(payload: BrowserWorkflowDecisionInput,
                                 x_pcos_electron_authority: str | None = Header(default=None)):
    """Record an owner decision and issue a five-minute exact-step grant."""
    _require_electron_authority(x_pcos_electron_authority)
    from app.workflows.approvals import create_approval_request, decide_approval
    owner = get_or_create_local_identity("PCOS Desktop Owner")
    try:
        request = create_approval_request(
            payload.revision_id, payload.step_id, owner.id,
            datetime.now(timezone.utc) + timedelta(minutes=5))
        decision = decide_approval(request.id, owner.id, payload.decision)
        return {"revision_id": payload.revision_id, "step_id": payload.step_id,
                "decision": decision.decision, "grant_id": decision.grant_id,
                "expires_at": request.expires_at.isoformat()}
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.get("/workflow-runs/{run_id}")
def read_typed_workflow_run(run_id: str,
                            x_pcos_electron_authority: str | None = Header(default=None)):
    _require_electron_authority(x_pcos_electron_authority)
    run = get_workflow_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Workflow run not found")
    return run


@router.post("/workflow-runs/{run_id}/emergency-stop")
def emergency_stop_typed_workflow(run_id: str,
                                  x_pcos_electron_authority: str | None = Header(default=None)):
    """Persist cancellation, revoke exact grants, and stop active desktop children."""
    _require_electron_authority(x_pcos_electron_authority)
    run = get_workflow_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Workflow run not found")
    stopped = request_cancel_workflow_run(run_id)
    from app.workflows.runner import cancel_active_browser_session
    cancel_active_browser_session(run_id)
    # Revoke the grants selected at dispatch, even if another action's grant
    # has since expired. Re-resolving all grants could fail partway and leave
    # the other grants live, or accidentally revoke a newer replacement.
    for grant_id in set(run.get("desktop_grant_ids", {}).values()):
        revoke_desktop_grant(grant_id)
    from app.workflows.grants import revoke_browser_grant
    for grant_id in set(run.get("browser_grant_ids", {}).values()):
        revoke_browser_grant(grant_id)
    stopped_children = set()
    for event in run.get("events", []):
        child_run_id = event.get("child_run_id")
        if child_run_id and child_run_id not in stopped_children:
            stopped_children.add(child_run_id)
            try:
                desktop_broker.cancel(child_run_id)
            except ValueError:
                pass
    return {"run_id": run_id, "stop_requested": stopped,
            "run": get_workflow_run(run_id)}
