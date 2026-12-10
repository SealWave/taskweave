"""User-selected model profiles and agent definitions; never stores key values."""

import ipaddress
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Literal
from urllib.parse import urlsplit

from openai import OpenAI
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db import memory_store
from app.ai.structured_output import validate_output_schema


_CLOUD_ENDPOINTS = {
    "openai": "https://api.openai.com/v1",
    "deepseek": "https://api.deepseek.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
}
GEMINI_FREE_MODELS = {"gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"}
_CREDENTIAL_ENV = re.compile(r"(?:PCOS_MODEL_[A-Z0-9_]+|OPENAI_API_KEY|DEEPSEEK_API_KEY|GEMINI_API_KEY)\Z")
_HOSTNAME = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+\Z")


class ModelProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str = Field(min_length=1, max_length=100)
    provider: Literal["lm_studio", "ollama", "openai", "deepseek", "gemini", "custom"]
    base_url: str
    model: str = Field(min_length=1, max_length=200)
    credential_env: str | None = None
    context_length: int | None = Field(default=None, ge=128, le=2_000_000)
    revision: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def validate_endpoint(self):
        parsed = urlsplit(self.base_url)
        try:
            port = parsed.port
        except ValueError as exc:
            raise ValueError("Model endpoint has an invalid port") from exc
        if parsed.username or parsed.password or parsed.query or parsed.fragment or not parsed.hostname:
            raise ValueError("Model endpoint contains unsupported URL parts")
        if self.provider == "gemini":
            if self.base_url != _CLOUD_ENDPOINTS["gemini"]:
                raise ValueError("Gemini model endpoint must use the official OpenAI-compatible URL")
        elif not self.base_url.endswith("/v1"):
            raise ValueError("Model endpoint must end in /v1")
        if self.provider in _CLOUD_ENDPOINTS and self.base_url != _CLOUD_ENDPOINTS[self.provider]:
            raise ValueError("Built-in cloud provider URL cannot be changed")
        if parsed.scheme == "http":
            if parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
                raise ValueError("HTTP model endpoint must be loopback")
            if port is None:
                raise ValueError("Local model endpoint requires an explicit port")
            if self.provider in _CLOUD_ENDPOINTS:
                raise ValueError("Cloud model endpoint must use HTTPS")
        elif parsed.scheme == "https":
            if self.provider in {"lm_studio", "ollama"}:
                raise ValueError("Local model provider must use loopback HTTP")
            if not _HOSTNAME.fullmatch(parsed.hostname):
                raise ValueError("Remote model endpoint needs a public hostname")
            if parsed.hostname.endswith((".local", ".localhost", ".internal", ".test", ".invalid")):
                raise ValueError("Remote model endpoint needs a public hostname")
            try:
                ipaddress.ip_address(parsed.hostname)
            except ValueError:
                pass
            else:
                raise ValueError("Remote model endpoint cannot be an IP address")
        else:
            raise ValueError("Model endpoint must use HTTP or HTTPS")
        if self.credential_env and not _CREDENTIAL_ENV.fullmatch(self.credential_env):
            raise ValueError("Credential environment variable is not allowed")
        expected_env = {"openai": "OPENAI_API_KEY", "deepseek": "DEEPSEEK_API_KEY",
                        "gemini": "GEMINI_API_KEY"}
        if self.provider in expected_env and self.credential_env != expected_env[self.provider]:
            raise ValueError("Cloud provider credential environment variable does not match provider")
        if self.provider == "custom" and self.credential_env and not self.credential_env.startswith("PCOS_MODEL_"):
            raise ValueError("Custom model credentials must use PCOS_MODEL_ variables")
        if self.provider in _CLOUD_ENDPOINTS and not self.credential_env:
            raise ValueError("Cloud model profile requires credential_env")
        if self.provider == "gemini" and self.model not in GEMINI_FREE_MODELS:
            raise ValueError("Gemini profiles are limited to the supported free-tier models")
        return self


class AgentDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str = Field(min_length=1, max_length=100)
    system_prompt: str = Field(min_length=1, max_length=20000)
    model_profile_id: str
    allowed_tools: list[str] = Field(default_factory=list, max_length=32)
    max_iterations: int = Field(default=10, ge=1, le=100)
    max_model_calls: int = Field(default=20, ge=1, le=100)
    max_duration_seconds: float = Field(default=120, gt=0, le=3600)
    temperature: float = Field(default=0.1, ge=0.0, le=2.0)
    output_schema: dict[str, Any] | None = None
    source_pipeline_id: str | None = None
    source_task_node_id: str | None = None
    source_workflow_revision_id: str | None = None
    source_conversation_id: str | None = None
    source_plan_id: str | None = None
    revision: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def unique_tools(self):
        if len(self.allowed_tools) != len(set(self.allowed_tools)):
            raise ValueError("Allowed tools must be unique")
        validate_output_schema(self.output_schema)
        return self


def init_ai_tables() -> None:
    conn = memory_store.get_connection()
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS model_profiles (
            id TEXT PRIMARY KEY, profile_json TEXT NOT NULL
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS agent_definitions (
            id TEXT PRIMARY KEY, definition_json TEXT NOT NULL
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS model_profile_revisions (
            profile_id TEXT NOT NULL, revision INTEGER NOT NULL, profile_json TEXT NOT NULL,
            created_at TEXT NOT NULL, PRIMARY KEY (profile_id, revision)
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS agent_definition_revisions (
            agent_id TEXT NOT NULL, revision INTEGER NOT NULL, definition_json TEXT NOT NULL,
            created_at TEXT NOT NULL, PRIMARY KEY (agent_id, revision)
        )""")
        conn.commit()
    finally:
        conn.close()
    # Keep direct test/tool callers that initialize only AI tables compatible
    # with the durable saved-agent runner.
    from app.ai.runs import init_agent_run_tables
    init_agent_run_tables()


def save_model_profile(profile: ModelProfile) -> ModelProfile:
    conn = memory_store.get_connection()
    try:
        row = conn.execute("SELECT profile_json FROM model_profiles WHERE id = ?", (profile.id,)).fetchone()
        current = ModelProfile.model_validate_json(row[0]) if row else None
        next_revision = (current.revision + 1) if current else 1
        saved = profile.model_copy(update={"revision": next_revision})
        created_at = datetime.now(timezone.utc).isoformat()
        conn.execute("INSERT OR REPLACE INTO model_profiles (id, profile_json) VALUES (?, ?)",
                     (saved.id, saved.model_dump_json()))
        conn.execute("""INSERT INTO model_profile_revisions
            (profile_id, revision, profile_json, created_at) VALUES (?, ?, ?, ?)""",
                     (saved.id, saved.revision, saved.model_dump_json(), created_at))
        conn.commit()
    finally:
        conn.close()
    return saved


def get_model_profile(profile_id: str) -> ModelProfile | None:
    conn = memory_store.get_connection()
    try:
        row = conn.execute("SELECT profile_json FROM model_profiles WHERE id = ?", (profile_id,)).fetchone()
    finally:
        conn.close()
    return ModelProfile.model_validate_json(row[0]) if row else None


def list_model_profiles() -> list[ModelProfile]:
    conn = memory_store.get_connection()
    try:
        rows = conn.execute("SELECT profile_json FROM model_profiles ORDER BY id").fetchall()
    finally:
        conn.close()
    return [ModelProfile.model_validate_json(row[0]) for row in rows]


def save_agent_definition(definition: AgentDefinition) -> AgentDefinition:
    if get_model_profile(definition.model_profile_id) is None:
        raise ValueError("Model profile not found")
    if "desktop_control" in definition.allowed_tools and (
            not definition.source_pipeline_id or not definition.source_workflow_revision_id):
        raise ValueError("Desktop agents must be bound to a source pipeline and its published typed workflow")
    if definition.source_pipeline_id:
        from app.db.pipeline_store import get_pipeline_by_id
        source_pipeline = get_pipeline_by_id(definition.source_pipeline_id)
        if source_pipeline is None:
            raise ValueError("Source pipeline not found")
        if definition.source_task_node_id and not any(
                task.id == definition.source_task_node_id for task in source_pipeline.subtasks):
            raise ValueError("Source task is not part of the source pipeline")
    elif definition.source_task_node_id:
        raise ValueError("Source task requires a source pipeline")
    if bool(definition.source_conversation_id) != bool(definition.source_plan_id):
        raise ValueError("Source planning conversation and plan must be provided together")
    if definition.source_conversation_id:
        if not definition.source_pipeline_id:
            raise ValueError("Source planning conversation requires a source pipeline")
        from app.db.automation_store import get_automation_plan
        from app.workflows.conversations import get_conversation
        source_conversation = get_conversation(definition.source_conversation_id)
        if (source_conversation is None or source_conversation.get("status") != "completed"
                or source_conversation.get("pipeline_id") != definition.source_pipeline_id
                or source_conversation.get("plan_id") != definition.source_plan_id):
            raise ValueError("Source planning conversation is incomplete or does not match the source plan")
        source_plan = get_automation_plan(definition.source_plan_id)
        if source_plan is None or source_plan.pipeline_id != definition.source_pipeline_id:
            raise ValueError("Source plan does not belong to the source pipeline")
    if definition.source_workflow_revision_id:
        from app.workflows.store import get_draft, get_revision
        revision = get_revision(definition.source_workflow_revision_id)
        if revision is None:
            raise ValueError("Source workflow revision not found")
        draft = get_draft(revision["draft_id"])
        if draft is None or (definition.source_pipeline_id and
                             draft.get("pipeline_id") != definition.source_pipeline_id):
            raise ValueError("Source workflow revision does not belong to the source pipeline")
        workflow_task = (revision.get("document") or {}).get("provenance", {}).get("task_node_id")
        if workflow_task != definition.source_task_node_id:
            raise ValueError("Source task does not match the published workflow revision")
    conn = memory_store.get_connection()
    try:
        row = conn.execute("SELECT definition_json FROM agent_definitions WHERE id = ?", (definition.id,)).fetchone()
        current = AgentDefinition.model_validate_json(row[0]) if row else None
        next_revision = (current.revision + 1) if current else 1
        saved = definition.model_copy(update={"revision": next_revision})
        created_at = datetime.now(timezone.utc).isoformat()
        conn.execute("INSERT OR REPLACE INTO agent_definitions (id, definition_json) VALUES (?, ?)",
                     (saved.id, saved.model_dump_json()))
        conn.execute("""INSERT INTO agent_definition_revisions
            (agent_id, revision, definition_json, created_at) VALUES (?, ?, ?, ?)""",
                     (saved.id, saved.revision, saved.model_dump_json(), created_at))
        conn.commit()
    finally:
        conn.close()
    return saved


def public_profile_snapshot(profile: ModelProfile) -> dict[str, Any]:
    """Expose selected endpoint/model metadata without credential configuration."""
    return {"id": profile.id, "revision": profile.revision, "name": profile.name,
            "provider": profile.provider, "base_url": profile.base_url, "model": profile.model}


def execution_snapshot(definition: AgentDefinition, profile: ModelProfile | None = None) -> dict[str, Any]:
    """Return the non-secret immutable settings that governed an agent invocation."""
    profile = profile or get_model_profile(definition.model_profile_id)
    if profile is None:
        raise ValueError("Model profile not found")
    agent_snapshot = {
        "id": definition.id,
        "revision": definition.revision,
        "name": definition.name,
        "model_profile_id": definition.model_profile_id,
        "max_iterations": definition.max_iterations,
        "max_model_calls": definition.max_model_calls,
        "max_duration_seconds": definition.max_duration_seconds,
        "temperature": definition.temperature,
        "output_schema": definition.output_schema,
        "source_pipeline_id": definition.source_pipeline_id,
        "source_task_node_id": definition.source_task_node_id,
        "source_workflow_revision_id": definition.source_workflow_revision_id,
        "source_conversation_id": definition.source_conversation_id,
        "source_plan_id": definition.source_plan_id,
    }
    if definition.source_pipeline_id:
        from app.db.pipeline_store import get_pipeline_by_id
        source_pipeline = get_pipeline_by_id(definition.source_pipeline_id)
        if source_pipeline is not None:
            # The source database path is intentionally omitted. The stable session
            # identifier links this run back to the OpenAdapt capture record.
            agent_snapshot["source_capture_session_id"] = source_pipeline.session_id or None
    return {
        "agent": agent_snapshot,
        "model_profile": public_profile_snapshot(profile),
    }


def client_for_model_profile(profile: ModelProfile, *, timeout_seconds: float = 120.0,
                             max_retries: int = 0) -> tuple[OpenAI, str]:
    """Build a client from stored metadata without returning credentials."""
    if profile.provider == "gemini" and not profile.context_length:
        raise ValueError("Gemini model input limit is unavailable; refresh model metadata before running")
    key = os.environ.get(profile.credential_env, "") if profile.credential_env else ""
    if profile.credential_env and not key:
        raise ValueError("Model profile credential is not available")
    client = OpenAI(base_url=profile.base_url, api_key=key or "local-model",
                    timeout=timeout_seconds, max_retries=max_retries)
    return client, profile.model


def get_agent_definition(agent_id: str) -> AgentDefinition | None:
    conn = memory_store.get_connection()
    try:
        row = conn.execute("SELECT definition_json FROM agent_definitions WHERE id = ?", (agent_id,)).fetchone()
    finally:
        conn.close()
    return AgentDefinition.model_validate_json(row[0]) if row else None


def list_agent_definitions() -> list[AgentDefinition]:
    conn = memory_store.get_connection()
    try:
        rows = conn.execute("SELECT definition_json FROM agent_definitions ORDER BY id").fetchall()
    finally:
        conn.close()
    return [AgentDefinition.model_validate_json(row[0]) for row in rows]


def client_for_profile(profile_id: str) -> tuple[OpenAI, str]:
    profile = get_model_profile(profile_id)
    if profile is None:
        raise ValueError("Model profile not found")
    return client_for_model_profile(profile)
