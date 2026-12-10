"""Persistent, per-agent decisions for exact published desktop actions."""

from datetime import datetime, timedelta, timezone

from app.auth.local_identity import get_or_create_local_identity
from app.db import memory_store
from app.desktop.contracts import (DesktopAction, DesktopGrant, desktop_action_sha256,
                                   required_capability)
from app.desktop.grants import revoke_desktop_grant, save_desktop_grant


def init_agent_permission_tables() -> None:
    conn = memory_store.get_connection()
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS agent_desktop_permissions (
            agent_id TEXT NOT NULL, agent_revision INTEGER NOT NULL,
            workflow_revision_id TEXT NOT NULL, action_sha256 TEXT NOT NULL,
            action_json TEXT NOT NULL, decision TEXT NOT NULL,
            grant_id TEXT, use_count INTEGER NOT NULL DEFAULT 0,
            last_used_at TEXT, updated_at TEXT NOT NULL,
            PRIMARY KEY(agent_id, agent_revision, workflow_revision_id, action_sha256)
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS agent_desktop_sessions (
            agent_id TEXT NOT NULL, agent_revision INTEGER NOT NULL,
            workflow_revision_id TEXT NOT NULL, grant_id TEXT NOT NULL,
            expires_at TEXT NOT NULL, created_at TEXT NOT NULL,
            PRIMARY KEY(agent_id, agent_revision, workflow_revision_id)
        )""")
        conn.commit()
    finally:
        conn.close()


def _agent_and_actions(agent_id: str) -> tuple[dict, list[DesktopAction]]:
    from app.ai.profiles import get_agent_definition
    from app.workflows.store import get_revision

    definition = get_agent_definition(agent_id)
    if definition is None:
        raise ValueError("Agent not found")
    if not definition.source_workflow_revision_id or "desktop_control" not in definition.allowed_tools:
        return definition.model_dump(mode="json"), []
    revision = get_revision(definition.source_workflow_revision_id)
    from app.workflows.store import get_draft
    draft = get_draft(revision["draft_id"]) if revision else None
    if revision is None or draft is None or draft.get("pipeline_id") != definition.source_pipeline_id:
        raise ValueError("Agent's published workflow is unavailable")
    workflow_task = revision.get("document", {}).get("provenance", {}).get("task_node_id")
    if workflow_task != definition.source_task_node_id:
        raise ValueError("Agent task scope does not match its published workflow")
    raw_steps = revision.get("document", {}).get("steps", [])
    actions: dict[str, DesktopAction] = {}
    for step in raw_steps:
        raw_action = step.get("desktop_action") if isinstance(step, dict) else None
        if not isinstance(raw_action, dict):
            continue
        action = DesktopAction.model_validate(raw_action)
        actions[desktop_action_sha256(action)] = action
    return definition.model_dump(mode="json"), list(actions.values())


def list_agent_permissions(agent_id: str) -> dict:
    definition, actions = _agent_and_actions(agent_id)
    revision_id = definition.get("source_workflow_revision_id")
    agent_revision = definition.get("revision", 0)
    conn = memory_store.get_connection()
    try:
        rows = conn.execute("""SELECT action_sha256, decision, grant_id, use_count, last_used_at
            FROM agent_desktop_permissions WHERE agent_id=? AND agent_revision=? AND workflow_revision_id=?""",
            (agent_id, agent_revision, revision_id or "")).fetchall()
    finally:
        conn.close()
    stored = {row[0]: row[1:] for row in rows}
    permissions = []
    for action in actions:
        digest = desktop_action_sha256(action)
        decision, grant_id, use_count, last_used_at = stored.get(digest, ("not_configured", None, 0, None))
        permissions.append({
            "action_sha256": digest,
            "action": action.model_dump(mode="json"),
            "capability": required_capability(action),
            "application": action.application,
            "decision": decision,
            "grant_id": grant_id,
            "use_count": use_count,
            "last_used_at": last_used_at,
        })
    session = get_agent_access_session(agent_id)
    return {"agent_id": agent_id, "agent_revision": agent_revision,
            "workflow_revision_id": revision_id, "permissions": permissions,
            "unrestricted_session": session}


def get_agent_access_session(agent_id: str) -> dict:
    from app.ai.profiles import get_agent_definition
    definition = get_agent_definition(agent_id)
    if definition is None or not definition.source_workflow_revision_id:
        return {"status": "inactive", "expires_at": None}
    conn = memory_store.get_connection()
    try:
        row = conn.execute("""SELECT grant_id, expires_at FROM agent_desktop_sessions
            WHERE agent_id=? AND agent_revision=? AND workflow_revision_id=?""",
            (agent_id, definition.revision, definition.source_workflow_revision_id)).fetchone()
    finally:
        conn.close()
    if row is None:
        return {"status": "inactive", "expires_at": None}
    grant_id, expires_at = row
    try:
        authorize_action = DesktopAction(operation="launch_application", application="firefox")
        from app.desktop.grants import authorize_persisted_desktop_action
        authorize_persisted_desktop_action(definition.source_workflow_revision_id,
                                            authorize_action, grant_id)
    except ValueError:
        return {"status": "expired_or_revoked", "expires_at": expires_at}
    return {"status": "active", "expires_at": expires_at}


def get_active_agent_session_grant_id(agent_id: str, workflow_revision_id: str) -> str | None:
    from app.ai.profiles import get_agent_definition
    definition = get_agent_definition(agent_id)
    if (definition is None or definition.source_workflow_revision_id != workflow_revision_id
            or "desktop_control" not in definition.allowed_tools):
        return None
    conn = memory_store.get_connection()
    try:
        row = conn.execute("""SELECT grant_id FROM agent_desktop_sessions
            WHERE agent_id=? AND agent_revision=? AND workflow_revision_id=?""",
            (agent_id, definition.revision, workflow_revision_id)).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    return row[0] if get_agent_access_session(agent_id)["status"] == "active" else None


def set_agent_unrestricted_session(agent_id: str, enabled: bool,
                                  expected_revision: int,
                                  duration_seconds: int = 300) -> dict:
    if not isinstance(enabled, bool):
        raise ValueError("Session enabled must be a boolean")
    if not 60 <= duration_seconds <= 1800:
        raise ValueError("Unrestricted agent sessions must last 1 to 30 minutes")
    definition, _actions = _agent_and_actions(agent_id)
    if definition["revision"] != expected_revision:
        raise ValueError("Agent changed; reload its permissions before deciding")
    workflow_revision_id = definition.get("source_workflow_revision_id")
    if not workflow_revision_id or "desktop_control" not in definition["allowed_tools"]:
        raise ValueError("This agent has no published desktop capability")
    conn = memory_store.get_connection()
    try:
        row = conn.execute("""SELECT grant_id FROM agent_desktop_sessions
            WHERE agent_id=? AND agent_revision=? AND workflow_revision_id=?""",
            (agent_id, expected_revision, workflow_revision_id)).fetchone()
    finally:
        conn.close()
    if row:
        revoke_desktop_grant(row[0])
    if enabled:
        owner = get_or_create_local_identity("PCOS Desktop Owner")
        expiry = datetime.now(timezone.utc) + timedelta(seconds=duration_seconds)
        grant = DesktopGrant(
            workflow_revision_id=workflow_revision_id, approved_by=owner.id,
            capabilities=["launch_application", "screen_read", "mouse_input", "keyboard_input"],
            allowed_applications=["firefox"], expires_at=expiry, access_mode="unrestricted",
            grant_kind="agent_session")
        save_desktop_grant(grant)
        conn = memory_store.get_connection()
        try:
            conn.execute("""INSERT OR REPLACE INTO agent_desktop_sessions
                (agent_id, agent_revision, workflow_revision_id, grant_id, expires_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?)""",
                (agent_id, expected_revision, workflow_revision_id, grant.id,
                 expiry.isoformat(), datetime.now(timezone.utc).isoformat()))
            conn.commit()
        finally:
            conn.close()
    else:
        conn = memory_store.get_connection()
        try:
            conn.execute("DELETE FROM agent_desktop_sessions WHERE agent_id=? AND agent_revision=? AND workflow_revision_id=?",
                         (agent_id, expected_revision, workflow_revision_id))
            conn.commit()
        finally:
            conn.close()
    from app.workflows.ledger import append_event
    append_event("agent_permission", agent_id, "owner", "decision", {
        "operation": "unrestricted_session_enabled" if enabled else "unrestricted_session_revoked",
        "agent_revision": expected_revision,
        "workflow_revision_id": workflow_revision_id,
        "expires_at": expiry.isoformat() if enabled else None,
    })
    return list_agent_permissions(agent_id)


def get_agent_action_decision(agent_id: str, workflow_revision_id: str,
                              action: DesktopAction) -> str | None:
    from app.ai.profiles import get_agent_definition
    definition = get_agent_definition(agent_id)
    if definition is None:
        return None
    conn = memory_store.get_connection()
    try:
        row = conn.execute("""SELECT decision FROM agent_desktop_permissions
            WHERE agent_id=? AND agent_revision=? AND workflow_revision_id=? AND action_sha256=?""",
            (agent_id, definition.revision, workflow_revision_id, desktop_action_sha256(action))).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def get_agent_action_grant_id(agent_id: str, workflow_revision_id: str,
                              action: DesktopAction) -> str | None:
    from app.ai.profiles import get_agent_definition
    definition = get_agent_definition(agent_id)
    if definition is None:
        return None
    conn = memory_store.get_connection()
    try:
        row = conn.execute("""SELECT grant_id FROM agent_desktop_permissions
            WHERE agent_id=? AND agent_revision=? AND workflow_revision_id=? AND action_sha256=?
              AND decision='allowed'""",
            (agent_id, definition.revision, workflow_revision_id, desktop_action_sha256(action))).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def set_agent_permission(agent_id: str, action_sha256: str, decision: str,
                         expected_revision: int | None = None) -> dict:
    if decision not in {"allowed", "denied", "not_configured"}:
        raise ValueError("Permission decision must be allowed, denied, or not_configured")
    definition, actions = _agent_and_actions(agent_id)
    agent_revision = definition["revision"]
    if expected_revision is not None and expected_revision != agent_revision:
        raise ValueError("Agent changed; reload its permissions before deciding")
    workflow_revision_id = definition.get("source_workflow_revision_id")
    action = next((item for item in actions if desktop_action_sha256(item) == action_sha256), None)
    if action is None:
        raise ValueError("Permission is not part of this agent's published workflow")
    conn = memory_store.get_connection()
    try:
        row = conn.execute("""SELECT grant_id FROM agent_desktop_permissions
            WHERE agent_id=? AND agent_revision=? AND workflow_revision_id=? AND action_sha256=?""",
            (agent_id, agent_revision, workflow_revision_id, action_sha256)).fetchone()
    finally:
        conn.close()
    old_grant = row[0] if row else None
    new_grant = None
    if decision == "allowed":
        if old_grant:
            from app.desktop.grants import authorize_persisted_desktop_action
            try:
                authorize_persisted_desktop_action(workflow_revision_id, action, old_grant)
                new_grant = old_grant
            except ValueError:
                pass
        if new_grant is None:
            owner = get_or_create_local_identity("PCOS Desktop Owner")
            grant = DesktopGrant(
                workflow_revision_id=workflow_revision_id, approved_by=owner.id,
                capabilities=[required_capability(action)], allowed_applications=["firefox"],
                action_sha256=action_sha256, expires_at=None, access_mode="scoped",
                grant_kind="agent_permission")
            save_desktop_grant(grant)
            new_grant = grant.id
    elif old_grant:
        revoke_desktop_grant(old_grant)

    updated_at = datetime.now(timezone.utc).isoformat()
    conn = memory_store.get_connection()
    try:
        conn.execute("""INSERT INTO agent_desktop_permissions
            (agent_id, agent_revision, workflow_revision_id, action_sha256, action_json,
             decision, grant_id, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(agent_id, agent_revision, workflow_revision_id, action_sha256)
            DO UPDATE SET action_json=excluded.action_json, decision=excluded.decision,
              grant_id=excluded.grant_id, updated_at=excluded.updated_at""",
            (agent_id, agent_revision, workflow_revision_id, action_sha256,
             action.model_dump_json(), decision, new_grant, updated_at))
        conn.commit()
    finally:
        conn.close()
    from app.workflows.ledger import append_event
    append_event("agent_permission", agent_id, "owner", "decision", {
        "operation": decision, "agent_revision": agent_revision,
        "workflow_revision_id": workflow_revision_id,
        "action_sha256": action_sha256,
    })
    return list_agent_permissions(agent_id)


def record_agent_permission_use(agent_id: str, workflow_revision_id: str,
                                action: DesktopAction) -> None:
    from app.ai.profiles import get_agent_definition
    definition = get_agent_definition(agent_id)
    if definition is None:
        return
    conn = memory_store.get_connection()
    try:
        stamp = datetime.now(timezone.utc).isoformat()
        digest = desktop_action_sha256(action)
        conn.execute("""INSERT INTO agent_desktop_permissions
            (agent_id, agent_revision, workflow_revision_id, action_sha256, action_json,
             decision, grant_id, use_count, last_used_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'not_configured', NULL, 1, ?, ?)
            ON CONFLICT(agent_id, agent_revision, workflow_revision_id, action_sha256)
            DO UPDATE SET use_count=agent_desktop_permissions.use_count+1,
              last_used_at=excluded.last_used_at""",
            (agent_id, definition.revision, workflow_revision_id, digest,
             action.model_dump_json(), stamp, stamp))
        conn.commit()
    finally:
        conn.close()
    from app.workflows.ledger import append_event
    append_event("agent_permission", agent_id, "agent", "message", {
        "operation": "action_used", "agent_revision": definition.revision,
        "workflow_revision_id": workflow_revision_id,
        "action_sha256": desktop_action_sha256(action),
    })


def persist_agent_approval_decision(agent_id: str | None, workflow_revision_id: str,
                                    action: DesktopAction, decision: str) -> None:
    """Remember an in-run owner decision for later runs of that same agent revision."""
    if not agent_id:
        return
    from app.ai.profiles import get_agent_definition
    definition = get_agent_definition(agent_id)
    if (definition is None or definition.source_workflow_revision_id != workflow_revision_id
            or "desktop_control" not in definition.allowed_tools):
        return
    set_agent_permission(agent_id, desktop_action_sha256(action),
                         "allowed" if decision == "approved" else "denied",
                         definition.revision)
