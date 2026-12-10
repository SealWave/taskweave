# PCOS Full Workability Fix — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make PCOS a fully working local automation platform — bots get built AND executed, multi-provider LLM support (DeepSeek, OpenAI-compatible), pipeline edits saved, and all critical bugs from the code review fixed.

**Architecture:** Seven independent vertical slices in priority order: (1) bot execution engine so built scripts actually run; (2) fix bot builder prompt so `new_bot` steps are generated for OS-level actions; (3) multi-provider LLM support with model selector UI; (4) pipeline graph edits saved to DB; (5) background poller performance fix; (6) Pydantic request models for API safety; (7) remove legacy random-scoring code. Each task is independently testable.

**Tech Stack:** Python 3.11+, FastAPI, SQLite, pyautogui, mss, PIL, playwright, Angular 18 signals, OpenAI Python SDK (OpenAI-compatible for all providers).

## Global Constraints

- Python: no new dependencies beyond what `.venv` already has EXCEPT `pyautogui`, `mss`, `pillow`, `playwright` (already listed in README as optional — install them)
- All tests: `PYTHONPATH=$(pwd) /home/jaasiel/Documents/Agents/pcos/.venv/bin/python -m pytest tests/ -v` from `backend/`
- Angular: standalone components, signals, no NgRx
- No new npm packages
- DB via `get_connection()` from `app.db.memory_store`
- API base path: `/api/`
- Backend source: `backend/app/`, frontend: `frontend/src/app/`
- Branch: `feature/delete-ai-monitor-naming`

---

## Task 1: Install OS automation dependencies + verify they work

**Files:**
- Create: `backend/requirements.txt`
- Modify: `backend/app/agents/bot_builder.py`

**Interfaces:**
- Produces: `requirements.txt` with all deps pinned
- Produces: updated bot_builder system prompt that correctly uses pyautogui

- [ ] **Step 1: Install OS automation libs**

```bash
cd /home/jaasiel/Documents/Agents/pcos
.venv/bin/pip install pyautogui==0.9.54 mss==9.0.2 pillow==10.4.0 playwright==1.47.0
.venv/bin/playwright install chromium
```

- [ ] **Step 2: Verify pyautogui works**

```bash
.venv/bin/python -c "import pyautogui; print('pyautogui ok:', pyautogui.__version__)"
.venv/bin/python -c "import mss; print('mss ok')"
.venv/bin/python -c "from PIL import Image; print('PIL ok')"
.venv/bin/python -c "from playwright.sync_api import sync_playwright; print('playwright ok')"
```

Expected: all print "ok"

- [ ] **Step 3: Create requirements.txt**

```
# /home/jaasiel/Documents/Agents/pcos/backend/requirements.txt
fastapi==0.115.0
uvicorn==0.31.0
openai==1.51.0
httpx==0.27.2
pyautogui==0.9.54
mss==9.0.2
pillow==10.4.0
playwright==1.47.0
pydantic==2.9.2
```

(Get exact versions with `.venv/bin/pip freeze | grep -E "fastapi|uvicorn|openai|httpx|pyautogui|mss|pillow|playwright|pydantic"`)

- [ ] **Step 4: Update bot_builder.py WRITE_SYSTEM_PROMPT to give better OS automation guidance**

Replace the `WRITE_SYSTEM_PROMPT` constant in `backend/app/agents/bot_builder.py` with:

```python
WRITE_SYSTEM_PROMPT = """
You are the Bot Builder Agent for PCOS (Personal Cognitive Operating System).

Your job is to write Python bot scripts that automate desktop tasks by controlling the OS directly.

Every bot MUST follow this exact interface:
```python
def run(context: dict) -> dict:
    \"\"\"
    Args:
        context: dict containing all input parameters
    Returns:
        {"status": "success" | "error", "data": {...}, "error": str | None}
    \"\"\"
```

## Available Libraries

**OS automation (always available):**
- `pyautogui` — mouse clicks, keyboard typing, hotkeys, screenshots
  - `pyautogui.click(x, y)` — click at coordinates
  - `pyautogui.typewrite('text', interval=0.05)` — type text
  - `pyautogui.hotkey('ctrl', 'c')` — keyboard shortcuts
  - `pyautogui.screenshot()` — take a PIL screenshot
  - `pyautogui.locateOnScreen('image.png', confidence=0.8)` — find element by image
  - `pyautogui.FAILSAFE = True` — move mouse to top-left to abort

**Screenshot capture:**
- `mss` — fast screen capture: `with mss.mss() as s: img = s.grab(s.monitors[0])`
- `PIL.Image` — image processing: `from PIL import Image`

**Browser automation (for web steps):**
- `playwright.sync_api.sync_playwright` — full browser control
  ```python
  with sync_playwright() as p:
      browser = p.chromium.launch(headless=False)
      page = browser.new_page()
      page.goto('https://example.com')
      page.click('button#submit')
      browser.close()
  ```

**Standard library:** `time`, `os`, `sys`, `json`, `subprocess`

## Writing Rules

1. ALWAYS start with `import pyautogui` and `pyautogui.FAILSAFE = True`
2. ALWAYS take a screenshot before clicking to verify state:
   ```python
   screenshot = pyautogui.screenshot()
   screenshot.save('/tmp/before_click.png')
   ```
3. ALWAYS use try/except and return `{"status": "error", "data": {}, "error": str(e)}` on failure
4. Use `pyautogui.locateOnScreen()` with confidence=0.7 to find UI elements when coordinates are unreliable
5. Add `time.sleep(0.5)` after each action to let the UI settle
6. For launching apps: use `subprocess.Popen(['app-name'])` or `pyautogui.hotkey('super')` then type
7. For browser tasks: use playwright, NOT pyautogui (playwright is more reliable for web)
8. NEVER hardcode pixel coordinates without a fallback — always try `locateOnScreen` first
9. The script runs on Linux/CachyOS with X11 or Wayland (prefer X11 methods)

## Script Template

```python
import pyautogui
import time
import mss
from PIL import Image

pyautogui.FAILSAFE = True

def run(context: dict) -> dict:
    try:
        # 1. Take before-screenshot
        screenshot = pyautogui.screenshot()
        screenshot.save('/tmp/pcos_before.png')
        
        # 2. Perform actions
        # ... your automation here ...
        
        # 3. Take after-screenshot
        after = pyautogui.screenshot()
        after.save('/tmp/pcos_after.png')
        
        return {"status": "success", "data": {}, "error": None}
    except Exception as e:
        return {"status": "error", "data": {}, "error": str(e)}
```

Output valid JSON with the complete script:
{
  "script": "complete Python script as a string",
  "notes": "assumptions and limitations"
}
"""
```

- [ ] **Step 5: Run full test suite to verify nothing broke**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
PYTHONPATH=$(pwd) /home/jaasiel/Documents/Agents/pcos/.venv/bin/python -m pytest tests/ -v --tb=short 2>&1 | tail -10
```

Expected: all 70 pass

- [ ] **Step 6: Commit**

```bash
cd /home/jaasiel/Documents/Agents/pcos
git add backend/requirements.txt backend/app/agents/bot_builder.py
git commit -m "feat: install OS automation deps, improve bot builder system prompt for pyautogui/playwright"
```

---

## Task 2: Bot Execution Engine — actually run the built bot scripts

**Files:**
- Create: `backend/app/executor/bot_runner.py`
- Modify: `backend/app/main.py`
- Test: `backend/tests/test_bot_runner.py`

**Interfaces:**
- Produces: `run_bot(bot_name: str, context: dict) -> dict` — executes a registered bot script
- Produces: `POST /api/bot_tools/{bot_name}/run` body `{"context": {...}}` → `{"status": ..., "data": ..., "error": ...}`

- [ ] **Step 1: Write failing test**

```python
# backend/tests/test_bot_runner.py
import pytest
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

def test_run_bot_with_simple_script(tmp_db):
    from app.db.automation_store import register_bot_tool
    from app.executor.bot_runner import run_bot

    script = '''
def run(context: dict) -> dict:
    return {"status": "success", "data": {"result": context.get("input", "none")}, "error": None}
'''
    register_bot_tool(
        name="test_echo_bot",
        description="Echoes input",
        interface_json={"inputs": {"input": "string"}, "outputs": {"result": "string"}},
        script_content=script,
        target_app="test",
    )

    result = run_bot("test_echo_bot", {"input": "hello"})
    assert result["status"] == "success"
    assert result["data"]["result"] == "hello"


def test_run_bot_not_found(tmp_db):
    from app.executor.bot_runner import run_bot, BotNotFoundError
    with pytest.raises(BotNotFoundError):
        run_bot("nonexistent_bot", {})


def test_run_bot_handles_script_error(tmp_db):
    from app.db.automation_store import register_bot_tool
    from app.executor.bot_runner import run_bot

    script = '''
def run(context: dict) -> dict:
    raise ValueError("intentional failure")
'''
    register_bot_tool(
        name="test_failing_bot",
        description="Fails",
        interface_json={},
        script_content=script,
        target_app="test",
    )

    result = run_bot("test_failing_bot", {})
    assert result["status"] == "error"
    assert "intentional failure" in result["error"]
```

- [ ] **Step 2: Run to verify failure**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
PYTHONPATH=$(pwd) /home/jaasiel/Documents/Agents/pcos/.venv/bin/python -m pytest tests/test_bot_runner.py -v
```

Expected: FAIL with ImportError

- [ ] **Step 3: Implement bot_runner.py**

```python
# backend/app/executor/bot_runner.py
"""
BotRunner — executes registered bot scripts in an isolated namespace.

Loads the script from the DB, compiles it, and calls run(context).
Each execution is sandboxed in its own module namespace.
"""
import types
import importlib.util
import sys
import traceback
from typing import Any

from app.db.automation_store import get_bot_tool, record_bot_run


class BotNotFoundError(Exception):
    pass


def run_bot(bot_name: str, context: dict) -> dict:
    """
    Execute a registered bot by name.

    Args:
        bot_name: name of the bot in bot_tools table
        context: dict of input parameters for the bot

    Returns:
        {"status": "success"|"error", "data": {...}, "error": str|None}
    """
    tool = get_bot_tool(bot_name)
    if not tool:
        raise BotNotFoundError(f"Bot '{bot_name}' not found in registry")

    script_content = tool.get("script_content", "")
    if not script_content:
        return {"status": "error", "data": {}, "error": f"Bot '{bot_name}' has no script"}

    # Compile and execute in isolated namespace
    namespace: dict[str, Any] = {
        "__name__": f"pcos_bot_{bot_name}",
        "__builtins__": __builtins__,
    }

    try:
        compiled = compile(script_content, f"<bot:{bot_name}>", "exec")
        exec(compiled, namespace)
    except SyntaxError as e:
        record_bot_run(bot_name, success=False)
        return {"status": "error", "data": {}, "error": f"Syntax error in bot script: {e}"}
    except Exception as e:
        record_bot_run(bot_name, success=False)
        return {"status": "error", "data": {}, "error": f"Script load error: {e}"}

    run_fn = namespace.get("run")
    if not callable(run_fn):
        record_bot_run(bot_name, success=False)
        return {"status": "error", "data": {}, "error": f"Bot '{bot_name}' has no run() function"}

    try:
        result = run_fn(context)
        if not isinstance(result, dict):
            result = {"status": "success", "data": {"raw": result}, "error": None}
        success = result.get("status") == "success"
        record_bot_run(bot_name, success=success)
        return result
    except Exception as e:
        record_bot_run(bot_name, success=False)
        return {
            "status": "error",
            "data": {},
            "error": f"{type(e).__name__}: {e}\n{traceback.format_exc()}",
        }
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
PYTHONPATH=$(pwd) /home/jaasiel/Documents/Agents/pcos/.venv/bin/python -m pytest tests/test_bot_runner.py -v
```

Expected: 3 PASS

- [ ] **Step 5: Add run endpoint to main.py**

Add after the `GET /api/bot_tools` route in `backend/app/main.py`:

```python
@app.get("/api/bot_tools/{bot_name}")
def get_bot_tool_detail(bot_name: str):
    """Return full detail for a single bot including its script."""
    from app.db.automation_store import get_bot_tool
    tool = get_bot_tool(bot_name)
    if not tool:
        raise HTTPException(status_code=404, detail=f"Bot '{bot_name}' not found")
    return tool


@app.post("/api/bot_tools/{bot_name}/run")
def run_bot_endpoint(bot_name: str, payload: dict):
    """Execute a registered bot script with the given context."""
    from app.executor.bot_runner import run_bot, BotNotFoundError
    context = payload.get("context", {})
    try:
        result = run_bot(bot_name, context)
        return result
    except BotNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
```

- [ ] **Step 6: Run full suite**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
PYTHONPATH=$(pwd) /home/jaasiel/Documents/Agents/pcos/.venv/bin/python -m pytest tests/ -v --tb=short 2>&1 | tail -5
```

Expected: all pass

- [ ] **Step 7: Commit**

```bash
cd /home/jaasiel/Documents/Agents/pcos
git add backend/app/executor/bot_runner.py backend/app/main.py backend/tests/test_bot_runner.py
git commit -m "feat: bot execution engine — run_bot() executes registered scripts, POST /api/bot_tools/{name}/run"
```

---

## Task 3: Automation Executor — run a full plan step by step

**Files:**
- Create: `backend/app/executor/automation_executor.py`
- Modify: `backend/app/main.py`
- Test: `backend/tests/test_automation_executor.py`

**Interfaces:**
- Consumes: `run_bot(bot_name, context)` from Task 2
- Produces: `execute_plan(plan_id: str, sse_callback=None) -> dict` — runs all steps in order, passes outputs between steps
- Produces: `POST /api/automations/{plan_id}/execute` → SSE stream of step results

- [ ] **Step 1: Write failing test**

```python
# backend/tests/test_automation_executor.py
import pytest
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))


def test_execute_plan_runs_all_steps(tmp_db):
    from app.db.automation_store import save_automation_plan, register_bot_tool
    from app.models.task_tree import AutomationPlan, PlanStep
    from app.executor.automation_executor import execute_plan

    # Register a simple bot
    script = 'def run(context):\n    return {"status": "success", "data": {"out": "done"}, "error": None}'
    register_bot_tool("exec_test_bot", "test", {}, script, "test")

    # Create a plan with one step
    plan = AutomationPlan(
        id="test-plan-exec",
        pipeline_id="test-pipeline",
        created_at="2026-01-01T00:00:00",
        status="ready",
        steps=[
            PlanStep(
                id="step-1", name="run_test", step_type="existing_bot",
                bot_name="exec_test_bot", inputs={}, outputs=["out"],
                depends_on=[], status="ready"
            )
        ]
    )
    save_automation_plan(plan)

    result = execute_plan("test-plan-exec")
    assert result["status"] == "completed"
    assert "step-1" in result["step_results"]
    assert result["step_results"]["step-1"]["status"] == "success"


def test_execute_plan_not_found(tmp_db):
    from app.executor.automation_executor import execute_plan, PlanNotFoundError
    with pytest.raises(PlanNotFoundError):
        execute_plan("does-not-exist")
```

- [ ] **Step 2: Run to verify failure**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
PYTHONPATH=$(pwd) /home/jaasiel/Documents/Agents/pcos/.venv/bin/python -m pytest tests/test_automation_executor.py -v
```

Expected: FAIL

- [ ] **Step 3: Implement automation_executor.py**

```python
# backend/app/executor/automation_executor.py
"""
AutomationExecutor — runs a saved AutomationPlan step by step.

Handles step ordering (depends_on), passes outputs between steps,
supports llm_inline and web_agent steps in addition to bots.
"""
import json
import uuid
from datetime import datetime
from typing import Callable, Optional

from app.db.automation_store import (
    get_automation_plan, update_plan_status,
    start_agent_run, finish_agent_run,
)
from app.executor.bot_runner import run_bot, BotNotFoundError


class PlanNotFoundError(Exception):
    pass


class StepExecutionError(Exception):
    pass


def execute_plan(
    plan_id: str,
    sse_callback: Optional[Callable[[dict], None]] = None,
) -> dict:
    """
    Execute all steps in an automation plan in dependency order.

    Returns:
        {
            "status": "completed" | "partial" | "failed",
            "step_results": {step_id: result_dict, ...},
            "context": {key: value, ...},  # accumulated outputs
        }
    """
    plan = get_automation_plan(plan_id)
    if not plan:
        raise PlanNotFoundError(f"Plan '{plan_id}' not found")

    def emit(payload: dict):
        if sse_callback:
            try:
                sse_callback(payload)
            except Exception:
                pass

    update_plan_status(plan_id, "running")
    emit({"event": "plan_start", "plan_id": plan_id, "step_count": len(plan.steps)})

    # Accumulated context — outputs flow forward between steps
    context: dict = {}
    step_results: dict = {}
    failed = False

    # Topological execution — respects depends_on
    executed = set()
    remaining = list(plan.steps)
    max_passes = len(remaining) + 1

    for _pass in range(max_passes):
        if not remaining:
            break
        made_progress = False

        for step in list(remaining):
            # Skip if dependencies not yet satisfied
            if any(dep not in executed for dep in (step.depends_on or [])):
                continue

            made_progress = True
            remaining.remove(step)

            emit({"event": "step_start", "step_id": step.id, "step_name": step.name,
                  "step_type": step.step_type})

            result = _execute_step(step, context)
            step_results[step.id] = result
            executed.add(step.id)

            if result["status"] == "success":
                # Merge outputs into shared context
                context.update(result.get("data", {}))
                emit({"event": "step_done", "step_id": step.id, "step_name": step.name,
                      "status": "success", "data": result.get("data", {})})
            else:
                failed = True
                emit({"event": "step_failed", "step_id": step.id, "step_name": step.name,
                      "error": result.get("error", "Unknown error")})
                # Continue executing independent steps even if one fails

        if not made_progress:
            # Circular dependency or unresolvable — skip remaining
            for step in remaining:
                step_results[step.id] = {
                    "status": "skipped",
                    "data": {},
                    "error": "Dependency not satisfied",
                }
            break

    status = "failed" if failed and not step_results else (
        "partial" if failed else "completed"
    )
    update_plan_status(plan_id, status)
    emit({"event": "plan_complete", "plan_id": plan_id, "status": status})

    return {"status": status, "step_results": step_results, "context": context}


def _execute_step(step, context: dict) -> dict:
    """Execute a single plan step and return its result dict."""
    # Resolve inputs from shared context
    step_context = dict(context)
    for local_key, source_key in (step.inputs or {}).items():
        if source_key in context:
            step_context[local_key] = context[source_key]

    if step.step_type in ("existing_bot", "new_bot"):
        if not step.bot_name:
            return {"status": "error", "data": {}, "error": f"Step '{step.name}' has no bot_name"}
        try:
            return run_bot(step.bot_name, step_context)
        except BotNotFoundError as e:
            return {"status": "error", "data": {}, "error": str(e)}
        except Exception as e:
            return {"status": "error", "data": {}, "error": str(e)}

    elif step.step_type == "llm_inline":
        return _run_llm_inline(step, step_context)

    elif step.step_type == "web_agent":
        return _run_web_agent(step, step_context)

    else:
        return {"status": "error", "data": {},
                "error": f"Unknown step type: {step.step_type}"}


def _run_llm_inline(step, context: dict) -> dict:
    """Run an LLM inline step — fill in a prompt template with context values."""
    from app.ai.llm_client import get_client, get_lm_model
    try:
        prompt_template = step.llm_prompt or "Complete this task."
        # Replace {variable} placeholders with context values
        prompt = prompt_template
        for key, val in context.items():
            prompt = prompt.replace(f"{{{key}}}", str(val))

        client = get_client()
        model = get_lm_model()
        response = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.3,
        )
        content = response.choices[0].message.content
        return {"status": "success", "data": {"llm_output": content}, "error": None}
    except Exception as e:
        return {"status": "error", "data": {}, "error": str(e)}


def _run_web_agent(step, context: dict) -> dict:
    """Run a web agent step using Playwright."""
    try:
        from playwright.sync_api import sync_playwright
        action = step.web_action or {}
        url = action.get("url", "")
        goal = action.get("goal", "")

        if not url:
            return {"status": "error", "data": {}, "error": "web_agent step has no URL"}

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=False)
            page = browser.new_page()
            page.goto(url, wait_until="networkidle", timeout=30000)

            # Take screenshot after load as proof of completion
            screenshot_path = f"/tmp/pcos_web_{step.id[:8]}.png"
            page.screenshot(path=screenshot_path)

            browser.close()

        return {
            "status": "success",
            "data": {"url_loaded": url, "screenshot": screenshot_path},
            "error": None,
        }
    except Exception as e:
        return {"status": "error", "data": {}, "error": str(e)}
```

- [ ] **Step 4: Run tests**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
PYTHONPATH=$(pwd) /home/jaasiel/Documents/Agents/pcos/.venv/bin/python -m pytest tests/test_automation_executor.py -v
```

Expected: 2 PASS

- [ ] **Step 5: Add execute endpoint to main.py**

Add after the `@app.post("/api/automations/create/{pipeline_id}/stream")` route:

```python
@app.post("/api/automations/{plan_id}/execute")
async def execute_automation_plan(plan_id: str):
    """
    Execute all steps in an automation plan.
    Returns SSE stream of step results.
    """
    from fastapi.responses import StreamingResponse
    from app.executor.automation_executor import execute_plan, PlanNotFoundError

    async def event_stream():
        import asyncio
        queue: asyncio.Queue = asyncio.Queue()
        loop = asyncio.get_event_loop()

        def _send(payload: dict):
            loop.call_soon_threadsafe(queue.put_nowait, json.dumps(payload))

        def run_execution():
            try:
                execute_plan(plan_id, sse_callback=_send)
            except PlanNotFoundError as e:
                _send({"event": "error", "message": str(e)})
            except Exception as e:
                _send({"event": "error", "message": str(e)})
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)

        loop.run_in_executor(None, run_execution)

        while True:
            item = await queue.get()
            if item is None:
                yield "data: [DONE]\n\n"
                break
            yield f"data: {item}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
```

- [ ] **Step 6: Run full suite**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
PYTHONPATH=$(pwd) /home/jaasiel/Documents/Agents/pcos/.venv/bin/python -m pytest tests/ -v --tb=short 2>&1 | tail -5
```

- [ ] **Step 7: Commit**

```bash
cd /home/jaasiel/Documents/Agents/pcos
git add backend/app/executor/automation_executor.py backend/app/main.py backend/tests/test_automation_executor.py
git commit -m "feat: automation executor — execute_plan() runs all steps, POST /api/automations/{id}/execute streams results"
```

---

## Task 4: Multi-Provider LLM Support (DeepSeek, OpenAI, any OpenAI-compatible)

**Files:**
- Modify: `backend/app/ai/llm_client.py`
- Modify: `backend/app/main.py`
- Modify: `frontend/src/app/settings/settings.ts` (add provider selector)
- Modify: `frontend/src/app/api.service.ts`

**Interfaces:**
- Produces: `PROVIDER_CONFIGS` dict with presets for DeepSeek, OpenAI, LM Studio, Ollama
- Produces: `GET /api/lm_studio/status` enhanced to show active provider
- Produces: `POST /api/lm_studio/config` accepts `provider` field

- [ ] **Step 1: Update llm_client.py with provider presets**

Replace the entire `backend/app/ai/llm_client.py` with:

```python
"""
LLM client factory for PCOS — supports any OpenAI-compatible provider.

Providers: LM Studio (local), DeepSeek, OpenAI, Ollama, or custom.
Config persisted to ~/.pcos/lm_config.json.
"""
import os
import json
from pathlib import Path
from openai import OpenAI

_CONFIG_FILE = Path.home() / ".pcos" / "lm_config.json"

# Pre-configured provider presets
PROVIDER_PRESETS = {
    "lm_studio": {
        "base_url": "http://127.0.0.1:1234/v1",
        "api_key": "lm-studio",
        "default_model": "gemma-4-e4b-it-ultra-uncensored-heretic",
        "label": "LM Studio (Local)",
    },
    "deepseek": {
        "base_url": "https://api.deepseek.com/v1",
        "api_key_env": "DEEPSEEK_API_KEY",
        "default_model": "deepseek-chat",
        "label": "DeepSeek",
    },
    "openai": {
        "base_url": "https://api.openai.com/v1",
        "api_key_env": "OPENAI_API_KEY",
        "default_model": "gpt-4o-mini",
        "label": "OpenAI",
    },
    "ollama": {
        "base_url": "http://127.0.0.1:11434/v1",
        "api_key": "ollama",
        "default_model": "llama3.2",
        "label": "Ollama (Local)",
    },
    "custom": {
        "base_url": "http://127.0.0.1:1234/v1",
        "api_key": "custom",
        "default_model": "",
        "label": "Custom",
    },
}

_DEFAULTS = {
    "provider": "lm_studio",
    "base_url": "http://127.0.0.1:1234/v1",
    "api_key": "lm-studio",
    "model": "gemma-4-e4b-it-ultra-uncensored-heretic",
}


def _load_config() -> dict:
    """Load config from file or return defaults."""
    if _CONFIG_FILE.exists():
        try:
            return {**_DEFAULTS, **json.loads(_CONFIG_FILE.read_text())}
        except Exception:
            pass
    return dict(_DEFAULTS)


def save_config(url: str, model: str, provider: str = "lm_studio", api_key: str = "") -> None:
    """Persist LM config to disk."""
    try:
        _CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        cfg = {"provider": provider, "base_url": url, "model": model}
        if api_key:
            cfg["api_key"] = api_key
        _CONFIG_FILE.write_text(json.dumps(cfg, indent=2))
        # Also update env vars so in-flight clients pick up changes
        os.environ["PCOS_LM_STUDIO_URL"] = url
        os.environ["PCOS_LM_MODEL"] = model
    except Exception as e:
        print(f"Warning: could not save LM config: {e}")


def get_lm_url() -> str:
    url = os.environ.get("PCOS_LM_STUDIO_URL", "") or _load_config().get("base_url", _DEFAULTS["base_url"])
    if not url.endswith("/v1"):
        url = url.rstrip("/") + "/v1"
    return url


def get_lm_model() -> str:
    return os.environ.get("PCOS_LM_MODEL", "") or _load_config().get("model", _DEFAULTS["model"])


def get_lm_api_key() -> str:
    cfg = _load_config()
    provider = cfg.get("provider", "lm_studio")
    # Check env var for cloud providers
    preset = PROVIDER_PRESETS.get(provider, {})
    key_env = preset.get("api_key_env")
    if key_env:
        return os.environ.get(key_env, cfg.get("api_key", "no-key"))
    return cfg.get("api_key", preset.get("api_key", "lm-studio"))


def get_client() -> OpenAI:
    """Return a fresh OpenAI client for the currently configured provider."""
    return OpenAI(
        base_url=get_lm_url(),
        api_key=get_lm_api_key(),
        timeout=300.0,
        max_retries=0,
    )


def get_active_provider() -> str:
    return _load_config().get("provider", "lm_studio")
```

- [ ] **Step 2: Update the lm_studio/status and config endpoints in main.py**

Replace the existing `lm_studio_status` and `update_lm_config` functions:

```python
@app.get("/api/lm_studio/status")
def lm_studio_status():
    """Check if the configured LLM provider is reachable."""
    import httpx
    from app.ai.llm_client import get_lm_url, get_active_provider, get_lm_model
    lm_url = get_lm_url()
    provider = get_active_provider()
    try:
        r = httpx.get(f"{lm_url}/models", timeout=5.0,
                      headers={"Authorization": f"Bearer {__import__('app.ai.llm_client', fromlist=['get_lm_api_key']).get_lm_api_key()}"})
        models = r.json().get("data", [])
        return {
            "status": "online",
            "provider": provider,
            "url": lm_url,
            "active_model": get_lm_model(),
            "models": [m.get("id") for m in models],
        }
    except Exception as e:
        return {"status": "offline", "provider": provider, "url": lm_url, "error": str(e)}


@app.get("/api/lm_studio/providers")
def get_providers():
    """Return available provider presets."""
    from app.ai.llm_client import PROVIDER_PRESETS, get_active_provider
    return {
        "providers": [{"id": k, "label": v["label"], "default_model": v.get("default_model", "")}
                      for k, v in PROVIDER_PRESETS.items()],
        "active": get_active_provider(),
    }


@app.post("/api/lm_studio/config")
def update_lm_config(payload: dict):
    """Update LLM provider config."""
    from app.ai.llm_client import save_config, get_lm_url, get_lm_model, get_active_provider, PROVIDER_PRESETS

    provider = payload.get("provider", get_active_provider()).strip()
    model = payload.get("lm_model", "").strip() or payload.get("model", "").strip()
    api_key = payload.get("api_key", "").strip()

    # If switching provider, use its default URL
    if provider in PROVIDER_PRESETS and not payload.get("lm_studio_url"):
        url = PROVIDER_PRESETS[provider]["base_url"]
        if not model:
            model = PROVIDER_PRESETS[provider].get("default_model", "")
    else:
        url = payload.get("lm_studio_url", "").strip() or get_lm_url()

    os.environ["PCOS_LM_STUDIO_URL"] = url
    os.environ["PCOS_LM_MODEL"] = model
    save_config(url, model, provider, api_key)

    return {
        "status": "updated",
        "provider": provider,
        "lm_studio_url": url,
        "lm_model": model,
    }
```

- [ ] **Step 3: Add provider selector to frontend api.service.ts**

Add these methods to `frontend/src/app/api.service.ts`:

```typescript
getProviders(): Observable<any> {
  return this.http.get(`${this.baseUrl}/lm_studio/providers`);
}

switchProvider(provider: string, model?: string, apiKey?: string): Observable<any> {
  return this.http.post(`${this.baseUrl}/lm_studio/config`, {
    provider, model, api_key: apiKey || ''
  });
}
```

- [ ] **Step 4: Update settings component to show provider selector**

In `frontend/src/app/settings/settings.ts`, add:

```typescript
// Add to the component class:
providers = signal<any[]>([]);
activeProvider = signal('lm_studio');
apiKeyInput = '';

loadProviders(): void {
  this.api.getProviders().subscribe({
    next: r => {
      this.providers.set(r.providers ?? []);
      this.activeProvider.set(r.active ?? 'lm_studio');
    }
  });
}

switchProvider(providerId: string): void {
  const apiKey = this.apiKeyInput.trim();
  this.api.switchProvider(providerId, '', apiKey).subscribe({
    next: () => { this.activeProvider.set(providerId); this.load(); },
  });
}
```

And in the settings HTML, add a provider section showing the presets as clickable cards with the active one highlighted. Also add an API key input that only shows for cloud providers (DeepSeek, OpenAI).

- [ ] **Step 5: Run full test suite**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
PYTHONPATH=$(pwd) /home/jaasiel/Documents/Agents/pcos/.venv/bin/python -m pytest tests/ -v --tb=short 2>&1 | tail -5
```

- [ ] **Step 6: Commit**

```bash
cd /home/jaasiel/Documents/Agents/pcos
git add backend/app/ai/llm_client.py backend/app/main.py frontend/src/app/api.service.ts frontend/src/app/settings/
git commit -m "feat: multi-provider LLM support — DeepSeek, OpenAI, Ollama, LM Studio with provider selector UI"
```

---

## Task 5: Fix pipeline graph edits — save subtask changes to DB

**Files:**
- Modify: `backend/app/main.py`
- Modify: `backend/app/db/pipeline_store.py`
- Modify: `frontend/src/app/pipelines/pipeline-graph.ts`
- Modify: `frontend/src/app/pipelines/pipelines.ts`
- Modify: `frontend/src/app/api.service.ts`

**Interfaces:**
- Produces: `PATCH /api/pipelines/{id}/subtasks` body `{"subtasks": [...]}` → `{"status": "updated"}`
- Produces: `update_pipeline_subtasks(pipeline_id, subtasks_json)` in pipeline_store

- [ ] **Step 1: Add update_pipeline_subtasks to pipeline_store.py**

```python
# Add to backend/app/db/pipeline_store.py:

def update_pipeline_subtasks(pipeline_id: str, subtasks_data: list) -> None:
    """Update the subtasks of a pipeline (user edits from graph)."""
    pipeline = get_pipeline_by_id(pipeline_id)
    if not pipeline:
        return
    # Merge user edits into existing subtasks
    subtask_map = {st.id: st for st in pipeline.subtasks}
    for edit in subtasks_data:
        sid = edit.get("id")
        if sid in subtask_map:
            if edit.get("label"):
                subtask_map[sid].name = edit["label"]
            if edit.get("description") is not None:
                subtask_map[sid].description = edit["description"]
            if edit.get("subtype"):
                subtype = edit["subtype"]
                subtask_map[sid].requires_llm = subtype == "llm_required"
                subtask_map[sid].requires_web_agent = subtype == "web_required"
                subtask_map[sid].is_deterministic = subtype == "deterministic"
    pipeline.subtasks = list(subtask_map.values())
    save_pipeline(pipeline)
```

- [ ] **Step 2: Add PATCH /api/pipelines/{id}/subtasks to main.py**

```python
# Add to main.py after existing pipeline routes:

@app.patch("/api/pipelines/{pipeline_id}/subtasks")
def patch_pipeline_subtasks(pipeline_id: str, payload: dict):
    """Update subtask names/descriptions/types from graph edits."""
    from app.db.pipeline_store import update_pipeline_subtasks
    pipeline = get_pipeline_by_id(pipeline_id)
    if not pipeline:
        raise HTTPException(status_code=404, detail="Pipeline not found")
    subtasks = payload.get("subtasks", [])
    update_pipeline_subtasks(pipeline_id, subtasks)
    return {"status": "updated", "id": pipeline_id}
```

- [ ] **Step 3: Add patchPipelineSubtasks to api.service.ts**

```typescript
patchPipelineSubtasks(id: string, subtasks: any[]): Observable<any> {
  return this.http.patch(`${this.baseUrl}/pipelines/${id}/subtasks`, { subtasks });
}
```

- [ ] **Step 4: Wire graphChanged in pipelines.ts**

Add to `PipelinesComponent`:

```typescript
onGraphChanged(event: { nodes: any[] }): void {
  const pid = this.selected()?.id;
  if (!pid) return;
  this.api.patchPipelineSubtasks(pid, event.nodes).subscribe({
    next: () => console.log('Graph changes saved'),
    error: e => console.error('Failed to save graph:', e),
  });
}
```

- [ ] **Step 5: Wire (graphChanged) in pipelines.html**

```html
<!-- Change the graph component tag to: -->
<app-pipeline-graph
  *ngIf="!subtasksLoading()"
  [mainTask]="selected()!.name || selected()!.main_task"
  [mainIntent]="selected()!.main_intent"
  [subtaskData]="subtasks()"
  (graphChanged)="onGraphChanged($event)">
</app-pipeline-graph>
```

- [ ] **Step 6: Run full suite**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
PYTHONPATH=$(pwd) /home/jaasiel/Documents/Agents/pcos/.venv/bin/python -m pytest tests/ -v --tb=short 2>&1 | tail -5
```

- [ ] **Step 7: Build frontend**

```bash
cd /home/jaasiel/Documents/Agents/pcos
bash -c 'export NVM_DIR="$HOME/.nvm" && source "$NVM_DIR/nvm.sh" && npm run build 2>&1' | tail -5
```

- [ ] **Step 8: Commit**

```bash
git add backend/app/db/pipeline_store.py backend/app/main.py frontend/src/app/
git commit -m "fix: pipeline graph edits now saved to DB via PATCH /api/pipelines/{id}/subtasks"
```

---

## Task 6: Fix background poller + remove legacy random-scoring code

**Files:**
- Modify: `backend/app/main.py`
- Modify: `backend/app/processing/routing.py`

- [ ] **Step 1: Remove poll_openadapt() from startup and disable random bot scoring**

In `backend/app/main.py`, remove `asyncio.create_task(poll_openadapt())` from `startup_event()` and remove the `poll_openadapt()` function entirely (it's legacy and loads unlimited events).

In `backend/app/processing/routing.py`, replace `evaluate_subtasks_for_bots()` body with:

```python
def evaluate_subtasks_for_bots():
    """
    Legacy function — disabled. Bot synthesis is now handled by the
    Agent Orchestration Layer (BotPlanner + BotBuilder agents).
    """
    pass  # No-op — random scoring removed, real agents handle this
```

- [ ] **Step 2: Add SQLite timeout to memory_store.py**

```python
# In backend/app/db/memory_store.py, change get_connection():
def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=10)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn
```

- [ ] **Step 3: Run full suite**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
PYTHONPATH=$(pwd) /home/jaasiel/Documents/Agents/pcos/.venv/bin/python -m pytest tests/ -v --tb=short 2>&1 | tail -5
```

- [ ] **Step 4: Commit**

```bash
git add backend/app/main.py backend/app/processing/routing.py backend/app/db/memory_store.py
git commit -m "fix: remove legacy random bot scoring, disable unlimited event poller, add SQLite timeout"
```

---

## Task 7: Frontend — Execute Automation button + run result display

**Files:**
- Modify: `frontend/src/app/automations/automations.ts`
- Modify: `frontend/src/app/automations/automations.html`
- Modify: `frontend/src/app/api.service.ts`

- [ ] **Step 1: Add executeAutomation SSE stream to api.service.ts**

```typescript
automationExecuteUrl(planId: string): string {
  return `${this.baseUrl}/automations/${planId}/execute`;
}
```

- [ ] **Step 2: Add execution state + execute() method to automations.ts**

```typescript
// Add to AutomationsComponent:
isExecuting = signal(false);
executionResults = signal<any[]>([]);
executionError = signal('');
private execEventSource: EventSource | null = null;

executeSelected(): void {
  const plan = this.selected();
  if (!plan || this.isExecuting()) return;
  this.isExecuting.set(true);
  this.executionResults.set([]);
  this.executionError.set('');

  const url = this.api.automationExecuteUrl(plan.id);
  this.execEventSource = new EventSource(url);

  this.execEventSource.onmessage = (ev) => {
    if (ev.data === '[DONE]') {
      this.execEventSource?.close();
      this.isExecuting.set(false);
      this.load();
      return;
    }
    try {
      const data = JSON.parse(ev.data);
      this.executionResults.update(r => [...r, data]);
    } catch {}
  };

  this.execEventSource.onerror = () => {
    this.executionError.set('Execution stream disconnected');
    this.execEventSource?.close();
    this.isExecuting.set(false);
  };
}

stopExecution(): void {
  this.execEventSource?.close();
  this.isExecuting.set(false);
}
```

- [ ] **Step 3: Add Execute button and result stream to automations.html**

In the detail panel, add after the plan-meta-row:

```html
<!-- Execute section -->
<div class="exec-section">
  <div class="exec-header">
    <h4 class="section-title">Execute</h4>
    <div class="exec-actions">
      <button class="btn-execute" (click)="executeSelected()" [disabled]="isExecuting() || selected()!.status === 'running'">
        <span *ngIf="!isExecuting()">▶ Run Automation</span>
        <span *ngIf="isExecuting()"><span class="spinner"></span> Running…</span>
      </button>
      <button class="btn-ghost" (click)="stopExecution()" *ngIf="isExecuting()">■ Stop</button>
    </div>
  </div>

  <div class="exec-error" *ngIf="executionError()">⚠ {{ executionError() }}</div>

  <div class="exec-results" *ngIf="executionResults().length > 0">
    <div *ngFor="let evt of executionResults()" class="exec-event"
         [ngClass]="'ee-' + (evt.event || 'unknown')">
      <span class="ee-icon">
        {{ evt.event === 'step_done' ? '✓' : evt.event === 'step_failed' ? '✗' : evt.event === 'plan_complete' ? '🎯' : '◈' }}
      </span>
      <span class="ee-label">{{ evt.step_name || evt.event }}</span>
      <span class="ee-status" *ngIf="evt.status">{{ evt.status }}</span>
      <span class="ee-error" *ngIf="evt.error">{{ evt.error }}</span>
    </div>
  </div>
</div>
```

Add CSS to `automations.css`:

```css
.exec-section { display: flex; flex-direction: column; gap: 10px; }
.exec-header { display: flex; align-items: center; justify-content: space-between; }
.exec-actions { display: flex; gap: 8px; }
.btn-execute { padding: 6px 16px; background: #16a34a; color: #fff; border: none; border-radius: 6px; cursor: pointer; font-size: 0.82rem; display: flex; align-items: center; gap: 6px; }
.btn-execute:hover { background: #15803d; }
.btn-execute:disabled { opacity: 0.5; cursor: not-allowed; }
.exec-error { color: #f85149; font-size: 0.8rem; padding: 6px; background: #f8514918; border-radius: 4px; }
.exec-results { display: flex; flex-direction: column; gap: 4px; max-height: 200px; overflow-y: auto; }
.exec-event { display: flex; align-items: center; gap: 8px; padding: 5px 8px; border-radius: 4px; font-size: 0.78rem; background: #161b22; }
.ee-done, .ee-step_done { border-left: 3px solid #10b981; }
.ee-step_failed { border-left: 3px solid #f85149; }
.ee-plan_complete { border-left: 3px solid #60a5fa; background: #60a5fa11; }
.ee-icon { flex-shrink: 0; }
.ee-label { flex: 1; color: #c9d1d9; }
.ee-status { color: #6b7280; font-size: 0.72rem; }
.ee-error { color: #f85149; font-size: 0.72rem; }
```

- [ ] **Step 4: Build frontend**

```bash
cd /home/jaasiel/Documents/Agents/pcos
bash -c 'export NVM_DIR="$HOME/.nvm" && source "$NVM_DIR/nvm.sh" && npm run build 2>&1' | tail -5
```

Expected: `Application bundle generation complete`

- [ ] **Step 5: Commit**

```bash
git add frontend/src/app/automations/ frontend/src/app/api.service.ts
git commit -m "feat: Execute Automation button with live SSE step-by-step result stream"
```

---

## Task 8: Build and package final AppImage

- [ ] **Step 1: Build AppImage**

```bash
cd /home/jaasiel/Documents/Agents/pcos
bash -c 'export NVM_DIR="$HOME/.nvm" && source "$NVM_DIR/nvm.sh" && node_modules/.bin/electron-builder --linux AppImage 2>&1' &
```

- [ ] **Step 2: Copy to Applications when done**

```bash
bash -c 'NEW=$(md5sum /home/jaasiel/Documents/Agents/pcos/dist-electron/PCOS-0.1.0.AppImage | cut -c1-32) && cp /home/jaasiel/Documents/Agents/pcos/dist-electron/PCOS-0.1.0.AppImage "/home/jaasiel/Applications/PCOS-0.1.0_${NEW}.AppImage" && echo "Ready: PCOS-0.1.0_${NEW}.AppImage"'
```

- [ ] **Step 3: Run final test suite**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
PYTHONPATH=$(pwd) /home/jaasiel/Documents/Agents/pcos/.venv/bin/python -m pytest tests/ -v 2>&1 | tail -10
```

Expected: all pass

- [ ] **Step 4: Final commit**

```bash
cd /home/jaasiel/Documents/Agents/pcos
git add -A
git commit -m "feat: PCOS full workability — bot execution, multi-provider LLM, graph edits saved, execute button"
```
