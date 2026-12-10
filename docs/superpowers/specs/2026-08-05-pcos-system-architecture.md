# PCOS — System Architecture Overview
**Personal Cognitive Operating System**
Date: 2026-08-05

---

## What This System Is

PCOS is an AI-powered automation platform. The core loop is:

1. **Record** — OpenAdapt captures raw desktop events (mouse, keyboard, screen) as a user performs a task.
2. **Ingest & Understand** — PCOS reads that recording, parses it into a structured pipeline, and uses local LLMs to infer what task was performed, what the subtasks were, and what a good automation of it would look like.
3. **Orchestrate** — AI agents with chain-of-thought reasoning take that pipeline and a todo list, then plan and build an automation.
4. **Execute** — Bots (computer-control scripts) execute the automation steps. The bots serve as *tools* to the orchestrating agents — they handle raw I/O (clicking, typing, screen reading) while agents handle reasoning.

The LinkedIn post example end-to-end:
- User records: open LinkedIn → pick topic → generate image via local LLM → write post → upload image → publish
- PCOS ingests the recording and produces a structured pipeline with labeled steps
- Orchestrator agent reads the pipeline, decomposes it into a todo list, and builds bots for each step
- On next run, the orchestrator runs the bots in sequence, passing context between them (topic → image prompt → post copy → upload)

---

## Sub-System Map

```
┌─────────────────────────────────────────────────────────────────┐
│                        PCOS Platform                            │
│                                                                 │
│  ┌──────────────────────────────────────────────────────────┐   │
│  │  1. PIPELINE INGESTION & INFERENCE                       │   │
│  │     OpenAdapt DB → Event Parser → Segmenter →           │   │
│  │     Intent Inferrer → Structured Pipeline               │   │
│  └──────────────────────────────────────────────────────────┘   │
│                              ↓                                  │
│  ┌──────────────────────────────────────────────────────────┐   │
│  │  2. AGENT ORCHESTRATION LAYER                            │   │
│  │     Pipeline Reader → Task Decomposer → Todo Builder →  │   │
│  │     Research Agent → Bot Planner → Bot Builder Agent    │   │
│  └──────────────────────────────────────────────────────────┘   │
│                              ↓                                  │
│  ┌──────────────────────────────────────────────────────────┐   │
│  │  3. BOT RUNTIME & COMPUTER CONTROL                       │   │
│  │     PyAutoGUI / OpenAdapt replayer / Screen Vision →    │   │
│  │     Bot Tool Registry → Bot Executor                    │   │
│  └──────────────────────────────────────────────────────────┘   │
│                              ↓                                  │
│  ┌──────────────────────────────────────────────────────────┐   │
│  │  4. WEB AGENT (Browser-Use)                              │   │
│  │     browser-use library → Headless Chrome →             │   │
│  │     Web LLM Prompter (ChatGPT, etc.) →                  │   │
│  │     Web Scraper / Data Gatherer                         │   │
│  └──────────────────────────────────────────────────────────┘   │
│                                                                 │
│  ┌──────────────────────────────────────────────────────────┐   │
│  │  5. MEMORY & STATE (existing + extended)                 │   │
│  │     SQLite: raw_events, tasks, subtasks, pipelines,     │   │
│  │     bots, agent_runs, world_state                       │   │
│  └──────────────────────────────────────────────────────────┘   │
│                                                                 │
│  ┌──────────────────────────────────────────────────────────┐   │
│  │  6. LOCAL LLM GATEWAY (LM Studio)                        │   │
│  │     OpenAI-compatible API on :1234                      │   │
│  │     Used by: all agents, intent inference, bot synthesis│   │
│  └──────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────┘
```

---

## Sub-Systems — Brief Descriptions

### 1. Pipeline Ingestion & Inference
Reads raw OpenAdapt recordings. Parses action/window events into temporal segments. Applies LLM-based intent inference to label each segment with a task name, subtask list, and confidence score. Outputs a `Pipeline` object — a structured, replayable description of what the user did and why. **This is the data source for everything else.**

See: `2026-08-05-pipeline-ingestion-design.md`

### 2. Agent Orchestration Layer
The brain. Receives a `Pipeline` and produces an executable automation plan. Contains:
- **Task Decomposer** — reads the pipeline, produces a hierarchical task/subtask tree
- **Research Agent** — can use the Web Agent (sub-system 4) or local tools to gather data needed for the automation (e.g., what LinkedIn's post API looks like, what image sizes it accepts)
- **Bot Planner** — decides which subtasks need bots vs. direct LLM calls vs. web agent
- **Bot Builder Agent** — writes, tests, and registers bots for each subtask

Agents use chain-of-thought prompting (multi-step reasoning with scratchpad) via the local LLM. They are kept strictly separate from the bots they create.

See: `2026-08-05-agent-orchestration-design.md`

### 3. Bot Runtime & Computer Control
Bots are Python scripts that expose a simple `run(context) -> result` interface. They use PyAutoGUI for mouse/keyboard, MSS or PIL for screen capture, and OpenAdapt replayer for event replay. Bots are registered in the DB and called as tools by the Orchestration Layer. **Bots do not reason — they execute.**

See: `2026-08-05-bot-runtime-design.md` *(future)*

### 4. Web Agent
Uses the `browser-use` Python library (wraps Playwright + LLM). Handles:
- Prompting web-based LLMs (ChatGPT, Claude.ai, Gemini, etc.) — used when local LLM is insufficient for a specific subtask
- Web scraping for research
- Web form filling / social media posting via browser automation

The Web Agent is a specialized bot — it exposes the same `run(context) -> result` interface but operates entirely in a browser context.

See: `2026-08-05-web-agent-design.md` *(future)*

### 5. Memory & State
SQLite remains the store. Schema will be extended with:
- `pipelines` table — structured pipeline objects
- `agent_runs` table — log of every agent reasoning trace
- `bot_tools` table — registered bot tools with their interfaces
- `automation_plans` table — the orchestrator's todo lists

### 6. Local LLM Gateway
LM Studio running an OpenAI-compatible server at `http://127.0.0.1:1234/v1`. All agents and inference modules talk to this. The model is configurable via `PCOS_LM_STUDIO_URL`. No cloud LLM calls by default — the Web Agent can optionally be pointed at a web-based LLM through browser-use when local capacity is insufficient.

---

## Agent Taxonomy

Agents in this system fall into two strict categories — they must never be mixed:

| Category | Role | Has Reasoning | Has Computer Access |
|---|---|---|---|
| **Orchestrator Agents** | Plan, decompose, build bots | Yes (CoT) | No — they call bots as tools |
| **Bots / Execution Agents** | Execute specific actions | No | Yes (mouse, keyboard, screen, browser) |

This separation is intentional. Orchestrators are LLM-driven reasoning engines. Bots are dumb, deterministic executors. The interface between them is a typed `ToolCall` — the orchestrator specifies what to do and with what parameters; the bot just does it and returns a result.

---

## Build Order

The two systems to build first, in order:

1. **Pipeline Ingestion & Inference** — without this, agents have no input data
2. **Agent Orchestration Layer** — depends on structured pipelines from (1)

Bots and the Web Agent are built in parallel after (2) because the orchestration layer defines the `ToolCall` interface that bots must implement.

---

## What Exists Today (MVP Baseline)

| Component | Status | Location |
|---|---|---|
| OpenAdapt event reader | ✅ Basic | `collectors/openadapt_client.py` |
| World state tracker | ✅ Basic | `processing/world_state.py` |
| Task segmentation (boundary detection) | ⚠️ Partial | `processing/segmentation.py` |
| Intent inference (LLM) | ✅ Working | `ai/intent_inference.py` |
| Bot synthesis (script gen) | ⚠️ Stub | `processing/routing.py` |
| Structured pipeline object | ❌ Missing | — |
| Agent orchestration | ❌ Missing | — |
| Bot tool registry & executor | ❌ Missing | — |
| Web agent | ❌ Missing | — |
| Multi-session pipeline storage | ❌ Missing | — |
