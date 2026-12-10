# PCOS — Comprehensive Design Document
**Personal Cognitive Operating System - Complete Architecture**
Date: 2026-08-06 (Comprehensive Architecture Design)
Revision: 2026-08-06 (Full System Design)

---

## 1. Overview

### 1.1 Purpose

PCOS (Personal Cognitive Operating System) is an AI-powered desktop automation platform that enables users to record desktop tasks, automatically parse them into structured workflows, orchestrate AI agents to build automation bots, and manage everything through a unified interface.

The system operates across three main layers:

1. **Pipeline Ingestion & Inference** - Converts raw OpenAdapt recordings into structured Pipeline objects with LLM annotation
2. **Agent Orchestration Layer** - Converts Pipeline objects into executable automation plans using AI agents (PipelineReader, BotPlanner, BotBuilder)
3. **Frontend Dashboard** - Angular-based desktop application with tabs for Pipelines, Bots, Automations, Agents, Monitoring, Settings

### 1.2 Core Principles

- **Privacy First** - All inference uses local LLM (LM Studio) - no cloud processing by default
- **Agent/Bot Separation** - Orchestrators reason, bots execute - strict separation of concerns
- **ReAct Pattern** - All agents use Reasoning → Tool Call → Reasoning → Result pattern
- **Idempotent Processing** - Re-running processing on same data produces same result
- **Structured Interfaces** - Bots implement fixed interface: `def run(context: dict) -> dict`

### 1.3 Architecture Diagram

```
┌─────────────────────────────────────────────────────────────────┐
│                    PCOS Platform                                  │
│                                                                  │
│  ┌──────────────────────────────────────────────────────────┐   │
│  │  LAYER 1: PIPELINE INGESTION & INFERENCE                 │   │
│  │     ┌────────────────────────────────────────────────┐   │   │
│  │     │  OpenAdapt SQLite DBs (~/.openadapt/captures/) │   │   │
│  │     └────────────────────────────────────────────────┘   │   │
│  │                              ↓                           │   │
│  │     ┌────────────────────────────────────────────────┐   │   │
│  │     │  EventLoader - Multi-session DB reader         │   │   │
│  │     └────────────────────────────────────────────────┘   │   │
│  │                              ↓                           │   │
│  │     ┌────────────────────────────────────────────────┐   │   │
│  │     │  StepAnnotator - Raw events → PipelineSteps    │   │   │
│  │     └────────────────────────────────────────────────┘   │   │
│  │                              ↓                           │   │
│  │     ┌────────────────────────────────────────────────┐   │   │
│  │     │  SubtaskGrouper - Steps → PipelineSubtasks     │   │   │
│  │     └────────────────────────────────────────────────┘   │   │
│  │                              ↓                           │   │
│  │     ┌────────────────────────────────────────────────┐   │   │
│  │     │  PipelineAnnotator - LLM inference             │   │   │
│  │     │     • Subtask annotation (name, description)    │   │   │
│  │     │     • Main task & intent inference              │   │   │
│  │     │     • Flag setting (deterministic, requires_*)  │   │   │
│  │     └────────────────────────────────────────────────┘   │   │
│  │                              ↓                           │   │
│  │     ┌────────────────────────────────────────────────┐   │   │
│  │     │  PipelineStore - Save to SQLite                │   │   │
│  │     │     • pipelines table                           │   │   │
│  │     │     • processed_sessions table                  │   │   │
│  │     └────────────────────────────────────────────────┘   │   │
│  └──────────────────────────────────────────────────────────┘   │
│                              ↓                                  │
│  ┌──────────────────────────────────────────────────────────┐   │
│  │  LAYER 2: AGENT ORCHESTRATION                            │   │
│  │     ┌────────────────────────────────────────────────┐   │   │
│  │     │  PipelineReader Agent (ReAct)                  │   │   │
│  │     │     Input: Pipeline → Output: TaskTree         │   │   │
│  │     └────────────────────────────────────────────────┘   │   │
│  │                              ↓                           │   │
│  │     ┌────────────────────────────────────────────────┐   │   │
│  │     │  BotPlanner Agent (ReAct)                      │   │   │
│  │     │     Input: TaskTree → Output: AutomationPlan   │   │   │
│  │     └────────────────────────────────────────────────┘   │   │
│  │                              ↓                           │   │
│  │     ┌────────────────────────────────────────────────┐   │   │
│  │     │  BotBuilder Agent (Write → Review → Fix)       │   │   │
│  │     │     Input: BotSpec → Output: Registered Bot    │   │   │
│  │     └────────────────────────────────────────────────┘   │   │
│  │                              ↓                           │   │
│  │     ┌────────────────────────────────────────────────┐   │   │
│  │     │  AutomationStore - Save to SQLite              │   │   │
│  │     │     • automation_plans table                    │   │   │
│  │     │     • agent_runs table                          │   │   │
│  │     │     • bot_tools table                           │   │   │
│  │     └────────────────────────────────────────────────┘   │   │
│  └──────────────────────────────────────────────────────────┘   │
│                              ↓                                  │
│  ┌──────────────────────────────────────────────────────────┐   │
│  │  LAYER 3: FRONTEND DASHBOARD (Angular)                   │   │
│  │     ┌────────────────────────────────────────────────┐   │   │
│  │     │  Tabs: Pipelines, Bots, Automations, Agents,   │   │   │
│  │     │         Monitoring, Settings                    │   │   │
│  │     └────────────────────────────────────────────────┘   │   │
│  │                              ↓                           │   │
│  │     ┌────────────────────────────────────────────────┐   │   │
│  │     │  API Service - Communicates with /api/ REST    │   │   │
│  │     └────────────────────────────────────────────────┘   │   │
│  └──────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────┘
```
---

## 2. Pipeline Ingestion & Inference Layer (Layer 1)

### 2.1 Data Flow Architecture

```
OpenAdapt SQLite DBs
    │
    ▼
┌──────────────────────────────────────────────────────────────────┐
│ EventLoader                                                      │
│ • Scans ~/.openadapt/captures/ recursively                      │
│ • Reads all .db files                                           │
│ • Checks processed_sessions table to skip already-processed    │
│ • Normalizes timestamps to Unix float (no rounding)            │
│ • Applies privacy filter (excludes configured apps/windows)    │
└──────────────────────────────────────────────────────────────────┘
    │
    ▼ list[RawEvent]
┌──────────────────────────────────────────────────────────────────┐
│ StepAnnotator                                                    │
│ • Maps raw events to PipelineSteps                              │
│ • Groups consecutive keystrokes into "type" steps              │
│ • Classifies action_type: click, type, navigate, scroll, read,│
│   wait                                                          │
│ • Attaches window title, OCR text as target                    │
│ • Preserves screenshot references                              │
└──────────────────────────────────────────────────────────────────┘
    │
    ▼ list[PipelineStep]
┌──────────────────────────────────────────────────────────────────┐
│ SubtaskGrouper                                                   │
│ • Groups steps into PipelineSubtasks using heuristics:         │
│   - App context switch (category switch)                       │
│   - Time pause > 30 seconds                                     │
│   - Form submission detection (Enter or click submit)          │
│   - URL domain change in browser context                       │
│ • Ensures every step belongs to exactly one subtask            │
│ • Skips segments with < 5 events (too noisy)                   │
└──────────────────────────────────────────────────────────────────┘
    │
    ▼ list[PipelineSubtask]
┌──────────────────────────────────────────────────────────────────┐
│ PipelineAnnotator                                                │
│ • LLM inference for each subtask:                              │
│   - name (≤5 words)                                             │
│   - description (1-2 sentences)                                 │
│   - is_deterministic (bool)                                     │
│   - requires_llm (bool)                                         │
│   - requires_web_agent (bool)                                   │
│ • LLM inference for full pipeline:                             │
│   - main_task (≤10 words)                                       │
│   - main_intent (2-3 sentences)                                 │
│   - confidence (0.0-1.0, clamped)                               │
│ • Sets status: raw → segmented → inferred → ready              │
└──────────────────────────────────────────────────────────────────┘
    │
    ▼ Pipeline
┌──────────────────────────────────────────────────────────────────┐
│ PipelineStore                                                    │
│ • Saves to pipelines table (JSON column for full object)      │
│ • Updates processed_sessions table                             │
│ • Validates: non-empty, steps in order, confidence in bounds   │
└──────────────────────────────────────────────────────────────────┘
```

### 2.2 Core Data Models

```python
# PipelineStep - Atomic action within a subtask
@dataclass
class PipelineStep:
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: float = 0.0
    action_type: str = ""        # "click" | "type" | "navigate" | "scroll" | "read" | "wait"
    target: str = ""             # window title or element description
    value: Optional[str] = None  # typed text, URL navigated to, etc.
    screenshot_ref: Optional[str] = None
    inferred_purpose: str = ""   # LLM annotation of what this step accomplished
```

```python
# PipelineSubtask - Logical group of steps that accomplish one sub-goal
@dataclass
class PipelineSubtask:
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    name: str = ""
    description: str = ""
    steps: list = field(default_factory=list)  # list[PipelineStep]
    estimated_duration_s: float = 0.0
    is_deterministic: bool = True    # can be replayed with fixed inputs
    requires_llm: bool = False       # needs local LLM during execution
    requires_web_agent: bool = False # needs browser-use
```

```python
# Pipeline - Top-level structured representation of a recorded user session
@dataclass
class Pipeline:
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    session_id: str = ""
    source_db_path: str = ""
    created_at: str = ""
    main_task: str = ""
    main_intent: str = ""
    confidence: float = 0.0
    subtasks: list = field(default_factory=list)  # list[PipelineSubtask]
    raw_event_count: int = 0
    duration_s: float = 0.0
    status: str = "raw"   # raw | segmented | inferred | ready
```

### 2.3 Key Functions and Classes

```python
# EventLoader - Loads all unprocessed OpenAdapt sessions
class EventLoader:
    def load_unprocessed_sessions(self) -> list[dict]:
        """Returns list of {session_id, db_path, events}"""
        pass
    
    def should_exclude_event(self, app_name: str, window_title: str) -> bool:
        """Returns True if event should be filtered by privacy settings"""
        pass
```

```python
# StepAnnotator - Converts raw events to PipelineSteps
class StepAnnotator:
    def annotate_steps(self, events: list[dict]) -> list[PipelineStep]:
        """Convert raw events to PipelineSteps with action_type classification"""
        pass
    
    def coalesce_keystrokes(self, events: list[dict]) -> list[dict]:
        """Merge consecutive keystrokes into single type step"""
        pass
```

```python
# SubtaskGrouper - Groups steps into subtasks
class SubtaskGrouper:
    def group_into_subtasks(self, steps: list[PipelineStep]) -> list[PipelineSubtask]:
        """Group steps into subtasks using heuristics"""
        pass
    
    def detect_subtask_boundary(self, current: PipelineStep, previous: PipelineStep) -> bool:
        """Check if current step starts a new subtask"""
        pass
```

```python
# PipelineAnnotator - LLM inference for pipeline
class PipelineAnnotator:
    def annotate_subtask(self, subtask: PipelineSubtask) -> PipelineSubtask:
        """Ask LLM to name and describe a subtask, set flags"""
        pass
    
    def annotate_pipeline(self, pipeline: Pipeline) -> Pipeline:
        """Ask LLM for main task and intent"""
        pass
    
    def fully_annotate_pipeline(self, pipeline: Pipeline) -> Pipeline:
        """Full annotation pass: subtasks then pipeline"""
        pass
```

```python
# PipelineStore - CRUD for Pipeline objects
class PipelineStore:
    def save_pipeline(self, pipeline: Pipeline) -> None:
        """Insert or replace a pipeline record"""
        pass
    
    def get_pipeline_by_id(self, pipeline_id: str) -> Optional[Pipeline]:
        """Load a Pipeline by its ID"""
        pass
    
    def list_pipelines(self, limit: int = 50) -> list[dict]:
        """Return summary rows for most recent pipelines"""
        pass
```

### 2.4 Database Schema

```sql
-- pipelines table
CREATE TABLE IF NOT EXISTS pipelines (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    source_db_path TEXT NOT NULL,
    created_at TEXT NOT NULL,
    main_task TEXT,
    main_intent TEXT,
    confidence REAL,
    raw_event_count INTEGER,
    duration_s REAL,
    status TEXT DEFAULT 'raw',
    pipeline_json TEXT NOT NULL
);

-- processed_sessions table
CREATE TABLE IF NOT EXISTS processed_sessions (
    session_id TEXT PRIMARY KEY,
    db_path TEXT NOT NULL,
    processed_at TEXT NOT NULL,
    pipeline_id TEXT,
    FOREIGN KEY(pipeline_id) REFERENCES pipelines(id)
);
```

### 2.5 API Endpoints

```
GET  /api/pipelines              - List all pipelines
GET  /api/pipelines/{id}         - Get full pipeline JSON
GET  /api/pipelines/{id}/subtasks - Get subtasks for pipeline
POST /api/pipelines/process      - Trigger ingestion of unprocessed sessions
GET  /api/pipelines/{id}/events  - Get raw events for pipeline
```

### 2.6 Error Handling

- **LLM Unavailable**: Pipeline created with empty annotations, status = "segmented" (not "inferred")
- **Empty Segment**: Skipped silently (< 5 events)
- **Invalid Pipeline**: Not saved (zero subtasks, empty steps, etc.)
- **Processing Failure**: One session failure doesn't abort processing of other sessions
- **Database Lock**: Retry logic (max 3 retries, 1 second apart)

### 2.7 Correctness Properties

1. **Completeness**: Every raw event appears in exactly one PipelineStep
2. **Temporal Ordering**: Steps within subtasks are in ascending timestamp order
3. **Subtask Coverage**: Every PipelineStep belongs to exactly one PipelineSubtask
4. **Confidence Bounds**: confidence is always in [0.0, 1.0]
5. **Status Progression**: status can only move forward: raw → segmented → inferred → ready
6. **Idempotency**: Processing same session twice produces same Pipeline
7. **Non-Empty**: Pipeline with zero subtasks is invalid and not saved

### 2.8 Performance Considerations

- Pipeline ingestion for typical session (100-500 events): < 60 seconds
- Background poller: Every 120 seconds (configurable via PCOS_POLL_INTERVAL_SECONDS)
- Batch processing: All unprocessed sessions processed in single run
- Caching: No caching for ingestion (always fresh data from DB)

---

## 3. Agent Orchestration Layer (Layer 2)

### 3.1 Core Principle: Strict Agent/Bot Separation

```
Orchestrator Agents          Bots (Execution Tools)
─────────────────────        ──────────────────────
- Have LLM reasoning         - Have computer access
- Call bots as tools         - Execute exactly what they're told
- Plan, research, decide     - No reasoning, no decisions
- Cannot touch keyboard/     - Cannot call other agents
  mouse/screen directly      - Return structured results
```

### 3.2 Agent Architecture Pattern: ReAct Loop

```
System Prompt (role + rules + output schema)
    +
User Prompt (input data)
    ↓
LLM → "Thought: ..." → decides next action
    ↓
If tool call needed:
    → execute tool → inject result into context
    → loop back to LLM
If no tool call:
    → parse final JSON output
    → validate against schema
    → return result
```

### 3.3 Agent Roster

#### 3.3.1 Pipeline Reader Agent

**Input**: Pipeline object  
**Output**: TaskTree (hierarchical decomposition)  
**Reasoning**: Single CoT pass  
**LLM calls**: 1 per pipeline

**Purpose**: Reads the pipeline and decomposes it into a task tree with dependencies.

```python
@dataclass
class TaskNode:
    id: str
    name: str
    description: str
    depends_on: list[str]
    estimated_type: str  # "deterministic" | "llm_required" | "web_required"
    inputs: list[str]
    outputs: list[str]
```
#### 3.3.2 Bot Planner Agent

**Input**: TaskTree  
**Output**: AutomationPlan (ordered list of steps)  
**Reasoning**: Single structured pass  
**LLM calls**: 1 per pipeline

**Purpose**: Maps each TaskNode to a plan step (existing_bot, new_bot, llm_inline, or web_agent).

```python
@dataclass
class BotSpec:
    name: str                          # snake_case
    description: str
    input_params: dict                 # param_name -> type description
    output_keys: dict                  # key -> type description
    required_capabilities: list        # ["mouse_click", "keyboard_type"]
    target_app: str
    target_url: Optional[str] = None

@dataclass
class PlanStep:
    id: str
    name: str
    step_type: str  # "existing_bot" | "new_bot" | "llm_inline" | "web_agent"
    bot_name: Optional[str]  # if existing_bot or new_bot
    bot_spec: Optional[dict]  # if new_bot (BotSpec as dict)
    llm_prompt: Optional[str]  # if llm_inline
    web_action: Optional[dict]  # if web_agent
    inputs: dict    # key mappings from prior step outputs
    outputs: list[str]
    depends_on: list[str]
    status: str     # "pending" | "built" | "ready" | "failed"
```

#### 3.3.3 Bot Builder Agent

**Input**: BotSpec  
**Output**: Registered Bot (Python script + DB entry)  
**Reasoning**: Multi-step CoT (write → review → fix)  
**LLM calls**: 2-4

**Purpose**: Generates Python bot scripts and registers them in the bot_tools table.

**Bot Script Interface (Invariant)**:
```python
def run(context: dict) -> dict:
    """
    Args:
        context: dict containing all input parameters
    Returns:
        {"status": "success" | "error", "data": dict, "error": str | None}
    """
```

### 3.4 Orchestration Flow

```
Pipeline (status="ready")
    │
    ▼
┌──────────────────────────────────────────────────────────────────┐
│ Orchestrator (top-level coordinator)                           │
│                                                                  │
│ Step 1: PipelineReaderAgent.run(pipeline)                      │
│   → TaskTree (nodes = subtasks, with dependencies)            │
│                                                                  │
│ Step 2: BotPlannerAgent.run(task_tree)                         │
│   → AutomationPlan (steps mapped to bots/LLM/web)             │
│                                                                  │
│ Step 3: For each "new_bot" step:                               │
│   BotBuilderAgent.build_bot(bot_spec)                          │
│   → Registered bot in bot_tools table                          │
│                                                                  │
│ Save AutomationPlan (status="planned")                        │
└──────────────────────────────────────────────────────────────────┘
```

### 3.5 Bot Runtime & Computer Control

Bots are Python scripts that expose the fixed `run(context) -> dict` interface.

**Available Libraries**:
- **pyautogui** - mouse, keyboard, screen capture
- **mss** - fast screenshot capture
- **PIL (Pillow)** - image processing
- **time** - for waits (use sparingly, max 2 seconds)
- **playwright** - for browser interactions

**Bot Script Template**:
```python
"""
Bot: linkedin_navigate_post_editor
Target: LinkedIn post editor
"""

import pyautogui
import time
from PIL import Image


def run(context: dict) -> dict:
    """
    Input:  {}
    Output: {"url": str}
    """
    try:
        # Step 1: Click Start Post button
        pyautogui.click(x=123, y=456)
        time.sleep(0.5)
        
        # Step 2: Verify we're at post editor
        screenshot = pyautogui.screenshot()
        if not _contains_post_editor(screenshot):
            return {"status": "error", "data": {}, "error": "Failed to reach post editor"}
        
        return {"status": "success", "data": {"url": "https://linkedin.com/post/new"}, "error": None}
        
    except Exception as e:
        return {"status": "error", "data": {}, "error": str(e)}


def _contains_post_editor(screenshot: Image.Image) -> bool:
    """Check if screenshot contains post editor elements"""
    # Implementation details...
    pass
```

### 3.6 Database Schema (Extended)

```sql
-- automation_plans table
CREATE TABLE IF NOT EXISTS automation_plans (
    id TEXT PRIMARY KEY,
    pipeline_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    status TEXT DEFAULT 'planned',
    plan_json TEXT NOT NULL,
    FOREIGN KEY(pipeline_id) REFERENCES pipelines(id)
);

-- agent_runs table
CREATE TABLE IF NOT EXISTS agent_runs (
    id TEXT PRIMARY KEY,
    agent_name TEXT NOT NULL,
    plan_id TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT DEFAULT 'running',
    input_summary TEXT,
    output_summary TEXT,
    reasoning_trace TEXT,     -- Full CoT scratchpad for debugging
    llm_call_count INTEGER DEFAULT 0,
    FOREIGN KEY(plan_id) REFERENCES automation_plans(id)
);

-- bot_tools table
CREATE TABLE IF NOT EXISTS bot_tools (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    description TEXT,
    interface_json TEXT NOT NULL,
    script_content TEXT NOT NULL,
    target_app TEXT,
    status TEXT DEFAULT 'active',
    created_at TEXT NOT NULL,
    last_run_at TEXT,
    run_count INTEGER DEFAULT 0,
    success_count INTEGER DEFAULT 0
);
```

### 3.7 API Endpoints (Extended)

```
GET  /api/automations                     - List all automation plans
GET  /api/automations/{id}                - Get full plan JSON
POST /api/automations/create/{pipeline_id} - Trigger orchestration
GET  /api/agent_runs                      - List all agent runs
GET  /api/agent_runs/{id}/trace           - Get reasoning trace
GET  /api/bot_tools                       - List registered bot tools
```

### 3.8 Error Handling

- **Bot Build Failure**: One bot failure doesn't abort entire orchestration
- **LLM Unavailable**: Fallback stub bot registered with NotImplementedError
- **Network Failure**: Retry logic (max 3 retries, exponential backoff)
- **Database Lock**: Retry logic (max 3 retries, 1 second apart)

### 3.9 Correctness Properties

1. **Pipeline Reader Completeness**: Every subtask appears in TaskTree
2. **Plan Coverage**: Every TaskNode maps to exactly one AutomationPlan step
3. **Dependency Ordering**: AutomationPlan steps are topologically sorted
4. **Bot Interface Contract**: All bots return `{"status": ..., "data": ..., "error": ...}`
5. **Agent Isolation**: No orchestrator agent directly calls PyAutoGUI or system I/O
6. **Reasoning Trace Persistence**: Every agent run saves full reasoning_trace
7. **Idempotent Planning**: Re-running planner produces same AutomationPlan

---

## 4. Frontend Dashboard (Layer 3)

### 4.1 Dashboard Layout

```
┌──────────────────────────────────────────────────────────────────┐
│  Header (PCOS branding, user session indicators)               │
├─────────────────────────────���────────────────────────────────────┤
│  Navigation Tabs:                                                │
│  [Pipelines] [Bots] [Automations] [Agents] [Monitoring] [Settings] │
├──────────────────────────────────────────────────────────────────┤
│                                                                  │
│  Main Content Area (tab-dependent)                              │
│                                                                  │
└──────────────────────────────────────────────────────────────────┘
```

### 4.2 Tab Components

#### 4.2.1 Pipelines Tab

**Features**:
- List of all pipelines with columns: ID, Main Task, Status, Created At, Event Count
- Status color-coding: raw (gray), segmented (yellow), inferred (orange), ready (green)
- Detail view modal for selected pipeline
- "Process New Sessions" button
- Filter by status
- Search by main task or ID
- Trigger automation plan creation

**Angular Component**:
```typescript
@Component({
  selector: 'pcos-pipelines',
  template: `
    <div class="pipelines-dashboard">
      <div class="toolbar">
        <button (click)="processSessions()">Process New Sessions</button>
        <input type="text" placeholder="Search pipelines..." [(ngModel)]="searchText" />
        <select [(ngModel)]="filterStatus">
          <option value="">All Statuses</option>
          <option value="raw">Raw</option>
          <option value="segmented">Segmented</option>
          <option value="inferred">Inferred</option>
          <option value="ready">Ready</option>
        </select>
      </div>
      
      <table class="pipeline-table">
        <thead>
          <tr>
            <th>ID</th>
            <th>Main Task</th>
            <th>Status</th>
            <th>Created At</th>
            <th>Event Count</th>
            <th>Actions</th>
          </tr>
        </thead>
        <tbody>
          <tr *ngFor="let pipeline of pipelines | async" 
              [class.selected]="pipeline.id === selectedId"
              (click)="selectPipeline(pipeline.id)">
            <td>{{ pipeline.id | slice:0:8 }}</td>
            <td>{{ pipeline.main_task }}</td>
            <td [class.status-{{pipeline.status}}]="true">{{ pipeline.status }}</td>
            <td>{{ pipeline.created_at | date:'short' }}</td>
            <td>{{ pipeline.raw_event_count }}</td>
            <td>
              <button (click)="createAutomation(pipeline.id)">Create Automation</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  `
})
export class PipelinesComponent {
  pipelines = this.api.getPipelines();
  selectedId: string | null = null;
  
  selectPipeline(id: string) {
    this.selectedId = id;
  }
  
  createAutomation(pipelineId: string) {
    this.api.createAutomation(pipelineId).subscribe();
  }
}
```

#### 4.2.2 Bots Tab

**Features**:
- List of registered bot tools
- Detail view with full script content
- Manual bot registration (upload Python script)
- Edit metadata without modifying script
- Delete bot (with confirmation)
- Show references from active automation plans

#### 4.2.3 Automations Tab

**Features**:
- List of automation plans with columns: ID, Name, Pipeline ID, Status, Created At
- Status color-coding: planned (blue), building (cyan), ready (green), running (purple), completed (success), failed (error)
- Detail view showing full plan structure
- Trigger plan execution from "ready" status
- View agent reasoning traces
- Duplicate plan for modification

#### 4.2.4 Agents Tab

**Features**:
- List of agent runs with columns: Agent Name, Plan ID, Status, Started At, Duration, LLM Calls
- Detail view with expandable reasoning trace
- Filter by agent name, status, or time range
- Export reasoning traces as JSON

#### 4.2.5 Monitoring Tab

**Features**:
- System health metrics: CPU usage, memory usage, disk space, database size
- Pipeline ingestion statistics
- Agent execution statistics
- Live log viewer
- Clear old data functionality

#### 4.2.6 Settings Tab

**Features**:
- LM Studio endpoint URL configuration
- LM Studio API key configuration
- OpenAdapt captures directory path
- Background poll interval (seconds)
- Idle gap threshold (seconds) for segmentation
- Privacy filter list (app names/window titles to exclude)
- All settings persisted to `~/.pcos/config.json`

### 4.3 Angular Configuration

```typescript
// app.routes.ts
export const routes: Route[] = [
  { path: '', redirectTo: 'pipelines', pathMatch: 'full' },
  { path: 'pipelines', component: PipelinesComponent },
  { path: 'bots', component: BotsComponent },
  { path: 'automations', component: AutomationsComponent },
  { path: 'agents', component: AgentsComponent },
  { path: 'monitoring', component: MonitoringComponent },
  { path: 'settings', component: SettingsComponent },
];
```

```typescript
// app.config.ts
export const appConfig: ApplicationConfig = {
  providers: [
    provideZoneChangeDetection({ eventCoalescing: true }),
    provideHttpClient(),
    provideRouter(routes),
  ]
};
```

### 4.4 Responsive Design

- Minimum resolution: 1280×720
- Desktop-optimized layout
- Dark-themed UI with developer tooling aesthetics
- Consistent header across all pages
- Responsive table layouts

### 4.5 API Integration

```typescript
// api.service.ts
@Injectable({ providedIn: 'root' })
export class ApiService {
  private baseUrl = 'http://127.0.0.1:8000/api';

  constructor(private http: HttpClient) {}

  // Pipeline endpoints
  getPipelines(limit = 50): Observable<any> { ... }
  getPipeline(id: string): Observable<any> { ... }
  getPipelineSubtasks(id: string): Observable<any> { ... }
  processPipelines(): Observable<any> { ... }
  
  // Automation endpoints
  getAutomations(): Observable<any> { ... }
  createAutomation(pipelineId: string): Observable<any> { ... }
  
  // Agent endpoints
  getAgentRuns(limit = 100): Observable<any> { ... }
  getAgentTrace(runId: string): Observable<any> { ... }
  
  // Bot endpoints
  getBotTools(): Observable<any> { ... }
  
  // Settings endpoints
  getSettings(): Observable<any> { ... }
  updateSettings(settings: any): Observable<any> { ... }
}
```

### 4.6 State Management

- **Angular Signals** for reactive state management
- **Central Store** for normalized API responses
- **Caching** for read-only operations with TTL
- **Time-travel debugging** support for development

### 4.7 Error Handling

- **404 Errors**: Graceful "not found" message
- **500 Errors**: Error summary with request ID
- **Network Failures**: Retry logic (max 3 retries, exponential backoff)
- **Developer Console**: Inspect API calls and errors

---

## 5. Configuration Management

### 5.1 Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `PCOS_LM_STUDIO_URL` | `http://127.0.0.1:1234/v1` | LM Studio endpoint |
| `PCOS_LM_MODEL` | `gemma-4-e4b-it-ultra-uncensored-heretic` | Model name for LLM |
| `PCOS_DB_PATH` | `backend/pcos_memory.db` | SQLite database path |
| `PCOS_CAPTURES_DIR` | `~/.openadapt/captures/` | OpenAdapt captures directory |
| `PCOS_POLL_INTERVAL_SECONDS` | `120` | Background poll interval |
| `PCOS_IDLE_GAP_SECONDS` | `300` | Segmentation idle gap threshold |
| `PCOS_LOG_LEVEL` | `INFO` | Log level |

### 5.2 Configuration File

**Path**: `~/.pcos/config.json`

**Schema**:
```json
{
  "lm_studio_url": "http://127.0.0.1:1234/v1",
  "lm_model": "gemma-4-e4b-it-ultra-uncensored-heretic",
  "db_path": "backend/pcos_memory.db",
  "captures_dir": "~/.openadapt/captures/",
  "poll_interval_seconds": 120,
  "idle_gap_seconds": 300,
  "log_level": "INFO",
  "privacy_filter": ["App1", "App2", "Window Title"],
  "screenshot_capture_enabled": true,
  "raw_retention_hours": 24
}
```

### 5.3 Validation

- URL format validation
- Positive integer for intervals
- Valid file paths
- Non-empty lists for privacy filter

---

## 6. Security Considerations

### 6.1 Privacy

- **Local-Only Processing**: All inference uses local LM Studio
- **Privacy Filter**: Pre-configured exclusion list for apps/windows
- **Local Storage**: All user data stored locally (SQLite, config files)
- **No External Transmission**: No data sent to external servers unless explicitly configured

### 6.2 Security

- **No Hardcoded Credentials**: API keys from environment/config
- **File Permissions**: Config files with 600 on Unix
- **Bot Sandboxing**: Future - sandboxed Python environment for bot execution
- **Input Validation**: All user input validated before processing

### 6.3 Audit Trail

- **Agent Runs**: Full reasoning trace stored in `agent_runs` table
- **Pipeline Processing**: Each pipeline tracks its source DB path
- **Bot Usage**: `run_count` and `success_count` tracked for each bot

---

## 7. Testing Strategy

### 7.1 Unit Tests

- **EventLoader**: Multi-DB scanning, privacy filtering, timestamp normalization
- **StepAnnotator**: Action type classification, keystroke coalescing
- **SubtaskGrouper**: Heuristic grouping, boundary detection
- **PipelineAnnotator**: LLM annotation, confidence clamping
- **BotBuilder**: Script generation, self-review loop

### 7.2 Integration Tests

- **End-to-End Pipeline**: Recording → Ingestion → Automation Plan
- **Agent Orchestration**: PipelineReader → BotPlanner → BotBuilder
- **API Endpoints**: All CRUD operations for pipelines, automations, bots

### 7.3 Property-Based Tests (for correctness properties)

See **Section 2.7** and **Section 3.9** for correctness properties that can be tested.

---

## 8. File Layout

### 8.1 Backend Structure

```
backend/app/
├── agents/                    # Agent implementations
│   ├── __init__.py
│   ├── base_agent.py          # BaseAgent class with ReAct loop
│   ├── pipeline_reader.py     # Pipeline Reader Agent
│   ├── bot_planner.py         # Bot Planner Agent
│   └── bot_builder.py         # Bot Builder Agent
├── ai/                        # AI/LLM components
│   ├── __init__.py
│   ├── intent_inference.py    # LLM client and inference
│   └── pipeline_annotator.py  # Subtask + pipeline annotation
├── collectors/                # Data collection
│   ├── __init__.py
│   ├── openadapt_client.py    # OpenAdapt DB reader
│   └── event_loader.py        # EventLoader class
├── db/                        # Database operations
│   ├── __init__.py
│   ├── memory_store.py        # SQLite connection
│   ├── pipeline_store.py      # Pipeline CRUD
│   └── automation_store.py    # Automation, agent, bot CRUD
├── executor/                  # Runtime execution
│   ├── __init__.py
│   └── orchestrator.py        # Top-level orchestration
├── models/                    # Data models
│   ├── __init__.py
│   ├── pipeline.py            # Pipeline, Subtask, Step
│   └── task_tree.py           # TaskTree, AutomationPlan, BotSpec
├── processing/                # Pipeline ingestion
│   ├── __init__.py
│   ├── pipeline_ingestion.py  # Top-level ingestion orchestrator
│   ├── segmentation.py        # Segmentation heuristics
│   ├── step_annotator.py      # Raw events → PipelineSteps
│   ├── subtask_grouper.py     # Steps → PipelineSubtasks
│   ├── world_state.py         # World state tracking
│   └── privacy.py             # Privacy filtering
└── main.py                    # FastAPI application
```

### 8.2 Frontend Structure

```
frontend/src/
├── app/
│   ├── app.config.ts          # Angular config
│   ├── app.routes.ts          # Route definitions
│   ├── app.ts                 # Root component
│   ├── app.html               # Root template
│   ├── api.service.ts         # HTTP client service
│   ├── pipelines/             # Pipelines tab
│   │   ├── pipelines.ts
│   │   └── pipelines.html
│   ├── bots/                  # Bots tab
│   │   ├── bots.ts
│   │   └── bots.html
│   ├── automations/           # Automations tab
│   │   ├── automations.ts
│   │   └── automations.html
│   ├── agents/                # Agents tab
│   │   ├── agents.ts
│   │   └── agents.html
│   ├── monitoring/            # Monitoring tab
│   │   ├── monitoring.ts
│   │   └── monitoring.html
│   └── settings/              # Settings tab
│       ├── settings.ts
│       └── settings.html
├── main.ts                    # Application entry point
└── styles.css                 # Global styles
```

---

## 9. Deployment

### 9.1 Prerequisites

- **Python 3.11+** (for backend)
- **Node.js 18+** (for Angular frontend)
- **LM Studio** running with OpenAI-compatible API
- **OpenAdapt** configured with capture directory

### 9.2 Setup

**Backend**:
```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

**Frontend**:
```bash
cd frontend
npm install
ng serve
```

### 9.3 Configuration

1. Set environment variables (see Section 5.1)
2. Create config file at `~/.pcos/config.json`
3. Configure LM Studio model and URL
4. Configure OpenAdapt captures directory path
5. Configure privacy filter list

---

## 10. Future Enhancements

### 10.1 Execution Layer (Out of Scope for Current Cycle)

- **EXEC-1**: Bot runtime execution engine (PyAutoGUI-based)
- **EXEC-2**: Web agent execution via browser-use library
- **EXEC-3**: Bot tool registry with versioning and dependencies
- **EXEC-4**: Context passing between bots (shared memory/state)

### 10.2 Advanced Features

- **ADV-1**: Real-time pipeline visualization during recording
- **ADV-2**: User feedback loop (mark steps as correct/incorrect)
- **ADV-3**: Bot template library and marketplace
- **ADV-4**: Multi-user support with authentication
- **ADV-5**: Cloud synchronization of pipelines and bots

### 10.3 Testing & Validation

- **TEST-1**: Automated property-based tests for all correctness properties
- **TEST-2**: Integration test suite for end-to-end flows
- **TEST-3**: Performance benchmarking suite

### 10.4 Documentation & Support

- **DOC-1**: Interactive tutorial for first-time users
- **DOC-2**: Context-sensitive help system
- **DOC-3**: API documentation with Swagger/OpenAPI
- **DOC-4**: Video tutorials and demo recordings

---

## 11. Summary

PCOS is a comprehensive AI-powered automation platform with:

1. **Pipeline Ingestion & Inference Layer** - Converts raw OpenAdapt recordings into structured Pipeline objects
2. **Agent Orchestration Layer** - Uses ReAct pattern agents to create automation plans
3. **Frontend Dashboard** - Angular-based desktop application with 6 tabs

**Key Features**:
- Privacy-first (local LLM only)
- Agent/Bot separation of concerns
- ReAct pattern for all agents
- Idempotent processing
- Structured interfaces for bots
- Comprehensive frontend dashboard

**Current Status**: Design phase complete. Ready for implementation.
