# PCOS project status matrix

Last updated: 2026-12-04. Entries are dated and distinguish source runtime, packaged runtime,
and automated-test evidence. This is an evidence record, not a release claim. A feature is
"runtime verified" only when it was exercised through a real local service or desktop surface.
Unit tests alone are labelled separately.

The finite v1 completion boundary and stop rule are defined in
[PROJECT_END_STATE.md](PROJECT_END_STATE.md), with the scope decision recorded in
[ADR-0004](architecture/adr-0004-finite-v1-project-end-state.md). The project remains incomplete
until its release gates have direct evidence; passing the test suites alone is not project completion.

## Goal-chain status

| Goal stage | Status | Current evidence | Release gap |
|---|---|---|---|
| OpenAdapt recording | Partially runtime verified | Created a 55-event real OpenAdapt capture in isolated Xvfb with 8 image-backed screenshots and 1280x800 screen geometry; recording metadata preserves the task description | Window identity was absent from this capture; fresh live KDE recording with app/window metadata and drag evidence remains needed |
| Automatic ingestion | Runtime verified for one local fixture | Loaded the real capture and generated a pipeline with a real LM Studio annotation call, preserved source task description and source session ID, and no manual database edits; text, key-up, Shift, Space, pointer move, click, and Enter normalization covered by tests | Broader real recordings, malformed events, and capture through the running app still need an end-to-end suite |
| Validated pipeline | Runtime verified for one processed capture; executable compilation remains partial | The processed capture preserves task text, source provenance, actions, and screen geometry. A prior 20-step typed draft is graph-valid, but its pointer steps have no target-window title, geometry, or window-relative coordinates; the compiler blocks equivalent new ambiguous actions for review | Create a fresh recording with linked target-window metadata, then compile a fully typed executable workflow and verify the task outcome |
| Real LM Studio planning | Runtime verified once; reliability partial; not the current v1 release path | A real Gemma 4E4B plan for the captured pipeline passed strict validation as a `new_bot`; a conversation-backed plan and typed draft were saved in temporary data; earlier LM Studio output chose an unavailable bot and was rejected | Gemini planning is the current bounded v1 path; local LM Studio remains supported but is not the required end-to-end planner |
| Gemini provider | Real generation and planning runtime verified once | The source app's saved Gemini 3.5 Flash-Lite profile returned a structured plan for the existing capture-derived pipeline; explicit profile selection completed Pipeline Reader and Bot Planner calls | Fresh OpenAdapt recording and packaged plan generation remain unverified |
| Validated agent creation | Partially runtime verified; current pipeline output is review-only | The source app created a typed bot draft from the plan. Plan detail/list reads now show `planned`, not `ready`, when drafts contain stop steps or pointer actions lack trusted target-window geometry. Live simulation returns `simulation_incomplete` and skips that step | Build a fresh executable draft from a reviewed capture, publish its exact revision, bind the task agent to it, then run and verify it |
| Permission decision | Exact persisted grants runtime verified for a legacy agent | Agent revision 2 has four saved `allowed` exact-action decisions for screenshot, click, type, and Enter; unrestricted access is inactive. Those grants do not repair the legacy workflow's missing target-window binding | Verify permission controls in the packaged acceptance run and exercise a complete permissioned run; KDE portal consent remains a separate operating-system prompt |
| Mouse/keyboard/screen/application execution | Partially runtime verified; coordinate targeting failed | Live Gemini-backed agent `39000a66-231b-4bfb-8a8a-d27f339229f3` captured screenshots and executed a restricted mouse click through the KDE portal; the workflow correctly stopped when the next screenshot showed no visible change | Captured ratio maps to screen point (630,432), below the task field in the offset Firefox window (window x320,y33,size 1280x972); no keyboard action or task submission occurred. Add window-aware mapping or stop for review when window identity is missing; preserve laptop resolution |
| Browser execution | Integrated in source; runtime acceptance pending | Electron-authorized routes resolve revision-bound browser grants; Desktop Access now displays the exact browser operation, domain, URL, locator, and entered text for explicit approval; grants expire after five minutes and are separately revoked on Stop; Agent Builder links published browser workflows into this review path | Exercise approval → run → verifier → Stop in the running Electron app against the local fixture; browser execution remains a separate typed workflow from desktop agent tools in the v1 design |
| Emergency stop | Global behavior test verified; packaged linked-run UI path runtime verified against isolated active run records | Always-visible titlebar stop control calls a trusted Electron IPC boundary; backend requests agent/workflow cancellation, kills registered browser workers, terminates broker-owned desktop applications, revokes temporary grants, retains persistent owner policy, and records an audit event | Exercise with real workers active simultaneously and measure completion latency; test stop/start races |
| Outcome verification | Partially implemented | The live click path independently compared before/after screenshots and stopped the agent when the screen did not change; final OCR criteria remain in the published workflow | Fix coordinate/window mapping, then verify fresh keyboard and click effects and final “Task added” text |
| Final audit record | Partially implemented | Append-only workflow, conversation, approval, desktop-run, simulation, and model-profile events exist | One correlated run ID does not yet connect capture, pipeline, plan, agent, grants, actions, verification, and final outcome |
| Windows runtime | Implemented but not verified | Windows input/screenshot adapter code is covered by unit tests | Run the bounded packaged Windows smoke defined in [PROJECT_END_STATE.md](PROJECT_END_STATE.md) before claiming Windows support |

## Working and runtime verified

- Electron loads the production Angular build and starts the FastAPI backend on KDE Wayland.
- Packaged Electron smoke on Linux/Xvfb passes through pipeline, Agent Builder, Desktop Access,
  capture continuation, simulation, and saved history replay. A second pass with an isolated
  synthetic Firefox pipeline compiled and published its typed workflow, created a model profile
  and pipeline-bound agent, and opened the exact-action approval flow. It created a pending
  approval request but executed no desktop action. All smoke records stayed in a temporary
  Electron profile; the development database checksum remained unchanged.
- Saved simulation history survives an Electron restart.
- LM Studio profile connection and model discovery use the real configured endpoint and do
  not silently substitute fake output.
- Real LM Studio generation produced a ready plan from the seeded YouTube pipeline after the
  LM Studio response-format compatibility repair.
- Scoped desktop approval can launch Firefox through the trusted Electron authority path.
- A desktop launch run can transition from `started` to `verified` only after an independent
  read-only process check confirms Firefox is present; this was exercised against the live
  Linux `/proc` state.
- The development SQLite database remains unchanged while backend tests run.

## Implemented and test verified

- Typed desktop actions for Firefox launch, normalized mouse movement/click, keyboard type,
  key press, hotkey, bounded mouse drag, mouse-wheel scroll, and screenshot. Drag uses normalized
  start/end coordinates, a supported button, a duration capped at three seconds, exact-action
  permissions, and releases the held button on errors, cancellation, or emergency stop. Mouse scrolling is bounded by typed
  horizontal/vertical deltas and remains under the existing exact-action mouse permission.
- Typed desktop scroll workflows require approved screenshots before and after the action,
  a matching scroll direction, and an exact mouse-input grant. The runner compares visible
  directional screen movement in memory and fails if it cannot establish the movement; run
  events retain only bounded numeric evidence, not screenshot bytes. Screenshot steps reject
  unused verifier, input, or output declarations.
- Scoped and time-limited unrestricted desktop grants, approval decisions, revocation,
  emergency stop, and durable desktop run events.
- Typed browser workflow revisions, grant binding, cancellation, interruption handling,
  verification, and append-only run journals.
- Revisioned model profiles and agents, structured-output validation, model-call/time budgets,
  safe screenshot transfer to vision-capable agents, and redacted conversation events.
- Capture trash/restore, trusted processed-capture links, pipeline editor, simulation, and
  permission review.
- Windows input and screenshot adapter code is unit tested behind the platform interface.

## Implemented but not runtime verified

- Windows application launch, mouse, keyboard, screenshot capture, UAC/integrity behavior,
  packaging, and installation.
- Browser runner against a real user-approved production website from the current frontend.
- A full real OpenAdapt recording created by the current UI and processed without manual setup.

## Partially implemented

- Capture to Agent Builder is direct, and capture-originated links auto-prepare a typed workflow
  draft. Desktop agent creation still requires profile selection, workflow review/publish,
  permission setup, agent creation, and a separate run action.
- Saved desktop agents call LM Studio and choose actions through the typed desktop tool. The
  published workflow bounds each action to an exact declared payload; this is an action allowlist,
  not ordered replay of the full workflow, and whole-goal verification remains incomplete.
- Progress and state animations exist for loading, running, connection, success, failure, and
  emergency-stop feedback; there is no comprehensive motion system and reduced-motion is
  intentionally respected.
- Frontend coverage exists for the main routes and capture continuation, but several backend
  capabilities remain visible only through specialized or internal controls.

## Missing or release-blocking

1. Finish the bounded v1 capture path: record one fresh OpenAdapt task, ingest it, produce a
   validated pipeline, and complete one real Gemini free-tier plan under the current strict schema.
   Continue to stop unsupported or ambiguous capture patterns for manual review.
2. Complete Linux/KDE runtime acceptance for the listed desktop inputs (application launch,
   keyboard, mouse movement/click/drag/scroll, and screenshots) using the local deterministic task
   fixture and independent outcome checks.
3. Exercise the separate local-fixture browser workflow end to end: owner approval, run, verifier,
   cancellation, and audit. The source UI is connected; this runtime path has not yet been exercised.
4. Exercise Emergency Stop in the packaged app with active agent, browser, and desktop workers,
   including a concurrent start/stop case.
5. Complete and inspect the linked audit trail after app restart, covering the fresh recording,
   pipeline, model plan, task agent/bot, permissions, actions, verifier results, and terminal state.
6. Finish the finite frontend acceptance at normal and narrow window sizes, including keyboard
   navigation, meaningful status/error feedback, and reduced-motion behavior. Scroll routing is
   verified on ten views; this is not full accessibility acceptance.
7. Run the focused unit, contract, integration, UI, and security checks in temporary data, then
   perform the packaged Linux/KDE acceptance and the real Windows smoke run defined in
   [PROJECT_END_STATE.md](PROJECT_END_STATE.md). Windows runtime remains unverified and is a v1
   release blocker.

## Current verification record

### LM Studio planner data-contract validation (2026-12-02)

- LM Studio initially listed nine local models, all not loaded. A one-off 1.2B load
  used an 8K context (estimated 1.49 GiB); its planner returned no steps for a two-node
  in-memory TaskTree. The current task-coverage validator rejected the response with
  both task IDs named as missing. No pipeline or plan was saved.
- A Gemma 4B model then ran through the real `run_bot_planner` path against a synthetic
  two-node tree. It returned both task IDs in order, preserved the dependency from `n2`
  to `n1`, and passed the then-current planner validation. The model was unloaded after
  the call. This did not use the packaged app or a saved source pipeline.
- Planner validation now also requires exact source input/output keys and maps each input
  only to a uniquely declared output from a dependency or ancestor; duplicate ancestor
  output names are rejected as ambiguous because the current binding format cannot identify
  which task produced the value. The prompt states these rules; focused validation tests pass.
  A repeat live call under the stricter checks timed out at the 120-second agent budget
  before a plan was returned. The Gemma model was unloaded.
- Model request timeouts now produce actionable guidance to check model load state or
  reduce prompt/context size without exposing the provider's internal error. This behavior
  is unit tested; the live 120-second planner timeout remains a performance limit.
- Focused planner tests: **7 passed**; the actionable timeout test passed; full backend suite: **313 passed**
  (four dependency deprecation warnings). Packaged planning with the current contract
  remains unverified.

### Shared scrolling and LM Studio agent tools (2026-12-02)

- The shared Angular shell scrolls the main content region vertically; `.view`
  pages expand with their content. The latest UI change removes nested scroll traps from
  captures, pipelines, and agent conversations so page scrolling works when the pointer is
  over those content regions.
- Headless Chromium measurement confirmed page scrolling at a 493px content height
  on Agents, Agent Builder, Captures, Workflows, Monitoring, and Settings. The Plans,
  Bots, and History views inside Workflows also scrolled. The empty Pipelines screen
  and Desktop Access content fit without a page scrollbar. Large real datasets still
  need a UI check.
- Agents and Captures no longer force a fixed-height page shell. Pipelines, Bots,
  and Automations split views grow with content so nested workflow screens can use
  the shared page scroller. Angular production build and CSS diff checks passed.
- A fresh headless Chromium run at 900×600 used real mouse-wheel input and keyboard
  End on every primary tab and all three Workflows views. Every overflowing view
  reached its bottom; tabs with empty, short content correctly needed no scroll.
  `npm run build` passed after the viewport sizing and keyboard-focus updates.
- After changing panel overflow behavior, a fresh Angular dev server and headless
  Chromium run injected a tall fixture into each primary route and sent mouse-wheel
  input over the shared content area. The page scroller moved 500px on Pipelines,
  Captures, Agents, Agent Builder, Workflows, Monitoring, Settings, and Desktop Access
  at a 900×600 viewport. This checks the shared scroller on every route, not scrolling
  through large real datasets.
- Follow-up browser check found Bots and Automations still had inner scroll regions
  that could catch the wheel. Their split panels, expanded traces, and execution
  results now grow with their content. Headless Chromium at 900×600 confirmed a
  350px shared-page scroll while the pointer was over each long list, detail, trace,
  and result panel. Large real datasets still need a visual check in the desktop app.
- Typed browser workflows now support bounded horizontal/vertical scrolling with a
  required verifier matching direction and target. Browser adapter and supervised
  workflow tests use a local long-page fixture; no internet page was contacted.
  This backend action is not yet generated from captured desktop scroll events or
  exposed in a frontend workflow editor. Full backend suite: **290 passed**.
- AI desktop agents now have a typed `mouse_scroll` tool action using bounded deltas,
  the existing mouse-input permission, owner approval, and exact-action grant. KDE uses
  the consent-mediated Remote Desktop pointer-axis method; Windows uses native wheel
  input. Adapter, broker, exact-grant, action-contract, and agent-tool schema checks pass.
  At the 302-test checkpoint, the published-workflow contract did not yet have a
  screen verifier and the capture compiler routed recorded desktop scrolls to manual
  review. The next entry records the verifier change; recorded-scroll compilation and
  live OS-level scrolling remain unimplemented/unverified.
- Typed published workflows now accept desktop scrolling only when they include approved
  before/after screenshots and a direction-matched `screen_scrolled` verifier. A synthetic
  integration test confirms visible movement completes the run and no movement fails it.
  Focused scroll, workflow-contract, and verifier checks passed (**19 passed**); the full
  backend suite passed (**310 passed**, four dependency deprecation warnings). No live KDE
  or Windows scroll was performed. The OpenAdapt compiler and workflow editor still do
  not generate or author this scroll-verification sequence.
- OpenAdapt key events with a `key_name` and no `key_char` now become typed
  `key_press` pipeline steps; common names normalize (for example `Super_L` to
  `Super`, `Return` to `Enter`). The compiler accepts that captured Super → type
  `firefox` → Enter sequence and still emits the bounded Firefox launch action
  with its process verifier. A temporary SQLite recording fixture now exercises
  database loading → annotation → compilation → graph validation. Focused
  annotation/compiler checks: **18 passed**;
  full backend suite: **282 passed** (four dependency deprecation warnings).
- Scroll event deltas are now read from optional OpenAdapt `mouse_dx`/`mouse_dy`
  columns, validated as finite numbers, stored on `PipelineStep`, and retained by
  its JSON serialization. Legacy databases without those fields remain supported;
  missing direction data stays `null` and scroll is still an explicit manual-review
  stop in the compiler. Loader/annotation/ingestion/compiler focused tests: **48 passed**.
- BaseAgent now sends LM Studio native function tool definitions and parses
  `message.tool_calls`; old JSON `tool_call` responses remain supported. Native
  tool results, call IDs, exact tool allowlisting, and screenshot observations
  are passed back through the conversation.
- Live verification used the real local LM Studio API and `lfm2.5-1.2b-instruct`:
  a BaseAgent invoked one harmless local addition tool and returned the answer
  after three model calls. No desktop action was exposed or executed.
- When an agent has a cancellation check, BaseAgent now starts request
  establishment separately, streams completions, aggregates text and partial
  native tool calls, and closes the response when Stop is requested. A real LM
  Studio run was interrupted 93 ms after the cancellation signal; the pending
  tool was not executed. A real OpenAI-compatible client against a local server
  stalled before response headers returned from Stop in 248 ms.
- Verification: full backend suite: 279 passed; frontend suite: 13 passed;
  Angular production build passed. Headless Chromium confirmed vertical movement
  in the shared content scroller on six long pages; Capture Sessions retains its
  internal scroll design and needs a denser-data UI check.

### Global emergency stop (2026-12-02)

- Added a persistent stop icon to the app titlebar and a trusted Electron IPC
  route. Its backend endpoint marks active agent and workflow runs for cancel,
  kills registered supervised browser workers, terminates broker-owned desktop
  applications, revokes temporary/session grants, and leaves durable owner
  permission policy intact. The action is written to the audit ledger.
- Unclaimed pending agent/workflow runs now become terminally cancelled so they
  cannot remain stuck pending after an owner stop request.
- Backend tests cover authorization, stopping all run classes, immediate browser
  process termination, grant revocation/policy retention, and stop audit records.
  Full backend suite: 279 passed. Frontend: 13 passed; Angular build and Electron
  syntax checks passed. A fresh isolated Linux/Xvfb package clicked the always-visible
  titlebar control with isolated linked agent, workflow, and desktop run records present.
  The UI reported the stop sent to three active runs; the agent/workflow flags were persisted,
  the desktop run became cancelled, the temporary grant was revoked, and an audit
  event was written. No actual agent/browser/desktop worker was attached to those
  seeded records, so worker completion latency through the package remains unverified.

### Per-agent permission controls (2026-12-02)

- Agent Builder now places the exact desktop actions required by each saved agent
  inside that agent's card. The owner can allow, deny, or reset each action and see
  its usage count and last-used time. Decisions are tied to the agent revision,
  immutable workflow revision, and exact action hash.
- Accepted agent permissions create persistent exact-action grants that stay active
  until denied/reset. Denials are retained. Agent execution no longer inherits
  workflow-wide grants from another agent using the same published workflow.
- The decision API is behind trusted Electron IPC and the Electron authority token.
  The desktop emergency stop terminates the active run without deleting persistent
  owner policy; temporary grants are still revoked.
- The Desktop Access page no longer contains a shared agent-allowance picker. Agent
  permissions live inside each agent. Typed bot draft cards now list their declared
  desktop and browser requirements, but those drafts cannot execute, so their
  permissions cannot yet be accepted or enforced. Browser permission management for
  runnable agents remains outstanding.
- Verification: 43 focused permission/desktop tests passed; Angular production build
  and `git diff --check` passed. A Linux packaged runtime check has not yet exercised
  saved permission changes or use counts.
- Scope: the five-minute session covers currently supported desktop capabilities
  for Firefox. It does not grant arbitrary applications, shell access, or browser
  actions. Bot drafts are still not runnable, and browser permission controls are
  outstanding.

### Typed planning-to-bot handoff (2026-12-02)

- Removed generated Python creation from orchestration. The compatibility `build_bot`
  entry point now fails closed, and the planner no longer accepts model roles for a
  Python script writer/reviewer.
- Each planned `new_bot` step must reference a task ID present in the source pipeline.
  PCOS compiles only supported patterns from that recorded subtask into a versioned
  typed bot draft with server-stored pipeline/task provenance. Unsupported patterns
  compile to an explicit `stop` step for manual review.
- Added migration for existing `bot_drafts` tables and displayed the generated typed
  draft ID in plan review plus source task in the bot library.
- Bot Library now offers a task-specific Agent Builder route for supported desktop
  drafts. That route scopes workflow compilation and agent context to the source task;
  unknown task IDs are rejected. The new agent continues to use the per-agent
  permission controls described above.
- Verification: full backend suite passed (263 tests), including migration,
  task-to-draft provenance, scoped compilation, unsupported-action stop, permission,
  and desktop suites.
  Angular production build, Electron main/preload syntax checks, and `git diff --check`
  passed after the UI/schema edits.
- Limit: typed bot drafts do not run directly; the task-specific agent route is a
  guided setup path and still requires workflow review/publication, agent creation,
  and a permission decision. Browser-only bot drafts are not routed into agents yet.
  A plan status of `ready` means planning completed; it does not mean the associated
  computer task can execute.

### Packaged backend instance isolation (2026-12-02)

- A second packaged app originally attached itself to whatever answered on port 8000,
  even when that port belonged to a different running PCOS instance. This could send
  renderer API calls to the wrong profile/database while Electron IPC used the second
  instance's authority token.
- Electron now selects a per-instance loopback port, always starts and owns its own
  backend, injects that port into the packaged UI before Angular starts, and routes
  all Electron IPC calls to the same backend. The desktop settings screen shows the
  backend address read-only because it is bound to that instance.
- Packaged Linux verification launched two app instances with the existing app still
  using port 8000. The new instances used ports 38191 and 45403, each rendered
  Pipeline Manager and fetched HTTP 200 from its own backend. Their profile data and
  databases are under separate temporary user-data directories.
- During that smoke, a real LM Studio profile discovered 9 models. A 27B model call
  failed at runtime; retrying with the loaded 1.2B model produced a two-node TaskTree,
  but its planner returned zero steps and was incorrectly marked ready. Added planner
  validation now rejects empty plans, missing/unknown task IDs, mismatched dependency
  edges, invalid step types, and missing per-type fields. The packaged app has not yet
  been rebuilt with this backend validation fix.

### Packaged LM Studio desktop-agent launch (2026-12-02)

- A Linux packaged app run used the local LM Studio model `lfm2.5-1.2b-instruct` with
  a pipeline-bound Firefox launch agent. The restricted agent requested owner approval;
  the user approved the launch from the app, and Firefox opened.
- The isolated Electron database records the approval as `approved`, an exact scoped grant
  for `launch_application` on Firefox, and two desktop runs ending `verified` after the
  independent Firefox process check. This confirms the approved path can reach the real
  desktop broker and launch Firefox.
- The end-to-end agent record still needs correction: the same run record reports a
  completed model result containing a nested `tool_call`, rather than cleanly recording
  the desktop action result. Two verified launch runs were created for the single test
  request. Prevent repeated execution from one approval and ensure final agent status and
  result are derived from recorded action/verifier evidence before treating this flow as
  complete.
- The JSON parser now accepts a valid object followed by trailing model garbage and both
  `args` and `arguments` tool argument keys. Focused BaseAgent/runtime/observability checks:
  23 passed. Packaged user-approved launch evidence supplements, but does not replace,
  final lifecycle and duplicate-dispatch fixes.

### Published desktop workflow integration (2026-12-02)

- Added private Electron-authorized start/read/stop routes for published desktop workflows.
- Dispatch resolves the exact approved action grants and persists their IDs with the run.
  Stop revokes those original grants, including when a replacement grant exists, and records
  cancellation before a pending worker can launch anything.
- Desktop Access now receives the published revision from Agent Builder and exposes run,
  polling status/events, and stop controls through named preload methods.
- Focused backend verification: 45 passed, including HTTP authority rejection, missing-grant
  rejection, independent verification with a fake desktop adapter, and pre-dispatch cancellation.
- Electron main/preload JavaScript syntax checks passed; development DB checksum unchanged.
- Frontend regression suite: 10 passed. Angular production build: passed.
- Full backend suite after integration: 234 passed (three dependency/lifecycle deprecation warnings).
- This new UI run path has **not** yet been exercised in packaged Electron with real approval
  and Firefox launch. Browser-containing revisions remain unsupported by this desktop route.
- Remaining execution concerns: bounded application-startup verification, concurrent dispatch
  controls, stop visibility after leaving the page, recovery/reconnection, and browser approval
  integration. This is not the global emergency-stop acceptance result.

### Saved AI-agent run lifecycle (2026-12-02)

- Desktop-capable saved agents now create a durable run record and return a run ID immediately;
  model calls and owner-approval waits run in the background.
- Agent Builder polls runtime status and exposes a Stop agent control. Cancellation is checked
  before model calls, before tool calls, and while a restricted desktop approval is pending.
  The current broker desktop-run ID is persisted during each action so Stop cancels that exact
  run and revokes its grant, including a Firefox process started by the agent.
- Non-desktop saved agents retain the synchronous compatibility path used by existing callers.
- Focused regression verification after this change: 49 backend tests passed; frontend suite 10
  passed; Angular production build passed.
- The new desktop-agent path still needs packaged Electron testing with a real approval and a
  real mouse/keyboard/application action. Context and tokens-per-second telemetry are now
  implemented for agent calls; the estimate is approximate and depends on LM Studio returning
  context metadata and token usage.

### Local-model observability (2026-12-02)

- Model connection testing now preserves provider-reported context metadata when LM Studio
  includes fields such as `context_length` or `max_context_length`; missing metadata is shown as
  not reported.
- Agent model-call events now include measured latency and output tokens/second when the provider
  reports completion-token usage. No throughput value is fabricated when usage is unavailable.
- Agent Monitor displays latency and output speed; Agent Builder displays discovered context
  capacity. Agent runs estimate prompt size before each model call, emit context-use events, and
  stop at 95% of a configured limit. This uses a character heuristic, not the model tokenizer;
  the limit is unknown when LM Studio omits context metadata. These details apply to agent runs,
  not every other LM Studio generation flow.
- Fresh verification on 2026-12-02: backend suite 245 passed; frontend suite 10 passed across
  2 files; Angular production build passed. The development database SHA-256 remained
  `4e6009b8a5a80e9e70bb0aa2fd5d5f9963dd355597ef7076284eed7f67ad8fab`.

### Agent provenance (2026-12-02)

- Saved agent definitions now carry optional source pipeline and source typed-workflow revision
  IDs. Agent creation rejects missing pipelines, missing revisions, and revisions belonging to a
  different pipeline.
- The execution snapshot records both source IDs, preserving the link used to build the agent.
- The model-driven agent runner now uses the published revision as its desktop capability boundary.
  Each tool action must exactly match a declared action payload before approval or broker dispatch.
  Existing exact scoped grants for that revision are honored; otherwise restricted agents request
  owner approval. Unrestricted grants remain bound to the same published revision.
- Firefox launches initiated through the agent tool now request independent process verification
  and return `verified` or `verification_failed` evidence when the broker supports it; a raw
  process-start response is not treated as task completion. Verification retries for a bounded
  five-second startup window and checks cancellation between attempts.
- Stop requests are recorded only while a saved-agent run is active; terminal runs are not given
  misleading late stop events.
- Agent Builder sends the selected pipeline and published revision when creating an agent. A
  freshly built Linux unpacked package passed its UI smoke, including compilation/publication and
  saving a pipeline-bound agent from a synthetic fixture. It validates packaged UI and backend
  handoff, not a real LM Studio desktop-agent run or an executed approved action.
- Desktop-capable agent definitions now require both a source pipeline and a published typed
  workflow revision. Agent Builder keeps creation disabled until that revision exists, and the
  backend rejects both new unbound definitions and legacy unbound definitions at run dispatch.
  A run now calls the selected LM Studio model and routes its tool choices through exact workflow
  action checks; it no longer skips the model and replays the whole workflow automatically. The
  full backend suite after this runner/Stop change passed: 245 tests. Frontend suite: 10 passed;
  Angular production build passed. Packaged live agent execution, browser approval, and the
  remaining manual steps are still outstanding.

### Earlier verification baseline

- Backend: `223 passed`.
- Frontend: `9 passed` across 2 test files.
- Angular production build: passed.
- Electron UI smoke: passed, including persisted-history replay after restart.
- Real LM Studio profile test: connected, 9 models discovered, configured model available.
- Real LM Studio planning: 2 task nodes, 2 plan steps, ready status, 0 failed steps.
- Development DB guard: SHA-256 remained
  `4e6009b8a5a80e9e70bb0aa2fd5d5f9963dd355597ef7076284eed7f67ad8fab`
  before and after the complete backend suite.


### Unified Agents & Bots permissions section (2026-12-02)

- Renamed the main agent-builder navigation entry to **Agents & Bots** and made its existing
  saved-agent cards the management area, while keeping AI Monitor as planning-history UI.
- Each saved-agent card continues to list every desktop action declared by its published workflow,
  with allow/deny/reset, persistent decision state, use count, last-used time, and the temporary
  broad-session revoke control. Previously accepted exact permissions apply on later runs until
  revoked; users do not need to approve them again each run.
- The same card now lists task-bot drafts associated with the agent's source pipeline. The bot
  draft retains its source task ID, so task-specific bots appear under their related agent rather
  than in a task-specific navigation tab. Bot drafts are displayed as drafts; this UI does not
  make them independently executable.
- Verification after this UI update: backend suite **266 passed**; frontend suite **12 passed**;
  Angular production build passed; `node --check` for Electron main/preload and `git diff --check`
  passed.
- Remaining: task-bot cards currently show the task ID prefix rather than the human task label;
  pipeline-to-agent grouping is by source pipeline, so multiple agents made from one pipeline can
  show the same task-bot list. A dedicated bot-to-agent association and editable per-bot permission
  set are not implemented. Real packaged agent execution with an approved mouse/keyboard action
  remains part of final usability verification.

### Task-scoped agent and bot ownership (2026-12-02)

- Agents now persist `source_task_node_id` alongside the source pipeline and typed workflow revision.
  Creation verifies the task belongs to that pipeline and that the published workflow provenance has
  the same task ID. Permission listing and action preparation enforce the same match at runtime.
- The Agents & Bots view now groups a task bot only under an agent matching both pipeline and task;
  pipeline-wide bots are grouped only under pipeline-wide agents. It resolves task IDs to task names
  from the pipeline API. Per-agent permission cards therefore correspond to the exact compiled
  task workflow and remain the place where its desktop permissions are accepted or denied.
- Verification: backend suite **267 passed**; frontend suite **13 passed**; Angular production build
  passed after the UI changes; Electron syntax and whitespace checks passed.
- Bot drafts still remain non-executable until adopted through the typed agent/workflow path. No
  independent bot execution or separate per-bot grant store is exposed, avoiding permissions that
  would not be checked by the execution broker.

### OpenAdapt polling and active-recording safety (2026-12-02)

- Automatic ingestion now scans once when the backend starts and then every two minutes. It skips
  a session while the trusted recorder process still owns it, so a partial live SQLite file cannot
  be ingested and permanently marked processed. Manual processing returns HTTP 409 with a clear
  stop-recording message while capture is active.
- Capture discovery resolves candidate database paths and excludes symlinks that point outside
  `~/.openadapt/captures` before ingestion. This preserves the user's recording data and narrows
  automatic ingestion to the configured OpenAdapt capture tree.
- Captures UI refreshes capture statuses every 30 seconds so automatic processing is reflected
  without requiring a manual refresh. Capture discovery is still user-data read-only.
- Tests cover skipping an active recording in background ingestion, rejecting manual processing
  while active, and rejecting symlinked DBs outside the capture root. Full backend/frontend checks
  passed: backend **271 passed**; frontend **13 passed**; Angular production build passed. A
  synthetic OpenAdapt SQLite recording was discovered, normalized, validated into a ready pipeline,
  and linked back to its session using isolated test storage.

### Agent duplicate-action and final-result integrity (2026-12-02)

- The desktop tool now suppresses repeated identical action payloads within one agent run, caching
  terminal outcomes so a model retry cannot create another approval prompt or repeat a launch.
- Agent runs persist sanitized desktop action evidence. A model response that wraps an unexecuted
  `tool_call` in its final result now ends as failed with a clear message instead of being marked
  completed. Cancellation and failures also retain action evidence without screenshot data URLs.
- Regression tests: duplicate calls invoke the broker once; nested tool calls fail finalization;
  successful run records retain action evidence. Full backend suite: **273 passed**; frontend:
  **13 passed**; Angular production build passed; Electron syntax and `git diff --check` passed.
- A fresh packaged Linux build started a real LM Studio 1.2B agent run and produced its restricted
  Firefox approval request. The test was stopped before approval because Firefox was already live
  in the user's desktop session; launching from the isolated Xvfb package could have targeted that
  process/profile, and the process-based verifier would have been ambiguous. The run ended
  `cancelled` with no desktop action. Therefore packaged duplicate suppression after real approval
  remains unverified; the broker-level regression tests establish single dispatch in isolation.

### Scroll fixes and planner timeout feedback (2026-12-02)

- Bots and Automations no longer trap the mouse wheel in tall lists, detail panels,
  expanded traces, or result lists. These areas grow with their content and the shared
  page scroller handles vertical movement. Headless Chromium confirmed wheel movement
  over each region at a 900×600 viewport. Large real datasets still need a desktop UI check.
- The Agents conversation route now exposes the planner's known safe LM Studio timeout
  guidance in both the conversation error and persisted failure status. Other planner
  exceptions continue to show a generic message so raw provider details remain hidden.
  Timeout classification follows wrapped causes as well, covering Pipeline Reader failures
  wrapped by the orchestrator. Regression coverage includes both direct and wrapped timeouts.
- Verification: backend suite **314 passed, 3 warnings**; frontend production build
  passed; Chromium long-panel wheel check passed; `git diff --check` passed.
- The current LM Studio endpoint reports nine model IDs but no loaded model instances, so
  a fresh live planner call could not be made in this continuation.

### Captured desktop scroll coordinate path (2026-12-02)

- OpenAdapt ingestion now reads recording monitor dimensions, pixel ratio, and window-capture
  mode. Pipeline JSON retains a versioned coordinate frame and numeric mouse coordinates through
  pipeline persistence. Missing or conflicting geometry remains absent and therefore cannot be
  replayed as a targeted action.
- For full-monitor recordings with a 1x pixel ratio, finite in-bounds scroll coordinates compile
  to approved screenshot → exact normalized scroll target → screenshot → direction verifier steps.
  The runner also checks the before-screenshot dimensions against the recording before issuing the
  scroll, so a changed screen size fails before desktop input. HiDPI and window-scoped captures
  remain manual-review stops.
- Linux Remote Desktop now maps normalized targets using the approved screen stream's logical
  dimensions; Windows sends pointer positioning and scroll in one native input sequence. The
  agent permission card and workflow preview display the target percentages for targeted scrolling.
- Added ADR: [captured monitor scroll coordinates](architecture/adr-0001-captured-monitor-scroll-coordinates.md).
- Verification: backend suite **324 passed, 3 warnings**; focused compiler, runner, verifier,
  Linux portal, Windows adapter, and ingestion checks passed (**37 passed**). Frontend suite:
  **13 passed**; Angular production build passed. A live recorded scroll and actual KDE/Windows
  action remain unverified.

### Capture-to-agent handoff and shared page scrolling (2026-12-02)

- Capture-originated Agent Builder links now compile the selected pipeline into a typed workflow
  draft automatically. The owner still reviews and publishes the workflow, chooses a model,
  configures permissions, creates the agent, and starts a run explicitly; auto-preparation does
  not grant access or execute desktop actions.
- The shared routed-page sizing rule is global so Angular's dynamically inserted route component
  receives it across tabs. The main content region uses the shared vertical scroller and the
  global scrollbar is wider and higher contrast.
- The shared scrollport fills its grid track without a second `100%` height constraint, exposes its
  vertical scrollbar when needed, and uses direct wheel/trackpad movement. This avoids a sizing
  ambiguity that could
  affect every routed tab. A headless Chromium check loaded all eight routed tabs, added a temporary
  tall scroll probe, and sent a wheel action; the main scrollport moved 500 px in all eight. This
  verifies the shared page scroller in a browser, but the packaged Electron window still needs a
  visual KDE check.
- Frontend suite: **14 passed**; Angular production build and `git diff --check` passed.
- Desktop visual scroll verification remains pending because no GUI windows were exposed to the
  session during the attempted isolated Electron launch.
- Follow-up source review found the bot, automation, and pipeline lists still had viewport-based
  height caps, while capture lists and agent conversations retained nested scroll panes. Those
  caps are removed so long-form content grows into the shared page scroller; the main tab scroller
  now keeps a visible vertical track. Angular production build passed after this follow-up. A fresh
  headless Chromium run at 900×600 then sent real CDP wheel input while positioned over the list or
  history pane on Pipelines, Captures, Agents, Agent Builder, Workflows plans/Bots/History,
  Monitoring, Settings, and Desktop Access. The shared page scrollTop advanced 450 px on all ten
  views; the affected nested panes report `overflow: visible`. Packaged Electron/KDE visual and
  keyboard checks remain outstanding. A follow-up removed the fixed height on the app-body grid
  item and the 100% height on its page scroller so they stretch to the actual remaining grid row;
  the Angular production build passed after this adjustment.

### Agent goal outcome reporting (2026-12-02)

- Desktop agent action results describe whether declared actions ran and whether an individual
  action verifier passed. A workflow with exactly one approved Firefox launch and its dependent
  process-presence check, or an exact captured-scroll graph with one or more fully verified scroll
  groups, can promote the run to `verified` when bound to the same pipeline and task as the agent.
  Other desktop-agent runs finish as `unknown_outcome`; non-desktop agent runs keep their existing
  `completed` status.
- The Agent Builder retains and displays the agent result, terminal status, error, and sanitized
  desktop action record so an owner can review what happened without treating the model's claim as
  verification.
- Added ADR: [agent outcome verification](architecture/adr-0002-agent-outcome-verification.md).
- The agent runtime recognizes one or more exact captured-scroll groups (before screenshot, screen
  geometry precondition, approved targeted scroll, after screenshot, and direction verifier). It
  checks every action hash and every screenshot pair in memory and keeps screenshot bytes out of
  stored verification evidence. Other multi-action pipeline criteria and keyboard/mouse/window
  outcomes still need independent end-to-end verification.
- The strict capture compiler now compiles ordered mixtures of supported monitor scrolls and named
  navigation keys (`Tab`, `Enter`, arrows, and related keys) as approved desktop actions. Each
  action has its own required screenshot and visible-result verifier; scroll also checks the recorded
  screen size and direction. Captured text, character keys, modifier keys, and other unsupported
  actions remain manual-review stops. A visible-change check proves only that the screen changed;
  agent-goal status remains unknown without a semantic postcondition.
- Verification: full backend suite **332 passed, 3 warnings**; frontend suite **14 passed**;
  Angular production build passed. Tests confirm an `executed` action stays unknown, the exact
  published Firefox verifier can produce `verified`, single and multiple captured-scroll groups
  require matching action and screenshot evidence, and action-level verification without a
  matching published verifier stays unknown.

### Honest capture annotation failures (2026-12-02)

- OpenAdapt ingestion no longer treats a failed LM Studio call, malformed JSON, missing annotation
  fields, or invalid confidence as a successful inferred pipeline. It defers that recording without
  marking it processed, allowing the next background poll to retry once the configured model is
  available. Provider exception details are reduced to the exception class in the safe error.
- Model-produced task labels are redacted against captured typed values before persistence, matching
  the existing ledger redaction. This prevents the annotation model from copying recorded sensitive
  text into pipeline summaries.
- Segment pipelines are staged until annotation for every segment succeeds. An LM Studio failure on
  a later segment therefore leaves the whole capture unprocessed and saves no earlier partial
  segment that could be duplicated on retry.
- Verification: annotation failure, retry behavior, empty/malformed annotation rejection, and
  persisted-label redaction have regression coverage. Backend suite at the prior checkpoint passed
  **339 tests**; after the agent cancellation race fix below, the full suite passed **340 tests**.
  frontend suite **14 passed**; Angular production build passed.

### Agent cancellation terminal race (2026-12-02)

- Agent run updates now serialize against cancellation and read the latest run JSON inside the
  transaction. A Stop request committed before a worker's late `completed` or `unknown_outcome`
  write wins as `cancelled`, and terminal runs cannot be revived by delayed progress callbacks.
- A regression exercises Stop immediately before worker finalization, then attempts a late progress
  update. The desktop broker now serializes emergency Stop against action dispatch and process
  registration. A queued pre-Stop action is invalidated when the barrier advances, and a launch
  already in progress is registered before Stop enumerates and terminates its process. A route-level
  concurrent test confirms the global Stop endpoint observes and terminates an in-flight launch.
  Published browser workflows now register their active supervised session, so Stop can terminate
  the browser worker directly as well as set the durable cancellation flag.
- Focused broker, global Stop, and browser interruption checks passed (**5 passed**); full backend suite **343 passed,
  3 warnings**. Packaged concurrent Emergency Stop across real desktop/browser/agent workers still
  needs runtime verification.

### Finite v1 release target and agent tool validation (2026-12-02)

- Added [PROJECT_END_STATE.md](PROJECT_END_STATE.md) with a finite v1 boundary and stop rule. It
  has since been expanded to ten evidence-based gates, including free-tier model selection and
  the cost limitation PCOS cannot control. Once all gates pass, move to maintenance and require a
  new scoped goal for later features. The current release is explicitly marked incomplete.
- Agent create/update APIs now reject tool names the runtime cannot execute, instead of saving an
  unusable definition that only fails at run time. Focused API regression test: **1 passed**.

### Durable run lease recovery (2026-12-02)

- Agent workers now claim runs once, renew a 90-second lease while running, and stop the heartbeat
  after the worker exits. Allowed tools are persisted with the run so restart recovery can classify
  a lost desktop-capable run as `unknown_outcome` instead of claiming success or definite failure.
- Startup and a 10-second backend poll recover expired agent and typed workflow runs. Pending work
  that never started becomes `failed` or `cancelled`; a stale run with possible unverified desktop
  effects becomes `unknown_outcome`. Terminal states release leases, and legacy active rows with no
  lease receive one from their last update time so they are eligible for recovery.
- Workflow recovery now commits the terminal status, snapshot, and event journal together under a
  transaction, so a concurrent worker update cannot be overwritten by an out-of-date reaper read.
- The recovery policy and trade-offs are recorded in [ADR-0003](architecture/adr-0003-durable-run-lease-recovery.md).
- Evidence: backend suite **351 passed, 3 warnings**; frontend suite **14 passed**; Angular production
  build and `git diff --check` passed. A startup-order regression verifies recovery runs before
  background pollers. A later packaged restart check is recorded below; killing a real active worker
  during an action still needs runtime verification.

### Packaged scroll smoke and truthful demo history (2026-12-02)

- The packaged demo seed now creates only the clearly synthetic pipeline and plan; it no longer
  stores fabricated completed agent runs, reasoning, script output, or model-call totals. The four
  known legacy fixture IDs are excluded from monitoring, plan summaries, and direct run/trace reads;
  existing local rows are preserved.
- The packaged Electron smoke now sends real CDP mouse-wheel input on all ten primary and nested
  routed views. It checks the shared page scroller while the pointer is over the current screen and
  removes its temporary tall-content probe after each route.
- A fresh Linux unpacked package ran under Xvfb with a new temporary Electron user-data profile.
  The full UI smoke passed across Pipelines, Agent Builder, Desktop Access, Captures, Workflows, and
  simulation-history replay. It also passed wheel scrolling on all ten views. SQLite inspection of
  that profile confirmed zero agent runs, one simulated automation run, and zero desktop runs. The
  static sample plan is visibly labeled “Synthetic sample · no AI generation.”
- The same temporary packaged profile then received one expired desktop-capable agent-run fixture.
  After restarting the packaged app, startup recovery changed it to `unknown_outcome`, cleared its
  lease, and recorded `worker_lease_expired`; no desktop action was sent.
- Verification: backend suite **352 passed, 3 warnings**; frontend suite **14 passed**; production
  Angular build, packaged Electron build, `node --check electron/smoke-ui.mjs`, and
  `git diff --check` passed. Xvfb verifies packaged UI behavior but does not replace the live
  KDE/Wayland input, permission, or restart acceptance gates.

### Shared scrolling correction (2026-12-02)

- Added a global routed-content rule so split views, list panels, and capture detail panels expand
  with the page instead of trapping wheel input in multiple nested scroll areas. This covers the
  tabs that use these shared panel patterns while preserving the dedicated sidebar scroller.
- Evidence: production Angular build and a fresh Linux unpacked Electron package succeeded. The
  packaged UI smoke delivered CDP wheel input and confirmed the shared page scroller moved on all
  ten routed views; the complete navigation and simulation replay smoke also passed. `git diff
  --check` passed. The scroll smoke uses a temporary tall probe to exercise the routed scroller,
  so it confirms wheel routing and layout plumbing; the live KDE/Wayland acceptance gate remains.

### LM Studio model readiness and context display (2026-12-02)

- The model profile test combines LM Studio's OpenAI-compatible inventory with native
  `/api/v0/models` metadata. Agent Builder displays whether the selected model is loaded, its
  active context size, and its maximum context size. The runtime context budget uses the active
  context only; the theoretical model maximum is never substituted when active context is absent.
- A real local API check returned HTTP 200 for the loaded `lfm2.5-1.2b-instruct` model and
  reported loaded state, active context **8,192**, and model maximum **128,000**. A fresh packaged
  Electron smoke configured this model through Agent Builder and verified those values were
  visible. It also passed the ten-view scroll smoke and main navigation/replay flow.
- Focused observability suite: **8 passed, 3 deprecation warnings**; full backend suite:
  **354 passed, 3 warnings**; frontend suite: **14 passed**. Production Angular build, packaged
  Electron build, `node --check electron/smoke-ui.mjs`, and `git diff --check` passed.
  The UI check confirms connection metadata only; full real-model plan generation and a desktop
  task run remain unmet end-to-end release gates.

### Live planner timeout and registry validation (2026-12-02)

- The live 1.2B model returned a minimal JSON completion in **12.34 seconds**, but the full
  two-step planner request exceeded its 120-second agent budget both before and after adding a
  1,024-token output cap. The failed requests created no plan and ran no desktop action.
- The live response exposed a planner validation gap: it labeled a task `existing_bot` while
  providing no bot name (and the registry was empty). The planner prompt now forbids choosing an
  unlisted existing bot, and post-generation validation rejects model-invented bot names.
- BaseAgent now supports an optional bounded output-token count; the planner applies a 1,024-token
  cap. Existing users and agents retain provider defaults unless the cap is explicitly configured.
  This has not improved this model's observed latency enough to complete the real planner call.
- Verification: backend suite **357 passed, 3 deprecation warnings**; frontend suite **14 passed**;
  Angular production build, `node --check electron/smoke-ui.mjs`, and `git diff --check` passed.
  Live planner generation with a usable configured model remains a release blocker; the observed
  small model and prompt configuration timed out and must not be represented as a successful plan.
- Follow-up: the planner prompt was reduced to a compact JSON contract and the retry loop limited
  to two iterations. A fresh real call returned quickly but omitted every source task. A separate
  one-task prompt returned an invented task ID (`new_bot`) and an invalid `web_action` value.
  All were rejected by existing coverage/contract validation; no plan was persisted. Do not treat
  this small model as a usable planner. Full backend suite after these changes: **357 passed**;
  frontend **14 passed**; Angular production build and `git diff --check` passed.
- The planner now retries one time only when the generated draft fails local validation, including
  the safe validation error in its correction prompt. A fresh live two-task attempt used both
  calls and remained invalid; no plan was saved. The retry does not bypass validation or change
  trusted source IDs/dependencies. Verification after the retry: backend **358 passed, 3 warnings**;
  frontend **14 passed**; production build and whitespace check passed.

### Capture task provenance validation (2026-12-02)

- Pipeline Reader output is now checked against the source capture before it can enter the planner:
  every captured subtask must appear exactly once, invented or omitted task IDs are rejected, task
  types and input/output keys are checked, and dependencies must refer to source subtasks in
  topological order. This prevents an LM Studio response from silently changing the recorded task
  identity or dependency chain.
- Focused reader/planner/agent checks: **33 passed**. Full backend suite: **361 passed, 3 warnings**;
  `git diff --check` passed. This is contract validation evidence; an actual OpenAdapt capture to
  real-model plan to approved desktop execution remains unverified.
- Planning conversation failures now distinguish safe timeout guidance from malformed/model
  provenance failures. The latter tells the user no plan was saved and recommends reviewing the
  capture or choosing another model, without exposing provider payloads or task contents. Test:
  `test_conversation_surfaces_safe_timeout_and_plan_validation_errors`; full backend suite remains
  **361 passed, 3 warnings**.

### Live Gemma capture-derived planning follow-up (2026-12-02)

- With the installed `gemma-4-e4b-it` loaded at 4,096 context and one parallel slot (5 GiB estimated),
  the real Pipeline Reader converted a two-subtask synthetic recording into a dependency-ordered
  TaskTree while preserving both source IDs. The real planner then produced a two-step plan from
  that same capture-derived structure, preserving IDs, dependency, and top-level input/output keys.
  These checks used isolated temporary SQLite databases and performed no application actions.
- That successful plan exposed shallow nested validation: its generated capability label was not
  supported and its second step mixed `new_bot` and browser-action metadata. Planner validation
  now checks bot spec shape, key maps, known capabilities, safe HTTPS targets, browser action shape,
  and step-type-specific fields. The prompt explicitly instructs the model to avoid tool calls and
  follow the BaseAgent final-result envelope, and documents the nested schema.
- The first live call had triggered a nonexistent `create_plan` tool because the shared BaseAgent
  prompt permits tool use; the planner-specific no-tools instruction fixed this, and the subsequent
  capture-derived plan passed the then-current validators. The follow-up with the stricter nested
  contract did not complete within its 150-second process cap, so strict nested live generation
  remains unverified and no plan was saved. Full backend suite after contract tests: **363 passed,
  3 warnings**; `git diff --check` passed.

### Strict planner retry and shared scroll sizing follow-up (2026-12-02)

- The strict planner validator now accepts bounded string or JSON Schema type descriptors for
  `input_params` and `output_keys`, while still requiring exact source-key coverage and rejecting
  unknown descriptor fields and unsupported capability names. Focused planner tests passed **11**.
- A live Gemma retry against the two-task capture-derived tree made two model calls and timed out
  after **244.83 seconds**. It created no plan and executed no action. The loaded model was unloaded
  afterward; the pre-existing LFM model remains loaded. Strict live nested generation is still
  unverified, and this small local model is not yet reliable for the full planner contract.
- The shared layout now sets explicit full-height bounds on `.app-body` and `.main-content`, with
  `.main-content` remaining the routed-page scroll viewport. Angular production build passed and
  `git diff --check` passed. The packaged scroll smoke could not connect because no packaged app
  was running on its expected CDP endpoint; the current CSS change therefore has compile evidence
  but not a fresh rendered-runtime confirmation.

### Shared scrolling nested-content confirmation (2026-12-02)

- A fresh local Chromium run at 800×600 injected tall content inside each visible view/panel and
  sent real wheel events over that content. The shared page scroller moved on Pipelines, Captures,
  Agents, Agent Builder, Workflows Plans/Bots/History, Monitoring, Settings, and Desktop Access.
  The Bots panel was first brought into the viewport; the initial probe point had been below the
  window and was corrected before the successful observation.
- Each measured movement was 400px at the target panel. This verifies wheel routing with tall
  fixture content, not visual quality or scrolling through a populated production database.

### Gemini free-tier provider integration (2026-12-03)

- Added Gemini to the shared provider layer used by default planning, capture processing, and
  default model calls. Agent Builder can create Gemini profiles for saved agents. Both paths use
  Google's OpenAI-compatible chat API; model inventory and input/output token limits come from
  Google's native Models API.
- Gemini selection is restricted to `gemini-3.8-flash` and `gemini-3.1-flash-lite`, which Google's
  current pricing documentation lists with free Standard-tier usage. Their API-reported input
  limit is stored on the profile/default model and passed into BaseAgent's context budget.
  Context is not silently truncated. Paid-only grounding/caching/priority features are not
  enabled. PCOS cannot inspect or control Google project billing; selecting a free-tier model
  does not stop charges if paid billing is enabled for the project.
- Settings accepts a Gemini key only through trusted Electron IPC, stores it encrypted using
  Electron `safeStorage`, rejects Linux's `basic_text` backend, and updates backend process memory
  through the Electron authority route. The key is not returned to the renderer or saved in the
  project database/config JSON. Older plaintext `api_key` values in the legacy LM config are
  removed on load.
- Architecture decision: [ADR-2026-12-03-gemini-provider-and-context.md](architecture/ADR-2026-12-03-gemini-provider-and-context.md).
- Static verification: Python compilation, Electron `node --check`, Angular production build, and
  `git diff --check` passed. The rendered local UI shows the Gemini provider selector, both
  free-tier model choices, secure key field, and billing-tier note; Agent Builder shows the AI
  model-profile control. This checks presentation and compilation only, not credential storage or
  a real Google API call.
- At the time of this initial entry, no live Gemini request had been made. The later live source-app
  verification, model profile, and successful generation are recorded in
  [Browser workflow approval and Gemini source-app recovery](#browser-workflow-approval-and-gemini-source-app-recovery-2026-12-03).
  The chat-exposed key still needs replacement; packaged Electron credential-store behavior remains
  unverified.

- The second model ID was corrected from `gemini-3.5-flash-lite` to `gemini-3.1-flash-lite` after
  checking Google's current pricing/model documentation. Backend validation, API inventory
  filtering, Settings, and Agent Builder now use the corrected ID. Free-tier status describes
  Google's offered tier, not a guarantee about an individual project's billing configuration.

### Agent-to-desktop audit correlation (2026-12-03)

- Desktop actions dispatched by saved agents now retain the parent agent runtime run ID on each
  durable desktop run and its initial event. Existing UI-originated desktop actions remain
  unparented; existing databases gain the nullable field through an additive migration. This
  lets a run reviewer follow an agent action to its native desktop execution record.
- Focused desktop contract and model-observability suites: **58 passed** (four dependency or
  framework deprecation warnings). This establishes the data link and migration path, not a
  complete capture-to-audit timeline. Permission-decision events and run-detail presentation are
  added in the following verification entry; capture and pipeline planning remain unlinked.

### Permission timeline in saved agent runs (2026-12-03)

- Saved-agent runs now record whether each typed action was allowed, denied, unrestricted, or
  awaiting owner approval. Approval request IDs and final decisions are recorded with the action
  hash and capability; keyboard text and other action payload contents are not copied into this
  timeline. The same events appear in the agent run detail and append-only run ledger.
- Agent Builder now displays these records under the run result. Parent agent run IDs are passed
  into each native desktop execution record, so the user can trace permission decision → agent run
  → desktop action.
- Agent execution snapshots now include the saved pipeline's OpenAdapt session ID alongside the
  source pipeline, task, and published workflow revision. The original source database path stays
  private and is not copied into the run audit record.
- Backend snapshot, runtime, desktop contract, and model observability suites: **75 passed** (four framework
  or dependency deprecation warnings). Angular production build passed. This does not yet link the
  pipeline-planning conversation or generated plan into the same execution ID.

### Planning conversation to agent provenance (2026-12-03)

- AI Monitor now offers **Build agent from plan** for completed pipeline planning conversations.
  It hands the exact pipeline, conversation, and generated plan IDs to Agent Builder.
- The backend validates that the conversation completed for that pipeline, points to the same
  saved plan, and that the plan belongs to the same pipeline. It rejects mismatched or incomplete
  provenance. Creating an agent writes an `agent_created` event back to the planning conversation;
  the saved agent and later execution snapshots retain the conversation and plan IDs.
- Agent Builder displays the source plan and conversation on saved agents and run results. Targeted
  backend tests: **17 passed** (four framework/dependency deprecation warnings); Angular production
  build passed. This joins capture → pipeline → planning conversation/plan → agent → run, while
  native permission/action/verifier events continue to join by the run ID.
- Follow-up review confirmed plan provenance alone did not make the plan guide the agent. Agent
  Builder now loads the saved plan, checks its pipeline ID, displays its ordered steps, and embeds
  a bounded structured summary as untrusted task guidance in the agent prompt. The published
  typed workflow remains the executable action allowlist; unsupported plan content cannot add
  tools or bypass permissions. Handoff component test: **11 passed**, including preservation of
  plan/conversation IDs and loaded plan data. Fresh Angular production build passed.

### Browser workflow approval and Gemini source-app recovery (2026-12-03)

- Published browser actions now use Electron-authorized review and run routes. Desktop Access shows
  each exact action payload (including text to be entered), records the owner's approve/deny
  decision, and issues a five-minute grant bound to revision, step digest, operation, and domain.
  Browser and desktop grant maps are persisted separately with each run; user Stop and global
  Stop revoke both sets. Agent Builder links the reviewed published workflow into this screen.
- A stale packaged AppImage and its menu shortcut were removed after they continued serving the
  old backend on port 8000. `launch.sh` now launches the workspace source. Electron development
  passes its per-instance backend port through the URL; SettingsService now prefers that port over
  stale local storage. Chromium `webSecurity` remains enabled in development, and the app index
  now supplies an explicit restrictive Content Security Policy.
- The live source Electron app restarted with its saved key present. Without displaying or reading
  the key, `/api/lm_studio/status` reported Gemini connected, the key configured, and both allowed
  free-tier models available with API-reported 1,048,576-token input limits. A `Gemini Free Tier`
  profile using Gemini 3.1 Flash-Lite was saved and its profile connection check passed. A short
  one-word inference returned `OK` using that profile.
- Angular development builds completed after the route/UI changes. No automated tests were run in
  this pass. Browser approval and live browser execution remain unverified; the browser runner is
  not yet exposed as an AI-agent tool. The key was pasted into chat, so rotate it again after this
  verification and replace the saved value in PCOS Settings.

### Permission-bound mouse drag path (2026-12-03)

- Added `mouse_drag` to the strict desktop action and AI tool contracts. It requires bounded
  normalized start/end points and a supported button, with duration limited to three seconds.
  The exact action digest includes all gesture parameters, so permission cannot be reused for a
  different path or button.
- Linux KDE portal and Windows `SendInput` adapters now hold the selected button while moving
  along a bounded interpolated path, and release it in a `finally` block after completion,
  cancellation, or adapter errors. Desktop Stop signals active drag cancellation before it waits
  on the action lock; adapters check at least every 100 ms. Agent results preserve the cancelled
  status.
- OpenAdapt ingestion now preserves `mouse_button_name`, maps button-bearing press/release records
  into an explicit drag only when coordinates, same-window movement, release, and duration are all
  present. The compiler requires recorded screen geometry and emits an exact permission-bound drag
  with before/after screenshots, a geometry precondition, and a visible-screen-change check.
  Ambiguous and incomplete gestures remain manual review steps.
- Read-only schema inspection found `mouse_button_name` in five existing OpenAdapt databases; no
  button-bearing gesture was present in the inspected action signatures, so real-capture drag
  compilation remains unverified. Focused backend suite: **143 passed**; Angular production build
  passed; `git diff --check` passed. Live KDE drag, real Windows drag, and packaged stop latency
  remain release checks.

### Full regression and packaged UI candidate (2026-12-03)

- Full backend suite: **382 passed**; Angular unit suite: **15 passed**; Angular production build
  passed. Existing FastAPI/Starlette deprecation warnings remain non-failing.
- Built an unpacked Linux candidate in `/tmp/pcos-v1-candidate-20261203` and ran it under Xvfb
  with a fresh `/tmp/pcos-v1-smoke-data-20261203` profile. The packaged UI smoke passed wheel
  scrolling on **10 routed views**, then Pipelines → Agent Builder → Desktop Access → Captures →
  saved simulation replay. The smoke used only synthetic demo data and dispatched no desktop
  action; it does not satisfy the recording-to-agent-to-verified-run or live-browser gates.
- The isolated candidate process was stopped after the smoke. Existing user app processes and
  workspace data were not used for the packaged UI run.

### Gemini agent-profile model selection and live provider check (2026-12-03)

- Agent Builder now discovers eligible Gemini free-tier models through the live provider status
  when Gemini is active, and otherwise uses a key-scoped free-model inventory route. It displays
  only models with an API-reported input context limit; this removes the stale hard-coded model
  choices that could trigger profile-creation 422 responses.
- The currently running source app reported its credential configured, both approved free models
  available, and a 1,048,576-token input limit for each. The saved Gemini 3.1 Flash-Lite profile
  passed its connection check and a real short inference returned the expected response.
- Backend profile tests: **10 passed**; Angular unit tests: **15 passed**; production Angular build
  passed; `git diff --check` passed. The already-running backend predates the new fallback route,
  but the active-Gemini status endpoint supplies the model inventory without that route. Its
  packaged Electron key-store behavior and credential rotation remain release/user follow-ups.


### OpenAdapt local fixture capture and ingestion (2026-12-03)

- Created a deterministic local task-board page at `test-fixtures/local-task-board/index.html`
  and recorded it with OpenAdapt in an isolated Xvfb Firefox session. The recording contains
  55 events, 8 image-backed screenshot rows, and 1280x800 monitor geometry. The resulting
  capture is `session_pcos_acceptance_20261203_local_task_board` under the user's OpenAdapt
  captures directory. An independent final screenshot confirmed the fixture displayed the
  added “PCOS acceptance task” with Normal priority.
- Loaded that recording through PCOS's real OpenAdapt event loader and ingestion function,
  with the real `lfm2.5-1.2b-instruct` LM Studio model, into a fresh temporary PCOS database.
  The saved pipeline is `092d7c7f-ffa1-410e-8c7c-d96a43291ca3`, status `ready`, one subtask,
  seven steps, and preserved text `PCOS acceptance task`. The source session ID and geometry
  are retained. No normal PCOS database was modified; no manual DB edits were used.
- This run found and fixed a key normalization defect: OpenAdapt emits separate key-up events,
  Shift records, and named Space events. The compiler now drops key-up rows, applies pending
  Shift to the next character, preserves spaces, and coalesces typed text. Regression suite:
  `backend/tests/test_step_annotator.py` (**14 passed**).
- It also revealed that the small local model can mislabel the task and its subtask: it described
  an Add task click as accepting a document. The captured actions and typed value are retained,
  but the semantic annotation is not reliable enough for unattended agent creation. The real
  planner reader produced a one-node tree; `lfm2.5-1.2b-instruct` then failed to produce the
  required steps array even after its correction attempt. No plan or agent was accepted or saved.
- A Gemini key saved in the app is not available to a separate CLI process by design. A first
  isolated ingestion attempt correctly failed rather than using a bogus cloud credential. A
  later attempt explicitly selected local LM Studio using an isolated config directory.
- Limits: this was source-code ingestion, not the packaged UI flow; Xvfb is not live KDE. The
  recording covers typing and clicking only; it does not prove launch, drag, scroll, screen
  action, permissions, agent execution, stop, or audit restart behavior.

### Capture task provenance, action compilation, and bot draft (2026-12-03)

- OpenAdapt's `recording.task_description` is now retained as pipeline source metadata and takes
  precedence over inferred task labels. This prevents a small model from replacing an explicit
  recording description with an unrelated guessed intent. The real local capture ingested into
  temporary database `/tmp/pcos-v1-openadapt-ingestion-20261203-final2.sqlite` as pipeline
  `27857239-8e20-46cd-aa9b-025f72f52588`; its task title is the source description
  “Add a task to the local PCOS test board.”
- Pointer `move` events now remain pointer moves instead of being mislabeled as navigation.
  The workflow compiler can absorb cursor movement immediately leading into an absolute click,
  and can compile mixed captured click, type, and supported named-key actions. Each effect action
  requires approval, before/after screenshots, a visible-change verifier, and a geometry check
  for coordinate-based input. Cursor movement without a following click remains a manual-review
  stop. Captured text is embedded in the typed draft and must be reviewed before publish/run.
- The real capture compiled and passed `validate_graph`: 20 workflow steps, 12 desktop actions,
  zero stop steps. Running the actual orchestrator against the fresh pipeline produced ready plan
  `4527b15f-8a38-4a65-8dfd-bd838c568a40` and typed bot draft
  `fd3676ac-fe56-4e58-9657-821cdb682dd8`, both in temporary data. The plan is explicitly a
  code-generated fallback: LM Studio's generated plan was rejected because it selected an
  unavailable existing bot. The fallback only applies to the reader's grounded, deterministic
  capture task. This is not evidence that LM Studio can reliably generate a valid plan.
- Final focused workflow/compiler, OpenAdapt loader, pipeline-reader, planner, ingestion, typed
  runner, and permission-review batch passed (**112 passed**, three deprecation warnings).
  `git diff --check` passed.
  No generated agent was granted permissions or executed on the desktop.
- Remaining: improve the capture so it records app/window identity, let the owner choose the
  missing target application before permission review, complete outcome-specific verification
  for the task-board item, and exercise the draft through real permission, run, stop, and audit
  restart in the packaged Linux/KDE app.

### Model-generated plan and task-bound agent construction (2026-12-03)

- With the stricter capture-only planning prompt, the real `gemma-4-e4b-it` model produced a
  one-step `new_bot` plan for the saved OpenAdapt pipeline. The stored plan was
  `092424a8-5670-466a-85ac-f76282dc362f`; its planner trace had no deterministic-fallback
  marker. This upgrades the evidence from fallback-only to one real model-generated plan. The
  earlier invalid `existing_bot` output remains a model reliability issue.
- Exercised the pipeline conversation service through completion. Conversation
  `6b9ac53b-4093-443e-b62c-9c11715da2a4` completed with plan
  `7524d4a1-aff0-4c94-ad0c-3d6073c41ccc`. From that same temp pipeline, created and published a
  graph-valid typed workflow revision `bf235a57-8419-4a98-b7e7-1af2194bf74d`, then saved
  task-bound agent `86f66cd2-57b3-423a-895f-b0a29e591bf9` linked to the exact pipeline,
  task, conversation, plan, and workflow revision. All artifacts are in the temporary DB.
- The agent's permission inventory contains four unique action permissions across keyboard,
  mouse, and screen capture. All four remain `not_configured`; **no grant was created and no
  desktop action was run**. The generated capture lacks app/window identity, so the fallback
  plan's `unknown.desktop` target still needs an owner-selected target before a meaningful run.
- This verifies backend plan/provenance/agent construction, not the frontend workflow or packaged
  Electron authority path. Real per-agent permission review, one owner-authorized run, task-level
  outcome verification, emergency stop, and audit replay remain outstanding.

### Responsive ingestion startup and retry recovery (2026-12-03)

- Observed the source Electron app time out after 45 seconds while startup ingestion
  was still waiting on model annotation. The synchronous ingestion batch ran inside
  an async poller and blocked the API event loop. It now runs in a worker thread;
  batches remain sequential. This is responsiveness, not inference cancellation.
- Added a regression that holds ingestion open while requesting API health. It
  failed before the fix because health only responded after ingestion finished;
  it passes after the fix. Startup and ingestion tests: 30 passed.
- The error page's Retry startup IPC call was rejected as an untrusted sender.
  Retry now additionally accepts only the bundled error.html URL in the current
  window's main frame. Desktop capability handlers retain their existing checks.
  Two Node tests cover the permitted error page and rejection of unrelated pages,
  windows, child frames, absent frames and destroyed windows. Syntax/diff checks passed.
- These changes have not yet been exercised in a rebuilt packaged app. Full
  capture-to-agent execution, final task verification, stop and audit replay remain
  incomplete; startup checks do not establish those acceptance gates.

### Saved Gemini credential live check (2026-12-03)

- The source Electron app loaded the existing encrypted credential after restart.
  Its provider API reported Gemini configured; live model discovery returned
  Gemini 3.8 Flash and Gemini 3.1 Flash-Lite with 1,048,576 input tokens each.
- Existing profile b56a1a8f-cf69-4b90-a5e1-2d5745c056c0 passed the connection
  check. A real short Flash-Lite generation returned the requested confirmation,
  HTTP 200, run f4af23e8-97e7-4ba2-a609-15c62642f6f3. No key was printed.
- Profile/observability tests: 18 passed. The historical profile-creation 422
  cannot be conclusively diagnosed without its response body; schema validation
  and unavailable model selection are both possible causes. The current saved
  profile and credential work. This was not a full agent execution test.

### Mixed desktop capture compilation (2026-12-03)

- Found a composition gap: click/type captures and drag/scroll/key captures each
  compiled separately, but a single subtask mixing those families produced a
  review stop. The regression reproduced this failure before the change.
- The input-sequence compiler now composes the existing typed groups in captured
  order. A move chain immediately followed by an absolute click is handled by
  the existing click compiler. Standalone motion, unknown actions and incomplete
  drags still reject the entire subtask without emitting an executable prefix.
- Each effect retains its approvals, screenshot evidence and independent verifier;
  each next group depends on the preceding verifier. Source subtask provenance
  remains attached to every generated step.
- Compiler, graph-contract and typed-runner checks: 42 passed. After preserving
  the existing one-based group numbering, compiler checks: 20 passed.
- This is compiler evidence, not an executed mixed desktop task. Missing target
  application context and semantic final-outcome checks remain open, alongside
  the complete packaged recording-to-agent acceptance run.

### Enforcing the published sequence in agent tool calls (2026-12-03)

- Runtime inspection found that a pipeline-bound agent only enforced action
  membership, so the model could request published actions out of order. The
  tool also suppressed identical actions globally, including legitimate repeated
  clicks in distinct workflow steps.
- Added DesktopAgentSequence: validates the desktop graph, supplies exact actions
  to the model, gates each tool invocation on the next published action, checks
  geometry and before/after evidence at the required points, and prevents further
  input after a failed verifier. Completion requires consuming the whole sequence.
- The sequence cursor bounds repeated actions for workflow-bound agents; existing
  duplicate suppression remains for standalone tools without a workflow sequence.
  Permission requests, saved decisions and broker authorization still apply.
- Runtime failures record a useful sequence/verification reason. Screenshot data
  remains transient and is not added to audit records. Final task success is still
  distinct from completing action checks; mixed captures retain unknown outcome
  until an appropriate independent task verifier exists.
- Focused runtime, execution snapshot, screenshot, permission and desktop contract
  batch: 89 passed. After the error-reporting change, sequence/runtime tests were
  rerun successfully. These are controlled tests, not live desktop execution.
- Remaining acceptance gates: target application context, task-specific outcome
  verification, full Linux/KDE packaged recording-to-agent run, emergency stop
  and audit replay after restart.

### Owner-defined visible result criteria (2026-12-03)

- Added an optional expected result line in the agent builder. Preparing a draft
  binds the criterion, recorded dimensions and a fresh final screenshot into the
  workflow revision. Changing the criterion invalidates the prior draft/revision
  selection so a new review is required. Graph validation rejects a final image
  that is not ordered after every desktop action/check.
- Both typed execution and model-driven agent execution check the final image
  with local Tesseract, bounded to five seconds, 8 MiB and 16 million pixels.
  Missing OCR, wrong geometry or absent text cannot produce a verified result.
  Matching uses complete lines with whitespace/case normalization. OCR output and
  screenshots are not included in the outcome audit record.
- This verifies the owner's visible-text criterion, not hidden state or arbitrary
  natural-language task success. Choose a line unique to the intended result;
  unrelated windows or an already-visible message can satisfy a whole-screen
  criterion. Foreground-app and fresh-state guards remain outstanding.
- Focused compiler/schema/runner/agent tests: 67 passed; final outcome and sequence
  checks including positive/negative final-result gating: 14 passed. Production
  frontend build passed after the UI invalidation change. Real local OCR accepted
  a controlled image containing “Task added” and rejected “Task deleted”.
- Real recording evidence: its first and last stored screenshots both correctly
  failed the “Task added” criterion. Visual inspection of screenshot 8 shows the
  populated input before submission, not the task result. Execution therefore
  needs the new final screenshot; recorded images do not prove task completion.
- Full live and packaged acceptance, application context, emergency stop and
  audit replay remain unverified.

### Fresh-state outcome guard and workflow-sized agent budgets (2026-12-03)

- Owner-defined result checks now capture an initial screenshot and require the
  expected success line to be absent before the first action. They capture again
  after the complete action graph and require the same whole line to appear.
  The graph validator enforces the baseline precedes every action and final image
  follows every action/check; both screenshots are approved read actions.
- Added local bounded OCR absence verification. Missing Tesseract, timeout, changed
  geometry or OCR failure cannot be treated as absence. The baseline image remains
  available to the original geometry verifier, then is discarded. OCR text and
  screenshots are not placed into audit events. Typed workflow outcomes now end
  as `verified` only when the final check passes; absent final evidence is
  `unknown_outcome`. Agent results retain visible-text verifier evidence.
- Agent creation sizes iteration/model-call budgets from the published action
  count and stays within bounded limits (100 iterations, 100 model calls, 900s).
  Server also expands older agents' runtime limits from their source action count
  so their prior fixed budgets do not prematurely block a valid workflow.
- A synthetic backend suite covering result OCR, baseline graph order, agent
  execution sequence, permissions, workflow compilation and provider definitions
  passed: 79 tests. Angular production build and `git diff --check` passed.
- The local task-board OpenAdapt capture's final stored image shows an unsubmitted
  form and rightly fails the desired “Task added” result check. A successful run
  must create fresh final screen evidence after submitting. Packaged KDE run, live
  emergency stop and audit replay remain untested.

### Packaged Linux UI and result-bound workflow check (2026-12-03)

- Built fresh Linux AppImage and deb successfully. Launching the unpacked package
  under Xvfb with isolated HOME, Electron user data and database showed the
  packaged backend healthy, loaded the bundled Angular UI, and confirmed both
  the workflow-draft and agent-run routes exist. No host OpenAdapt captures were
  discovered in the isolated profile.
- Updated the packaged UI smoke to match the current Capture Sessions controls
  and assert that the expected-result input and guidance appear in Agents & task
  bots. Packaged page wheel checks passed on 10 routed views; smoke passed pipeline,
  agent-builder, desktop access, capture controls and saved simulation replay.
- Seeded only the temporary package database with a typed click/type/Enter capture.
  The packaged workflow endpoint built a 17-step graph with baseline and final
  screenshots and “Task added” outcome criteria. Publish endpoint accepted revision
  1 (HTTP 201). No desktop action ran; the agent permission decision was not
  created, and live KDE execution was not tested under Xvfb.
- The former smoke script timed out because it expected a removed capture
  continuation button. Replaced that stale expectation with current recording
  controls and the smoke passed.
- Remaining: create/review per-agent permissions through the app, execute the exact
  actions on the supported KDE desktop, verify fresh final task text, exercise stop,
  restart the packaged app and inspect the linked audit history. Windows remains
  unverified per the v1 end state.

### Packaged real OpenAdapt to agent permission review (2026-12-03)

- Launched the rebuilt packaged app with a temporary HOME, isolated OpenAdapt
  directory and temporary PCOS database, then copied the real saved 55-event
  capture into that isolated profile. Automatic startup ingestion saved pipeline
  `7de006f6-9a0e-4727-ae4b-a78cc3600916` without editing a database by hand.
- Started packaged pipeline conversation `54e20be5-1b29-4fd1-99a1-de47185a6be1`.
  Real LM Studio model `lfm2.5-1.2b-instruct` completed one planning call; typed
  plan `c8bf9355-f006-410d-a0e9-59e3c8d605a3` is ready with one plan node and one
  typed capture-bot draft.
- Compiled the actual captured click/type/Enter sequence and “Task added” criterion
  through the packaged API. Draft `7e0b585c-b41e-4520-9a6b-6e4e295f835c` contains
  22 steps, 14 desktop actions, eight visual/geometry checks, baseline and final
  screenshots, and no manual stop. Published workflow revision
  `936c7aa4-a514-4c79-8924-cb8fb375fd53` was accepted by the packaged service.
- Created a local LM Studio profile in temporary package data and agent
  `54cbdecf-531a-4d60-9533-07ee74dbf4e1`, linked to the exact capture, plan,
  conversation and published workflow. In the packaged Agents & task bots UI, the
  agent appeared with four required permissions: screen read, mouse click, keyboard
  type and Enter. All displayed `Needs a decision`; none was accepted or denied.
- The AppImage and Debian package build successfully. Packaged UI wheel tests passed
  on 10 routes; revised smoke also passed agent-builder, desktop access, captures
  and simulation replay. UI/API workflow compilation and publication passed.
- This is the strongest packaged evidence so far, but no desktop input was run.
  Xvfb is not KDE. Owner permission decisions, real Linux/KDE execution and final
  OCR, emergency stop while active, and audit replay after app restart are still
  required for v1. All acceptance records and profiles above are under temporary
  `/tmp/pcos-v1-capture-*` data. The original OpenAdapt recording was only read
  and copied; it was not changed.

### Main-profile Gemini workflow attempt (2026-12-03)

- The normal source app's profile database contains the OpenAdapt local task-board
  pipeline `16b402be-e9fb-417d-a4ca-70fddf4df4ef`. Gemini is selected as the active
  provider. Its live API inventory currently reports `gemini-3.8-flash` and
  `gemini-3.1-flash-lite` as the app's allowed free-tier models, each with an API-
  reported 1,048,576-token input limit. This confirms availability metadata, not
  free quota or successful generation.
- A conversation using the active Gemini provider failed before producing a plan.
  A separate short direct model call also returned HTTP 502 for both Gemini profile
  models. The profile connection check only listed models and therefore did not
  detect the generation failure. The saved Gemini profile was switched to Flash
  (`gemini-3.8-flash`) to use the requested faster model; this is persisted at
  profile revision 2.
- Compiled and published the real capture-derived workflow in the normal app:
  draft `9948d5e1-8752-40a4-a52e-884b2de22687`, published revision
  `f1d465b3-c55c-426c-9828-2dfb7f87c2a3`, with a final “Task added” OCR condition.
  It has 20 steps, including initial/final screenshots and typed recorded actions.
- No Gemini-generated plan or corresponding agent was created in the normal app,
  and no desktop action was run. Need to diagnose and restore actual Gemini
  generation before claiming the requested Gemini end-to-end path. The published
  workflow and existing local-model plan do not prove that path.
- To avoid repeating a discovery-only false positive, the Agent Builder's Gemini
  profile check now performs one short real generation, reports its measured
  latency, and returns a credential-safe failure category for rate/quota,
  temporary provider, access, request, timeout, and connection errors. Direct AI
  call failures use the same safe categories; provider response bodies and keys
  are excluded from the response and audit event.
- Updated the finite v1 boundary to use Gemini for the one complete capture-to-run
  path. LM Studio remains available but its hardware-dependent inference is not a
  second end-to-end release gate. The successful plan call also satisfies Gemini's
  real-generation requirement, avoiding a separate throwaway call.
- Focused model-profile and observability checks passed: 20 tests. The Angular
  production build and Python compilation passed. At that point, they did not
  resolve the live provider's HTTP 502; later source-app retries are recorded below.
- On the reloaded source app, the 45-second Flash generation check was classified
  as a timeout. Flash-Lite completed capture analysis but its structured planning
  request exceeded the planner's 180-second limit. The Gemini profile check then
  surfaced an upstream HTTP 503 (`provider_unavailable`), and one bounded plan
  retry after a 15-second pause also failed. This is now separated from model
  discovery and credential status; no plan or agent was created by these attempts.
- Added Gemini `reasoning_effort=low` to planner/direct calls and to the short
  profile generation check to reduce unnecessary thinking latency. This is
  covered by the focused tests, but the provider's 503 prevents runtime verification
  of whether it improves plan latency. Focused profile, telemetry, planner and
  reader checks now pass: 43 tests. Angular production build and Python compile
  checks pass.

### Runtime planning visibility and offline browser acceptance fixture (2026-12-04)

- Corrected the runtime UI finding: the **AI Monitor** (`/agents`) does subscribe to the
  pipeline conversation SSE stream. While planning runs, its conversation timeline displays
  the pipeline reader and bot planner starting and finishing, usage after each model call,
  short stage summaries, plan completion, and safe errors. The user can open it from the AI
  Monitor tab, select a pipeline, enter an optional goal, and choose **Start planning run**.
- It is a live progress timeline rather than token-by-token model output. Private reasoning
  events are intentionally excluded from the persisted conversation. Later, **Build agent from
  plan** opens Agent Builder; saving that agent is a configuration write and does not run a
  model to write code. Agent Builder displays “Creating agent…” during that save.
- Added the one bundled task-board page to the backend package and a reserved fixture hostname.
  The dedicated adapter serves only `/` or `/index.html` from that fixed file, skips DNS, and
  aborts every other request. The normal public HTTPS browser policy remains unchanged.
- The default published browser runner now selects that offline adapter only for the exact
  fixture hostname. A real Chromium workflow test navigates, fills the task name, submits it, and
  verifies each step. Focused browser policy, adapter, and runner suite: 24 passed. Python
  compilation, package JSON validation, fixture-copy comparison, and `git diff --check` passed.
- Remaining: create a fresh OpenAdapt recording and complete the packaged Linux/KDE path, then
  gather final end-to-end gate evidence. Runtime planning progress is already represented in AI
  Monitor.
- A fresh connection test through the running source app on 2026-12-04 confirmed that Gemini
  discovery and credentials still work, but generation remains unavailable: the configured
  Flash-Lite model returned upstream HTTP 503 (`provider_unavailable`). No plan or agent was
  created by this check.
- Later on 2026-12-04, a real source-app planning run completed with `gemini-3.5-flash-lite`:
  one model call, 1,187 reported tokens, and a ready plan bound to the existing pipeline.
  A pipeline-bound agent and typed bot draft were saved from that plan. This verifies real
  generation and construction against the existing processed pipeline, but does not satisfy
  the fresh OpenAdapt recording gate or any live desktop execution gate. The four narrowly
  scoped desktop permissions still require owner decisions before the agent can run.
- Improved AI Monitor's active-run display with a persistent live status banner and readable
  capture-reader, plan-builder, and task-bot stage labels. The backend continues to omit private
  reasoning and raw token streams. `npm run build` in `frontend/` passed on 2026-12-04; the
  KDE display could not be accessed from the current automation session, so the owner UI and
  live visual result are not yet verified.
- Focused permission and owner-authority route tests passed: **20 passed** across
  `test_agent_permissions.py`, `test_permission_review.py`, and
  `test_desktop_workflow_routes.py`. These use test fixtures; they do not grant permissions to
  the live saved agent or prove the real KDE desktop run.

### Live agent execution and coordinate diagnosis (2026-12-04)

- The main-profile agent `6951ff71-9807-4a82-a637-ea5eec862fb9` is bound to the
  existing pipeline, Gemini profile, and published capture-derived workflow. Its four exact
  screenshot/click/type/Enter permissions are saved as `allowed`; its unrestricted session is
  inactive. This rules out PCOS's saved agent grants as the cause of the click failure.
- Two source-app runs used real Gemini tool calls and the saved ordered workflow. The first
  stopped after a 60-second KDE Remote Desktop portal timeout. In the second, KDE accepted the
  screenshot and pointer operations; PCOS recorded the mouse click as completed, then rejected
  the workflow because the following screenshot did not show a visible change. No typing or task
  submission occurred. The run ended `failed`, as required by the verifier.
- The screenshot showed a 1920x1080 desktop with Firefox positioned at x=320, y=33, sized
  1280x972. The workflow's recorded 1280x800 coordinate became screen ratio (0.3284, 0.4005),
  or about (630,432), below the visible task input at about y=322–383. This is a target-window
  mapping problem, not a laptop-resolution problem. The v1 end state now requires window-aware
  coordinate mapping and forbids changing the laptop display resolution; recordings without
  enough window identity must stop for review.
- The capture compiler now refuses to publish pointer actions whose OpenAdapt target is blank or
  `Unknown Window`, saves a recorded target-window title on supported click/drag/scroll steps,
  and blocks agent execution of older pointer workflows without that title. Agent Builder now
  shows the target-window field and explains why ambiguous pointer actions stop for review.
- Ordered workflow replay tests, portal-stage diagnostic tests, and KDE screenshot tests passed:
  **50 passed** after adding missing-window review coverage. The Angular production build passed.
  The backend returned HTTP 200 after its previous restart; these latest guard changes are covered
  by isolated tests and will load in the desktop process on its next restart.
  The owner has since confirmed they are no longer gaming, so gaming is no longer a test blocker.
- Remaining: acquire fresh OpenAdapt window identity/geometry in a live desktop interaction session, verify
  the live KWin geometry query, then run the full local fixture through final task verification,
  emergency stop, restart, and audit replay. Packaged acceptance and Windows runtime remain
  outstanding.

### OpenAdapt metadata hook and resumed desktop acceptance (2026-12-04)

- The recording worker now turns on OpenAdapt window events and, on KDE Wayland, supplies the
  active window title, bounds, and KWin identity through the OpenAdapt window provider. A live
  call through the actual worker context returned the current ChatGPT window as 1920×1038 on the
  unchanged 1920×1080 single display. This validates the adapter hook and live KWin lookup; it
  does not yet prove a fresh recording contains linked window events.
- Focused coordinate, worker, compiler, agent-sequence, desktop-contract, and portal tests passed:
  **114 passed**. The worker tests cover cached KWin metadata, failure handling, and invalid bounds.
- The source Electron app started successfully on backend port 40715. The Angular development
  frontend rendered pipeline records when opened with that per-instance backend port.
- The desktop automation bridge reports no `DISPLAY` or Wayland socket in its own process, despite
  the project shell being in a Wayland session. It therefore cannot list windows or send native
  input from this session. Firefox launch through that bridge could not be confirmed. This is the
  current live capture/run blocker; the user has confirmed gaming is no longer a concern.
- Remaining: record a fresh live OpenAdapt task with linked window metadata; complete its ingest,
  Gemini plan, agent creation, permissioned mouse/keyboard/screenshot run, browser run, emergency
  stop, verification, restart, and audit replay; then repeat the acceptance in the packaged Linux
  app. Windows remains implemented-but-unverified.

### Capture-relative pointer mapping implementation (2026-12-04)

- Added pure coordinate transforms that convert monitor pixels into recorded-window ratios, then
  map those ratios to the current active window and screen. Captured click, drag, and scroll
  actions now compile with window-relative coordinates; pointer actions with missing or
  out-of-bounds capture geometry remain review stops.
- Added a read-only KDE/KWin geometry query. Before a window-relative pointer action, PCOS requires
  the exact recorded title to be the active window and requires a single display. It does not
  focus, move, resize, or change the display resolution. A missing KWin response, wrong active
  window, invalid bounds, or multi-display setup fails closed.
- The grant is still checked against the original published action before the runtime coordinate
  transform. Existing screen-relative action hashes retain their prior shape; window-relative
  actions bind their coordinate space in the hash.
- Focused compiler, sequence, coordinate, desktop-contract, and KDE portal tests passed:
  **110 passed**. `git diff --check` passed.
- The KWin query was subsequently exercised against the live desktop without sending input. It
  returned a 1920x1038 active window on the unchanged 1920x1080 single display. The broker mapping
  was also exercised with the active `ChatGPT` window and converted a window-relative center point
  to screen ratio `(0.5, 0.4805)` without clicking.
- Focused compiler, sequence, coordinate, desktop-contract, and KDE portal tests passed:
  **110 passed** after moving the KWin response from optional journal logging to a temporary
  D-Bus reply service. The D-Bus adapter tests are simulated; the live lookup verified the actual
  script, reply channel, and geometry response.
- The running source app backend has not yet been restarted to load this implementation, and no
  full task input was sent. A fresh OpenAdapt capture is still needed because the earlier capture
  database had no window-event rows to provide recorded bounds.

### Typed desktop replay target handoff and full backend rerun (2026-12-04)

- Fixed the typed workflow runner so each captured pointer action passes its published target
  window title to the desktop broker. Without this, a valid window-relative scroll failed closed
  with `Window-relative pointer action has no published target window` during replay.
- Updated the multi-scroll evidence fixture to include the compiler's second pre-action screenshot,
  and updated the broker stub to match the target-window argument in the execution contract.
- Full backend suite passes: **441 passed, 4 warnings**. `git diff --check` passed.
- Fixed the global provider badge: it now reads the active provider and model from backend status.
  The live Angular frontend now displays **Gemini** instead of the incorrect **LM Studio** label.
  The backend reports the active `gemini-3.5-flash-lite` profile available, with a reported
  context of 1,048,576 tokens. This confirms discovery and context metadata, but does not prove
  that the model generated a plan.
- The Angular production build passes after the status fix.
- The proposed LinkedIn-draft task is a clear future end-to-end acceptance scenario only if it uses
  an authorized model API and saves to one owner-approved text file for manual review. The current
  v1 acceptance excludes ChatGPT website output extraction and LinkedIn posting; scoped file-write
  support has not been implemented. The live task still needs a fresh OpenAdapt capture and a
  desktop bridge that can access this Wayland session.

### Existing capture through Gemini planning and simulation (2026-12-04)

- Re-ran the existing `Add a task to the local PCOS test board` capture-derived pipeline through
  the source app's explicit Gemini free-model profile path. Pipeline Reader and Bot Planner each
  completed with one real model call; the resulting plan passed validation and bound one typed bot
  draft to the source pipeline. The first conversation-backed attempt failed before plan creation;
  supplying the Gemini profile explicitly through the orchestration route succeeded.
- The generated bot draft is review-only. Its capture compilation contains a `stop` step because
  the recording has no trusted target-window title/identity and the supported action pattern was
  not fully established. The plan's `ready` state means planning/building completed; it does not
  mean the desktop workflow is executable.
- Ran the plan simulation successfully: one step simulated, zero failed, and no input was sent.
  The permission review reports execution blocked, and the live execute route returned HTTP 403
  (`Live automation execution is disabled; use plan simulation`).
- This verifies an existing capture → Gemini planning → typed bot draft → simulation path in the
  source app. It does not satisfy the fresh-recording, trusted-window, live keyboard/mouse,
  independent task-verification, emergency-stop, or packaged-acceptance gates. The earlier
  conversation failure and the live-execution gate remain visible follow-up work.

### Plan readiness reflects manual-review stops (2026-12-04)

- Fixed orchestration status calculation: a successfully saved typed bot draft no longer makes its
  plan `ready` when the draft contains a compiler `stop` step, has no workflow steps, or has an
  invalid step collection. Such plans remain `planned` for review; fully typed nonempty drafts
  without stop steps can still become `ready`.
- Plan detail and list reads also downgrade older stale `ready` records when a generated bot draft
  is missing, empty, contains a stop step, or has pointer actions without a recorded window and
  window-relative coordinates. This is a returned status correction; it does not edit the source
  capture or the published workflow.
- Added regression coverage for both review-stop and executable-draft outcomes. Focused orchestrator
  and status-store tests pass: **17 passed**; the full backend suite passes: **443 passed, 4 warnings**.
  The source app was restarted and the saved plan's detail and list both returned `planned`.
- Live simulation now respects plan readiness. A review-only plan returned `simulation_incomplete`,
  skipped its step with `Plan requires review; no action was simulated`, and reported zero simulated
  actions. The execute route remains HTTP 403; no desktop input was sent.
- Added simulation regression coverage for review-only plans. The current full backend suite passes:
  **444 passed, 4 warnings**. Live source-app checks verified status reconciliation and incomplete
  simulation on the existing plan; real capture and desktop execution remain outstanding.
