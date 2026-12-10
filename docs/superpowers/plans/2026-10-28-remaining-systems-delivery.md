# Remaining PCOS Systems Delivery Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver the remaining reliable, user-controlled PCOS runtime systems: approvals, browser automation, reusable bots, composable workflows, AI/agent provenance, and functional product controls.

**Architecture:** The existing typed workflow revision is the source of truth. Every proposed or effectful operation is persisted, explicitly approved where required, executed by a scoped adapter, independently verified, and made inspectable through events. Legacy generated Python remains a disabled import/simulation artifact until a separately proven sandbox exists.

**Tech Stack:** Python 3.11+, FastAPI, Pydantic 2, SQLite, Playwright/Chromium, Angular, Electron, pytest, Angular test runner.

## Global Constraints

- Preserve existing `Pipeline`, `AutomationPlan`, bot, and SQLite data.
- Do not execute generated Python, model-produced JavaScript, or arbitrary shell commands in the API process.
- Never persist API keys, browser credentials, cookies, hidden reasoning, or unredacted sensitive capture data.
- A model proposal, workflow draft, manifest, and localhost request are never an approval.
- A consequential action is permitted only with a revision-bound grant, explicit user decision, expiry, audit event, and independent verifier.
- Existing legacy execution endpoints remain HTTP 403 until their replacement has met its release gate.
- User edits create a new workflow revision; a running revision never mutates.
- All new public APIs need route tests, authorization/validation tests, and persisted-state replay tests.

## Current baseline

The following foundations already exist and must be preserved:

- Typed workflow drafts, immutable revisions, dependency validation, and ordered conversation ledger.
- Saved model profiles, per-agent model selection, direct AI calls, and bounded two-to-four-agent teams.
- Browser HTTPS/domain/DNS policy, revision-step grants, fresh Playwright contexts, browser verification, and an internal browser-only runner.
- Persisted run rows and cooperative cancellation at action boundaries.
- A legacy automation/bot surface that remains disabled rather than executing AI-generated code.

## Delivery order

```text
Identity + approval decisions ─────┐
                                  ├─> Browser run lifecycle + cancellation ─> hardened browser release gate
Workflow compiler/import ─────────┤                                            │
Bot fragments + contracts ────────┤                                            ├─> functional workflow controls
Agent trace/redaction ────────────┘                                            │
Desktop/code sandbox research ─────────────────────────────────────────────────┘ (separate release gate)
```

The first five workstreams can progress independently where their file scopes do not overlap. The browser API may not be enabled until workstreams 1 and 2 pass their release tests. Desktop and arbitrary-code execution deliberately remain a later, separately auditable workstream.

## Workstream 1 — Local identity, approvals, and audit authority

**Why it is difficult:** Existing browser grants contain an `approved_by` string but no authenticated local identity or independently persisted decision. That is sufficient for internal fixture tests, not a user-facing control plane.

**Newly confirmed hard constraint (2026-10-28):** A FastAPI endpoint that mints its own localhost cookie cannot prove which local process is the human-controlled Electron UI; another process running as the same OS user could request the same cookie. The bootstrap must instead be anchored in a user-profile secret supplied only through a narrow Electron preload/OS-keychain path, or the live approval route remains disabled. CORS and a `pcos://app` origin check are not authentication.

**Desktop-control refinement (2026-10-28):** Electron currently exposes only version, backend-health, and retry IPC. Its sandboxed renderer has no authority channel for desktop approvals, while the FastAPI backend may be launched outside Electron. Do not add a direct renderer-to-backend desktop-launch route. First add a main-process-only approval IPC handler, persist a verifier derived from OS-backed Electron secret storage, and have the backend accept only a short-lived proof presented by that handler. The renderer must receive approval results but never the bootstrap material. This is required before exposing Firefox launch, screen, mouse, or keyboard capabilities.

**Files:**

- Create: `backend/app/auth/local_identity.py`
- Create: `backend/app/workflows/approvals.py`
- Modify: `backend/app/workflows/grants.py`
- Modify: `backend/app/workflows/routes.py`
- Modify: `backend/app/db/memory_store.py`
- Create: `backend/tests/test_local_identity.py`
- Create: `backend/tests/test_workflow_approvals.py`

**Deliverable contract:** A locally authenticated session has a stable user ID. `create_approval_request(revision_id, step_id, action_digest, target, expires_at)` stores a pending decision. `decide_approval(request_id, user_id, decision)` accepts only the authenticated session owner and produces a grant only for `approved`; `denied`, `expired`, and `revoked` are terminal. Every decision is append-only and returns a public, credential-free audit representation.

- [ ] **Task 1.1: Establish local authentication boundary.** Write route tests that reject a missing or invalid local session and accept a server-issued, HttpOnly, SameSite cookie. Implement a first-run local identity record with a random session secret stored outside API response payloads, hashed session tokens in SQLite, expiry, and logout/revocation. Confirm a copied random `approved_by` string cannot authenticate a decision.
- [ ] **Task 1.1a: Prove Electron-to-backend bootstrap authority before enabling session minting.** Map the Electron main-process/preload boundary and OS credential storage available on each supported platform. Test that the renderer cannot read the bootstrap secret, a non-Electron localhost client cannot mint a session, secret rotation invalidates prior sessions, and backend restart preserves only hashed verifier material. If no cross-platform OS-backed path is proven, retain read-only workflow APIs and do not expose approval decisions.
- [ ] **Task 1.2: Persist approval requests and decisions.** Test a write action creates `pending`, then only the request owner may approve/deny it; test an expired or revoked request cannot create a grant. Implement `workflow_approval_requests`, `workflow_approval_decisions`, and a transaction that records the decision before `BrowserGrant` creation.
- [ ] **Task 1.3: Expose review APIs without an execution API.** Add authenticated `GET /api/workflows/revisions/{id}/approval-requests`, `POST /api/workflow-approval-requests`, and `POST /api/workflow-approval-requests/{id}/decision`. Test returned payloads contain revision, step, operation, domain, expiry, and decision—but no secret values.
- [ ] **Task 1.4: Verify authority integrity.** Run `pytest tests/test_local_identity.py tests/test_workflow_approvals.py -q`. Add a database-reopen test proving audit decisions/grants survive process restart and a cross-user denial test proving user A cannot decide user B's request.

**Acceptance evidence:** Browser write approval is bound to an authenticated local session, exact published revision/step digest/scope, and expiry; no API caller can manufacture approval with a JSON field.

## Workstream 2 — Browser run lifecycle, cancellation, and recovery

**Why it is difficult:** A workflow must survive UI reconnects, handle an action timeout without claiming success, reliably stop a browser operation, and distinguish cancellation, denial, failure, and unknown outcome.

**Files:**

- Modify: `backend/app/workflows/runner.py`
- Modify: `backend/app/workflows/browser_adapter.py`
- Modify: `backend/app/workflows/verify.py`
- Modify: `backend/app/workflows/routes.py`
- Modify: `backend/app/db/memory_store.py`
- Modify: `backend/tests/test_browser_runner.py`
- Create: `backend/tests/test_workflow_run_routes.py`

**Deliverable contract:** `WorkflowRun` has a terminal `completed`, `failed`, `cancelled`, `blocked`, or `unknown_outcome` state. `POST /api/workflow-runs/{id}/cancel` requests cancellation; the adapter closes its browser context and the runner performs no later action. A reconnect may read every persisted event in sequence. A timed-out non-idempotent write becomes `unknown_outcome`, never retries automatically.

- [ ] **Task 2.1: Make run states explicit and append-only.** Write failing tests for legal state transitions (`pending → running → completed`, `running → cancelled`, `running → unknown_outcome`) and reject a terminal-to-running transition. Replace JSON-only state mutation with a run-event table plus derived run status so every transition is replayable.
- [ ] **Task 2.2: Interrupt the actual browser context.** Test a blocking navigation/action receives cancellation, its context is closed, and the next workflow step is never evaluated. Add a thread-safe cancellation handle to `BrowserSession`; `request_cancel_workflow_run` signals the active handle and runner records whether interruption happened before, during, or after an action.
- [ ] **Task 2.3: Apply operation deadlines.** Test a navigation timeout results in `failed` before any next action, while a timed-out non-idempotent click/fill results in `unknown_outcome`. Enforce each typed step's `timeout_seconds`, preserve the exception class only, and require independent verification/manual review before retry of an unknown effect.
- [ ] **Task 2.4: Add read/cancel run routes.** Add authenticated `GET /api/workflow-runs/{id}`, `GET /api/workflow-runs/{id}/events`, and `POST /api/workflow-runs/{id}/cancel`. Route tests must prove a disconnected/reconnected reader sees the same ordered history and cancellation is idempotent.

**Acceptance evidence:** Cancellation closes an in-flight browser instead of merely setting a flag; all status transitions can be replayed; uncertain writes are not silently retried.

### Runtime progress and newly exposed hard dependency — 2026-10-28

The internal browser runner now uses a Linux supervised worker. Real Chromium tests
cover cancellation during a blocked locator call, bounded verification, worker
reaping, and termination of captured descendants. Chromium starts a separate
process group, so cleanup uses `/proc` traversal, stop signals, and PID handles
rather than assuming a single process group contains the browser.

Run events and status snapshots commit atomically. Fault-injection coverage
proves an event insertion failure rolls back the snapshot; terminal runs reject
resurrection; cancellation wins against a stale completion update. Interrupted
or failed writes without verification are recorded as `unknown_outcome` and are
not retried. These tests exercise the internal runner, not a live HTTP endpoint.

- [ ] **Task 2.2a: Prove supervisor-crash containment.** The process-tree cleanup
  runs while the coordinator and worker are alive. Establish a Linux cgroup or
  equivalent lifetime boundary for the complete browser tree, then kill the
  coordinator and worker independently and verify descendants cannot survive.
  Include detached Chromium descendants and startup races. Design and test the
  equivalent Windows/macOS lifecycle before enabling those platforms; the
  current supervisor explicitly requires Linux and PID-handle support.
- [ ] **Task 2.1a: Recover interrupted run records.** Persist a worker lease and
  dispatch state; after a confirmed worker death, reconcile the last durable
  action-start/verifier events into failure or unknown outcome. Do not interpret
  an observation timeout as worker death, and do not retry an uncertain write.

## Workstream 3 — Hardened browser broker release gate

**Why it is difficult:** Request interception alone is not full network isolation. Browser DNS and redirect behavior must be exercised against hostile content before exposing a live route.

**Files:**

- Modify: `backend/app/workflows/browser_policy.py`
- Modify: `backend/app/workflows/browser_adapter.py`
- Modify: `backend/app/workflows/runner.py`
- Modify: `backend/app/workflows/routes.py`
- Modify: `docs/EXECUTION_SAFETY_BOUNDARY.md`
- Create: `backend/tests/test_browser_hostile_content.py`
- Create: `backend/tests/test_browser_live_route.py`

**Deliverable contract:** The only live browser endpoint starts one published, browser-only revision after authorization and exact grants are present. It uses an allowlisted domain and fresh context; it rejects IP literals, credentials in URLs, non-HTTPS traffic, redirects to a different host, private/local DNS addresses, WebSockets, downloads, service workers, and unapproved write actions.

- [ ] **Task 3.1: Test hostile page behavior.** Serve controlled pages that try image/script/form/frame/WebSocket requests to a private IP and foreign domain, downloads, cross-host redirect, and client-side navigation. Prove the broker records aborts and no unintended request succeeds.
- [ ] **Task 3.2: Bind network requests to observed addresses.** Replace DNS preflight-only enforcement with an adapter mechanism that validates the host and every resolved address at the browser connection boundary or refuses live mode if Playwright cannot provide that capability. Document the verified limitation explicitly; no inference of protection from a preflight check alone.
- [ ] **Task 3.3: Add narrow run-start API.** Add authenticated `POST /api/workflow-revisions/{revision_id}/runs` accepting only approval-request IDs/grant IDs—not arbitrary action JSON. It validates published browser-only revision, consumes valid grants, starts one run, and returns the run ID. Tests prove malformed, unapproved, expired, multi-domain, and non-browser revisions return non-success responses.
- [ ] **Task 3.4: Package smoke test and release decision.** Run the fixture and hostile-content suite through the packaged Electron/backend runtime, document supported platform/version/limits, and keep the route 403 if any hostile network or cancellation test is unproven.

**Acceptance evidence:** A real typed browser route exists only if the hostile-content and packaging evidence is green. Otherwise the internal runner remains test-only and all live endpoints stay blocked.

## Workstream 4 — Workflow compiler, import review, and editable pipeline semantics

**Why it is difficult:** Existing captured pipelines and legacy plans are informal and can contain AI-authored scripts. They need a reviewable conversion path without upgrading those scripts into capability.

**Files:**

- Create: `backend/app/workflows/compiler.py`
- Create: `backend/app/workflows/imports.py`
- Modify: `backend/app/workflows/schema.py`
- Modify: `backend/app/workflows/store.py`
- Modify: `backend/app/workflows/routes.py`
- Modify: `backend/app/processing/pipeline_ingestion.py`
- Create: `backend/tests/test_workflow_compiler.py`
- Create: `backend/tests/test_workflow_imports.py`

**Deliverable contract:** `compile_pipeline_to_draft(pipeline_id)` creates a non-executable draft with provenance links and typed steps only where the source is unambiguous. `import_legacy_plan(plan_id)` returns a review report for untrusted scripts/capabilities and never creates an executable action. The user may edit nodes/edges/bindings; validation previews publish blockers before publication.

- [ ] **Task 4.1: Define compiler input/output boundary.** Add tests that a pipeline with inferred substeps compiles to a draft preserving source IDs and provenance, while an ambiguous action becomes a `stop`/manual-review step. Implement compiler output without reading or executing legacy script content.
- [ ] **Task 4.2: Add legacy import review.** Test a plan containing Python and claimed capabilities is classified as `requires_manual_rebuild`; verify returned review payload redacts script secrets and has no execution path. Persist import report/event separately from workflow definition.
- [ ] **Task 4.3: Add graph editing and preview endpoint.** Test node deletion, edge edits, binding type mismatches, and browser verifier requirements return a structured validation report before publication. Expose authenticated draft preview/validate route; preserve optimistic version conflicts.
- [ ] **Task 4.4: Connect capture-to-draft provenance.** Test a user correction to a pipeline results in a new draft/version and ledger event that links correction, pipeline, and resulting revision without overwriting older evidence.

**Acceptance evidence:** Captures and legacy automations can become editable, inspectable workflow proposals without treating AI or scripts as authority.

## Workstream 5 — Reusable typed bots and composition

**Why it is difficult:** Today's bot representations include generated code. A reusable bot must instead be a versioned, scoped workflow fragment with a clear contract and tests.

**Files:**

- Create: `backend/app/bots/contracts.py`
- Create: `backend/app/bots/store.py`
- Create: `backend/app/bots/routes.py`
- Modify: `backend/app/workflows/schema.py`
- Modify: `backend/app/workflows/compiler.py`
- Modify: `backend/app/main.py`
- Create: `backend/tests/test_bot_contracts.py`
- Create: `backend/tests/test_bot_composition.py`

**Deliverable contract:** A `BotDefinition` references an immutable workflow fragment, declares typed inputs/outputs, required approvals, allowed domains, verifier requirements, provenance, and executable test fixtures. A bot call expands a referenced immutable revision during publication; user edits produce a new bot revision.

- [ ] **Task 5.1: Create strict bot contract.** Test reject of undeclared input, output type mismatch, unscoped browser target, and fragment with no verifier. Implement contract models and immutable revision persistence without a `script_content` field.
- [ ] **Task 5.2: Implement bot fixture tests.** Test a bot browser fragment against local Playwright fixture pages and save each run's verifier evidence. A bot cannot publish unless its declared fixtures pass or the user explicitly marks it manual-review-only.
- [ ] **Task 5.3: Compose bot calls safely.** Test a workflow embeds a bot revision exactly once, binds inputs by type, preserves source revision provenance, and cannot be changed by a later bot draft edit. Expand bot calls at workflow publication, not at runtime.
- [ ] **Task 5.3a: Define and implement typed runtime-value bindings before parameterized bot composition.** Browser actions currently accept literal `value` fields, while workflow input bindings name source outputs but have no evaluated value-reference representation. Specify an immutable input snapshot, explicit reference syntax, value type coercion rules, redaction behavior, and binding failure state. Test that an unbound/mistyped value cannot reach a browser fill, that secrets never appear in revision JSON or trace payloads, and that a run snapshots values before any action. Until this exists, composition supports only zero-input/zero-output static typed bots; it must reject parameterized bot contracts instead of silently discarding inputs.
- [ ] **Task 5.4: Migrate display-only legacy bots.** Test legacy rows appear as non-executable import candidates with links to a review report. Keep `run_bot` and legacy approval/dry-run APIs disabled.

**Acceptance evidence:** Users can make, test, inspect, version, and compose bots without granting execution power to generated code.

## Workstream 6 — Agent control, structured outputs, trace quality, and redaction

**Why it is difficult:** Multiple agents are present, but user control needs enforceable budgets, explicit model/agent settings, structured output validation, and a reconstructible public trace that excludes private reasoning and secrets.

**Files:**

- Modify: `backend/app/ai/profiles.py`
- Modify: `backend/app/ai/team.py`
- Modify: `backend/app/ai/routes.py`
- Modify: `backend/app/agents/base_agent.py`
- Modify: `backend/app/workflows/ledger.py`
- Create: `backend/app/ai/structured_output.py`
- Modify: `backend/tests/test_ai_profiles.py`
- Modify: `backend/tests/test_agent_team.py`
- Create: `backend/tests/test_agent_trace_controls.py`

**Deliverable contract:** User-controlled agent definitions declare selected profile, prompt, output schema, no-tool/tool policy, token/iteration/time budgets, and fallback behavior. Team events preserve agent/model identity, user-visible prompt/response summaries, errors, and decision handoffs in order. Hidden chain-of-thought is never requested or represented as an available artifact.

**Implemented progress (2026-10-28):** Agent and team coordinators now enforce model-call and elapsed-time budgets on every provider attempt, including the explicit unsupported-response-format fallback. Saved profiles and agent definitions have append-only revision records; create/update actions emit safe control events, and direct, single-agent, and team runs record non-secret immutable configuration snapshots. Public trace and response paths redact bearer/API-key patterns and currently configured credential values, preserving `redacted_fields` paths. Remaining work is structured-output recovery, logger/sink redaction coverage, expanded credential-format coverage, and UI exposure.

- [ ] **Task 6.1: Enforce agent and team budgets.** Test iteration, elapsed-time, and participant limits produce a terminal error event before a further model call. Enforce limits inside the coordinator, not only client-side request validation.
- [ ] **Task 6.2: Validate structured output.** Test valid JSON conforms to a saved output schema; malformed or incompatible output records a validation failure and preserves raw public response only when it passes redaction. Add an explicit user choice between manual correction and a bounded retry for idempotent inference only.
- [ ] **Task 6.3: Make user controls auditable.** Test changing a profile, prompt, or team ordering results in a new definition version and ledger event. A run snapshots definition versions so later edits do not rewrite provenance.
- [ ] **Task 6.4: Harden trace redaction.** Test nested credential-shaped keys, bearer strings, and known profile environment-variable values are absent from API response, logs, and persisted event payloads. Keep a clear `redacted_fields` indicator rather than silently fabricating values.

**Acceptance evidence:** Single and multi-agent use is configurable and bounded by the user, and traces explain outcomes without leaking secrets or pretending to expose hidden reasoning.

## Workstream 7 — Desktop and arbitrary-code capability research (separate release gate)

**Why it is difficult:** Desktop sockets, browser profiles, user home directories, and network access can bypass an application-level capability model. This must not be folded into browser enablement.

**Files:**

- Create: `backend/app/sandbox/contracts.py`
- Create: `backend/app/sandbox/worker_protocol.py`
- Create: `backend/tests/test_sandbox_contracts.py`
- Create: `docs/superpowers/specs/2026-10-28-worker-isolation-design.md`
- Modify: `docs/EXECUTION_SAFETY_BOUNDARY.md`

**Deliverable contract:** This workstream produces an executable threat-model and platform test harness first—not a live desktop/code endpoint. Any future worker can request a typed broker action over narrow IPC, has no host network/filesystem/desktop socket by default, and is stopped through an enforceable process lifecycle.

- [ ] **Task 7.1: Specify worker protocol and threat model.** Document exact IPC messages, capability grants, mounts, process limits, cancellation semantics, supported OS matrix, and non-goals. Include attacks involving inherited environment, `/proc`, symlinks, DNS rebinding, Unix/Wayland/X11 sockets, browser profile paths, and child-process escape.
- [ ] **Task 7.2: Build contract-level harness.** Test a fake worker protocol rejects unknown actions, unauthorized file/domain targets, malformed messages, and action requests after revocation. No direct desktop/network implementation is enabled here.
- [ ] **Task 7.3: Validate one platform sandbox.** Only after the contract suite is green, test a real isolated worker cannot read a seeded secret, reach a test network listener, access a desktop socket, or outlive cancellation. Record exact OS/kernel/container prerequisites and do not generalize results to other platforms.
- [ ] **Task 7.4: Decide release scope from evidence.** Add an explicit go/no-go record. If isolation is incomplete, retain simulation/import-only behavior; if complete, create a new dedicated implementation plan for one narrowly scoped adapter.

**Acceptance evidence:** No desktop or arbitrary-code capability is exposed based solely on a theoretical sandbox or a successful `bwrap` launch.

## Workstream 8 — Functional UI controls and end-to-end usability

**Why it is difficult:** The UI should make user authority legible and operational, not merely display plans. It follows backend controls so every visible state maps to persisted runtime data.

**Files:**

- Modify: `frontend/src/app/api.service.ts`
- Modify: `frontend/src/app/pipelines/pipelines.ts`
- Modify: `frontend/src/app/pipelines/pipelines.html`
- Modify: `frontend/src/app/agents/agents.ts`
- Modify: `frontend/src/app/agents/agents.html`
- Modify: `frontend/src/app/automations/automations.ts`
- Modify: `frontend/src/app/automations/automations.html`
- Create: `frontend/src/app/workflows/workflow-editor.ts`
- Create: `frontend/src/app/workflows/workflow-editor.html`
- Create: `frontend/src/app/workflows/run-detail.ts`
- Create: `frontend/src/app/workflows/run-detail.html`
- Modify: `frontend/src/app/app.routes.ts`
- Create: `frontend/src/app/workflows/workflow-editor.spec.ts`
- Create: `frontend/src/app/workflows/run-detail.spec.ts`

**Deliverable contract:** A user can edit a workflow draft, see validation blockers, publish a revision, view exact approval request scope, approve/deny with a visible expiry, start only eligible runs, cancel a run, inspect ordered events/verifier evidence, configure model profiles/agents, and see multi-agent conversation handoffs. The UI never offers a live arbitrary-code action.

- [ ] **Task 8.1: Build editable workflow draft screen.** Test form/graph edits call optimistic-version draft API, render conflict state, render server validation exactly, and do not claim a draft is executable. Include explicit publish confirmation showing revision number and blockers.
- [ ] **Task 8.2: Build approvals and run detail.** Test pending/approved/denied/expired UI states against fixture API responses; cancellation button becomes terminal once accepted; events are time-ordered and verifier results are visually distinct from action returns.
- [ ] **Task 8.3: Build agent configuration and conversation trace.** Test profile assignment, bounded team configuration, direct-call history, redaction markers, and agent handoff display. The visible trace labels model output as output, tool/verification output as independent evidence, and never labels hidden reasoning.
- [ ] **Task 8.4: Run Electron usability smoke.** Execute a packaged desktop smoke covering draft edit → publish → approval review → fixture run → verification → trace replay. Also test backend disconnect/reconnect status and ensure no non-functioning button is presented as live execution.

**Acceptance evidence:** The last-priority UI is fully wired to working APIs and gives users final say at every consequential decision.

## Cross-cutting verification matrix

| Requirement | Proof before calling it complete |
| --- | --- |
| Editable pipelines | Draft/revision APIs, compiler provenance tests, UI edit/conflict test |
| Single AI calls | Profile selection, direct-call event/redaction test, UI history test |
| Multiple AI agents | Different-profile team test, budgets, ordered handoffs, UI trace test |
| Reusable bots | Typed bot contract, fixture test, immutable composition test |
| User ultimate control | Authenticated approval decision, expiry/revoke/deny tests, run cancellation test |
| Browser automation | Hostile-content, grant, verifier, timeout, cancellation, packaged smoke tests |
| Conversation visibility | Ordered persisted events, redaction suite, reconnect/replay test |
| Desktop/code safety | Per-platform isolation evidence; otherwise remains disabled |

## Completion audit

The finite v1 end state is documented in `docs/PROJECT_END_STATE.md`. The project is not
complete merely because all current backend tests pass. Completion requires direct, current
evidence for each v1 release gate and a working UI control where the system is user-facing.
The browser and desktop/code release gates are separate: a failed gate keeps that capability
disabled. Once the v1 gates pass, stop adding features to this delivery plan; move later ideas
to a separately scoped post-v1 goal.
