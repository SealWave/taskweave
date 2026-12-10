# PCOS/AWI Reconnaissance and Bug Map

Date: 2026-10-27

Scope: source code, tests, configuration, and project documentation. Generated
artifacts, dependency trees, packaged binaries, caches, `__pycache__`, and the
SQLite database were inspected only for repository/package/runtime impact.

## Executive summary

PCOS is a local desktop application composed of an Electron shell, Angular
dashboard, FastAPI backend, SQLite stores, OpenAdapt-style capture ingestion,
LLM-backed pipeline/agent planning, and Python bot execution.

The backend unit suite passes (`78 passed`) and the Angular production build
passes. Frontend tests do not currently run because the configured command
requests a ChromeHeadless browser provider that is not installed. The most
important correctness/security issue is that generated bot code is compiled
and executed with unrestricted Python builtins in the backend process. This
violates the AWI security boundary and can expose the host to arbitrary code
execution whenever a bot is run.

## Architecture map

### Product intent

`PCOS_AWI_Project_Context.md` is the product source of truth. AWI is intended
to observe consented sessions, normalize events, infer an editable typed
workflow, route deterministic steps to bots, use agents for uncertainty,
independently verify outcomes, recover safely, and enforce privacy,
permissions, approvals, and auditability.

### Current runtime flow

```text
Electron main process
  -> starts/health-checks uvicorn and loads Angular
Angular routes/components
  -> ApiService
FastAPI routes in backend/app/main.py
  -> SQLite stores and processing/executor modules
OpenAdapt capture DBs
  -> EventLoader
  -> privacy filter
  -> StepAnnotator
  -> SubtaskGrouper
  -> PipelineAnnotator/LLM
  -> PipelineStore
Pipeline review/edit
  -> Orchestrator
  -> PipelineReader
  -> BotPlanner
  -> BotBuilder
  -> AutomationPlan + bot_tools
Automation execution
  -> AutomationExecutor
  -> BotRunner / inline LLM / Playwright web agent
  -> agent_runs, bot run counters, SSE/frontend traces
```

### Source responsibilities

- `backend/app/main.py`: FastAPI application, startup pollers, legacy APIs,
  capture lifecycle, pipeline APIs, LLM configuration, orchestration SSE, and
  execution endpoints. It is currently a large integration boundary.
- `backend/app/models/`: dataclass JSON contracts for pipelines, task trees,
  bot specs, plan steps, and automation plans.
- `backend/app/collectors/`: OpenAdapt DB discovery, event loading, and legacy
  single-session access.
- `backend/app/processing/`: privacy filtering, event annotation, grouping,
  pipeline ingestion, legacy task segmentation, routing placeholder, and world
  state tracking.
- `backend/app/ai/`: OpenAI-compatible client configuration and LLM annotation
  or legacy intent inference.
- `backend/app/agents/`: ReAct-style base agent plus pipeline reader, bot
  planner, and bot builder.
- `backend/app/executor/`: plan orchestration, bot execution, and step-by-step
  plan execution.
- `backend/app/db/`: SQLite initialization and CRUD stores for legacy memory,
  pipelines, automation plans, agent runs, and bot tools.
- `frontend/src/app/`: lazy-loaded Angular tabs for captures, pipelines, bots,
  automations, agents, monitoring, and settings; `api.service.ts` is the HTTP
  contract layer.
- `electron/`: backend process startup, health polling, Angular loading,
  external-window handling, IPC, and preload bridge.

## End-to-end boundary trace

| Boundary | Input/output | Persistence/API | Current coverage |
|---|---|---|---|
| Recording | Task description -> worker PID/state file | `~/.pcos/recording_state.json`; `/api/recording/start`, `/stop`, `/status` | No dedicated lifecycle/concurrency tests found |
| Capture discovery | OpenAdapt DB -> normalized event dicts | `~/.openadapt/captures`; `/api/captures` | Event loader tests cover schema/timestamps/missing DB |
| Privacy | Event app/window -> included/excluded event | Settings row; `should_exclude_event()` | Filter behavior covered indirectly; settings validation absent |
| Annotation | Events -> `PipelineStep` list | In-memory | Step annotator tests present |
| Grouping | Steps -> `PipelineSubtask` list | In-memory | Grouping tests present |
| LLM annotation | Pipeline shell -> ready `Pipeline` | `pipelines.pipeline_json`; ingestion trace and `agent_runs` | Ingestion validation/failure tests present |
| Review/edit | Graph changes -> updated subtasks | `PATCH /api/pipelines/{id}/subtasks` | Store/model tests present; API contract tests limited |
| Planning | Pipeline -> TaskTree -> AutomationPlan | `automation_plans.plan_json` | Reader/planner/orchestrator tests present |
| Bot build | BotSpec -> Python script -> `bot_tools` | `bot_tools.script_content` | Builder tests cover fallback/review behavior |
| Execution | Plan -> step results/context/SSE | plan status, bot counters, agent traces | Executor/runner tests present; safety sandbox absent |
| Verification | Runtime outputs/screenshots | Mostly result dicts | No independent outcome verifier implementation found |

## Prioritized bug and risk ledger

### Critical

#### C1 — Generated bot code executes unrestricted in backend process

Location: `backend/app/executor/bot_runner.py:35-42,55-67`

`run_bot()` places full `__builtins__` into a namespace, compiles database-
stored script content, executes it, and calls its `run()` function. Generated
scripts can import modules, access the filesystem, spawn processes, make
network calls, or mutate the host with the same privileges as the backend.

Impact: arbitrary code execution through a bot tool. This directly conflicts
with AWI's least-privilege tools, permission scopes, approval gates, and safe
execution requirements.

Fix direction: move bot execution into a separately controlled worker/sandbox;
allowlist capabilities; apply process, filesystem, network, timeout, and
resource limits; require approval and provenance for executable scripts; never
treat LLM-generated Python as trusted code.

Regression test: malicious bot attempting file/process/network access must be
blocked; timeout and cancellation must terminate the worker.

#### C2 — Local API exposes mutating and execution operations without an
application-level authorization boundary

Locations: `backend/app/main.py:132-148,154-168,179-182,619-639,665-676,679-719`

Binding to localhost and localhost-only CORS reduce remote browser exposure,
but any local process can call bot execution, automation execution, LLM
provider switching, recording control, deletion, purge, and bot approval.
There is no token, capability check, confirmation token, or per-operation
permission enforcement.

Impact: malware or an untrusted local process can trigger consequential
automation or redirect LLM traffic to an arbitrary provider. Local-first does
not equal trusted-local-process security.

Fix direction: define a local IPC/auth boundary or one-time session token;
separate read-only, recording, planning, and consequential execution scopes;
require explicit approval for risky operations; validate provider allowlists and
log authorization decisions.

Regression test: unauthenticated execution/configuration requests are rejected;
approved execution works only with the required capability.

### Major

#### M1 — Failed dependencies do not prevent dependent steps from running

Location: `backend/app/executor/automation_executor.py:58-81`

Every processed step is added to `executed` at line 70, including failed steps.
Dependency checks only test whether a dependency ID is present in `executed`,
not whether it succeeded. A downstream step can therefore run after its
prerequisite failed.

Fix direction: track successful/completed states separately; mark dependent
steps skipped/blocked when any dependency fails; expose the reason in SSE and
final results.

#### M2 — Dependency deadlock/cycle can be reported as `completed`

Location: `backend/app/executor/automation_executor.py:83-98`

When no step makes progress, remaining steps become `skipped`, but
`any_failed` remains false. The final status can therefore be `completed` even
though steps did not execute.

Fix direction: classify unresolved dependencies as failed or blocked and ensure
final status cannot be `completed` when any step is skipped.

#### M3 — Generated bot registry bypasses legacy approval model

Locations: `backend/app/db/memory_store.py:66-79`,
`backend/app/db/automation_store.py:277-345`,
`backend/app/main.py:109-148,649-676`

Legacy approval endpoints update the `bots` table. LLM-generated executable
tools are stored in `bot_tools`, whose execution endpoint runs them directly;
no approval state is checked before execution.

Impact: the UI/product concept of approving a bot does not protect the actual
generated-bot execution path.

Fix direction: unify bot registries or enforce an explicit lifecycle on
`bot_tools` (`draft`, `reviewed`, `approved`, `disabled`) and reject execution
unless policy permits it.

#### M4 — Recording lifecycle is single-state-file based and race-prone

Locations: `backend/app/main.py:305-431`

Multiple start requests can launch multiple workers while overwriting one
state file. Stop/status can then target only the latest PID, leaving an older
recording alive. There is no lock, atomic compare-and-swap, stale-PID cleanup,
or shutdown cleanup.

Fix direction: use a durable recording-session record with an OS/file lock,
single-active-session invariant, PID identity validation, and startup/shutdown
reconciliation.

#### M5 — Startup background tasks are never retained or cancelled

Locations: `backend/app/main.py:46-78`

`asyncio.create_task()` launches infinite pollers without storing task handles
or cancelling them during shutdown. Pollers also perform synchronous ingestion
and database work from the event-loop coroutine.

Impact: unclean shutdown, duplicate pollers under reload/multi-worker setups,
and event-loop blocking during ingestion.

Fix direction: use FastAPI lifespan, retain/cancel tasks, prevent multi-worker
duplication, and run blocking work in a controlled worker/thread.

#### M6 — Input validation and API contracts are mostly untyped

Locations: `backend/app/main.py:154,208,229,257,620,666,736,757` and
`frontend/src/app/api.service.ts:16-207`

Mutating endpoints accept raw `dict` payloads; frontend methods return
`Observable<any>`. Settings perform `int()` conversion without range checks,
batch IDs are not shape-validated, bot context is unrestricted, and provider
URLs/API keys are accepted without policy validation.

Impact: malformed input becomes runtime 500s or unsafe state; frontend/backend
contract drift is invisible to TypeScript.

Fix direction: introduce Pydantic request/response models, range and enum
validation, provider URL/key policy, typed Angular interfaces, and contract
tests.

#### M7 — No independent outcome verification or bounded recovery exists

Locations: `backend/app/executor/automation_executor.py:152-173`,
`backend/app/agents/bot_builder.py:210-235`

The web-agent path navigates and takes a screenshot, then reports success; it
does not inspect an expected outcome. Bot results are trusted based on a
returned status. The fallback bot is a deliberate `NotImplementedError` stub.
No generic postcondition verifier, idempotency check, repair proposal, or
approval gate is present.

Impact: a bot can claim success after partial or incorrect execution, and the
system can perform non-idempotent work without duplicate-completion checks.

Fix direction: add typed preconditions/postconditions, independent verifiers,
bounded retries, duplicate detection, safe stop/escalation, and explicit
human approval for consequential actions.

#### M8 — Packaging includes broad backend state and a project virtualenv

Location: `package.json:30-45`

Electron packaging includes `backend/**/*` and the entire `.venv` as an extra
resource. This can package the local SQLite database, user state, development
artifacts, secrets/config files, and unnecessary dependencies unless filters
remain complete.

Fix direction: package an explicit runtime allowlist, externalize user data,
exclude databases/config/secrets/tests/caches, and verify archive contents in CI.

### Minor / maintenance

#### N1 — Frontend unit test targets removed component/template

Location: `frontend/src/app/app.spec.ts:2,7,12,18-21`

The test imports `App`, but `frontend/src/app/app.ts` exports `AppComponent`.
It also asserts obsolete `Hello, frontend` markup. This test cannot validate the
current root router shell.

#### N2 — Frontend test runner lacks its required browser provider

Location: `frontend/angular.json` test target and `frontend/package.json`

`npm --prefix frontend test -- --watch=false --browsers=ChromeHeadless` fails
before test execution because the required Vitest browser provider is absent.
Choose a supported jsdom/browser setup and make CI execute the same command.

#### N3 — README contains stale test count and incomplete API/layout docs

Locations: `README.md:99-105,128-188`

README says `43 tests` while backend currently reports `78 passed`; it omits
many newer execution/capture routes and describes the frontend as separate from
the current routed dashboard.

#### N4 — Repository hygiene is poor and obscures source-of-truth changes

Working tree contains modified bytecode/database files, build output, caches,
untracked packaged artifacts, and untracked files named `json`, `os`, `sqlite3`,
`sys,json`, `urllib.request`, `backend/app.main`, `backend/sys`, `backend/uuid`,
and `backend/uvicorn`. File inspection identifies these as ImageMagick
PostScript exports, not source code. They should be classified and excluded or
removed only with explicit user approval.

#### N5 — API module is a large integration/god module

Location: `backend/app/main.py`

Routing, request parsing, process control, persistence, orchestration, SSE,
provider configuration, and legacy compatibility all live in one file. This
raises regression risk and makes security policy inconsistent across endpoints.

## Spec compliance summary

Implemented partially:

- Local-first OpenAI-compatible LLM client.
- Event ingestion, privacy filtering, segmentation/grouping, and pipeline CRUD.
- Editable pipeline graph persistence.
- Agent planning/building and execution traces.
- Basic retention purge and audit log table.
- Electron desktop packaging and localhost binding.

Missing or materially incomplete relative to AWI context:

- Typed AWIR with explicit permissions, branches, retries, postconditions, and
  verification.
- Safe executable isolation and capability-based tool policy.
- Independent outcome verification and recovery.
- Consequential-action approval gates.
- Strong consent UX, credential redaction, encryption, and secrets isolation.
- Versioned skill registry, provenance, regression fixtures, and benchmarks.
- Reproducible complete vertical slice with acceptance benchmark.
- Robust frontend retry/backoff and typed API contracts.

## Validation record

- Backend: `78 passed in 2.03s`.
- Python compilation: passed.
- Angular production build: passed.
- Frontend unit tests: blocked before execution by missing browser provider.
- No source files changed during audit.

## Recommended fix order

1. Isolate bot execution and add authorization/approval enforcement.
2. Correct dependency failure/deadlock semantics and add execution state tests.
3. Make recording lifecycle single-session and shutdown-safe.
4. Add typed request models, provider validation, and typed frontend contracts.
5. Add independent verification, idempotency, bounded retries, and safe stop.
6. Repair frontend test infrastructure and stale tests/docs.
7. Define packaging allowlists and repository hygiene policy.
8. Split `main.py` by boundary only after behavior is covered by API tests.
