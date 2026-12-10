"""Durable human decisions that issue exact, short-lived desktop grants."""

import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.db import memory_store
from app.desktop.contracts import (DesktopAction, DesktopGrant, desktop_action_sha256,
                                   required_capability)
from app.desktop.grants import init_desktop_grants


def _now() -> datetime:
    return datetime.now(timezone.utc)


def action_sha256(action: DesktopAction) -> str:
    """Compatibility alias for the canonical desktop action digest."""
    return desktop_action_sha256(action)


class DesktopApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    workflow_revision_id: str = Field(min_length=1, max_length=128)
    action: DesktopAction | None = None
    action_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    requested_for_identity_id: str = Field(min_length=1, max_length=128)
    expires_at: datetime
    created_at: datetime = Field(default_factory=_now)
    access_mode: Literal["scoped", "unrestricted"] = "scoped"
    requested_by_agent_id: str | None = Field(default=None, min_length=1, max_length=128)
    auto_execute_on_approval: bool = False


class DesktopApprovalDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    request_id: str
    decided_by_identity_id: str
    decision: Literal["approved", "denied"]
    decided_at: datetime = Field(default_factory=_now)
    grant_id: str | None = None


def _load_request(encoded: str) -> DesktopApprovalRequest:
    """Load only requests that still satisfy the current safe action contract."""
    try:
        return DesktopApprovalRequest.model_validate_json(encoded)
    except (ValidationError, ValueError, TypeError) as exc:
        raise ValueError(
            "Desktop approval request uses an unsupported legacy action schema"
        ) from exc


def _invalid_request_review(request_id: str, encoded: str, revoked_at: str | None) -> dict:
    """Keep malformed historical rows visible without making them actionable.

    Legacy pixel coordinates cannot be converted to normalized coordinates
    without knowing the original virtual-desktop geometry.  Returning only a
    bounded summary preserves the audit record while failing closed.
    """
    try:
        raw = json.loads(encoded)
    except (json.JSONDecodeError, TypeError):
        raw = {}
    action = raw.get("action") if isinstance(raw.get("action"), dict) else None
    public_action = None
    if action and action.get("operation") in {
        "launch_application", "take_screenshot", "mouse_move", "mouse_click", "mouse_drag",
        "mouse_scroll", "keyboard_type", "key_press", "hotkey",
    }:
        public_action = {"operation": action["operation"]}
        if action.get("application") == "firefox":
            public_action["application"] = "firefox"
    access_mode = raw.get("access_mode")
    return {
        "id": request_id,
        "workflow_revision_id": str(raw.get("workflow_revision_id") or "legacy-request"),
        "action": public_action,
        "requested_for_identity_id": str(raw.get("requested_for_identity_id") or "unknown"),
        "expires_at": str(raw.get("expires_at") or "unknown"),
        "created_at": str(raw.get("created_at") or "unknown"),
        "access_mode": access_mode if access_mode in {"scoped", "unrestricted"} else "scoped",
        "requested_by_agent_id": None,
        "auto_execute_on_approval": False,
        "status": "invalid_schema",
        "revoked_at": revoked_at,
        "invalid_reason": (
            "Stored request predates the normalized desktop-action contract and cannot be approved or executed"
        ),
    }


def init_desktop_approval_tables() -> None:
    init_desktop_grants()
    conn = memory_store.get_connection()
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS desktop_approval_requests (
            id TEXT PRIMARY KEY, request_json TEXT NOT NULL, status TEXT NOT NULL, revoked_at TEXT
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS desktop_approval_decisions (
            id TEXT PRIMARY KEY, request_id TEXT NOT NULL UNIQUE, decision_json TEXT NOT NULL,
            FOREIGN KEY(request_id) REFERENCES desktop_approval_requests(id)
        )""")
        conn.commit()
    finally:
        conn.close()


def create_desktop_approval_request(workflow_revision_id: str, action: DesktopAction,
                                    requested_for_identity_id: str,
                                    expires_at: datetime, *, requested_by_agent_id: str | None = None,
                                    auto_execute_on_approval: bool = False) -> DesktopApprovalRequest:
    if expires_at.tzinfo is None or expires_at.utcoffset() is None:
        raise ValueError("Desktop approval expiry must include a timezone")
    request = DesktopApprovalRequest(workflow_revision_id=workflow_revision_id, action=action,
                                     action_sha256=action_sha256(action),
                                     requested_for_identity_id=requested_for_identity_id,
                                     expires_at=expires_at, requested_by_agent_id=requested_by_agent_id,
                                     auto_execute_on_approval=auto_execute_on_approval)
    conn = memory_store.get_connection()
    try:
        identity = conn.execute("SELECT id FROM local_identities WHERE id = ?",
                                (requested_for_identity_id,)).fetchone()
        if identity is None:
            raise ValueError("Approval identity not found")
        conn.execute("""INSERT INTO desktop_approval_requests
            (id, request_json, status, revoked_at) VALUES (?, ?, 'pending', NULL)""",
                     (request.id, request.model_dump_json()))
        conn.commit()
    finally:
        conn.close()
    return request


def create_unrestricted_desktop_approval_request(workflow_revision_id: str,
                                                  requested_for_identity_id: str,
                                                  expires_at: datetime) -> DesktopApprovalRequest:
    """Request all currently supported desktop capabilities for one short-lived revision.

    This is deliberately still a typed desktop grant: it does not permit shell commands,
    scripts, filesystem access, or network access outside the broker's adapters.
    """
    if expires_at.tzinfo is None or expires_at.utcoffset() is None:
        raise ValueError("Desktop approval expiry must include a timezone")
    request = DesktopApprovalRequest(
        workflow_revision_id=workflow_revision_id,
        action_sha256=hashlib.sha256(b"unrestricted-desktop-session-v1").hexdigest(),
        requested_for_identity_id=requested_for_identity_id,
        expires_at=expires_at,
        access_mode="unrestricted",
    )
    conn = memory_store.get_connection()
    try:
        identity = conn.execute("SELECT id FROM local_identities WHERE id = ?",
                                (requested_for_identity_id,)).fetchone()
        if identity is None:
            raise ValueError("Approval identity not found")
        conn.execute("""INSERT INTO desktop_approval_requests
            (id, request_json, status, revoked_at) VALUES (?, ?, 'pending', NULL)""",
                     (request.id, request.model_dump_json()))
        conn.commit()
    finally:
        conn.close()
    return request


def decide_desktop_approval(request_id: str, identity_id: str,
                            decision: Literal["approved", "denied"],
                            now: datetime | None = None) -> DesktopApprovalDecision:
    if decision not in {"approved", "denied"}:
        raise ValueError("Desktop approval decision must be approved or denied")
    decided_at = now or _now()
    conn = memory_store.get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT request_json, status, revoked_at FROM desktop_approval_requests WHERE id = ?",
                           (request_id,)).fetchone()
        if row is None:
            raise ValueError("Desktop approval request not found")
        request = _load_request(row[0])
        if row[1] != "pending" or row[2] is not None:
            raise ValueError("Desktop approval request is terminal")
        if decided_at >= request.expires_at:
            conn.execute("UPDATE desktop_approval_requests SET status = 'expired' WHERE id = ?", (request_id,))
            conn.commit()
            raise ValueError("Desktop approval request is expired")
        if identity_id != request.requested_for_identity_id:
            raise ValueError("Only the request owner may decide desktop approval")
        if conn.execute("SELECT id FROM local_identities WHERE id = ?", (identity_id,)).fetchone() is None:
            raise ValueError("Approval identity not found")
        grant_id = None
        if decision == "approved":
            if request.access_mode == "unrestricted":
                capabilities = ["launch_application", "screen_read", "mouse_input", "keyboard_input"]
                applications = ["firefox"]
            else:
                if request.action is None:
                    raise ValueError("Scoped desktop approval request has no action")
                capabilities = [required_capability(request.action)]
                applications = [request.action.application] if request.action.application else ["firefox"]
            grant = DesktopGrant(workflow_revision_id=request.workflow_revision_id, approved_by=identity_id,
                                 capabilities=capabilities, allowed_applications=applications,
                                 action_sha256=(request.action_sha256
                                                if request.access_mode == "scoped" else None),
                                 expires_at=request.expires_at, access_mode=request.access_mode)
            conn.execute("""INSERT INTO desktop_grants
                (id, workflow_revision_id, grant_json, revoked_at) VALUES (?, ?, ?, NULL)""",
                         (grant.id, grant.workflow_revision_id, grant.model_dump_json()))
            grant_id = grant.id
        result = DesktopApprovalDecision(request_id=request_id, decided_by_identity_id=identity_id,
                                         decision=decision, decided_at=decided_at, grant_id=grant_id)
        conn.execute("INSERT INTO desktop_approval_decisions (id, request_id, decision_json) VALUES (?, ?, ?)",
                     (result.id, request_id, result.model_dump_json()))
        conn.execute("UPDATE desktop_approval_requests SET status = ? WHERE id = ?", (decision, request_id))
        conn.commit()
        return result
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def list_desktop_approval_requests() -> list[dict]:
    """Return review metadata only; grants and authority secrets are never included."""
    conn = memory_store.get_connection()
    try:
        rows = conn.execute("SELECT id, request_json, status, revoked_at FROM desktop_approval_requests "
                            "ORDER BY rowid DESC").fetchall()
    finally:
        conn.close()
    result = []
    for request_id, encoded, status, revoked_at in rows:
        try:
            request = _load_request(encoded)
        except ValueError:
            result.append(_invalid_request_review(request_id, encoded, revoked_at))
            continue
        result.append({**request.model_dump(mode="json"),
                       "status": status, "revoked_at": revoked_at})
    return result


def get_desktop_approval_request(request_id: str) -> tuple[DesktopApprovalRequest, str] | None:
    """Read one request's public decision state for an in-flight agent wait."""
    conn = memory_store.get_connection()
    try:
        row = conn.execute("SELECT request_json, status FROM desktop_approval_requests WHERE id = ?",
                           (request_id,)).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    return _load_request(row[0]), row[1]


def approved_desktop_request(request_id: str) -> tuple[DesktopApprovalRequest, str]:
    """Resolve the immutable action and grant created by one approved request."""
    conn = memory_store.get_connection()
    try:
        row = conn.execute("""SELECT r.request_json, r.status, d.decision_json
            FROM desktop_approval_requests r JOIN desktop_approval_decisions d ON d.request_id = r.id
            WHERE r.id = ?""", (request_id,)).fetchone()
    finally:
        conn.close()
    if row is None or row[1] != "approved":
        raise ValueError("Desktop approval request is not approved")
    decision = DesktopApprovalDecision.model_validate_json(row[2])
    if not decision.grant_id:
        raise ValueError("Desktop approval has no grant")
    return _load_request(row[0]), decision.grant_id
