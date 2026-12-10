# Workflow Contract and Provenance Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Persist validated, editable workflow drafts and immutable published revisions with an ordered conversation ledger.

**Architecture:** Pydantic validates versioned workflow documents independently of legacy plans. SQLite stores draft and published JSON plus append-only ledger events. Thin FastAPI routes expose validation, revision creation, and trace reads. No draft or legacy plan can reach live execution through this work.

**Tech Stack:** Python 3.11+, FastAPI 0.141.1, Pydantic 2.13.4, SQLite, pytest.

## Global Constraints

- Preserve current `Pipeline` and `AutomationPlan` rows and user SQLite data.
- Live generated-code execution stays blocked.
- Treat AI output and capability claims as untrusted.
- Do not expose API keys or hidden model reasoning in traces.
- Existing simulation remains available.

## File map

- `backend/app/workflows/schema.py`: strict workflow step and document schema, dependency and reference validation.
- `backend/app/workflows/store.py`: draft/revision persistence and optimistic draft updates.
- `backend/app/workflows/ledger.py`: ordered append-only conversation events.
- `backend/app/workflows/routes.py`: HTTP boundary and error mapping.
- `backend/app/db/memory_store.py`: initialize the new tables through the store modules.
- `backend/app/main.py`: include the workflow router.
- `backend/tests/test_workflow_contract.py`: schema, persistence, and route checks.
- `backend/tests/test_conversation_ledger.py`: ordering and provenance checks.

### Task 1: Versioned workflow schema

**Files:** Create `backend/app/workflows/schema.py`; test `backend/tests/test_workflow_contract.py`.

**Interfaces:** `WorkflowDocument.model_validate(raw)` returns a strict document; `validate_graph(document)` raises `ValueError` for missing dependencies, duplicate IDs, and cycles.

- [ ] **Step 1: Write a failing test**

```python
def test_cycle_is_rejected():
    from app.workflows.schema import WorkflowDocument, validate_graph
    doc = WorkflowDocument.model_validate({"schema_version": 1, "name": "cycle", "steps": [
        {"id": "a", "kind": "ai_call", "depends_on": ["b"], "prompt": "a"},
        {"id": "b", "kind": "ai_call", "depends_on": ["a"], "prompt": "b"},
    ]})
    with pytest.raises(ValueError, match="cycle"):
        validate_graph(doc)
```

- [ ] **Step 2: Run `../.venv/bin/python -m pytest tests/test_workflow_contract.py::test_cycle_is_rejected -q` from `backend`; expect failure before implementation.**
- [ ] **Step 3: Implement `WorkflowDocument`, discriminated step kinds, strict fields, and DFS graph validation in `schema.py`; reject unknown kinds, missing IDs, and cycles.**
- [ ] **Step 4: Run the test plus schema edge tests; expect all pass.**
- [ ] **Step 5: Commit only task files with `git add backend/app/workflows/schema.py backend/tests/test_workflow_contract.py && git commit -m 'feat: validate versioned workflow definitions'`.**

### Task 2: Draft and immutable revision store

**Files:** Create `backend/app/workflows/store.py`; modify `backend/app/db/memory_store.py`; extend `backend/tests/test_workflow_contract.py`.

**Interfaces:** `create_draft(document: WorkflowDocument, pipeline_id: str | None) -> dict`; `update_draft(draft_id: str, document: WorkflowDocument, expected_version: int) -> dict`; `publish_draft(draft_id: str, expected_version: int) -> dict`; `get_draft(draft_id: str) -> dict | None`; `get_revision(revision_id: str) -> dict | None`.

- [ ] **Step 1: Test that updating with a stale version raises `ValueError` and that changing a draft after publishing does not change the published revision.**

```python
created = create_draft(document, None)
published = publish_draft(created["id"], created["version"])
updated = update_draft(created["id"], changed_document, created["version"])
assert get_revision(published["id"])["document"] == document.model_dump(mode="json")
with pytest.raises(ValueError, match="version"):
    update_draft(created["id"], changed_document, created["version"])
```

- [ ] **Step 2: Run the focused test; expect missing store functions.**
- [ ] **Step 3: Create tables `workflow_drafts` and `workflow_revisions`; use parameterized SQL and transactionally compare draft versions. Serialize with `model_dump_json()` and parse with `WorkflowDocument.model_validate_json()`.**
- [ ] **Step 4: Run focused tests; expect immutable revision and stale-update checks to pass.**
- [ ] **Step 5: Commit only task files with `git add backend/app/workflows/store.py backend/app/db/memory_store.py backend/tests/test_workflow_contract.py && git commit -m 'feat: persist workflow drafts and revisions'`.**

### Task 3: Ordered conversation ledger

**Files:** Create `backend/app/workflows/ledger.py`; modify `backend/app/db/memory_store.py`; test `backend/tests/test_conversation_ledger.py`.

**Interfaces:** `append_event(subject_type: str, subject_id: str, actor: str, event_type: str, payload: dict) -> dict`; `list_events(subject_type: str, subject_id: str) -> list[dict]`.

- [ ] **Step 1: Test two agent events and one user correction return in insertion order with sequence IDs and that payloads containing `api_key` are rejected.**

```python
append_event("pipeline", "p1", "inference", "message", {"text": "draft"})
append_event("pipeline", "p1", "user", "correction", {"text": "approved edit"})
events = list_events("pipeline", "p1")
assert [item["actor"] for item in events] == ["inference", "user"]
assert events[0]["seq"] < events[1]["seq"]
```

- [ ] **Step 2: Run focused test; expect missing ledger module.**
- [ ] **Step 3: Create append-only `conversation_events` with integer sequence, UTC timestamp, subject index, actor, type, JSON payload. Reject credential-shaped keys recursively before persistence.**
- [ ] **Step 4: Run focused tests; expect ordered results and secret rejection.**
- [ ] **Step 5: Commit only task files with `git add backend/app/workflows/ledger.py backend/app/db/memory_store.py backend/tests/test_conversation_ledger.py && git commit -m 'feat: persist agent conversation events'`.**

### Task 4: HTTP contract

**Files:** Create `backend/app/workflows/routes.py`; modify `backend/app/main.py`; extend `backend/tests/test_workflow_contract.py` and `backend/tests/test_conversation_ledger.py`.

**Interfaces:** `POST /api/workflows/drafts`, `GET /api/workflows/drafts/{id}`, `PUT /api/workflows/drafts/{id}`, `POST /api/workflows/drafts/{id}/publish`, `GET /api/workflows/revisions/{id}`, `GET /api/conversations/{subject_type}/{subject_id}`.

- [ ] **Step 1: Test valid create/edit/publish/read through `TestClient`, a cycle returning 422, and a stale update returning 409.**
- [ ] **Step 2: Run focused tests; expect route 404.**
- [ ] **Step 3: Add a router with Pydantic request bodies. Map invalid graph to 422, missing ID to 404, stale draft to 409. Include it from `main.py`.**
- [ ] **Step 4: Run backend suite; expect current tests and the new contract tests to pass.**
- [ ] **Step 5: Commit only task files with `git add backend/app/workflows/routes.py backend/app/main.py backend/tests/test_workflow_contract.py backend/tests/test_conversation_ledger.py && git commit -m 'feat: expose workflow and conversation APIs'`.**

### Task 5: Connect inference and orchestration to the ledger

**Files:** Modify `backend/app/ai/pipeline_annotator.py`, `backend/app/executor/orchestrator.py`, and `backend/app/agents/base_agent.py`; test `backend/tests/test_pipeline_conversation.py`.

**Interfaces:** Existing annotation and orchestration callers keep their signatures. Each actual model exchange appends an ordered, user-visible event under the pipeline or plan subject. The stored event names the agent, model profile, input summary, output, and failure state. Captured text values and credentials are redacted before persistence.

- [ ] **Step 1: Test two subtask annotations followed by a pipeline annotation produce three ordered agent messages, and that typed capture values do not appear in `list_events("pipeline", pipeline.id)`.**
- [ ] **Step 2: Run `../.venv/bin/python -m pytest tests/test_pipeline_conversation.py -q` from `backend`; expect failure before integration.**
- [ ] **Step 3: Add a shared redaction helper and append messages at the existing model call boundaries. Record explicit errors and keep the current fallback when the model is unavailable.**
- [ ] **Step 4: Run focused tests and `../.venv/bin/python -m pytest tests -q`; expect all pass.**
- [ ] **Step 5: Commit only task files with `git add backend/app/ai/pipeline_annotator.py backend/app/executor/orchestrator.py backend/app/agents/base_agent.py backend/tests/test_pipeline_conversation.py && git commit -m 'feat: expose inference agent exchanges'`.**

## Self-review

This plan covers stage A of `2026-10-28-runtime-foundation-design.md`. Stages B through E require separate plans after this contract is exercised. The code paths here never unlock the existing live routes. Tests prove the exact draft, revision, and ledger contracts; later execution work must add capability and verification tests before enabling effects.

## Progress on 2026-10-28

Tasks 1 through 4 have working implementations and focused tests. Pipeline annotation now records ordered redacted inference exchanges, covering part of Task 5. The backend suite passed with 99 tests. Orchestrator handoffs and full agent transcript integration remain open. The code changes in `main.py` and `memory_store.py` overlap existing user changes, so those task files were left uncommitted rather than staging unrelated edits.
