# PCOS Pipeline Ingestion & Agent Orchestration — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a working pipeline ingestion system that converts raw OpenAdapt recordings into structured Pipeline objects, and an agent orchestration layer that turns those pipelines into AI-planned automation plans with generated bot scripts.

**Architecture:** Sub-System 1 (Pipeline Ingestion) reads OpenAdapt SQLite DBs → normalizes events → segments into subtasks → annotates with local LLM → stores as Pipeline in SQLite. Sub-System 2 (Agent Orchestration) reads Pipelines → Pipeline Reader Agent decomposes tasks → Bot Planner Agent maps to steps → Bot Builder Agent generates scripts → stores AutomationPlan.

**Tech Stack:** Python 3.11+, FastAPI, SQLite, OpenAI SDK (pointed at LM Studio :1234), pytest

## Global Constraints

- All LLM calls use `http://127.0.0.1:1234/v1` (LM Studio) — never cloud endpoints
- No new pip dependencies beyond what's already in the project venv unless explicitly noted
- All new files live under `backend/app/`; test files live under `backend/tests/`
- Privacy filter (`should_exclude_event`) must be applied before any event data is stored or processed
- Bot scripts must always implement `run(context: dict) -> dict` — never raise unhandled exceptions
- Pipeline status may only advance: `raw → segmented → inferred → ready` — never backward

---

## File Map

### New Files (already scaffolded — need tests + integration verified)
| File | Responsibility |
|---|---|
| `app/models/pipeline.py` | `PipelineStep`, `PipelineSubtask`, `Pipeline` dataclasses + serialization |
| `app/models/task_tree.py` | `TaskNode`, `TaskTree`, `BotSpec`, `PlanStep`, `AutomationPlan` dataclasses |
| `app/collectors/event_loader.py` | Multi-session OpenAdapt DB loader |
| `app/processing/step_annotator.py` | Raw events → PipelineSteps (keystroke coalescing) |
| `app/processing/subtask_grouper.py` | PipelineSteps → PipelineSubtasks (heuristic grouping) |
| `app/processing/pipeline_ingestion.py` | Top-level ingestion orchestrator |
| `app/ai/pipeline_annotator.py` | LLM annotation for subtasks + full pipeline |
| `app/db/pipeline_store.py` | CRUD for pipelines + processed_sessions tables |
| `app/db/automation_store.py` | CRUD for automation_plans, agent_runs, bot_tools |
| `app/agents/base_agent.py` | ReAct loop base class |
| `app/agents/pipeline_reader.py` | Pipeline Reader Agent |
| `app/agents/bot_planner.py` | Bot Planner Agent |
| `app/agents/bot_builder.py` | Bot Builder Agent (write + review) |
| `app/executor/orchestrator.py` | Full orchestration coordinator |

### Modified Files
| File | Change |
|---|---|
| `app/main.py` | Added pipeline + orchestration API endpoints, background poller |
| `app/db/memory_store.py` | `init_db()` now calls `init_pipeline_tables()` + `init_automation_tables()` |

---

## Task 1: Pipeline Data Models + DB Tables

**Files:**
- Verify: `app/models/pipeline.py`
- Verify: `app/models/task_tree.py`
- Verify: `app/db/pipeline_store.py`
- Verify: `app/db/automation_store.py`
- Create: `tests/test_models.py`
- Create: `tests/test_db_stores.py`

**Interfaces:**
- Produces: `Pipeline`, `PipelineSubtask`, `PipelineStep` — used by Tasks 2, 3, 4
- Produces: `AutomationPlan`, `PlanStep`, `TaskTree`, `TaskNode` — used by Tasks 5, 6, 7
- Produces: `init_pipeline_tables()`, `init_automation_tables()` — called at startup
- Produces: `save_pipeline(p)`, `get_pipeline_by_id(id)`, `list_pipelines()` — used by Task 4
- Produces: `save_automation_plan(p)`, `get_automation_plan(id)`, `register_bot_tool(...)` — used by Task 7

- [ ] **Step 1: Create test file for models**

```bash
mkdir -p /home/jaasiel/Documents/Agents/pcos/backend/tests
touch /home/jaasiel/Documents/Agents/pcos/backend/tests/__init__.py
```

- [ ] **Step 2: Write model round-trip tests**

Create `backend/tests/test_models.py`:
```python
import pytest
from app.models.pipeline import PipelineStep, PipelineSubtask, Pipeline
from app.models.task_tree import TaskNode, TaskTree, PlanStep, AutomationPlan, BotSpec

def test_pipeline_step_roundtrip():
    step = PipelineStep(timestamp=1234.5, action_type="click", target="Chrome @ (100,200)", value=None)
    d = step.to_dict()
    restored = PipelineStep.from_dict(d)
    assert restored.timestamp == step.timestamp
    assert restored.action_type == step.action_type
    assert restored.target == step.target

def test_pipeline_subtask_roundtrip():
    step = PipelineStep(timestamp=1.0, action_type="type", target="LinkedIn", value="Hello world")
    st = PipelineSubtask(name="Write post", description="User typed post content", steps=[step])
    d = st.to_dict()
    restored = PipelineSubtask.from_dict(d)
    assert restored.name == st.name
    assert len(restored.steps) == 1
    assert restored.steps[0].value == "Hello world"

def test_pipeline_roundtrip():
    step = PipelineStep(timestamp=1.0, action_type="click", target="LinkedIn")
    st = PipelineSubtask(name="Navigate", steps=[step])
    p = Pipeline(
        session_id="test/session",
        source_db_path="/tmp/test.db",
        created_at="2026-01-01T00:00:00",
        main_task="Post on LinkedIn",
        main_intent="User wants to post content",
        confidence=0.9,
        subtasks=[st],
        raw_event_count=5,
        duration_s=120.0,
        status="ready",
    )
    d = p.to_dict()
    restored = Pipeline.from_dict(d)
    assert restored.main_task == p.main_task
    assert restored.confidence == p.confidence
    assert len(restored.subtasks) == 1
    assert len(restored.subtasks[0].steps) == 1

def test_confidence_is_float():
    p = Pipeline(confidence=0.75)
    assert isinstance(p.to_dict()["confidence"], float)

def test_automation_plan_roundtrip():
    step = PlanStep(name="click_post", step_type="new_bot", outputs=["url"])
    plan = AutomationPlan(pipeline_id="p1", created_at="2026-01-01T00:00:00", steps=[step])
    d = plan.to_dict()
    restored = AutomationPlan.from_dict(d)
    assert len(restored.steps) == 1
    assert restored.steps[0].name == "click_post"
```

- [ ] **Step 3: Run model tests**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
python -m pytest tests/test_models.py -v
```
Expected: 5 PASS

- [ ] **Step 4: Write DB store tests**

Create `backend/tests/test_db_stores.py`:
```python
import os, tempfile, pytest
os.environ["PCOS_DB_PATH_OVERRIDE"] = ""  # will use temp path set below

from app.models.pipeline import Pipeline, PipelineSubtask, PipelineStep
from app.models.task_tree import AutomationPlan, PlanStep

def _make_ready_pipeline(session_id="s1"):
    step = PipelineStep(timestamp=1.0, action_type="click", target="Test")
    st = PipelineSubtask(name="Test subtask", steps=[step])
    return Pipeline(
        session_id=session_id, source_db_path="/tmp/x.db",
        created_at="2026-01-01T00:00:00", main_task="Test task",
        main_intent="Testing", confidence=0.8,
        subtasks=[st], raw_event_count=1, duration_s=5.0, status="ready"
    )

def test_save_and_retrieve_pipeline(tmp_path, monkeypatch):
    db = str(tmp_path / "test.db")
    monkeypatch.setenv("PCOS_TEST_DB", db)
    # Patch get_connection to use temp db
    import app.db.memory_store as ms
    import sqlite3
    monkeypatch.setattr(ms, "get_connection", lambda: sqlite3.connect(db))
    from app.db.pipeline_store import init_pipeline_tables, save_pipeline, get_pipeline_by_id
    init_pipeline_tables()
    p = _make_ready_pipeline()
    save_pipeline(p)
    loaded = get_pipeline_by_id(p.id)
    assert loaded is not None
    assert loaded.main_task == p.main_task
    assert loaded.status == "ready"

def test_processed_session_idempotency(tmp_path, monkeypatch):
    db = str(tmp_path / "test2.db")
    import app.db.memory_store as ms
    import sqlite3
    monkeypatch.setattr(ms, "get_connection", lambda: sqlite3.connect(db))
    from app.db.pipeline_store import init_pipeline_tables, mark_session_processed, get_processed_session_ids
    init_pipeline_tables()
    mark_session_processed("s1", "/tmp/x.db", "plan-id-1")
    mark_session_processed("s1", "/tmp/x.db", "plan-id-1")  # second call must not fail
    ids = get_processed_session_ids()
    assert "s1" in ids
    assert len([x for x in ids if x == "s1"]) == 1
```

- [ ] **Step 5: Run DB tests**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
python -m pytest tests/test_db_stores.py -v
```
Expected: 2 PASS

- [ ] **Step 6: Commit**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
git add tests/ app/models/ app/db/pipeline_store.py app/db/automation_store.py
git commit -m "feat: pipeline + orchestration data models and DB stores"
```

---

## Task 2: Event Loading & Step Annotation

**Files:**
- Verify: `app/collectors/event_loader.py`
- Verify: `app/processing/step_annotator.py`
- Create: `tests/test_event_loader.py`
- Create: `tests/test_step_annotator.py`

**Interfaces:**
- Consumes: `should_exclude_event(app, title) -> bool` from `app/processing/privacy.py`
- Produces: `load_events_from_db(path) -> list[dict]` — used by `pipeline_ingestion.py`
- Produces: `load_unprocessed_sessions() -> list[dict]` — used by `pipeline_ingestion.py`
- Produces: `annotate_steps(events: list[dict]) -> list[PipelineStep]` — used by `pipeline_ingestion.py`

- [ ] **Step 1: Write step annotator tests**

Create `backend/tests/test_step_annotator.py`:
```python
from app.processing.step_annotator import annotate_steps
from app.models.pipeline import PipelineStep

def _evt(ts, name, key_char=None, key_name=None, x=None, y=None, window="Chrome"):
    return {"timestamp": ts, "action_name": name, "key_char": key_char,
            "key_name": key_name, "mouse_x": x, "mouse_y": y, "window_title": window, "app_name": "Chrome"}

def test_click_becomes_click_step():
    events = [_evt(1.0, "click", x=100, y=200)]
    steps = annotate_steps(events)
    assert len(steps) == 1
    assert steps[0].action_type == "click"

def test_keystrokes_coalesced_into_type():
    events = [
        _evt(1.0, "type", key_char="H"),
        _evt(1.1, "type", key_char="e"),
        _evt(1.2, "type", key_char="l"),
        _evt(1.3, "type", key_char="l"),
        _evt(1.4, "type", key_char="o"),
    ]
    steps = annotate_steps(events)
    assert len(steps) == 1
    assert steps[0].action_type == "type"
    assert steps[0].value == "Hello"

def test_typing_split_by_window():
    events = [
        _evt(1.0, "type", key_char="A", window="Chrome"),
        _evt(1.1, "type", key_char="B", window="VSCode"),
    ]
    steps = annotate_steps(events)
    assert len(steps) == 2

def test_empty_events_returns_empty():
    assert annotate_steps([]) == []

def test_scroll_action_type():
    events = [_evt(1.0, "scroll", x=300, y=400)]
    steps = annotate_steps(events)
    assert steps[0].action_type == "scroll"

def test_timestamps_preserved():
    events = [_evt(999.5, "click", x=1, y=1)]
    steps = annotate_steps(events)
    assert steps[0].timestamp == 999.5
```

- [ ] **Step 2: Run step annotator tests**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
python -m pytest tests/test_step_annotator.py -v
```
Expected: 6 PASS

- [ ] **Step 3: Write event loader tests (with mock DB)**

Create `backend/tests/test_event_loader.py`:
```python
import sqlite3, os, tempfile, pytest
from app.collectors.event_loader import load_events_from_db, _session_id_from_path

def _make_openadapt_db(path: str):
    """Create a minimal OpenAdapt-like DB for testing."""
    conn = sqlite3.connect(path)
    conn.execute("""CREATE TABLE action_event (
        timestamp REAL, name TEXT, key_char TEXT, key_name TEXT,
        mouse_x INTEGER, mouse_y INTEGER, window_event_timestamp REAL
    )""")
    conn.execute("""CREATE TABLE window_event (
        timestamp REAL, title TEXT
    )""")
    conn.execute("INSERT INTO window_event VALUES (1.0, 'Google Chrome')")
    conn.execute("INSERT INTO action_event VALUES (1.0, 'click', NULL, NULL, 100, 200, 1.0)")
    conn.execute("INSERT INTO action_event VALUES (1.5, 'type', 'H', NULL, NULL, NULL, 1.0)")
    conn.execute("INSERT INTO action_event VALUES (1.6, 'type', 'i', NULL, NULL, NULL, 1.0)")
    conn.commit()
    conn.close()

def test_load_events_returns_list(tmp_path):
    db = str(tmp_path / "test.db")
    _make_openadapt_db(db)
    events = load_events_from_db(db, privacy_filter=False)
    assert len(events) == 3

def test_load_events_timestamps_float(tmp_path):
    db = str(tmp_path / "test.db")
    _make_openadapt_db(db)
    events = load_events_from_db(db, privacy_filter=False)
    for e in events:
        assert isinstance(e["timestamp"], float)

def test_session_id_from_path():
    sid = _session_id_from_path("/home/user/.openadapt/captures/session1/recording.db")
    assert "session1" in sid
    assert sid.endswith("recording.db")

def test_missing_db_returns_empty():
    events = load_events_from_db("/nonexistent/path/db.db", privacy_filter=False)
    assert events == []
```

- [ ] **Step 4: Run event loader tests**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
python -m pytest tests/test_event_loader.py -v
```
Expected: 4 PASS

- [ ] **Step 5: Commit**

```bash
git add tests/test_step_annotator.py tests/test_event_loader.py app/collectors/event_loader.py app/processing/step_annotator.py
git commit -m "feat: event loader and step annotator with tests"
```

---

## Task 3: Subtask Grouper

**Files:**
- Verify: `app/processing/subtask_grouper.py`
- Create: `tests/test_subtask_grouper.py`

**Interfaces:**
- Consumes: `PipelineStep` from `app/models/pipeline.py`
- Produces: `group_into_subtasks(steps: list[PipelineStep]) -> list[PipelineSubtask]` — used by `pipeline_ingestion.py`

- [ ] **Step 1: Write subtask grouper tests**

Create `backend/tests/test_subtask_grouper.py`:
```python
from app.processing.subtask_grouper import group_into_subtasks
from app.models.pipeline import PipelineStep

def _step(ts, action="click", target="Chrome @ (0,0)"):
    return PipelineStep(timestamp=ts, action_type=action, target=target)

def test_empty_steps_returns_empty():
    assert group_into_subtasks([]) == []

def test_single_step_creates_one_subtask():
    result = group_into_subtasks([_step(1.0)])
    assert len(result) == 1
    assert len(result[0].steps) == 1

def test_all_steps_accounted_for():
    steps = [_step(float(i)) for i in range(10)]
    subtasks = group_into_subtasks(steps)
    total = sum(len(st.steps) for st in subtasks)
    assert total == 10

def test_idle_gap_creates_new_subtask():
    steps = [
        _step(1.0),
        _step(2.0),
        _step(400.0),  # 398s gap > 30s threshold
        _step(401.0),
    ]
    subtasks = group_into_subtasks(steps)
    assert len(subtasks) >= 2

def test_app_category_switch_creates_new_subtask():
    steps = [
        _step(1.0, target="Google Chrome @ (100,100)"),
        _step(2.0, target="Google Chrome @ (200,200)"),
        _step(3.0, target="Visual Studio Code @ (50,50)"),  # editor vs browser
        _step(4.0, target="Visual Studio Code @ (60,60)"),
    ]
    subtasks = group_into_subtasks(steps)
    assert len(subtasks) >= 2

def test_no_step_dropped_or_duplicated():
    steps = [_step(float(i), target=f"App{i % 3} @ (0,0)") for i in range(20)]
    subtasks = group_into_subtasks(steps)
    all_step_ids = [s.id for st in subtasks for s in st.steps]
    original_ids = [s.id for s in steps]
    assert sorted(all_step_ids) == sorted(original_ids)

def test_subtask_duration_calculated():
    steps = [_step(10.0), _step(20.0), _step(30.0)]
    subtasks = group_into_subtasks(steps)
    assert subtasks[0].estimated_duration_s >= 0
```

- [ ] **Step 2: Run grouper tests**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
python -m pytest tests/test_subtask_grouper.py -v
```
Expected: 7 PASS

- [ ] **Step 3: Commit**

```bash
git add tests/test_subtask_grouper.py app/processing/subtask_grouper.py
git commit -m "feat: subtask grouper with heuristic segmentation"
```

---

## Task 4: Pipeline Ingestion Integration

**Files:**
- Verify: `app/processing/pipeline_ingestion.py`
- Verify: `app/ai/pipeline_annotator.py`
- Create: `tests/test_pipeline_ingestion.py`

**Interfaces:**
- Consumes: `annotate_steps()`, `group_into_subtasks()`, `save_pipeline()`, `mark_session_processed()`
- Produces: `process_all_unprocessed_sessions() -> list[Pipeline]` — called by background poller and `POST /api/pipelines/process`
- Produces: `ingest_session(session_id, db_path, events) -> list[Pipeline]` — directly testable

- [ ] **Step 1: Write ingestion integration tests (LLM mocked)**

Create `backend/tests/test_pipeline_ingestion.py`:
```python
import sqlite3, pytest
from unittest.mock import patch
from app.processing.pipeline_ingestion import ingest_session, _split_by_idle_gaps, _validate_pipeline
from app.models.pipeline import Pipeline, PipelineSubtask, PipelineStep

# Mock LLM annotation so tests don't need LM Studio running
MOCK_SUBTASK = {"name": "Test subtask", "description": "A test action", "is_deterministic": True, "requires_llm": False, "requires_web_agent": False}
MOCK_PIPELINE = {"main_task": "Test task", "main_intent": "Testing the system", "confidence": 0.85}

def _make_events(n=10, gap=0.5):
    return [{"timestamp": float(i) * gap, "action_name": "click", "key_char": None,
             "key_name": None, "mouse_x": i*10, "mouse_y": i*10,
             "window_title": "Chrome", "app_name": "Chrome"} for i in range(n)]

def test_split_by_idle_gaps_no_gap():
    events = _make_events(5, gap=1.0)
    segments = _split_by_idle_gaps(events)
    assert len(segments) == 1
    assert len(segments[0]) == 5

def test_split_by_idle_gaps_with_gap():
    events = _make_events(3, gap=1.0)
    events.append({"timestamp": 500.0, "action_name": "click", "key_char": None,
                   "key_name": None, "mouse_x": 0, "mouse_y": 0,
                   "window_title": "VSCode", "app_name": "VSCode"})
    segments = _split_by_idle_gaps(events)
    assert len(segments) == 2

@patch("app.processing.pipeline_ingestion.fully_annotate_pipeline")
@patch("app.processing.pipeline_ingestion.save_pipeline")
@patch("app.processing.pipeline_ingestion.mark_session_processed")
def test_ingest_session_creates_pipeline(mock_mark, mock_save, mock_annotate, monkeypatch, tmp_path):
    import app.db.memory_store as ms
    import sqlite3 as sq
    db = str(tmp_path / "pcos.db")
    monkeypatch.setattr(ms, "get_connection", lambda: sq.connect(db))
    # Make annotate a no-op that sets status
    def fake_annotate(p):
        p.status = "inferred"
        p.main_task = "Mocked task"
        p.main_intent = "Mocked intent"
        p.confidence = 0.9
        return p
    mock_annotate.side_effect = fake_annotate
    events = _make_events(15)
    pipelines = ingest_session("test/session.db", "/tmp/test.db", events)
    assert len(pipelines) == 1
    assert pipelines[0].main_task == "Mocked task"
    mock_save.assert_called_once()

def test_validate_pipeline_rejects_empty_subtasks():
    p = Pipeline(subtasks=[], confidence=0.5, status="inferred")
    from app.processing.pipeline_ingestion import _validate_pipeline
    assert _validate_pipeline(p) is False

def test_validate_pipeline_rejects_out_of_order_timestamps():
    step1 = PipelineStep(timestamp=10.0, action_type="click", target="Chrome")
    step2 = PipelineStep(timestamp=5.0, action_type="click", target="Chrome")  # earlier than step1
    st = PipelineSubtask(name="test", steps=[step1, step2])
    p = Pipeline(subtasks=[st], confidence=0.8, status="inferred")
    assert _validate_pipeline(p) is False

def test_validate_pipeline_accepts_valid():
    step = PipelineStep(timestamp=1.0, action_type="click", target="Chrome")
    st = PipelineSubtask(name="test", steps=[step])
    p = Pipeline(subtasks=[st], confidence=0.8, status="inferred")
    assert _validate_pipeline(p) is True
```

- [ ] **Step 2: Run ingestion tests**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
python -m pytest tests/test_pipeline_ingestion.py -v
```
Expected: 6 PASS

- [ ] **Step 3: Smoke test the API endpoint (server must be running)**

```bash
# In one terminal: start the server
cd /home/jaasiel/Documents/Agents/pcos/backend
uvicorn app.main:app --reload

# In another terminal:
curl -X POST http://localhost:8000/api/pipelines/process
# Expected: {"status": "success", "pipelines_created": N, "pipeline_ids": [...]}

curl http://localhost:8000/api/pipelines
# Expected: {"pipelines": [...]}
```

- [ ] **Step 4: Commit**

```bash
git add tests/test_pipeline_ingestion.py app/processing/pipeline_ingestion.py app/ai/pipeline_annotator.py
git commit -m "feat: pipeline ingestion integration + validation"
```

---

## Task 5: BaseAgent + Pipeline Reader Agent

**Files:**
- Verify: `app/agents/base_agent.py`
- Verify: `app/agents/pipeline_reader.py`
- Create: `tests/test_base_agent.py`
- Create: `tests/test_pipeline_reader.py`

**Interfaces:**
- Produces: `BaseAgent.run(user_prompt: str) -> dict` — used by all agents
- Produces: `BaseAgent.reasoning_trace: list[dict]` — saved to agent_runs
- Produces: `run_pipeline_reader(pipeline: Pipeline) -> tuple[TaskTree, list]` — used by orchestrator

- [ ] **Step 1: Write BaseAgent tests (LLM mocked)**

Create `backend/tests/test_base_agent.py`:
```python
import pytest
from unittest.mock import patch, MagicMock
from app.agents.base_agent import BaseAgent, Tool, AgentError
import json

def _mock_llm_response(content: dict):
    mock_resp = MagicMock()
    mock_resp.choices[0].message.content = json.dumps(content)
    return mock_resp

@patch("app.agents.base_agent._client")
def test_base_agent_returns_result(mock_client):
    mock_client.chat.completions.create.return_value = _mock_llm_response(
        {"thought": "Done", "result": {"answer": 42}}
    )
    agent = BaseAgent("test", "You are a test agent.")
    result = agent.run("What is 6*7?")
    assert result == {"answer": 42}

@patch("app.agents.base_agent._client")
def test_base_agent_tool_call_then_result(mock_client):
    call_count = 0
    def side_effect(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return _mock_llm_response({"thought": "Need tool", "tool_call": {"name": "add", "args": {"a": 1, "b": 2}}})
        return _mock_llm_response({"thought": "Got 3", "result": {"sum": 3}})
    mock_client.chat.completions.create.side_effect = side_effect

    tool = Tool(name="add", description="adds", execute=lambda args: args["a"] + args["b"])
    agent = BaseAgent("test", "You are a test agent.", tools=[tool])
    result = agent.run("Add 1 and 2")
    assert result == {"sum": 3}
    assert call_count == 2

@patch("app.agents.base_agent._client")
def test_base_agent_raises_on_max_iterations(mock_client):
    # Always return a tool call that loops forever
    mock_client.chat.completions.create.return_value = _mock_llm_response(
        {"thought": "loop", "tool_call": {"name": "unknown", "args": {}}}
    )
    agent = BaseAgent("test", "test", max_iterations=3)
    with pytest.raises(AgentError):
        agent.run("loop forever")

@patch("app.agents.base_agent._client")
def test_reasoning_trace_populated(mock_client):
    mock_client.chat.completions.create.return_value = _mock_llm_response(
        {"thought": "Answer is yes", "result": {"ok": True}}
    )
    agent = BaseAgent("test", "test")
    agent.run("test prompt")
    assert len(agent.reasoning_trace) == 1
    assert agent.reasoning_trace[0]["thought"] == "Answer is yes"
```

- [ ] **Step 2: Run BaseAgent tests**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
python -m pytest tests/test_base_agent.py -v
```
Expected: 4 PASS

- [ ] **Step 3: Write Pipeline Reader Agent tests**

Create `backend/tests/test_pipeline_reader.py`:
```python
import pytest
from unittest.mock import patch
import json
from app.models.pipeline import Pipeline, PipelineSubtask, PipelineStep
from app.models.task_tree import TaskTree

def _make_pipeline():
    step = PipelineStep(id="s1", timestamp=1.0, action_type="click", target="LinkedIn")
    st = PipelineSubtask(id="st1", name="Navigate to LinkedIn", description="Open LinkedIn",
                         steps=[step], is_deterministic=True)
    return Pipeline(id="p1", session_id="test", source_db_path="/tmp/x.db",
                    created_at="2026-01-01", main_task="Post on LinkedIn",
                    main_intent="User wants to create a LinkedIn post", confidence=0.9,
                    subtasks=[st], raw_event_count=1, duration_s=5.0, status="ready")

MOCK_TREE_RESULT = {
    "main_task": "Post on LinkedIn",
    "goal": "Successfully create and publish a LinkedIn post",
    "requires_research": False,
    "nodes": [{
        "id": "st1",
        "name": "navigate_linkedin",
        "description": "Open LinkedIn website",
        "depends_on": [],
        "estimated_type": "web_required",
        "inputs": [],
        "outputs": ["linkedin_url"]
    }]
}

@patch("app.agents.base_agent._client")
def test_pipeline_reader_produces_task_tree(mock_client):
    import json
    mock_client.chat.completions.create.return_value.choices[0].message.content = json.dumps(
        {"thought": "Analyzed pipeline", "result": MOCK_TREE_RESULT}
    )
    from app.agents.pipeline_reader import run_pipeline_reader
    pipeline = _make_pipeline()
    tree, trace = run_pipeline_reader(pipeline)
    assert isinstance(tree, TaskTree)
    assert tree.pipeline_id == "p1"
    assert len(tree.nodes) == 1
    assert tree.nodes[0].name == "navigate_linkedin"

@patch("app.agents.base_agent._client")
def test_pipeline_reader_preserves_subtask_ids(mock_client):
    import json
    mock_client.chat.completions.create.return_value.choices[0].message.content = json.dumps(
        {"thought": "Done", "result": MOCK_TREE_RESULT}
    )
    from app.agents.pipeline_reader import run_pipeline_reader
    pipeline = _make_pipeline()
    tree, _ = run_pipeline_reader(pipeline)
    node_ids = [n.id for n in tree.nodes]
    assert "st1" in node_ids
```

- [ ] **Step 4: Run pipeline reader tests**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
python -m pytest tests/test_pipeline_reader.py -v
```
Expected: 2 PASS

- [ ] **Step 5: Commit**

```bash
git add tests/test_base_agent.py tests/test_pipeline_reader.py app/agents/
git commit -m "feat: BaseAgent ReAct loop and Pipeline Reader Agent"
```

---

## Task 6: Bot Planner + Bot Builder Agents

**Files:**
- Verify: `app/agents/bot_planner.py`
- Verify: `app/agents/bot_builder.py`
- Create: `tests/test_bot_planner.py`
- Create: `tests/test_bot_builder.py`

**Interfaces:**
- Consumes: `TaskTree` from `app/models/task_tree.py`
- Consumes: `get_all_bot_tool_names() -> list[str]` from `app/db/automation_store.py`
- Produces: `run_bot_planner(task_tree: TaskTree) -> tuple[AutomationPlan, list]` — used by orchestrator
- Produces: `build_bot(spec_dict: dict) -> tuple[str, list]` — returns (script, trace), used by orchestrator

- [ ] **Step 1: Write bot planner tests**

Create `backend/tests/test_bot_planner.py`:
```python
import pytest
from unittest.mock import patch
import json
from app.models.task_tree import TaskTree, TaskNode, AutomationPlan

def _make_tree():
    node = TaskNode(id="n1", name="navigate_linkedin", description="Open LinkedIn",
                    depends_on=[], estimated_type="web_required",
                    inputs=[], outputs=["url"])
    return TaskTree(pipeline_id="p1", main_task="Post on LinkedIn",
                    goal="Publish a post", requires_research=False, nodes=[node])

MOCK_PLAN = {
    "steps": [{
        "id": "n1", "name": "navigate_linkedin", "step_type": "web_agent",
        "bot_name": None, "bot_spec": None, "llm_prompt": None,
        "web_action": {"url": "https://linkedin.com", "goal": "Navigate to post editor",
                       "input_keys": [], "output_keys": ["url"]},
        "inputs": {}, "outputs": ["url"], "depends_on": []
    }]
}

@patch("app.agents.bot_planner.get_all_bot_tool_names", return_value=[])
@patch("app.agents.base_agent._client")
def test_bot_planner_produces_plan(mock_client, mock_tools):
    mock_client.chat.completions.create.return_value.choices[0].message.content = json.dumps(
        {"thought": "Planned", "result": MOCK_PLAN}
    )
    from app.agents.bot_planner import run_bot_planner
    tree = _make_tree()
    plan, trace = run_bot_planner(tree)
    assert isinstance(plan, AutomationPlan)
    assert len(plan.steps) == 1
    assert plan.steps[0].step_type == "web_agent"

@patch("app.agents.bot_planner.get_all_bot_tool_names", return_value=["linkedin_navigate"])
@patch("app.agents.base_agent._client")
def test_bot_planner_uses_existing_bot(mock_client, mock_tools):
    existing_plan = {
        "steps": [{"id": "n1", "name": "navigate_linkedin", "step_type": "existing_bot",
                   "bot_name": "linkedin_navigate", "bot_spec": None, "llm_prompt": None,
                   "web_action": None, "inputs": {}, "outputs": ["url"], "depends_on": []}]
    }
    mock_client.chat.completions.create.return_value.choices[0].message.content = json.dumps(
        {"thought": "Reused bot", "result": existing_plan}
    )
    from app.agents.bot_planner import run_bot_planner
    plan, _ = run_bot_planner(_make_tree())
    assert plan.steps[0].step_type == "existing_bot"
    assert plan.steps[0].bot_name == "linkedin_navigate"
```

- [ ] **Step 2: Write bot builder tests**

Create `backend/tests/test_bot_builder.py`:
```python
import pytest
from unittest.mock import patch
import json

BOT_SPEC = {
    "name": "linkedin_navigate",
    "description": "Navigate to LinkedIn post editor",
    "input_params": {},
    "output_keys": {"url": "str — the current URL after navigation"},
    "required_capabilities": ["browser"],
    "target_app": "browser",
    "target_url": "https://linkedin.com"
}

MOCK_SCRIPT = """
import pyautogui

def run(context: dict) -> dict:
    try:
        import webbrowser
        webbrowser.open("https://linkedin.com")
        return {"status": "success", "data": {"url": "https://linkedin.com"}, "error": None}
    except Exception as e:
        return {"status": "error", "data": {}, "error": str(e)}
"""

@patch("app.agents.base_agent._client")
def test_bot_builder_returns_script(mock_client):
    call_count = 0
    def side_effect(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:  # write pass
            return type("R", (), {"choices": [type("C", (), {"message": type("M", (), {"content": json.dumps({"thought": "Writing", "result": {"script": MOCK_SCRIPT, "notes": "test"}})})()})()]})()
        # review pass
        return type("R", (), {"choices": [type("C", (), {"message": type("M", (), {"content": json.dumps({"thought": "Reviewing", "result": {"passes": True, "issues": [], "fixed_script": None}})})()})()]})()
    mock_client.chat.completions.create.side_effect = side_effect
    from app.agents.bot_builder import build_bot
    script, trace = build_bot(BOT_SPEC)
    assert "def run(context: dict)" in script or "def run(" in script

@patch("app.agents.base_agent._client")
def test_bot_builder_falls_back_on_empty_script(mock_client):
    mock_client.chat.completions.create.return_value.choices[0].message.content = json.dumps(
        {"thought": "Failed", "result": {"script": "", "notes": "error"}}
    )
    from app.agents.bot_builder import build_bot
    script, trace = build_bot(BOT_SPEC)
    assert "def run(" in script  # fallback script always has run()
    assert "NotImplementedError" in script
```

- [ ] **Step 3: Run planner and builder tests**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
python -m pytest tests/test_bot_planner.py tests/test_bot_builder.py -v
```
Expected: 4 PASS

- [ ] **Step 4: Commit**

```bash
git add tests/test_bot_planner.py tests/test_bot_builder.py app/agents/bot_planner.py app/agents/bot_builder.py
git commit -m "feat: Bot Planner and Bot Builder agents"
```

---

## Task 7: Orchestrator + API Integration

**Files:**
- Verify: `app/executor/orchestrator.py`
- Verify: `app/main.py` (new endpoints)
- Create: `tests/test_orchestrator.py`

**Interfaces:**
- Consumes: `run_pipeline_reader()`, `run_bot_planner()`, `build_bot()`, all store functions
- Produces: `orchestrate_pipeline(pipeline_id: str) -> AutomationPlan` — called by `POST /api/automations/create/{id}`
- Produces: REST endpoints at `/api/pipelines/*`, `/api/automations/*`, `/api/agent_runs/*`, `/api/bot_tools`

- [ ] **Step 1: Write orchestrator integration test**

Create `backend/tests/test_orchestrator.py`:
```python
import pytest
from unittest.mock import patch, MagicMock
import json, sqlite3

from app.models.pipeline import Pipeline, PipelineSubtask, PipelineStep
from app.models.task_tree import TaskTree, TaskNode, AutomationPlan

def _make_ready_pipeline():
    step = PipelineStep(id="s1", timestamp=1.0, action_type="click", target="LinkedIn")
    st = PipelineSubtask(id="st1", name="Navigate", description="Go to LinkedIn", steps=[step])
    return Pipeline(id="p1", session_id="test", source_db_path="/tmp/x.db",
                    created_at="2026-01-01", main_task="Post on LinkedIn",
                    main_intent="Create a post", confidence=0.85,
                    subtasks=[st], raw_event_count=1, duration_s=5.0, status="ready")

MOCK_TREE = TaskTree(
    pipeline_id="p1", main_task="Post on LinkedIn",
    goal="Publish post", requires_research=False,
    nodes=[TaskNode(id="st1", name="navigate_linkedin", description="Open LinkedIn",
                    estimated_type="web_required", inputs=[], outputs=["url"])]
)

MOCK_PLAN = AutomationPlan(
    pipeline_id="p1", created_at="2026-01-01",
    steps=[]
)

@patch("app.executor.orchestrator.save_automation_plan")
@patch("app.executor.orchestrator.register_bot_tool")
@patch("app.executor.orchestrator.start_agent_run")
@patch("app.executor.orchestrator.finish_agent_run")
@patch("app.executor.orchestrator.run_bot_planner", return_value=(MOCK_PLAN, []))
@patch("app.executor.orchestrator.run_pipeline_reader", return_value=(MOCK_TREE, []))
@patch("app.executor.orchestrator.get_pipeline_by_id")
def test_orchestrate_pipeline_end_to_end(
    mock_get_pipeline, mock_reader, mock_planner,
    mock_finish, mock_start, mock_register, mock_save
):
    mock_get_pipeline.return_value = _make_ready_pipeline()
    from app.executor.orchestrator import orchestrate_pipeline
    plan = orchestrate_pipeline("p1")
    assert isinstance(plan, AutomationPlan)
    mock_reader.assert_called_once()
    mock_planner.assert_called_once()
    mock_save.assert_called_once()

@patch("app.executor.orchestrator.get_pipeline_by_id", return_value=None)
def test_orchestrate_raises_on_missing_pipeline(mock_get):
    from app.executor.orchestrator import orchestrate_pipeline
    with pytest.raises(ValueError, match="not found"):
        orchestrate_pipeline("nonexistent")

def test_orchestrate_raises_on_non_ready_pipeline():
    from app.models.pipeline import Pipeline
    from unittest.mock import patch
    p = _make_ready_pipeline()
    p.status = "segmented"  # not ready
    with patch("app.executor.orchestrator.get_pipeline_by_id", return_value=p):
        from app.executor.orchestrator import orchestrate_pipeline
        with pytest.raises(ValueError, match="not ready"):
            orchestrate_pipeline("p1")
```

- [ ] **Step 2: Run orchestrator tests**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
python -m pytest tests/test_orchestrator.py -v
```
Expected: 3 PASS

- [ ] **Step 3: Run all tests together**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
python -m pytest tests/ -v
```
Expected: all PASS (22+ tests)

- [ ] **Step 4: Verify new API endpoints exist**

```bash
# Start server
cd /home/jaasiel/Documents/Agents/pcos/backend
uvicorn app.main:app --reload &
sleep 3

# Check all new routes are registered
curl -s http://localhost:8000/openapi.json | python -c "
import json, sys
spec = json.load(sys.stdin)
routes = list(spec['paths'].keys())
required = ['/api/pipelines', '/api/automations', '/api/agent_runs', '/api/bot_tools']
for r in required:
    found = any(route.startswith(r) for route in routes)
    print(f'{'OK' if found else 'MISSING'}: {r}')
"
```
Expected: OK for all 4 routes

- [ ] **Step 5: Final commit**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
git add tests/test_orchestrator.py app/executor/orchestrator.py app/main.py app/db/memory_store.py
git commit -m "feat: orchestrator integration and API endpoints for pipelines + automations"
```

---

## Self-Review Checklist

**Spec coverage:**
- FR-1 (multi-session): Task 2 event_loader + Task 4 ingestion ✓
- FR-2 (event normalization): Task 2 step_annotator ✓
- FR-3 (segmentation): Task 3 subtask_grouper ✓
- FR-4 (LLM annotation): Task 4 pipeline_annotator ✓
- FR-5 (validation/storage): Task 4 _validate_pipeline + pipeline_store ✓
- FR-6 (API): Task 7 main.py endpoints ✓
- FR-7 (Pipeline Reader): Task 5 pipeline_reader ✓
- FR-8 (Bot Planner): Task 6 bot_planner ✓
- FR-9 (Bot Builder): Task 6 bot_builder ✓
- FR-10 (Reasoning logs): Task 7 orchestrator agent_runs logging ✓
- FR-11 (Plan lifecycle API): Task 7 main.py ✓
- NFR-1 (privacy): Covered in event_loader (Task 2) + privacy filter in ingestion (Task 4) ✓
- NFR-2 (idempotency): processed_sessions in Task 1 + existing_bot check in Task 6 ✓
- NFR-3 (resilience): bot build failure isolation in orchestrator (Task 7) ✓
- NFR-4 (observability): agent_runs trace storage in Task 7 ✓

**No gaps identified.**
