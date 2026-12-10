# PCOS — Requirements
**Personal Cognitive Operating System - Complete Architecture**
Date: 2026-08-05
Revision: 2026-08-06 (Expanded to include Frontend Dashboard)

---

## Scope

This document defines requirements for the complete PCOS system architecture across three main layers:

1. **Pipeline Ingestion & Inference** — Converts raw OpenAdapt recordings into structured Pipeline objects with LLM annotation
2. **Agent Orchestration Layer** — Converts Pipeline objects into executable automation plans using AI agents (PipelineReader, BotPlanner, BotBuilder)
3. **Frontend Dashboard** — Angular-based desktop application with tabs for Pipelines, Bots, Automations, Agents, Monitoring, Settings

The system enables users to record desktop tasks, automatically parse them into structured workflows, orchestrate AI agents to build automation bots, and manage everything through a unified interface.

---

## Glossary

- **PCOS**: Personal Cognitive Operating System — the AI-powered automation platform
- **OpenAdapt**: Desktop event capture library that records mouse, keyboard, and screen events
- **Pipeline**: Structured representation of a recorded user session, broken into main task, subtasks, and steps
- **PipelineStep**: Atomic action within a subtask (click, type, navigate, scroll, read, wait)
- **PipelineSubtask**: Logical group of steps that accomplish one sub-goal
- **Bot**: Python script implementing computer control via PyAutoGUI or browser-use
- **Bot Tool**: Registered bot script with standardized `run(context) -> result` interface
- **Orchestrator Agent**: LLM-driven reasoning engine that plans and coordinates automation tasks
- **Automation Plan**: Ordered sequence of steps (bots, LLM calls, web agent) to automate a pipeline
- **LM Studio**: Local LLM server providing OpenAI-compatible API at `http://127.0.0.1:1234/v1`
- **ReAct**: Reasoning + acting pattern where agents alternate between thought and tool use
- **Privacy Filter**: Pre-configured list of apps/windows to exclude from capture and processing

---

## System Overview

PCOS is an AI-powered automation platform with a three-layer architecture:

```
┌─────────────────────────────────────────────────────────────────┐
│                    PCOS Platform                                  │
│                                                                  │
│  ┌──────────────────────────────────────────────────────────┐   │
│  │  LAYER 1: PIPELINE INGESTION & INFERENCE                 │   │
│  │     - Reads OpenAdapt SQLite DBs                          │   │
│  │     - Parses raw events into structured Pipeline objects  │   │
│  │     - Uses local LLM for intent annotation                │   │
│  └──────────────────────────────────────────────────────────┘   │
│                              ↓                                  │
│  ┌──────────────────────────────────────────────────────────┐   │
│  │  LAYER 2: AGENT ORCHESTRATION                            │   │
│  │     - PipelineReader: Decomposes pipeline into tasks      │   │
│  │     - BotPlanner: Maps tasks to automation steps          │   │
│  │     - BotBuilder: Generates bot scripts                   │   │
│  │     - All use ReAct pattern with local LLM                │   │
│  └──────────────────────────────────────────────────────────┘   │
│                              ↓                                  │
│  ┌──────────────────────────────────────────────────────────┐   │
│  │  LAYER 3: FRONTEND DASHBOARD (Angular)                   │   │
│  │     - Pipelines tab: View and manage recorded workflows  │   │
│  │     - Bots tab: Register and manage automation scripts   │   │
│  │     - Automations tab: Plan and run automation sequences │   │
│  │     - Agents tab: Monitor agent reasoning traces          │   │
│  │     - Monitoring tab: System health and performance       │   │
│  │     - Settings tab: Configure PCOS parameters             │   │
│  └──────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────┘
```

**Data Flow:**
1. User performs task → OpenAdapt records raw events
2. Pipeline ingestion reads and structures the recording
3. Agent orchestration creates automation plan from structured pipeline
4. Frontend provides visibility and control throughout the pipeline

---

## Functional Requirements

### Layer 1: Pipeline Ingestion & Inference

#### FR-L1-1: Multi-Session Database Support

- **FR-L1-1.1** The system must read ALL OpenAdapt SQLite databases found under `~/.openadapt/captures/`, not only the most recently modified one.
- **FR-L1-1.2** The system must track which sessions have already been processed (via `processed_sessions` table) and skip them on subsequent runs.
- **FR-L1-1.3** Processing the same session twice must be a no-op — it must not create duplicate pipelines or alter existing pipeline data.

#### FR-L1-2: Event Normalization

- **FR-L1-2.1** Raw events must be loaded with their Unix float timestamps preserved exactly (no rounding or conversion).
- **FR-L1-2.2** Events matching the privacy exclusion list (app name or window title) must be filtered out before any processing or storage.
- **FR-L1-2.3** Consecutive keystroke events targeting the same window must be coalesced into a single `type` step containing the full typed text.
- **FR-L1-2.4** Each raw event must map to exactly one `PipelineStep` with an `action_type` of: `click`, `type`, `navigate`, `scroll`, `read`, or `wait`.
- **FR-L1-2.5** Events with null or empty window titles must be excluded from processing (noise events).

#### FR-L1-3: Pipeline Segmentation

- **FR-L1-3.1** A flat event stream must be split at idle gaps exceeding 300 seconds (configurable via `PCOS_IDLE_GAP_SECONDS`).
- **FR-L1-3.2** Within a segment, steps must be grouped into `PipelineSubtask` objects using at minimum two of these signals:
  - App category switch (browser, editor, terminal, comms, docs, design, social, ai)
  - Time pause > 30 seconds
  - Form submission detection (Enter on form element or click on submit-type button)
  - URL domain change in browser context
- **FR-L1-3.3** Every `PipelineStep` must belong to exactly one `PipelineSubtask`. No step may be duplicated or dropped during grouping.
- **FR-L1-3.4** Segments with fewer than 5 events must be skipped without error (too noisy to be meaningful).

#### FR-L1-4: LLM Annotation

- **FR-L1-4.1** Each `PipelineSubtask` must be annotated with: `name` (≤5 words), `description` (1–2 sentences), `is_deterministic` (bool), `requires_llm` (bool), `requires_web_agent` (bool).
- **FR-L1-4.2** The full `Pipeline` must be annotated with: `main_task` (≤10 words), `main_intent` (2–3 sentences), `confidence` (float in [0.0, 1.0]).
- **FR-L1-4.3** LLM calls must use the local LM Studio endpoint (`http://127.0.0.1:1234/v1` by default, configurable via `PCOS_LM_STUDIO_URL`).
- **FR-L1-4.4** If the LLM is unavailable, the pipeline must still be created with empty annotation fields rather than failing. The `status` must be set to `segmented` (not `inferred` or `ready`) to indicate incomplete annotation.
- **FR-L1-4.5** LLM inference must NOT include raw event data (OCR text, screenshots) — only app context, action types, and window titles.

#### FR-L1-5: Validation & Storage

- **FR-L1-5.1** A pipeline must not be saved if it has zero subtasks.
- **FR-L1-5.2** A pipeline must not be saved if any subtask has zero steps.
- **FR-L1-5.3** Steps within each subtask must be in ascending timestamp order.
- **FR-L1-5.4** `confidence` must be clamped to [0.0, 1.0] before saving (any out-of-range value becomes 0.0 or 1.0).
- **FR-L1-5.5** The full `Pipeline` object must be serialized to JSON and stored in `pipelines.pipeline_json`.
- **FR-L1-5.6** The `status` field must only advance forward: `raw → segmented → inferred → ready`. It must never regress.
- **FR-L1-5.7** The `source_db_path` must be recorded exactly as the file path where the OpenAdapt session was found.

#### FR-L1-6: Pipeline Ingestion API

- **FR-L1-6.1** `GET /api/pipelines` must return a list of pipeline summaries with: `id`, `main_task`, `status`, `created_at`, `raw_event_count`.
- **FR-L1-6.2** `GET /api/pipelines/{id}` must return the full pipeline JSON object.
- **FR-L1-6.3** `GET /api/pipelines/{id}/subtasks` must return the list of subtasks for a pipeline (with full step details).
- **FR-L1-6.4** `POST /api/pipelines/process` must trigger immediate ingestion of all unprocessed sessions and return the count and IDs of newly created pipelines.
- **FR-L1-6.5** `GET /api/pipelines/{id}/events` must return all raw events for a pipeline (for debugging and audit).

#### FR-L1-7: Background Processing

- **FR-L1-7.1** The system must poll for new OpenAdapt sessions every 120 seconds (configurable via `PCOS_POLL_INTERVAL_SECONDS`).
- **FR-L1-7.2** The background poller must catch all exceptions without crashing the server.
- **FR-L1-7.3** If processing fails for one session, other sessions must continue to be processed.

---

### Layer 2: Agent Orchestration Layer

#### FR-L2-1: Agent Execution Pattern

- **FR-L2-1.1** Every orchestrator agent must use the ReAct (Reasoning → Tool Call → Reasoning → Result) pattern via the local LLM.
- **FR-L2-1.2** Agents must not directly invoke `pyautogui`, `subprocess`, or any system I/O. Only LLM calls and tool calls are permitted from agents.
- **FR-L2-1.3** Every agent run must be logged to the `agent_runs` table with: `agent_name`, `plan_id`, `started_at`, `finished_at`, `status`, `input_summary`, `output_summary`, `reasoning_trace`, `llm_call_count`.
- **FR-L2-1.4** Agent reasoning traces must be stored in full in `agent_runs.reasoning_trace` and accessible via API.

#### FR-L2-2: Pipeline Reader Agent

- **FR-L2-2.1** The Pipeline Reader Agent must consume a `Pipeline` and produce a `TaskTree` containing one `TaskNode` per pipeline subtask.
- **FR-L2-2.2** Each `TaskNode` must have: `id`, `name`, `description`, `depends_on` (list of prior node IDs), `estimated_type` (`deterministic` | `llm_required` | `web_required`), `inputs` (list of data key names), `outputs` (list of data key names).
- **FR-L2-2.3** Nodes in the `TaskTree` must be in topological order — no node appears before any of its dependencies.
- **FR-L2-2.4** The agent must set `requires_research: true` in the `TaskTree` if any subtask involves a website or tool not previously automated.
- **FR-L2-2.5** The Pipeline Reader must respect `is_deterministic`, `requires_llm`, `requires_web_agent` flags from the Pipeline subtask annotations.

#### FR-L2-3: Bot Planner Agent

- **FR-L2-3.1** The Bot Planner Agent must map every `TaskNode` to a `PlanStep` with a `step_type` of: `existing_bot`, `new_bot`, `llm_inline`, or `web_agent`.
- **FR-L2-3.2** The planner must check the `bot_tools` registry and prefer `existing_bot` over `new_bot` when a suitable bot already exists.
- **FR-L2-3.3** Every `PlanStep` with `step_type=new_bot` must include a `bot_spec` dict containing: `name` (snake_case), `description`, `input_params`, `output_keys`, `required_capabilities`, `target_app`.
- **FR-L2-3.4** Every `PlanStep` with `step_type=llm_inline` must include a `llm_prompt` string template using `{variable_name}` syntax for dynamic inputs.
- **FR-L2-3.5** The `AutomationPlan` steps must be in topological order matching the `TaskTree` dependencies.
- **FR-L2-3.6** The planner must set `plan_status: planned` when creating the plan, even if some bots have not yet been built.

#### FR-L2-4: Bot Builder Agent

- **FR-L2-4.1** The Bot Builder Agent must generate a Python script for each `new_bot` step that implements `run(context: dict) -> dict`.
- **FR-L2-4.2** Every generated bot script must return `{"status": "error", "data": {}, "error": "<message>"}` on any exception — it must never raise an unhandled exception.
- **FR-L2-4.3** The bot builder must perform a self-review pass and apply fixes before registering the script.
- **FR-L2-4.4** If the LLM fails to generate a bot script, a stub fallback script (with `NotImplementedError`) must be registered instead. The step status must be set to `failed`.
- **FR-L2-4.5** Completed bots must be registered to the `bot_tools` table with their `name`, `description`, `interface_json`, and `script_content`.
- **FR-L2-4.6** Bot script interface must NEVER change: `def run(context: dict) -> dict` returning `{"status": "success" | "error", "data": dict, "error": str | None}`.

#### FR-L2-5: Automation Plan Lifecycle API

- **FR-L2-5.1** `GET /api/automations` must return a list of automation plan summaries (id, plan_name, status, created_at, step_count).
- **FR-L2-5.2** `GET /api/automations/{id}` must return the full plan JSON.
- **FR-L2-5.3** `POST /api/automations/create/{pipeline_id}` must trigger the full orchestration sequence (Reader → Planner → Builder) and return the resulting plan ID and status.
- **FR-L2-5.4** `GET /api/bot_tools` must return the list of registered bot tool names and descriptions.
- **FR-L2-5.5** `POST /api/automations/run/{plan_id}` must execute the automation plan (future scope).
- **FR-L2-5.6** `GET /api/agent_runs` must return a list of all agent run summaries.
- **FR-L2-5.7** `GET /api/agent_runs/{id}/trace` must return the full reasoning trace for a specific agent run.

#### FR-L2-6: Idempotency & Deduplication

- **FR-L2-6.1** Orchestration (Reader → Planner → Builder) on the same pipeline ID must reuse existing bots rather than creating duplicates.
- **FR-L2-6.2** If a bot with the same `name` already exists in the registry, the builder must reuse it instead of overwriting.
- **FR-L2-6.3** Re-running orchestration must not modify existing bot scripts unless they are marked for rebuild.

---

### Layer 3: Frontend Dashboard

#### FR-L3-1: Dashboard Layout

- **FR-L3-1.1** The dashboard must provide navigation tabs for: Pipelines, Bots, Automations, Agents, Monitoring, Settings.
- **FR-L3-1.2** The layout must be responsive and work on desktop monitors (minimum 1280×720 resolution).
- **FR-L3-1.3** The dashboard must use a clean, dark-themed UI consistent with developer tooling aesthetics.
- **FR-L3-1.4** All pages must include a consistent header with PCOS branding and user session indicators.

#### FR-L3-2: Pipelines Tab

- **FR-L3-2.1** The Pipelines tab must display a list of all pipelines with columns: ID, Main Task, Status, Created At, Event Count.
- **FR-L3-2.2** Status must be color-coded: `raw` (gray), `segmented` (yellow), `inferred` (orange), `ready` (green).
- **FR-L3-2.3** Clicking a pipeline must open a modal or detail view showing: full pipeline JSON, subtasks with steps, LLM annotations, confidence score.
- **FR-L3-2.4** The tab must include a "Process New Sessions" button that triggers the background pipeline ingestion.
- **FR-L3-2.5** Users can filter pipelines by status (raw, segmented, inferred, ready).
- **FR-L3-2.6** Users can search pipelines by main task or ID.
- **FR-L3-2.7** Users can trigger automation plan creation from any ready pipeline.

#### FR-L3-3: Bots Tab

- **FR-L3-3.1** The Bots tab must display a list of all registered bot tools with columns: Name, Description, Last Used, Status.
- **FR-L3-3.2** Users can click a bot to view its full script content, input/output schema, and usage statistics.
- **FR-L3-3.3** Users can manually register a new bot by uploading a Python script file.
- **FR-L3-3.4** Users can edit a bot's metadata (name, description) without modifying the script content.
- **FR-L3-3.5** Users can delete a bot (with confirmation dialog).
- **FR-L3-3.6** The bot list must show which bots are currently referenced by active automation plans.

#### FR-L3-4: Automations Tab

- **FR-L3-4.1** The Automations tab must display a list of all automation plans with columns: ID, Name, Pipeline ID, Status, Created At.
- **FR-L3-4.2** Status must be color-coded: `planned` (blue), `building` (cyan), `ready` (green), `running` (purple), `completed` (success), `failed` (error).
- **FR-L3-4.3** Clicking an automation plan must show the full plan structure: ordered steps, step types (existing_bot, new_bot, llm_inline, web_agent), input/output mappings.
- **FR-L3-4.4** Users can trigger plan execution from the `ready` status.
- **FR-L3-4.5** Users can view agent reasoning traces for each step during plan creation.
- **FR-L3-4.6** Users can duplicate an existing plan to create a modified version.

#### FR-L3-5: Agents Tab

- **FR-L3-5.1** The Agents tab must display a list of all agent runs with columns: Agent Name, Plan ID, Status, Started At, Duration, LLM Calls.
- **FR-L3-5.2** Users can click an agent run to view its full reasoning trace (multi-step think/tool calls).
- **FR-L3-5.3** Users can filter agent runs by agent name, status, or time range.
- **FR-L3-5.4** The reasoning trace must be displayed as an expandable tree or timeline.
- **FR-L3-5.5** Users can export agent reasoning traces as JSON for debugging.

#### FR-L3-6: Monitoring Tab

- **FR-L3-6.1** The Monitoring tab must display system health metrics: CPU usage, memory usage, disk space, database size.
- **FR-L3-6.2** The tab must show recent pipeline ingestion statistics: sessions processed today, pipelines created, average processing time.
- **FR-L3-6.3** The tab must show recent agent execution statistics: plans created today, bots built, LLM call counts.
- **FR-L3-6.4** The tab must include a live log viewer showing recent system events (pipeline ingestion, agent runs, bot builds).
- **FR-L3-6.5** Users can clear old data (with confirmation and cleanup options).

#### FR-L3-7: Settings Tab

- **FR-L3-7.1** The Settings tab must allow users to configure LM Studio endpoint URL.
- **FR-L3-7.2** The Settings tab must allow users to configure LM Studio API key.
- **FR-L3-7.3** The Settings tab must allow users to configure OpenAdapt captures directory path.
- **FR-L3-7.4** The Settings tab must allow users to configure background poll interval (seconds).
- **FR-L3-7.5** The Settings tab must allow users to configure idle gap threshold (seconds) for segmentation.
- **FR-L3-7.6** The Settings tab must allow users to configure the privacy filter list (app names/window titles to exclude).
- **FR-L3-7.7** All settings must be persisted to a configuration file (`~/.pcos/config.json`).
- **FR-L3-7.8** Settings must validate before saving (e.g., valid URL format, positive integer for intervals).

#### FR-L3-8: API Service Integration

- **FR-L3-8.1** The frontend must communicate with the backend only through the `/api/` REST endpoints defined in FR-L1-6 and FR-L2-5.
- **FR-L3-8.2** All API responses must be properly handled with success/error states.
- **FR-L3-8.3** The frontend must handle 404 errors gracefully (show "not found" message).
- **FR-L3-8.4** The frontend must handle 500 errors gracefully (show error summary, include request ID if available).
- **FR-L3-8.5** The frontend must implement retry logic for transient network errors (max 3 retries, exponential backoff).
- **FR-L3-8.6** The frontend must cache GET responses for read-only operations (pipelines list, bots list) with appropriate TTL.

---

## Non-Functional Requirements

### NFR-1: Privacy

- **NFR-1.1** No pipeline data (event content, OCR text, window titles) may be sent to any cloud LLM. All inference must use the local LM Studio endpoint.
- **NFR-1.2** Events matching the pre-capture exclusion list must be filtered at load time, before any processing or storage.
- **NFR-1.3** All user data must be stored locally on the user's machine (SQLite database, configuration files).
- **NFR-1.4** The system must not transmit any data to external servers unless explicitly configured by the user.

### NFR-2: Correctness

- **NFR-2.1** The pipeline processing loop must be idempotent — running it N times on the same data must produce the same result as running it once.
- **NFR-2.2** Orchestration (Reader → Planner → Builder) on the same pipeline ID must reuse existing bots rather than creating duplicates.
- **NFR-2.3** The frontend must display accurate, up-to-date information from the backend (no stale caches without user consent).
- **NFR-2.4** Bot scripts must NEVER modify their own source files after registration — they are immutable once registered.

### NFR-3: Resilience

- **NFR-3.1** LLM unavailability must degrade gracefully — pipelines get partial annotation, plans get stub bots — but the system must not crash.
- **NFR-3.2** A single bot build failure must not abort the entire orchestration run. Other bots must continue building.
- **NFR-3.3** The background pipeline ingestion poller must run every 120 seconds (configurable) and catch all exceptions without crashing the server.
- **NFR-3.4** Network failures during frontend API calls must not crash the application — the UI must handle errors gracefully.
- **NFR-3.5** Database locks must be handled with retry logic (max 3 retries, 1 second apart).

### NFR-4: Observability

- **NFR-4.1** Every agent reasoning trace must be stored in full in `agent_runs.reasoning_trace` and accessible via API.
- **NFR-4.2** Pipeline `status` and plan `status` must accurately reflect the current processing state at all times.
- **NFR-4.3** The system must log all errors to a structured log file (`~/.pcos/logs/system.log`).
- **NFR-4.4** The frontend must include a developer console for inspecting API calls and errors.
- **NFR-4.5** Performance metrics must be collected: processing time per pipeline, agent run time per step, LLM call latency.

### NFR-5: Performance

- **NFR-5.1** Pipeline ingestion for a typical session (100-500 events) must complete within 60 seconds on a modern machine.
- **NFR-5.2** The frontend must load and display the pipelines list within 2 seconds for up to 1000 pipelines.
- **NFR-5.3** Agent reasoning traces must be streamed to the UI as they are generated (not batched at the end).
- **NFR-5.4** Bot script generation must timeout after 30 seconds if the LLM is not responding.

### NFR-6: Maintainability

- **NFR-6.1** All configuration must be externalized to configuration files, not hardcoded.
- **NFR-6.2** All AI prompts must be externalized to template files for easy iteration.
- **NFR-6.3** The frontend must use Angular's dependency injection for loose coupling.
- **NFR-6.4** The backend must use clear module boundaries (collectors, processing, ai, agents, db, models).

---

## Data Model Contracts

### Pipeline status progression
```
raw → segmented → inferred → ready
```
- `raw`: created, no processing done
- `segmented`: events split into subtasks, no LLM annotation yet
- `inferred`: LLM annotation complete
- `ready`: validated and available for orchestration

### AutomationPlan status progression
```
planned → building → ready → running → completed | failed
```
- `planned`: created, some bot steps may not be built
- `building`: bot builder in progress
- `ready`: all steps have built bots or are llm_inline/web_agent
- `running`: executor is active (future scope)
- `completed` / `failed`: terminal states (future scope)

### Bot script interface (invariant)
```python
def run(context: dict) -> dict:
    # Always returns:
    return {"status": "success" | "error", "data": dict, "error": str | None}
```
This interface must never change. All bots registered in `bot_tools` must implement it.

### Frontend State Management

- The frontend must use Angular Signals for reactive state management.
- All API responses must be normalized and stored in a central store.
- The frontend must support time-travel debugging for development.

---

## Future Capabilities (Out of Scope for Current Cycle)

These capabilities are acknowledged but NOT required for the current implementation cycle:

### Execution Layer
- **EXEC-1** Bot runtime execution engine (PyAutoGUI-based)
- **EXEC-2** Web agent execution via browser-use library
- **EXEC-3** Bot tool registry with versioning and dependencies
- **EXEC-4** Context passing between bots (shared memory/state)

### Advanced Features
- **ADV-1** Real-time pipeline visualization during recording
- **ADV-2** User feedback loop (mark steps as correct/incorrect)
- **ADV-3** Bot template library and marketplace
- **ADV-4** Multi-user support with authentication
- **ADV-5** Cloud synchronization of pipelines and bots

### Testing & Validation
- **TEST-1** Automated property-based tests for all correctness properties
- **TEST-2** Integration test suite for end-to-end flows
- **TEST-3** Performance benchmarking suite

### Documentation & Support
- **DOC-1** Interactive tutorial for first-time users
- **DOC-2** Context-sensitive help system
- **DOC-3** API documentation with Swagger/OpenAPI
- **DOC-4** Video tutorials and demo recordings

---

## System Boundaries

### What is IN scope
- Pipeline ingestion from OpenAdapt recordings
- LLM-based annotation and inference
- Agent orchestration (Reader → Planner → Builder)
- Bot script generation with self-review
- SQLite database storage and management
- REST API endpoints for all layers
- Angular frontend dashboard with all 6 tabs
- Local configuration management
- Background processing poller

### What is OUT of scope
- Bot runtime execution (execution engine implementation)
- Web agent execution (browser-use library integration)
- Multi-user authentication and access control
- Cloud synchronization and backup
- Real-time collaborative editing
- Deployment infrastructure (Docker, Kubernetes manifests)
- CI/CD pipelines
- Monitoring infrastructure (Prometheus, Grafana dashboards)

### What is FUTURE scope
- Execution layer (EXEC-1 through EXEC-4)
- Advanced features (ADV-1 through ADV-5)
- Testing and validation infrastructure (TEST-1 through TEST-3)
- Documentation and support system (DOC-1 through DOC-4)

---

## Integration Points

### Layer 1 → Layer 2
- **Pipeline** objects from ingestion serve as input to orchestration
- **Pipeline.status** field controls whether orchestration can proceed (`ready` status required)
- **Subtask annotations** (`is_deterministic`, `requires_llm`, `requires_web_agent`) guide agent decisions

### Layer 2 → Layer 1
- **Bot registry** from orchestration influences bot reuse in ingestion pipeline
- **Agent run logs** provide visibility into processing decisions

### Layer 3 (Frontend) ↔ Layer 1 & 2
- Frontend provides UI for all Layer 1 and Layer 2 operations
- Frontend polls backend for status updates (pipelines, automations, agents)
- Frontend sends user commands to backend (process sessions, create plans, execute bots)

---

## Configuration

### Environment Variables
- `PCOS_LM_STUDIO_URL`: LM Studio endpoint URL (default: `http://127.0.0.1:1234/v1`)
- `PCOS_LM_MODEL`: Model name for LLM calls (default: `gemma-4-e4b-it-ultra-uncensored-heretic`)
- `PCOS_DB_PATH`: SQLite database path (default: `backend/pcos_memory.db`)
- `PCOS_CAPTURES_DIR`: OpenAdapt captures directory (default: `~/.openadapt/captures/`)
- `PCOS_POLL_INTERVAL_SECONDS`: Background poll interval (default: `120`)
- `PCOS_IDLE_GAP_SECONDS`: Segmentation idle gap threshold (default: `300`)
- `PCOS_LOG_LEVEL`: Log level (default: `INFO`)

### Configuration File
- Path: `~/.pcos/config.json`
- Contains: All settings from Environment Variables plus additional UI preferences
- Schema must be validated on load

---

## Compliance

### Privacy Compliance
- All processing occurs locally on user's machine
- No telemetry or usage data collection by default
- Users can opt-in to anonymous analytics (future)

### Security Compliance
- No hardcoded credentials or API keys
- Configuration files must have appropriate file permissions (600 on Unix)
- Bot scripts run in sandboxed Python environment (future)

### Accessibility Compliance (Future)
- Frontend must meet WCAG 2.1 AA standards
- Keyboard navigation must be fully functional
- Screen reader support must be implemented
