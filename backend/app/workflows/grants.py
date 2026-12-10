"""Revision-bound browser grant records; no HTTP approval path exists yet."""

import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db import memory_store
from app.workflows.schema import WorkflowDocument, WorkflowStep
from app.workflows.store import get_revision


def step_sha256(step: WorkflowStep) -> str:
    canonical = json.dumps(step.model_dump(mode="json"), sort_keys=True,
                           separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class BrowserGrant(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    revision_id: str = Field(min_length=1)
    step_id: str = Field(min_length=1)
    step_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    operation: Literal["navigate", "click", "fill", "read", "scroll"]
    domain: str = Field(min_length=1)
    approved_by: str = Field(min_length=1, max_length=100)
    expires_at: datetime
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @model_validator(mode="after")
    def timezone_required(self):
        if self.expires_at.tzinfo is None or self.expires_at.utcoffset() is None:
            raise ValueError("Grant expiry must include a timezone")
        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValueError("Grant creation must include a timezone")
        return self


def init_browser_grants() -> None:
    conn = memory_store.get_connection()
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS browser_grants (
            id TEXT PRIMARY KEY,
            revision_id TEXT NOT NULL,
            step_id TEXT NOT NULL,
            grant_json TEXT NOT NULL,
            revoked_at TEXT
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS browser_grants_by_revision ON browser_grants(revision_id, step_id)")
        conn.commit()
    finally:
        conn.close()


def save_browser_grant(grant: BrowserGrant) -> BrowserGrant:
    """Internal persistence only. The caller must authenticate a real approver."""
    conn = memory_store.get_connection()
    try:
        conn.execute("""INSERT INTO browser_grants
            (id, revision_id, step_id, grant_json, revoked_at)
            VALUES (?, ?, ?, ?, NULL)""",
            (grant.id, grant.revision_id, grant.step_id, grant.model_dump_json()))
        conn.commit()
    finally:
        conn.close()
    return grant


def revoke_browser_grant(grant_id: str) -> None:
    conn = memory_store.get_connection()
    try:
        conn.execute("UPDATE browser_grants SET revoked_at = ? WHERE id = ?",
                     (datetime.now(timezone.utc).isoformat(), grant_id))
        conn.commit()
    finally:
        conn.close()


def authorize_step(revision_id: str, step_id: str, grant_id: str,
                   now: datetime | None = None) -> BrowserGrant:
    conn = memory_store.get_connection()
    try:
        row = conn.execute("SELECT grant_json, revoked_at FROM browser_grants WHERE id = ?",
                           (grant_id,)).fetchone()
    finally:
        conn.close()
    if row is None:
        raise ValueError("Browser grant not found")
    if row[1] is not None:
        raise ValueError("Browser grant is revoked")
    grant = BrowserGrant.model_validate_json(row[0])
    current = now or datetime.now(timezone.utc)
    if current >= grant.expires_at:
        raise ValueError("Browser grant is expired")
    if grant.revision_id != revision_id or grant.step_id != step_id:
        raise ValueError("Browser grant does not match revision and step")
    revision = get_revision(revision_id)
    if revision is None:
        raise ValueError("Workflow revision not found")
    document = WorkflowDocument.model_validate(revision["document"])
    step = next((item for item in document.steps if item.id == step_id), None)
    if step is None or step.kind != "browser_action" or step.browser_action is None:
        raise ValueError("Browser step not found in revision")
    if (grant.step_sha256 != step_sha256(step) or
            grant.operation != step.browser_action.operation or
            grant.domain != step.browser_action.domain):
        raise ValueError("Browser grant does not match step digest or scope")
    return grant


def find_authorized_browser_grant(revision_id: str, step_id: str,
                                  now: datetime | None = None) -> BrowserGrant | None:
    """Return a currently valid exact grant for dispatch, if one exists."""
    conn = memory_store.get_connection()
    try:
        rows = conn.execute("""SELECT id FROM browser_grants
            WHERE revision_id = ? AND step_id = ? AND revoked_at IS NULL""",
            (revision_id, step_id)).fetchall()
    finally:
        conn.close()
    for (grant_id,) in reversed(rows):
        try:
            return authorize_step(revision_id, step_id, grant_id, now)
        except ValueError:
            continue
    return None
