"""Authenticated-decision records that can issue narrow browser grants.

This persistence layer is deliberately separate from HTTP authentication. An
API may call it only after proving the caller's local identity.
"""

import json
import uuid
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.db import memory_store
from app.workflows.grants import BrowserGrant, init_browser_grants, step_sha256
from app.workflows.schema import WorkflowDocument
from app.workflows.store import get_revision


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _timestamp(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Approval timestamp must include a timezone")
    return value.astimezone(timezone.utc).isoformat()


def _parse_timestamp(value: str) -> datetime:
    result = datetime.fromisoformat(value)
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError("Stored approval timestamp has no timezone")
    return result.astimezone(timezone.utc)


class ApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    revision_id: str
    step_id: str
    step_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    operation: Literal["navigate", "click", "fill", "read", "scroll"]
    domain: str
    requested_for_identity_id: str
    expires_at: datetime
    created_at: datetime = Field(default_factory=_now)


class ApprovalDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    request_id: str
    decided_by_identity_id: str
    decision: Literal["approved", "denied"]
    decided_at: datetime = Field(default_factory=_now)
    grant_id: str | None = None


def init_approval_tables() -> None:
    init_browser_grants()
    conn = memory_store.get_connection()
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS workflow_approval_requests (
            id TEXT PRIMARY KEY,
            request_json TEXT NOT NULL,
            status TEXT NOT NULL,
            revoked_at TEXT
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS workflow_approval_decisions (
            id TEXT PRIMARY KEY,
            request_id TEXT NOT NULL UNIQUE,
            decision_json TEXT NOT NULL,
            FOREIGN KEY(request_id) REFERENCES workflow_approval_requests(id)
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS approval_requests_by_revision ON workflow_approval_requests(id, status)")
        conn.commit()
    finally:
        conn.close()


def _request_from_row(row) -> ApprovalRequest | None:
    return ApprovalRequest.model_validate_json(row[0]) if row else None


def get_approval_request(request_id: str) -> ApprovalRequest | None:
    conn = memory_store.get_connection()
    try:
        row = conn.execute("SELECT request_json FROM workflow_approval_requests WHERE id = ?",
                           (request_id,)).fetchone()
    finally:
        conn.close()
    return _request_from_row(row)


def create_approval_request(revision_id: str, step_id: str, requested_for_identity_id: str,
                            expires_at: datetime) -> ApprovalRequest:
    revision = get_revision(revision_id)
    if revision is None:
        raise ValueError("Workflow revision not found")
    document = WorkflowDocument.model_validate(revision["document"])
    step = next((candidate for candidate in document.steps if candidate.id == step_id), None)
    if step is None or step.kind != "browser_action" or step.browser_action is None:
        raise ValueError("Approval requires a browser action in the published revision")
    request = ApprovalRequest(
        revision_id=revision_id, step_id=step_id, step_sha256=step_sha256(step),
        operation=step.browser_action.operation, domain=step.browser_action.domain,
        requested_for_identity_id=requested_for_identity_id, expires_at=expires_at,
    )
    conn = memory_store.get_connection()
    try:
        identity = conn.execute("SELECT id FROM local_identities WHERE id = ?",
                                (requested_for_identity_id,)).fetchone()
        if identity is None:
            raise ValueError("Approval identity not found")
        conn.execute("""INSERT INTO workflow_approval_requests
            (id, request_json, status, revoked_at) VALUES (?, ?, 'pending', NULL)""",
            (request.id, request.model_dump_json()))
        conn.commit()
    finally:
        conn.close()
    return request


def decide_approval(request_id: str, identity_id: str,
                    decision: Literal["approved", "denied"],
                    now: datetime | None = None) -> ApprovalDecision:
    if decision not in {"approved", "denied"}:
        raise ValueError("Approval decision must be approved or denied")
    decided_at = now or _now()
    conn = memory_store.get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("""SELECT request_json, status, revoked_at
            FROM workflow_approval_requests WHERE id = ?""", (request_id,)).fetchone()
        if row is None:
            raise ValueError("Approval request not found")
        request = ApprovalRequest.model_validate_json(row[0])
        if row[1] != "pending":
            raise ValueError("Approval request is terminal")
        if row[2] is not None:
            raise ValueError("Approval request is revoked")
        if decided_at >= request.expires_at:
            conn.execute("UPDATE workflow_approval_requests SET status = 'expired' WHERE id = ?", (request_id,))
            conn.commit()
            raise ValueError("Approval request is expired")
        if identity_id != request.requested_for_identity_id:
            raise ValueError("Only the request owner may decide approval")
        identity = conn.execute("SELECT id FROM local_identities WHERE id = ?", (identity_id,)).fetchone()
        if identity is None:
            raise ValueError("Approval identity not found")
        grant_id = None
        if decision == "approved":
            grant = BrowserGrant(revision_id=request.revision_id, step_id=request.step_id,
                step_sha256=request.step_sha256, operation=request.operation,
                domain=request.domain, approved_by=identity_id, expires_at=request.expires_at,
                created_at=decided_at)
            conn.execute("""INSERT INTO browser_grants
                (id, revision_id, step_id, grant_json, revoked_at) VALUES (?, ?, ?, ?, NULL)""",
                (grant.id, grant.revision_id, grant.step_id, grant.model_dump_json()))
            grant_id = grant.id
        result = ApprovalDecision(request_id=request_id, decided_by_identity_id=identity_id,
                                  decision=decision, decided_at=decided_at, grant_id=grant_id)
        conn.execute("""INSERT INTO workflow_approval_decisions (id, request_id, decision_json)
            VALUES (?, ?, ?)""", (result.id, request_id, result.model_dump_json()))
        conn.execute("UPDATE workflow_approval_requests SET status = ? WHERE id = ?",
                     (decision, request_id))
        conn.commit()
        return result
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
