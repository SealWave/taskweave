# Pipeline Ingestion & Inference — Design
**PCOS Sub-System 1**
Date: 2026-08-05

---

## Purpose

Take a raw OpenAdapt recording (a flat list of action/window events) and produce a `Pipeline` — a structured, hierarchical, LLM-annotated description of what the user did, broken into a main task, subtasks, and individual steps. This is the canonical input for the Agent Orchestration Layer.

---

## Current State Problems

The existing MVP has several gaps that must be fixed:

1. **Only reads the latest DB** — ignores older recordings; no multi-session support
2. **Boundary detection is project-switch only** — misses time gaps, app context shifts, intentional pauses
3. **Intent inference runs on app/window names only** — ignores key presses, mouse coordinates, OCR content, screenshots
4. **No subtask decomposition** — tasks are inferred but never broken into steps
5. **No persistent `Pipeline` object** — results are written to flat `tasks` table rows, not a replayable structure
6. **Timestamp handling is broken** — `start_time_placeholder` / `end_time_placeholder` in the DB

---

## Data Model

### Raw OpenAdapt Event (input)
From OpenAdapt's SQLite schema:
```python
RawEvent = {
    "timestamp": float,          # Unix timestamp
    "action_name": str,          # e.g. "click", "type", "scroll", "move"
    "key_char": str | None,      # typed character
    "key_name": str | None,      # e.g. "ctrl", "enter"
    "mouse_x": int | None,
    "mouse_y": int | None,
    "mouse_dx": float | None,   # optional scroll delta in OpenAdapt schemas that provide it
    "mouse_dy": float | None,
    "window_title": str | None,
    "screenshot_path": str | None,  # path to screenshot if captured
}
```

### PipelineStep (atomic action)
```python
PipelineStep = {
    "id": str,                   # uuid
    "timestamp": float,
    "action_type": str,          # "click" | "type" | "navigate" | "read" | "wait"
    "target": str,               # what was acted on (window title, element description)
    "value": str | None,         # typed text, URL, etc.
    "screenshot_ref": str | None,
    "inferred_purpose": str,     # LLM annotation: "Clicked 'Post' button to submit"
}
```

### PipelineSubtask (group of steps)
```python
PipelineSubtask = {
    "id": str,
    "name": str,                 # "Navigate to LinkedIn post editor"
    "description": str,          # fuller description
    "steps": list[PipelineStep],
    "estimated_duration_s": float,
    "is_deterministic": bool,    # can this be replayed exactly, or does it need reasoning?
    "requires_llm": bool,        # does this subtask need a local LLM call?
    "requires_web_agent": bool,  # does this subtask need browser-use?
}
```

### Pipeline (top-level object)
```python
Pipeline = {
    "id": str,                   # uuid
    "session_id": str,           # OpenAdapt recording session
    "created_at": str,           # ISO timestamp
    "main_task": str,            # "Post on LinkedIn with AI-generated image"
    "main_intent": str,          # fuller description of overall goal
    "confidence": float,
    "subtasks": list[PipelineSubtask],
    "raw_event_count": int,
    "duration_s": float,
    "status": str,               # "raw" | "segmented" | "inferred" | "ready"
    "source_db_path": str,       # path to the OpenAdapt DB this came from
}
```

---

## Architecture

```
OpenAdapt DB(s)
      │
      ▼
┌─────────────────┐
│  EventLoader    │  Reads all unprocessed sessions. Handles multi-DB.
│                 │  Normalizes timestamps to float unix.
└────────┬────────┘
         │  list[RawEvent]
         ▼
┌─────────────────┐
│  Segmenter      │  Splits flat event stream into segments using:
│                 │  - Time gaps > threshold (5 min default)
│                 │  - Major app context switches
│                 │  - Idle periods (no events for N seconds)
│                 │  - Explicit session boundaries from OpenAdapt
└────────┬────────┘
         │  list[list[RawEvent]]  (segments)
         ▼
┌─────────────────┐
│  StepAnnotator  │  For each segment, maps raw events to PipelineSteps.
│                 │  Groups keystrokes into typing sequences.
│                 │  Classifies action_type from action_name.
│                 │  Attaches OCR/screenshot refs where available.
└────────┬────────┘
         │  list[list[PipelineStep]]
         ▼
┌─────────────────┐
│  SubtaskGrouper │  Groups steps into subtasks using heuristics:
│                 │  - App switch = new subtask boundary
│                 │  - URL change in browser = new subtask
│                 │  - Form submit = end of subtask
│                 │  - Long pause mid-segment = subtask break
└────────┬────────┘
         │  list[PipelineSubtask] (steps grouped, not yet annotated)
         ▼
┌─────────────────────────────────┐
│  IntentInferenceEngine (LLM)    │  Calls local LLM once per subtask to:
│                                 │  - Name the subtask
│                                 │  - Write its description
│                                 │  - Set is_deterministic, requires_llm,
│                                 │    requires_web_agent flags
│                                 │  Then calls LLM once for the whole pipeline to:
│                                 │  - Name the main task
│                                 │  - Write the main intent
│                                 │  - Set overall confidence
└────────┬────────────────────────┘
         │  Pipeline (status="inferred")
         ▼
┌─────────────────┐
│  PipelineStore  │  Saves Pipeline to DB (new `pipelines` table).
│                 │  Marks OpenAdapt session as processed.
│                 │  Updates `status` to "ready".
└─────────────────┘
```

---

## Segmentation Rules (detailed)

The current segmenter only detects project switches. The new one uses a multi-signal approach:

```python
SEGMENTATION_SIGNALS = {
    "idle_gap_seconds": 300,       # 5 min of no events = new task
    "major_app_switch": True,      # switch between "work categories"
    "url_navigation": True,        # new top-level domain = new subtask (not new task)
    "explicit_boundary": True,     # OpenAdapt session start/end
}

# App categories — switching between categories = major switch
APP_CATEGORIES = {
    "browser":   ["Chrome", "Firefox", "Safari", "Edge", "Chromium"],
    "editor":    ["Visual Studio Code", "Cursor", "PyCharm", "Vim", "Neovim"],
    "terminal":  ["Terminal", "iTerm", "Alacritty", "Warp", "Konsole"],
    "comms":     ["Slack", "Discord", "Teams", "Telegram", "Signal"],
    "docs":      ["Notion", "Obsidian", "Google Docs", "Word"],
    "design":    ["Figma", "Photoshop", "GIMP", "Canva"],
    "social":    ["LinkedIn", "Twitter", "Instagram"],
}
```

Within a segment, subtask boundaries are detected by:
- App switch (any, not just category)
- URL change at the top-level domain
- Form submission (Enter on a form element, or click on a submit-type button inferred from OCR)
- Pause > 30 seconds within a segment

---

## Intent Inference — LLM Prompts

### Subtask Annotation Prompt
```
You are the Pipeline Segmentation Engine for PCOS.

Given this sequence of user actions, identify:
1. The name of this subtask (5 words max)
2. A description of what the user was doing and why
3. Whether this can be replayed deterministically (is_deterministic: true if the same clicks/types always work; false if it needs reasoning each time)
4. Whether a local LLM is needed during automation (requires_llm: true if content must be generated)
5. Whether a browser agent is needed (requires_web_agent: true if this requires navigating a live website)

Steps:
{steps_json}

Current app context: {app_name}
Window title: {window_title}

Output JSON only:
{
  "name": "...",
  "description": "...",
  "is_deterministic": true|false,
  "requires_llm": true|false,
  "requires_web_agent": true|false
}
```

### Main Task Annotation Prompt
```
You are the Intent Inference Engine for PCOS.

Given this list of subtasks from a single recorded session, identify the overall task:
1. The main task name (10 words max)
2. The main intent — what was the user ultimately trying to accomplish?
3. Your confidence score (0.0–1.0)

Subtasks:
{subtasks_summary}

Output JSON only:
{
  "main_task": "...",
  "main_intent": "...",
  "confidence": 0.85
}
```

---

## DB Schema Changes

New table: `pipelines`
```sql
CREATE TABLE IF NOT EXISTS pipelines (
    id TEXT PRIMARY KEY,                -- uuid
    session_id TEXT NOT NULL,           -- OpenAdapt session identifier
    source_db_path TEXT NOT NULL,       -- path to the OpenAdapt DB file
    created_at TEXT NOT NULL,
    main_task TEXT,
    main_intent TEXT,
    confidence REAL,
    raw_event_count INTEGER,
    duration_s REAL,
    status TEXT DEFAULT 'raw',          -- raw | segmented | inferred | ready
    pipeline_json TEXT NOT NULL         -- full Pipeline object as JSON
);
```

New table: `processed_sessions`
```sql
CREATE TABLE IF NOT EXISTS processed_sessions (
    session_id TEXT PRIMARY KEY,
    db_path TEXT NOT NULL,
    processed_at TEXT NOT NULL,
    pipeline_id TEXT,
    FOREIGN KEY(pipeline_id) REFERENCES pipelines(id)
);
```

Existing `tasks` table — keep as-is for backward compat. New code writes to `pipelines`.

---

## File Layout

```
backend/app/
├── collectors/
│   ├── openadapt_client.py       (existing — extend to support multi-session)
│   └── event_loader.py           (NEW — EventLoader class)
├── processing/
│   ├── segmentation.py           (existing — replace with new Segmenter)
│   ├── step_annotator.py         (NEW — RawEvent → PipelineStep)
│   ├── subtask_grouper.py        (NEW — steps → subtask groups)
│   ├── world_state.py            (existing — keep)
│   ├── routing.py                (existing — keep for bot synthesis)
│   └── privacy.py                (existing — keep)
├── ai/
│   ├── intent_inference.py       (existing — extend for subtask + main task)
│   └── pipeline_annotator.py     (NEW — orchestrates LLM calls for full pipeline)
├── db/
│   ├── memory_store.py           (existing — add new tables)
│   └── pipeline_store.py         (NEW — CRUD for Pipeline objects)
├── models/
│   └── pipeline.py               (NEW — dataclasses for Pipeline, Subtask, Step)
└── main.py                       (extend: add /api/pipelines endpoints)
```

---

## API Endpoints (new)

```
GET  /api/pipelines              — list all pipelines (id, main_task, status, created_at)
GET  /api/pipelines/{id}         — full pipeline JSON
POST /api/pipelines/process      — trigger processing of all unprocessed sessions
GET  /api/pipelines/{id}/subtasks — list subtasks for a pipeline
```

---

## Correctness Properties (for testing)

1. **Completeness** — every raw event from a session must appear in exactly one PipelineStep. No events dropped, no events duplicated.
2. **Temporal ordering** — steps within a subtask must be in ascending timestamp order. Subtasks within a pipeline must be in ascending timestamp order.
3. **Subtask coverage** — every PipelineStep must belong to exactly one PipelineSubtask.
4. **Confidence bounds** — `confidence` is always in [0.0, 1.0].
5. **Status progression** — `status` can only move forward: `raw → segmented → inferred → ready`. Never backward.
6. **Idempotency** — processing the same session twice must produce the same Pipeline (same id, same structure). The second run must be a no-op.
7. **Non-empty pipelines** — a Pipeline with zero subtasks is invalid and must not be saved.

---

## Key Design Decisions

**Why not stream events in real-time?**
The MVP polls every 10 seconds. Real-time streaming creates incomplete segments — you can't know if a task is done until there's a boundary. Batch processing after a session ends (or after an idle gap) produces cleaner pipelines. The polling loop continues to trigger processing; the improvement is in how we process.

**Why separate StepAnnotator from SubtaskGrouper?**
They have different jobs and different failure modes. StepAnnotator works on raw event data (pure transformation, no LLM). SubtaskGrouper applies heuristics (configurable rules). Keeping them separate makes each unit testable in isolation and swappable.

**Why one LLM call per subtask, not one per step?**
Per-step LLM calls would be 100x more expensive and slow. Steps are atomic actions (click, type) that have no inherent meaning alone. Subtasks have enough context (5–30 steps, window title, app name) for meaningful inference.

**Why store the full pipeline as JSON in addition to relational tables?**
The Orchestration Layer needs to consume a complete Pipeline object atomically. Reconstructing it from relational rows on every read adds complexity and fragility. The JSON column is the canonical representation; the relational columns are for querying/filtering.
