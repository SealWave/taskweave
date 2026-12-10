# Agent Orchestration Layer — Design
**PCOS Sub-System 2**
Date: 2026-08-05

---

## Purpose

Receive a `Pipeline` from Sub-System 1 and turn it into a working, executable automation. This layer handles all reasoning. It decomposes tasks, researches unknowns, plans which bots to build, and produces the bot code. Bots are treated as tools — the orchestrator calls them; it does not become one.

---

## Core Principle: Strict Agent/Bot Separation

```
Orchestrator Agents          Bots (Execution Tools)
─────────────────────        ──────────────────────
- Have LLM reasoning         - Have computer access
- Call bots as tools         - Execute exactly what they're told
- Plan, research, decide     - No reasoning, no decisions
- Cannot touch keyboard/     - Cannot call other agents
  mouse/screen directly      - Return structured results
```

An orchestrator agent calling a bot looks like this:
```python
result = await tool_registry.call("linkedin_navigate_to_post_editor", context={})
# result = {"status": "success", "url": "https://linkedin.com/post/new", "screenshot": "..."}
```

The bot does not decide anything. The orchestrator decides everything.

---

## Agent Roster

### 1. Pipeline Reader Agent
**Input:** Pipeline object  
**Output:** TaskTree (hierarchical decomposition)  
**Reasoning:** Single CoT pass — reads the pipeline and asks "what is the user trying to do and what are the discrete subtasks?"  
**LLM calls:** 1 per pipeline

```python
TaskTree = {
    "main_task": str,
    "goal": str,           # what success looks like
    "subtasks": [
        {
            "id": str,
            "name": str,
            "description": str,
            "depends_on": list[str],    # subtask ids this depends on
            "estimated_type": str,      # "deterministic" | "llm_required" | "web_required"
            "inputs": list[str],        # what data this step needs from prior steps
            "outputs": list[str],       # what data this step produces for later steps
        }
    ]
}
```

### 2. Research Agent
**Input:** TaskTree  
**Output:** ResearchReport (answers to unknowns discovered during planning)  
**Reasoning:** Multi-step ReAct loop — identifies unknowns, issues tool calls to investigate, synthesizes findings  
**Tools available:**
- `web_search(query) -> results` — searches the web via browser-use
- `web_fetch(url) -> content` — fetches a page via browser-use
- `local_kb_lookup(topic) -> facts` — checks previously gathered knowledge in the DB

**When does it run?**
Not every pipeline needs research. The Pipeline Reader flags `requires_research: true` when it detects:
- A step involves a website the system hasn't automated before
- A step requires data the system doesn't have (API endpoints, UI selectors, form structure)
- A step involves a tool (image generator, LLM) with unknown parameters

**LLM calls:** Variable (ReAct loop, 2–10 iterations typical)

### 3. Bot Planner Agent
**Input:** TaskTree + ResearchReport  
**Output:** AutomationPlan (todo list of bots to build/call)  
**Reasoning:** Single structured pass — maps each TaskTree subtask to either:
  - An existing registered bot (check bot registry first)
  - A new bot to be built
  - A direct LLM call (no bot needed, agent handles it inline)
  - A web agent call (browser-use, treated as a special bot)

```python
AutomationPlan = {
    "pipeline_id": str,
    "steps": [
        {
            "id": str,
            "name": str,
            "type": "existing_bot" | "new_bot" | "llm_inline" | "web_agent",
            "bot_id": str | None,        # if existing_bot
            "bot_spec": BotSpec | None,  # if new_bot
            "llm_prompt": str | None,    # if llm_inline
            "web_action": WebAction | None, # if web_agent
            "inputs": dict,              # parameter mapping from prior step outputs
            "outputs": list[str],        # keys this step will produce
        }
    ]
}
```

### 4. Bot Builder Agent
**Input:** BotSpec  
**Output:** Registered Bot (Python script + DB entry)  
**Reasoning:** Multi-step CoT — writes the bot script, reviews it, tests it in dry-run, registers it  
**LLM calls:** 2–4 (write → self-review → fix if needed → finalize)

This agent is the only one that writes code. It follows a strict pattern:

```python
BotSpec = {
    "name": str,                    # snake_case, e.g. "linkedin_open_post_editor"
    "description": str,
    "interface": {
        "inputs": dict[str, str],   # param_name -> type description
        "outputs": dict[str, str],  # key -> type description
    },
    "required_capabilities": list[str],  # ["mouse_click", "keyboard_type", "screenshot"]
    "target_app": str,
    "target_url": str | None,
}
```

Bot output contract (every generated bot must follow this):
```python
def run(context: dict) -> dict:
    """
    Returns:
        {"status": "success" | "error", "data": {...}, "error": str | None}
    """
```

### 5. Automation Executor (not an agent — the runtime)
Takes an `AutomationPlan` and executes it step by step, passing `outputs` from each step as `inputs` to the next. Handles errors, retries (configurable), and logs everything to `agent_runs`.

---

## Agent Architecture Pattern: Chain-of-Thought with Tool Calls

Each agent (except Executor) uses this pattern:

```
System Prompt (role + rules + output schema)
    +
User Prompt (input data: pipeline / task tree / etc.)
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

This is implemented as a simple synchronous ReAct loop — no framework (no LangChain, no LlamaIndex). Direct LM Studio API calls.

---

## File Layout

```
backend/app/
├── agents/
│   ├── __init__.py
│   ├── base_agent.py              (NEW — BaseAgent class with ReAct loop)
│   ├── pipeline_reader.py         (NEW — Pipeline Reader Agent)
│   ├── research_agent.py          (NEW — Research Agent)
│   ├── bot_planner.py             (NEW — Bot Planner Agent)
│   └── bot_builder.py             (NEW — Bot Builder Agent)
├── tools/
│   ├── __init__.py
│   ├── tool_registry.py           (NEW — ToolRegistry: register + call bots)
│   ├── web_search_tool.py         (NEW — browser-use web search wrapper)
│   ├── web_fetch_tool.py          (NEW — browser-use page fetch wrapper)
│   └── local_kb_tool.py           (NEW — local knowledge base lookup)
├── executor/
│   ├── __init__.py
│   └── automation_executor.py     (NEW — AutomationExecutor runtime)
├── db/
│   ├── memory_store.py            (extend with new tables)
│   ├── pipeline_store.py          (from Sub-System 1)
│   └── automation_store.py        (NEW — CRUD for AutomationPlan, agent_runs)
└── models/
    ├── pipeline.py                (from Sub-System 1)
    ├── task_tree.py               (NEW — TaskTree, AutomationPlan dataclasses)
    └── bot_spec.py                (NEW — BotSpec dataclass)
```

---

## DB Schema Changes

New table: `automation_plans`
```sql
CREATE TABLE IF NOT EXISTS automation_plans (
    id TEXT PRIMARY KEY,
    pipeline_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    status TEXT DEFAULT 'planned',   -- planned | running | completed | failed
    plan_json TEXT NOT NULL,
    FOREIGN KEY(pipeline_id) REFERENCES pipelines(id)
);
```

New table: `agent_runs`
```sql
CREATE TABLE IF NOT EXISTS agent_runs (
    id TEXT PRIMARY KEY,
    agent_name TEXT NOT NULL,         -- "pipeline_reader" | "research" | etc.
    plan_id TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT DEFAULT 'running',    -- running | completed | failed
    input_summary TEXT,               -- truncated JSON of inputs
    output_summary TEXT,              -- truncated JSON of outputs
    reasoning_trace TEXT,             -- full CoT scratchpad (for debugging)
    llm_call_count INTEGER DEFAULT 0,
    FOREIGN KEY(plan_id) REFERENCES automation_plans(id)
);
```

New table: `bot_tools`
```sql
CREATE TABLE IF NOT EXISTS bot_tools (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,        -- snake_case tool name
    description TEXT,
    interface_json TEXT NOT NULL,     -- inputs/outputs schema
    script_content TEXT NOT NULL,
    target_app TEXT,
    status TEXT DEFAULT 'active',     -- active | deprecated | failed
    created_at TEXT NOT NULL,
    last_run_at TEXT,
    run_count INTEGER DEFAULT 0,
    success_count INTEGER DEFAULT 0
);
```

---

## API Endpoints (new)

```
GET  /api/automations                     — list all automation plans
GET  /api/automations/{id}                — full plan JSON
POST /api/automations/create/{pipeline_id} — trigger orchestration for a pipeline
POST /api/automations/{id}/run            — execute an approved plan
GET  /api/automations/{id}/runs           — execution history for a plan
GET  /api/agent_runs                      — all agent run logs
GET  /api/agent_runs/{id}                 — full reasoning trace for a run
GET  /api/bot_tools                       — registered bot tools
POST /api/bot_tools/{name}/test           — dry-run a specific bot tool
```

---

## BaseAgent — Core Implementation

```python
class BaseAgent:
    def __init__(self, name: str, system_prompt: str, tools: list[Tool] = None):
        self.name = name
        self.system_prompt = system_prompt
        self.tools = {t.name: t for t in (tools or [])}
        self.client = get_lm_studio_client()
        self.reasoning_trace = []

    def run(self, user_prompt: str, max_iterations: int = 10) -> dict:
        messages = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        
        for i in range(max_iterations):
            response = self.client.chat.completions.create(
                model=get_model_name(),
                messages=messages,
                temperature=0.1,
                response_format={"type": "json_object"},
            )
            content = response.choices[0].message.content
            parsed = json.loads(content)
            self.reasoning_trace.append({"iteration": i, "response": parsed})
            
            # If agent wants a tool call
            if "tool_call" in parsed:
                tool_name = parsed["tool_call"]["name"]
                tool_args = parsed["tool_call"]["args"]
                if tool_name in self.tools:
                    tool_result = self.tools[tool_name].execute(tool_args)
                    messages.append({"role": "assistant", "content": content})
                    messages.append({"role": "user", "content": f"Tool result: {json.dumps(tool_result)}"})
                    continue
            
            # If agent is done
            if "result" in parsed:
                return parsed["result"]
            
            # Unexpected response — treat as done
            return parsed
        
        raise RuntimeError(f"Agent {self.name} exceeded max iterations")
```

---

## Orchestration Flow (end-to-end example)

LinkedIn post automation, step by step:

```
1. Pipeline arrives (status="ready"):
   - main_task: "Post on LinkedIn with AI-generated image"
   - subtasks: [navigate, pick_topic, generate_image, write_post, upload_image, publish]

2. Pipeline Reader Agent runs:
   - Reads pipeline → produces TaskTree
   - Identifies: pick_topic needs LLM, generate_image needs local LLM via browser-use,
     navigate/upload/publish are deterministic, write_post needs LLM

3. Research Agent runs (if required_research=True):
   - Queries: "LinkedIn post editor URL" → web search
   - Queries: "LinkedIn image upload button selector" → web fetch LinkedIn
   - Queries: "local LLM prompt for image generation" → local KB
   - Produces ResearchReport with selectors, URLs, prompt templates

4. Bot Planner Agent runs:
   - Maps each subtask to a bot or inline action:
     - navigate → new_bot: "linkedin_navigate_post_editor"
     - pick_topic → llm_inline (no bot, agent generates topic directly)
     - generate_image → web_agent (browser-use to prompt ChatGPT/local LLM UI)
     - write_post → llm_inline (agent writes copy directly)
     - upload_image → new_bot: "linkedin_upload_image"
     - publish → new_bot: "linkedin_click_publish"

5. Bot Builder Agent runs (for each new_bot):
   - Writes "linkedin_navigate_post_editor" → script using PyAutoGUI/browser-use
   - Self-reviews → fixes any issues
   - Registers to bot_tools table

6. AutomationPlan saved (status="planned")

7. User reviews in dashboard → approves

8. AutomationExecutor runs the plan:
   - Step 1: linkedin_navigate_post_editor() → {status: success, url: ...}
   - Step 2: llm_inline(pick_topic) → {topic: "Future of AI in healthcare"}
   - Step 3: web_agent(generate_image, prompt=topic) → {image_path: "/tmp/..."}
   - Step 4: llm_inline(write_post, topic=topic) → {post_text: "..."}
   - Step 5: linkedin_upload_image(image_path=image_path) → {status: success}
   - Step 6: linkedin_click_publish() → {status: success}
```

---

## Correctness Properties (for testing)

1. **Pipeline reader completeness** — every subtask in the input Pipeline appears in the output TaskTree. Nothing is dropped.
2. **Plan coverage** — every node in the TaskTree maps to exactly one step in the AutomationPlan. No subtask is unplanned.
3. **Dependency ordering** — the AutomationPlan steps must be topologically sorted by `depends_on`. No step runs before its dependencies.
4. **Bot interface contract** — every bot registered via BotBuilder must have a `run(context: dict) -> dict` function. Calling it without required inputs must return `{"status": "error", ...}`, not raise an exception.
5. **Agent isolation** — no orchestrator agent may directly call PyAutoGUI, subprocess, or any system I/O. Only bot tool calls and LLM calls are permitted.
6. **Reasoning trace persistence** — every agent run must save its full `reasoning_trace` to `agent_runs.reasoning_trace` before returning, even on failure.
7. **Idempotent planning** — running the planner twice on the same pipeline must produce the same AutomationPlan (same steps, same bot names). The second run must reuse existing bots rather than creating duplicates.

---

## Key Design Decisions

**Why no LangChain or LlamaIndex?**
Those frameworks add significant complexity and opinionated abstractions that fight against tight control of prompts and tool calls. A simple ReAct loop in `base_agent.py` is ~80 lines, fully debuggable, and gives complete visibility into what the LLM said at each step. The `reasoning_trace` column in `agent_runs` is only possible because we control every LLM call.

**Why is Research Agent optional?**
Most automations of a familiar site (LinkedIn, which the user has already recorded) don't need research — the pipeline already contains the selectors and URLs as events. Research runs only when `requires_research=True`, which keeps the common case fast (3 agent runs instead of 4) and avoids unnecessary web traffic.

**Why do bots return structured dicts instead of just running?**
Bots as tools need to pass data to the next step. `linkedin_navigate_post_editor` returns `{"url": "..."}` so the next step can verify it reached the right page. `generate_image` returns `{"image_path": "..."}` so `upload_image` knows what to upload. The structured return is what makes chaining possible.

**Why store reasoning traces?**
This is the most valuable debugging data in the system. When an agent makes a wrong plan, you need to see its chain of thought to understand why. Traces are truncated in the API response but stored in full in the DB. They also feed future fine-tuning data.

**Why local LLM only (no cloud)?**
The user's desktop activity is sensitive data. Sending it to a cloud LLM is a privacy violation by default. The local LM Studio gateway handles all inference. The Web Agent exception is explicit: it only sends the *prompt* (which the user controls) to web LLMs, never raw pipeline data.
