"""Immutable capability draft history, separate from AI-authored plans and bot code."""

import uuid

from app.db.memory_store import get_connection
from app.db.automation_store import get_automation_plan
from app.policy.manifest import CapabilityManifest, step_digest


def init_manifest_tables() -> None:
    conn = get_connection()
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS capability_manifest_drafts (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            id TEXT NOT NULL UNIQUE,
            plan_id TEXT NOT NULL,
            step_id TEXT NOT NULL,
            schema_version INTEGER NOT NULL,
            step_sha256 TEXT NOT NULL,
            created_at TEXT NOT NULL,
            manifest_json TEXT NOT NULL
        )""")
        conn.execute("""CREATE INDEX IF NOT EXISTS capability_manifest_drafts_by_step
            ON capability_manifest_drafts(plan_id, step_id, seq)""")
        conn.commit()
    finally:
        conn.close()


def save_manifest_draft(raw: dict) -> str:
    """Save a validated draft. This internal function does not attest reviewer identity."""
    manifest = CapabilityManifest.model_validate(raw)
    plan = get_automation_plan(manifest.plan_id)
    if plan is None:
        raise ValueError("Plan does not exist")
    step = next((item for item in plan.steps if item.id == manifest.step_id), None)
    if step is None or sum(item.id == manifest.step_id for item in plan.steps) != 1:
        raise ValueError("Step does not exist uniquely in plan")
    if manifest.step_sha256 != step_digest(step):
        raise ValueError("Manifest does not match the current plan step")

    draft_id = str(uuid.uuid4())
    conn = get_connection()
    try:
        conn.execute("""INSERT INTO capability_manifest_drafts
            (id, plan_id, step_id, schema_version, step_sha256, created_at, manifest_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (draft_id, manifest.plan_id, manifest.step_id, manifest.schema_version,
             manifest.step_sha256, manifest.provenance.created_at.isoformat(),
             manifest.model_dump_json()),
        )
        conn.commit()
    finally:
        conn.close()
    return draft_id


def latest_manifest_drafts(plan_id: str) -> dict[str, dict]:
    conn = get_connection()
    try:
        rows = conn.execute("""SELECT id, step_id, manifest_json FROM capability_manifest_drafts
            WHERE plan_id = ? ORDER BY rowid DESC""", (plan_id,)).fetchall()
    finally:
        conn.close()
    latest = {}
    for draft_id, step_id, raw in rows:
        if step_id not in latest:
            latest[step_id] = {"id": draft_id, "manifest": CapabilityManifest.model_validate_json(raw)}
    return latest
