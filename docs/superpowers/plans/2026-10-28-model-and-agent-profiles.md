# Model and Agent Profiles Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a user save several model profiles, assign one to each agent, and make a focused single model call through a selected profile.

**Architecture:** New SQLite tables store public profile metadata and agent definitions. Credentials remain environment variable references. The existing global provider remains the default for old agents. `BaseAgent` resolves an explicit profile when one is selected; direct calls use the same resolver and append a user-visible ledger event.

**Tech Stack:** Python 3.11+, FastAPI 0.141.1, Pydantic 2.13.4, SQLite, OpenAI-compatible client, pytest.

## Global Constraints

- Preserve current global LM Studio/provider configuration and old agent behavior.
- Do not persist API key values in SQLite, responses, logs, or conversation events.
- Local HTTP model endpoints must be loopback addresses; remote custom endpoints must use HTTPS.
- All model and agent settings are editable by the user. Live generated-code execution remains blocked.

## File map

- `backend/app/ai/profiles.py`: strict model profile and agent definition types, storage, and client resolver.
- `backend/app/ai/routes.py`: create/list/read/update APIs and direct AI call endpoint.
- `backend/app/agents/base_agent.py`: optional per-agent profile selection.
- `backend/app/db/memory_store.py`: profile table initialization.
- `backend/app/main.py`: include AI router.
- `backend/tests/test_ai_profiles.py`: validation, persistence, routing, and per-agent selection.

### Task 1: Model profiles

**Interfaces:** `ModelProfile` has `id`, `name`, `provider`, `base_url`, `model`, and optional `credential_env`; `save_model_profile(profile)` and `get_model_profile(id)` preserve only these fields; `client_for_profile(id)` returns `(client, model)`.

- [ ] Write a test that saves two profiles, reads both, rejects a non-loopback `http://` URL, and proves no key value is stored.
- [ ] Run `../.venv/bin/python -m pytest tests/test_ai_profiles.py -q` from `backend`; expect failure.
- [ ] Implement strict profile validation and parameterized SQLite persistence in `backend/app/ai/profiles.py`. A local endpoint uses `http://127.0.0.1:<port>/v1`; remote uses `https://<public-host>/v1`. Resolve `credential_env` only when constructing the client.
- [ ] Run the focused tests; expect pass.

### Task 2: Agent definitions and explicit model selection

**Interfaces:** `AgentDefinition` has `id`, `name`, `system_prompt`, `model_profile_id`, `allowed_tools`, `max_iterations`, and `temperature`. `BaseAgent(..., model_profile_id=None)` uses the selected profile when present and the legacy global client otherwise.

- [ ] Test that two agents select two different model names and that an unknown profile fails before a model call.
- [ ] Run the focused test; expect failure.
- [ ] Add agent definition storage and `BaseAgent` profile resolution. Keep all existing `BaseAgent` constructor calls valid.
- [ ] Run existing agent tests plus focused tests; expect pass.

### Task 3: User APIs and direct calls

**Interfaces:** `POST/GET /api/model_profiles`, `GET/PUT /api/model_profiles/{id}`, `POST/GET /api/agent_definitions`, and `POST /api/ai/calls`. A direct call returns text, profile ID, model, and an event ID; it records no credential material.

- [ ] Test CRUD HTTP status and a mocked direct call that writes an ordered ledger event without a key.
- [ ] Run focused route tests; expect 404 before implementation.
- [ ] Add typed FastAPI bodies in `backend/app/ai/routes.py`, include the router in `main.py`, and initialize tables from `init_db()`.
- [ ] Run `../.venv/bin/python -m pytest tests -q` from `backend`; expect all pass.

### Task 4: Bounded agent team handoffs

**Interfaces:** `run_agent_team(agent_ids: list[str], prompt: str) -> dict` runs two to four saved agents in order. Each agent receives the original request plus the previous agent's structured result. The returned `run_id` identifies ordered conversation events. No team agent may request tools until a broker and grants exist.

- [ ] Test two agents with different model profiles, the handoff input reaching the second model, ordered events, and rejection of unknown or tool-enabled agents.
- [ ] Run `../.venv/bin/python -m pytest tests/test_agent_team.py -q` from `backend`; expect failure.
- [ ] Implement the bounded coordinator in `backend/app/ai/team.py` and expose `POST /api/agent_teams/run` in `backend/app/ai/routes.py`. Cap the team at four agents and each agent at five model iterations. Stop on the first failure and record an error event.
- [ ] Run focused tests and the backend suite; expect all pass.

## Self-review

This plan covers model and agent selection plus bounded multi-agent delegation. Browser execution remains a separate stage C plan and does not inherit access to credentials or tools from model profiles.

## Progress on 2026-10-28

Model profiles, agent definitions, selected-model `BaseAgent` runs, direct model calls, per-role model routing in the existing planner, and bounded team handoffs are implemented. The execution runtime remains open. Existing shared files contain user changes, so new integration edits remain in the working tree rather than being committed together with unrelated changes.
