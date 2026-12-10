"""Durable, revocable desktop capability grants."""

from datetime import datetime, timezone

from app.db import memory_store
from app.desktop.contracts import DesktopAction, DesktopGrant, authorize_desktop_action


def init_desktop_grants() -> None:
    conn = memory_store.get_connection()
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS desktop_grants (
            id TEXT PRIMARY KEY,
            workflow_revision_id TEXT NOT NULL,
            grant_json TEXT NOT NULL,
            revoked_at TEXT
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS desktop_grants_by_revision "
                     "ON desktop_grants(workflow_revision_id)")
        conn.commit()
    finally:
        conn.close()


def save_desktop_grant(grant: DesktopGrant) -> DesktopGrant:
    conn = memory_store.get_connection()
    try:
        conn.execute("""INSERT INTO desktop_grants
            (id, workflow_revision_id, grant_json, revoked_at) VALUES (?, ?, ?, NULL)""",
                     (grant.id, grant.workflow_revision_id, grant.model_dump_json()))
        conn.commit()
    finally:
        conn.close()
    return grant


def revoke_desktop_grant(grant_id: str) -> bool:
    conn = memory_store.get_connection()
    try:
        cursor = conn.execute("UPDATE desktop_grants SET revoked_at = ? "
                              "WHERE id = ? AND revoked_at IS NULL",
                              (datetime.now(timezone.utc).isoformat(), grant_id))
        conn.commit()
        return cursor.rowcount == 1
    finally:
        conn.close()


def revoke_active_nonpersistent_desktop_grants() -> int:
    """Revoke active temporary/session grants while preserving owner policy."""
    conn = memory_store.get_connection()
    try:
        rows = conn.execute("SELECT id, grant_json FROM desktop_grants WHERE revoked_at IS NULL").fetchall()
    finally:
        conn.close()
    revoked = 0
    for grant_id, grant_json in rows:
        try:
            grant = DesktopGrant.model_validate_json(grant_json)
        except Exception:
            # Invalid grant records fail closed during an emergency stop too.
            grant = None
        if grant is not None and grant.grant_kind == "agent_permission":
            continue
        if revoke_desktop_grant(grant_id):
            revoked += 1
    return revoked


def is_persistent_agent_grant(grant_id: str) -> bool:
    conn = memory_store.get_connection()
    try:
        row = conn.execute("SELECT grant_json, revoked_at FROM desktop_grants WHERE id = ?",
                           (grant_id,)).fetchone()
    finally:
        conn.close()
    if row is None or row[1] is not None:
        return False
    return DesktopGrant.model_validate_json(row[0]).grant_kind == "agent_permission"


def find_active_unrestricted_grant(workflow_revision_id: str,
                                   now: datetime | None = None) -> DesktopGrant | None:
    """Return the one live unrestricted grant for this immutable workflow revision."""
    current = now or datetime.now(timezone.utc)
    conn = memory_store.get_connection()
    try:
        rows = conn.execute("SELECT grant_json, revoked_at FROM desktop_grants "
                            "WHERE workflow_revision_id = ? ORDER BY rowid DESC",
                            (workflow_revision_id,)).fetchall()
    finally:
        conn.close()
    for grant_json, revoked_at in rows:
        if revoked_at is not None:
            continue
        grant = DesktopGrant.model_validate_json(grant_json)
        if grant.access_mode == "unrestricted" and (grant.expires_at is None or current < grant.expires_at):
            return grant
    return None


def find_authorized_desktop_grant(workflow_revision_id: str, action: DesktopAction,
                                  now: datetime | None = None) -> DesktopGrant | None:
    """Find the newest live grant that authorizes this exact typed action.

    Callers do not get to choose a weaker or unrelated grant.  Each candidate
    is passed through the same revision, digest, capability, application, and
    expiry checks used immediately before execution.
    """
    conn = memory_store.get_connection()
    try:
        rows = conn.execute("SELECT id FROM desktop_grants "
                            "WHERE workflow_revision_id = ? ORDER BY rowid DESC",
                            (workflow_revision_id,)).fetchall()
    finally:
        conn.close()
    for (grant_id,) in rows:
        try:
            grant = authorize_persisted_desktop_action(
                workflow_revision_id, action, grant_id, now)
            if grant.grant_kind == "agent_permission":
                # An agent's durable permission is not a workflow-wide grant.
                continue
            return grant
        except ValueError:
            continue
    return None


def authorize_persisted_desktop_action(workflow_revision_id: str, action: DesktopAction,
                                        grant_id: str,
                                        now: datetime | None = None) -> DesktopGrant:
    conn = memory_store.get_connection()
    try:
        row = conn.execute("SELECT grant_json, revoked_at FROM desktop_grants WHERE id = ?",
                           (grant_id,)).fetchone()
    finally:
        conn.close()
    if row is None:
        raise ValueError("Desktop grant not found")
    if row[1] is not None:
        raise ValueError("Desktop grant is revoked")
    grant = DesktopGrant.model_validate_json(row[0])
    authorize_desktop_action(workflow_revision_id, action, grant, now)
    return grant
