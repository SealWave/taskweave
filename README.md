# PCOS — Personal Cognitive Operating System

> Local-first workflow capture and planning prototype. Live automation execution is currently disabled for safety.

---

## What Is This?

PCOS is a local-first desktop automation prototype. It can ingest recordings, build editable pipelines, create agent plans, and preview a saved plan through a deterministic simulation. The simulation never runs a bot, opens a browser, contacts YouTube, or verifies a real outcome. Live generated-code execution is disabled until isolation and approval controls exist. A non-local model provider can be configured; do not assume data stays on-device when using one.

The full loop:

1. **Record** — OpenAdapt captures every action you take (clicks, keystrokes, screen context)
2. **Ingest** — PCOS reads the recording, segments it into steps and subtasks, and annotates it using a local LLM
3. **Understand** — A Pipeline Reader AI agent decomposes your task into a structured plan
4. **Plan** — A Bot Planner AI agent proposes task steps using LM Studio
5. **Build** — Supported planned steps become typed bot drafts compiled from their matching recorded pipeline subtask. Unsupported actions become explicit manual-review stop steps. PCOS does not execute model-generated Python.
6. **Simulate** — Preview dependency order and failure/skip behavior, then inspect the saved result; live execution is not available yet

---

## Quick Start

### Prerequisites

- Python 3.11+
- LM Studio or another supported model provider for real planning (not needed for the seeded demo)
- OpenAdapt for real capture (not needed for the seeded demo)

### Setup

```bash
# Clone and enter the project
cd /path/to/pcos

# Create and activate a venv
python3 -m venv .venv
source .venv/bin/activate  # Linux/Mac
.venv\Scripts\activate     # Windows

# Install backend dependencies
pip install -r backend/requirements.txt

# Start the backend
cd backend
uvicorn app.main:app --reload
```

The API is now at `http://127.0.0.1:8000`.

### Visible YouTube demo

The demo is sample data, not a recording or a live browser run. To launch locally from the repository root:

```bash
python backend/scripts/seed_youtube_demo.py  # safe to repeat; fixed demo IDs
npm install
npm --prefix frontend install
npm run build
npm run electron
```

Open **Pipelines** (the default tab), select **Open YouTube in Firefox**, then **View Automation Plan**. In **Automations**, click **Simulate plan**. Events and the explicit **simulated / verification not performed** result remain in saved history after restarting. **AI Monitor → By Plan** shows labeled sample planning traces. The demo does not register an executable bot.

For a packaged Linux directory, run `npm run build && frontend/node_modules/.bin/electron-builder --linux dir`, then launch `dist-electron/linux-unpacked/pcos`. The packaged app seeds the same demo into its own writable user-data database on startup. It bundles the Python virtual environment and backend source as resources; the build is platform-specific. On Linux without a display, use `xvfb-run -a env WAYLAND_DISPLAY= XDG_SESSION_TYPE=x11 dist-electron/linux-unpacked/pcos --no-sandbox --disable-gpu --ozone-platform=x11 --remote-debugging-port=9222` in one terminal, then `npm run smoke:ui` in another to assert the rendered pipeline → plan → simulation flow. Forcing X11 matters if the host normally runs Wayland. The debugging port is for local test runs only, not normal use.

### Start LM Studio

1. Open LM Studio
2. Load any model (Gemma 4B, Llama 3.2, Mistral, etc.)
3. Start the local server — it listens on `http://127.0.0.1:1234/v1` by default

If your model name or port differs, set environment variables:
```bash
export PCOS_LM_STUDIO_URL=http://127.0.0.1:1234/v1
export PCOS_LM_MODEL=your-model-name
```

### Record a Task with OpenAdapt

```bash
# Start a recording
openadapt record "Post on LinkedIn"

# ... do the task ...

# Stop recording with Ctrl+C
```

OpenAdapt saves the session to `~/.openadapt/captures/`.

### Ingest the Recording

```bash
# Trigger pipeline processing via API
curl -X POST http://localhost:8000/api/pipelines/process
```

Or wait — the background poller automatically picks up new recordings every 2 minutes.

### Build the Automation

```bash
# See your pipelines
curl http://localhost:8000/api/pipelines

# Create an automation plan for a pipeline
curl -X POST http://localhost:8000/api/automations/create/<pipeline_id>

# See the plan
curl http://localhost:8000/api/automations/<plan_id>
```

### Run Tests

```bash
cd backend
../.venv/bin/python -m pytest tests/ -q
cd ../frontend && npm test -- --watch=false
```

---

## API Reference

### Pipelines (Sub-System 1)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/pipelines` | List all pipelines with summary info |
| GET | `/api/pipelines/{id}` | Full pipeline JSON including all subtasks and steps |
| GET | `/api/pipelines/{id}/subtasks` | Just the subtasks for a pipeline |
| POST | `/api/pipelines/process` | Manually trigger ingestion of all unprocessed sessions |

### Automations (Sub-System 2)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/automations` | List all automation plans |
| GET | `/api/automations/{id}` | Full plan JSON including all steps |
| GET | `/api/automations/{id}/permission_review` | Read-only review of claimed capabilities and execution blockers; never grants execution |
| POST | `/api/automations/create/{pipeline_id}` | Run full orchestration for a pipeline |
| POST | `/api/automations/{plan_id}/simulate` | Persist a safe simulation run |
| GET | `/api/automations/{plan_id}/simulation_runs` | List saved simulation runs |
| GET | `/api/automation_runs/{run_id}` | Persisted simulation result |
| GET | `/api/automation_runs/{run_id}/events` | SSE replay; disconnect does not cancel the saved run |
| POST | `/api/automations/{plan_id}/execute` | Disabled (403) |

### Agent Runs & Bots

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/agent_runs` | List all agent execution logs |
| GET | `/api/agent_runs/{id}/trace` | Full reasoning trace for a specific agent run |
| GET | `/api/bot_tools` | List all registered bot tool names |
| POST | `/api/bot_tools/{name}/run` | Disabled (403) |

### Workflow drafts and AI profiles

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/workflows/drafts` | Create a typed workflow draft |
| GET/PUT | `/api/workflows/drafts/{id}` | Read or edit a draft with `expected_version` |
| POST | `/api/workflows/drafts/{id}/publish` | Validate and publish an immutable revision |
| GET | `/api/workflows/revisions/{id}` | Read a published revision |
| GET | `/api/conversations/{subject_type}/{subject_id}` | Read ordered conversation events |
| POST/GET | `/api/model_profiles` | Save or list model profiles |
| GET/PUT | `/api/model_profiles/{id}` | Read or edit one profile |
| POST/GET | `/api/agent_definitions` | Save or list user-defined agents |
| GET/PUT | `/api/agent_definitions/{id}` | Read or edit one agent definition |
| POST | `/api/agent_definitions/{id}/run` | Run a defined agent without tools |
| POST | `/api/agent_teams/run` | Run two to four defined agents in order with handoffs |
| POST | `/api/ai/calls` | Make one model call with a selected profile |

Profile records contain a model name, endpoint, and optionally an environment-variable name for the credential. They never contain the credential value. For example, create a local profile with `POST /api/model_profiles` and JSON `{"name":"Local","provider":"lm_studio","base_url":"http://127.0.0.1:1234/v1","model":"your-model"}`. Use its returned `id` as `model_profile_id` in `POST /api/ai/calls` with `{"model_profile_id":"<id>","prompt":"Summarize this text"}`. The returned `run_id` can be read at `/api/conversations/run/<run_id>`.

For different planning models, send `{"model_profiles":{"pipeline_reader":"<profile-id>","bot_planner":"<profile-id>"}}` to `POST /api/automations/create/{pipeline_id}`. Omit any role to use the existing global model configuration. A new bot step is bound to a task ID in the source pipeline and produces a versioned typed draft. The plan and draft must still be reviewed and published separately; bot drafts do not yet have their own permission and run controls.

To run a bounded team, send `{"agent_ids":["<first-agent-id>","<second-agent-id>"],"prompt":"Draft and review this request"}` to `POST /api/agent_teams/run`. The second agent receives the first agent's structured result. Read the returned `run_id` at `/api/conversations/run/<run_id>`. Tool-enabled team agents are currently rejected; a team run cannot execute a bot or change the computer.

### Legacy (MVP endpoints kept for dashboard compatibility)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/tasks` | Segmented tasks from legacy system |
| GET | `/api/bots` | Bot candidates from legacy synthesis |
| GET | `/api/world_state` | Current world state snapshot |
| GET/POST | `/api/settings` | Privacy settings |
| GET | `/api/audit_logs` | Privacy audit log |
| POST | `/api/purge` | Manually trigger raw data purge |

---

## Project Layout

```
pcos/
├── backend/
│   ├── app/
│   │   ├── main.py                  # FastAPI app + all routes
│   │   ├── models/
│   │   │   ├── pipeline.py          # Pipeline, PipelineSubtask, PipelineStep
│   │   │   └── task_tree.py         # TaskTree, AutomationPlan, BotSpec, PlanStep
│   │   ├── collectors/
│   │   │   ├── event_loader.py      # Multi-session OpenAdapt DB reader
│   │   │   └── openadapt_client.py  # Legacy single-session reader
│   │   ├── processing/
│   │   │   ├── pipeline_ingestion.py # Top-level ingestion orchestrator
│   │   │   ├── step_annotator.py    # Raw events → PipelineSteps
│   │   │   ├── subtask_grouper.py   # PipelineSteps → PipelineSubtasks
│   │   │   ├── segmentation.py      # Legacy segmenter (kept)
│   │   │   └── world_state.py       # World state tracker
│   │   ├── ai/
│   │   │   ├── pipeline_annotator.py # LLM annotation for pipelines
│   │   │   └── intent_inference.py  # Legacy intent inference (kept)
│   │   ├── agents/
│   │   │   ├── base_agent.py        # ReAct loop base class
│   │   │   ├── pipeline_reader.py   # Pipeline → TaskTree agent
│   │   │   ├── bot_planner.py       # TaskTree → AutomationPlan agent
│   │   │   └── bot_builder.py       # BotSpec → Python script agent
│   │   ├── executor/
│   │   │   └── orchestrator.py      # Runs Reader→Planner→Builder pipeline
│   │   └── db/
│   │       ├── memory_store.py      # Core SQLite setup
│   │       ├── pipeline_store.py    # Pipeline CRUD
│   │       └── automation_store.py  # Plans, agent_runs, bot_tools CRUD
│   └── tests/                       # Backend tests
├── frontend/                        # Angular dashboard
├── electron/                        # Desktop shell and packaged startup
├── docs/
│   └── superpowers/
│       ├── specs/                   # Architecture + design documents
│       └── plans/                   # Implementation plan
└── pcos_document.md                 # Original vision document
```

---

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `PCOS_LM_STUDIO_URL` | `http://127.0.0.1:1234/v1` | LM Studio API base URL |
| `PCOS_LM_MODEL` | `gemma-4-e4b-it-ultra-uncensored-heretic` | Model name to use |
| `PCOS_DB_PATH` | `backend/pcos_memory.db` | SQLite path; packaged app sets this to Electron user data |

---

## Privacy

Local model routing is available, but this prototype does not yet provide full capture consent, credential redaction, encryption, or a permissioned execution runtime. Configure model providers with care: cloud providers can receive pipeline content. The seeded demo contains only synthetic sample data.

The privacy filter (`settings.pre_capture_exclusions`) runs at event load time — before any data is processed or stored. Default exclusions: `1Password, Bitwarden, Keepass, KeePassXC, Private Browsing, Incognito`.

Raw events are auto-purged after 24 hours by default (configurable via `/api/settings`).

### Checking a desktop task result

In Agents & task bots, enter **Expected result text** before preparing the typed
workflow. Use a complete line that appears only when the intended task succeeds,
for example `Task added`. Review the criterion in the draft before publishing.
Changing it requires preparing and publishing a new draft. PCOS also checks an initial screenshot to confirm the expected success line was absent before execution.

This optional check uses Tesseract installed on the backend machine, available as
`tesseract` on PATH, with its default English language data. PCOS does not install
it automatically. Missing text recognition, changed screen dimensions or missing
text fails the check. It reads a fresh approved screenshot after all actions, and
does not store the recognized desktop text in the audit record. Whole-screen text
matching checks visible evidence only; avoid generic text that might already
appear elsewhere. Packaged Linux/KDE acceptance of this feature is still pending.
