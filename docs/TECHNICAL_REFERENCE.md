# PCOS Technical Reference — How It All Works

This document explains every component of the system in depth: what it does, how it works internally, the data it produces, the decisions it makes, and how each piece connects to the next. Read this when you want to understand the system well enough to extend, debug, or replace any part of it.

---

## Table of Contents

1. [System Overview](#1-system-overview)
2. [Data Models](#2-data-models)
3. [Sub-System 1: Pipeline Ingestion & Inference](#3-sub-system-1-pipeline-ingestion--inference)
4. [Sub-System 2: Agent Orchestration Layer](#4-sub-system-2-agent-orchestration-layer)
5. [The Local LLM Gateway](#5-the-local-llm-gateway)
6. [Database Schema](#6-database-schema)
7. [API Endpoints](#7-api-endpoints)
8. [Background Pollers](#8-background-pollers)
9. [Privacy Layer](#9-privacy-layer)
10. [Agent Design Principles](#10-agent-design-principles)
11. [Bot Interface Contract](#11-bot-interface-contract)
12. [End-to-End Example: LinkedIn Post Automation](#12-end-to-end-example-linkedin-post-automation)
13. [Extending the System](#13-extending-the-system)
14. [Testing](#14-testing)
15. [Known Limitations & Future Work](#15-known-limitations--future-work)

---

## 1. System Overview

PCOS is structured as a pipeline of sub-systems, each producing a well-defined artifact consumed by the next:

```
OpenAdapt Recording
        │
        ▼
┌───────────────────────────────────────┐
│  SUB-SYSTEM 1: Pipeline Ingestion     │
│  EventLoader → StepAnnotator →        │
│  SubtaskGrouper → PipelineAnnotator → │
│  Pipeline (ready)                     │
└───────────────────┬───────────────────┘
                    │ Pipeline
                    ▼
┌───────────────────────────────────────┐
│  SUB-SYSTEM 2: Agent Orchestration    │
│  PipelineReader → BotPlanner →        │
│  BotBuilder(s) → AutomationPlan       │
└───────────────────┬───────────────────┘
                    │ AutomationPlan
                    ▼
         [Future: Automation Executor]
              (bots run as tools)
```

The key design rule: **Sub-System 1 never reasons, it transforms. Sub-System 2 reasons, it never acts on the computer.**

---

## 2. Data Models

All models live in `backend/app/models/`. Every model has `to_dict()` and `from_dict()` for JSON serialization. The canonical stored form is always JSON — relational columns exist for querying/filtering only.

### PipelineStep

The smallest atom. Represents one action.

```python
@dataclass
class PipelineStep:
    id: str              # UUID, auto-generated
    timestamp: float     # Unix epoch float — ALWAYS float, never string
    action_type: str     # "click" | "type" | "scroll" | "navigate" | "read" | "wait"
    target: str          # "Google Chrome @ (100,200)" or just "LinkedIn - Chrome"
    value: str | None    # typed text for "type" steps; URL for "navigate"; None for clicks
    screenshot_ref: str | None   # path to screenshot if captured (not yet wired)
    inferred_purpose: str        # LLM annotation: "Clicked the Post button"
    scroll_dx: float | None      # horizontal OpenAdapt mouse delta for scroll steps
    scroll_dy: float | None      # vertical OpenAdapt mouse delta for scroll steps
```

`action_type` is classified from OpenAdapt's `action_name` field:
- `click`, `doubleclick`, `rightclick`, `mousedown`, `mouseup` → `"click"`
- `type`, `key`, `press` → `"type"` (consecutive ones in same window are merged)
- `scroll` → `"scroll"`
- `navigate`, `move` → `"navigate"`
- anything else → `"read"`

When the OpenAdapt database contains `mouse_dx`/`mouse_dy`, the loader carries
finite numeric values into `PipelineStep.scroll_dx`/`scroll_dy`. Older schemas
without those columns load with `None`; they do not receive invented directions.

### PipelineSubtask

A logical group of steps that accomplish one sub-goal within a task.

```python
@dataclass
class PipelineSubtask:
    id: str
    name: str                  # "Navigate to post editor" — filled by LLM
    description: str           # fuller explanation — filled by LLM
    steps: list[PipelineStep]
    estimated_duration_s: float
    is_deterministic: bool     # True = same inputs always produce same outputs
    requires_llm: bool         # True = LLM must generate content during replay
    requires_web_agent: bool   # True = needs browser-use to interact with live site
```

The three boolean flags are set by the SubtaskGrouper (from heuristics) and refined by the LLM annotation. They drive the Bot Planner's decision about what type of step to create.

### Pipeline

The top-level artifact from Sub-System 1. One Pipeline = one recorded task session (or one idle-gap-separated segment of a session).

```python
@dataclass
class Pipeline:
    id: str                  # UUID
    session_id: str          # relative path to the OpenAdapt DB within captures dir
    source_db_path: str      # absolute path to the OpenAdapt SQLite file
    created_at: str          # ISO timestamp
    main_task: str           # "Post on LinkedIn with AI image" — filled by LLM
    main_intent: str         # fuller description of the overall goal
    confidence: float        # 0.0–1.0, always clamped before saving
    subtasks: list[PipelineSubtask]
    raw_event_count: int
    duration_s: float
    status: str              # "raw" | "segmented" | "inferred" | "ready"
```

**Status progression is strictly forward-only:** `raw → segmented → inferred → ready`. A pipeline with status `ready` is safe for orchestration. One with status `segmented` has no LLM annotation yet (LM Studio was probably down when it was processed).

### TaskNode

Produced by the Pipeline Reader Agent. Represents one subtask in the orchestration plan.

```python
@dataclass
class TaskNode:
    id: str              # Kept from the Pipeline subtask id
    name: str            # snake_case: "navigate_linkedin_post_editor"
    description: str
    depends_on: list[str]  # IDs of TaskNodes that must complete first
    estimated_type: str    # "deterministic" | "llm_required" | "web_required"
    inputs: list[str]      # Keys expected from prior step outputs, e.g. ["topic"]
    outputs: list[str]     # Keys this step will produce, e.g. ["image_path"]
```

### TaskTree

The hierarchical decomposition produced by the Pipeline Reader Agent.

```python
@dataclass
class TaskTree:
    pipeline_id: str
    main_task: str
    goal: str              # What success looks like
    requires_research: bool
    nodes: list[TaskNode]  # Topologically sorted
```

### BotSpec

A specification for a bot the Bot Builder Agent must create.

```python
@dataclass
class BotSpec:
    name: str                        # "linkedin_click_publish" — snake_case
    description: str
    input_params: dict[str, str]     # {"topic": "str — the post topic"}
    output_keys: dict[str, str]      # {"post_url": "str — URL after posting"}
    required_capabilities: list[str] # ["mouse_click", "keyboard_type", "browser"]
    target_app: str                  # "browser", "LinkedIn", etc.
    target_url: str | None
```

### PlanStep

One step in the AutomationPlan. Maps a TaskNode to a concrete execution strategy.

```python
@dataclass
class PlanStep:
    id: str              # Kept from TaskNode id
    name: str
    step_type: str       # "existing_bot" | "new_bot" | "llm_inline" | "web_agent"
    bot_name: str | None        # if existing_bot or new_bot
    bot_spec: dict | None       # if new_bot — BotSpec as dict
    llm_prompt: str | None      # if llm_inline — template with {variable} syntax
    web_action: dict | None     # if web_agent — {url, goal, input_keys, output_keys}
    inputs: dict                # key mapping: {"local_name": "source_step_output_key"}
    outputs: list[str]          # keys this step produces
    depends_on: list[str]
    status: str                 # "pending" | "built" | "ready" | "failed"
```

### AutomationPlan

The top-level artifact from Sub-System 2.

```python
@dataclass
class AutomationPlan:
    id: str
    pipeline_id: str
    created_at: str
    status: str     # "planned" | "building" | "ready" | "running" | "completed" | "failed"
    steps: list[PlanStep]
```

---

## 3. Sub-System 1: Pipeline Ingestion & Inference

This sub-system lives in `backend/app/collectors/`, `backend/app/processing/`, `backend/app/ai/`, and `backend/app/db/pipeline_store.py`. Its sole job is to convert raw OpenAdapt recordings into `Pipeline` objects.

### 3.1 EventLoader (`collectors/event_loader.py`)

**What it does:** Finds all OpenAdapt SQLite databases on the machine and loads events from any that haven't been processed yet.

**How OpenAdapt stores data:** Every recording session creates a directory under `~/.openadapt/captures/`. Inside that directory is a SQLite `.db` file containing two tables we care about:

- `action_event` — every mouse/keyboard action with a float Unix timestamp
- `window_event` — window title snapshots, linked to action_events by timestamp

**The join:** `action_event.window_event_timestamp = window_event.timestamp`. This join is fragile in some OpenAdapt versions (the timestamp match can miss by tiny float precision), so the code uses `LEFT JOIN` so events without a matching window still load.

**Multi-session logic:**

```python
def load_unprocessed_sessions() -> list[dict]:
    all_dbs = get_all_openadapt_dbs()       # sorted by mtime, oldest first
    processed = get_processed_session_ids() # from processed_sessions table
    return [load_events_from_db(db) for db in all_dbs if session_id not in processed]
```

Session IDs are derived from the relative path inside the captures directory — stable across restarts, unique per recording.

**Privacy filtering:** Every event passes through `should_exclude_event(app_name, window_title)` before being included. Events from excluded apps are silently dropped here, before any further processing. This is the only privacy gate — there is no post-processing redaction.

**Output format** (one dict per event):
```python
{
    "timestamp": 1721234567.891,   # float, always
    "action_name": "click",
    "key_char": None,
    "key_name": None,
    "mouse_x": 342,
    "mouse_y": 189,
    "window_title": "Create a post - LinkedIn",
    "app_name": "Chrome",
}
```

---

### 3.2 StepAnnotator (`processing/step_annotator.py`)

**What it does:** Converts a flat list of raw event dicts into a list of `PipelineStep` objects. Pure transformation — no LLM, no I/O.

**Action type classification:**

| OpenAdapt `action_name` | PCOS `action_type` |
|---|---|
| click, doubleclick, rightclick, mousedown, mouseup | `click` |
| type, key, press with `key_char` | `type` |
| type, key, press with `key_name` but no `key_char`; key_press, keypress | `key_press` |
| scroll | `scroll` |
| navigate, move | `navigate` |
| wait, idle | `wait` |
| anything else | `read` |

**Keystroke coalescing — the important part:**

OpenAdapt records every single keypress as a separate event. If the user types "Hello world", that's 11 separate `action_event` rows. StepAnnotator merges consecutive text events with `key_char` targeting the same window into one `PipelineStep` with `value = "Hello world"`.

The merge condition is: the event is classified as text and `window_title` is unchanged. A named key closes the current text sequence and becomes its own `key_press` step.

Common X11/Wayland key names are normalized (`Super_L` → `Super`, `Return` → `Enter`, `Control_L` → `Ctrl`). Other names are preserved for review. The stored text is the text events OpenAdapt supplied; named keys such as Enter, Backspace, and modifiers remain separate steps and are not silently dropped.

**Target format:** `"Window Title @ (x,y)"` for clicks, `"Window Title"` for typing, and the normalized key name for `key_press` steps.

---

### 3.3 SubtaskGrouper (`processing/subtask_grouper.py`)

**What it does:** Groups `PipelineStep` objects into `PipelineSubtask` objects using heuristic rules. No LLM. The LLM only names and describes subtasks — it does not create them.

**Boundary signals (in priority order):**

1. **App category switch** — The grouper has a map of app categories:
   ```python
   APP_CATEGORIES = {
       "browser":  ["Chrome", "Firefox", "Safari", "Edge", "Brave"],
       "editor":   ["Visual Studio Code", "Cursor", "PyCharm"],
       "terminal": ["Terminal", "iTerm", "Alacritty", "Warp"],
       "comms":    ["Slack", "Discord", "Teams", "Telegram"],
       "social":   ["LinkedIn", "Twitter", "Instagram"],
       "ai":       ["LM Studio", "ChatGPT", "Claude", "Ollama"],
       ...
   }
   ```
   When the window's app category changes (e.g., from `browser` to `editor`), a subtask boundary is created. Same-category switches (Chrome tab to Chrome tab) do not create boundaries — they stay in the same subtask.

2. **Idle gap > 30 seconds** — If the time between two consecutive steps exceeds 30 seconds, a new subtask begins. This catches pauses within a session (user stopped to think, got distracted briefly).

3. **Form submission** — If the previous step was a form submit (pressing Enter in a form, or clicking a button whose target contains "submit", "post", "publish", "save", "send"), a boundary is created. The completed form = end of one subtask.

**No step is ever dropped.** The invariant `sum(len(st.steps) for st in subtasks) == len(input_steps)` must always hold. Tests verify this.

**Flags set by the grouper:**
- `requires_web_agent = True` if any step in the subtask targets an app in the `browser` or `social` category
- `requires_llm = True` if any step targets an app in the `ai` category
- `is_deterministic = not requires_llm` (if LLM content must be generated, it can't be deterministic)

These are heuristic defaults. The LLM annotation pass can override them.

---

### 3.4 PipelineAnnotator (`ai/pipeline_annotator.py`)

**What it does:** Makes LLM calls to name, describe, and classify each subtask, then makes one more call to label the whole pipeline.

**LLM call budget:** One call per subtask + one call for the full pipeline. For a 6-subtask pipeline that's 7 LLM calls total. Each call sends at most 20 steps of context (capped to keep tokens manageable).

**Subtask annotation prompt (what the LLM receives):**

```
[SYSTEM] You are the Pipeline Segmentation Engine for PCOS.
Analyze a sequence of user desktop actions and describe the subtask they form.
Output valid JSON only.

[USER] Sequence of user actions:
[click] target='LinkedIn @ (0,0)'
[type] target='LinkedIn' value='Future of AI in healthcare'
[click] target='LinkedIn @ (342,189)'

Identify this subtask. Output JSON:
{
  "name": "<5 words max>",
  "description": "<1-2 sentences>",
  "is_deterministic": true|false,
  "requires_llm": true|false,
  "requires_web_agent": true|false
}
```

**Full pipeline annotation prompt:**

After all subtasks are annotated, a second prompt summarizes them:
```
Subtasks observed in this session:
- Navigate to LinkedIn: User opened LinkedIn and navigated to the post creation page
- Enter post topic: User typed the topic for the AI image
...

Output JSON: { "main_task": "...", "main_intent": "...", "confidence": 0.0-1.0 }
```

**LLM failure handling:** If LM Studio is unreachable or returns malformed JSON, the subtask keeps its heuristic values from the grouper (name stays as `"Actions in: Chrome"`, description stays empty). The pipeline status is set to `"segmented"` instead of `"inferred"`, signaling that annotation is incomplete. The pipeline is still saved and usable — it just won't have clean names and descriptions until re-annotated.

---

### 3.5 PipelineIngestion (`processing/pipeline_ingestion.py`)

**What it does:** The top-level coordinator that sequences all the above steps and applies validation.

**Idle gap splitting:** Before segmentation, the full event stream for a session is split at idle gaps ≥ 300 seconds (5 minutes). Each resulting segment becomes a separate `Pipeline` candidate. This handles recording sessions that span multiple distinct activities (you started recording, did task A, went to lunch, did task B, stopped recording — that becomes two separate pipelines).

**Full flow:**

```
events = EventLoader.load_events_from_db(db_path)
segments = split_by_idle_gaps(events, threshold=300s)

for segment in segments:
    if len(segment) < 5:
        skip  # too short to be meaningful
    steps = StepAnnotator.annotate_steps(segment)
    subtasks = SubtaskGrouper.group_into_subtasks(steps)
    pipeline = Pipeline(subtasks=subtasks, status="segmented", ...)
    pipeline = PipelineAnnotator.fully_annotate_pipeline(pipeline)
    if validate_pipeline(pipeline):
        pipeline.status = "ready"
        PipelineStore.save_pipeline(pipeline)
```

**Validation rules (all must pass before saving):**
1. Pipeline has at least one subtask
2. Every subtask has at least one step
3. Steps within each subtask are in ascending timestamp order
4. Confidence is in [0.0, 1.0]

**Idempotency:** After a session is processed (successfully or not), `mark_session_processed(session_id, ...)` is called. This writes a row to `processed_sessions`. On the next run, `load_unprocessed_sessions()` skips that DB file. Running the ingestion 100 times produces the same pipelines as running it once.

---
