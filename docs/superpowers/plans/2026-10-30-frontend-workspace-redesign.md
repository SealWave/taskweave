# Frontend Workspace Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make PCOS easier to operate by consolidating the workflow UI, adding recoverable capture deletion, and giving AI planning runs durable pipeline-scoped conversation history with exact provider usage counts.

**Architecture:** Extend the existing append-only conversation ledger and SQLite stores instead of introducing a parallel history system. Add local API resources for capture trash and pipeline conversations, then build focused Angular screens for capture lifecycle, conversation history, and a unified Workflows workspace. Keep planning, simulation, legacy bot scripts, and permissioned computer execution visibly separate.

**Tech Stack:** Angular 22 standalone components/signals, TypeScript, FastAPI, SQLite, OpenAPI 3.1, existing local desktop API boundary.

## Global Constraints

- Existing `/api` routes and response fields remain compatible; new endpoints and optional fields are additive.
- Capture deletion moves files to PCOS-managed recoverable trash and never deletes derived pipelines, plans, conversations, or bots.
- Only exact provider-reported token counts are displayed. Unknown counts remain unavailable, not zero or estimates.
- Internal model reasoning and raw screenshot payloads are not conversation messages.
- Planning and simulation never imply desktop execution; legacy generated scripts do not receive a new run action.
- Keep the existing dark theme and restrained purple accent; use consistent semantic status color, keyboard support, visible focus, readable contrast, responsive layout, and reduced-motion support.
- Do not add or run automated tests unless the user explicitly asks. Use compilation, OpenAPI lint, and manual UI/API review for validation.
- Preserve all pre-existing uncommitted user changes. Stage only files belonging to this objective.

---

## File map

| File | Responsibility |
|---|---|
| `backend/app/captures/store.py` | Validate capture ids/paths, track trash metadata, perform reversible directory moves |
| `backend/app/captures/routes.py` | HTTP boundary for capture trash/restore |
| `backend/app/main.py`, `backend/app/processing/pipeline_ingestion.py` | Add capture ids to list response, share per-session lock across manual and background ingestion, mount capture router |
| `backend/app/db/memory_store.py` | Initialize capture-trash and conversation metadata tables |
| `backend/app/workflows/conversations.py` | Conversation lifecycle, pipeline grouping, cursor pagination, token totals |
| `backend/app/workflows/routes.py` | Start/list/replay pipeline conversations and list typed bot drafts |
| `backend/app/workflows/ledger.py` | Add safe pagination and accept only numeric token-usage fields without weakening secret checks |
| `backend/app/agents/base_agent.py` | Capture exact provider-reported per-call model usage |
| `backend/app/agents/pipeline_reader.py` | Include optional user goal in the pipeline-analysis request |
| `backend/app/db/automation_store.py` | Link agent runs to pipeline/conversation and persist per-run usage |
| `backend/app/executor/orchestrator.py` | Persist conversation lifecycle/events and associate plans/bots with pipeline/run |
| `backend/app/bots/store.py`, `backend/app/bots/routes.py` | List typed bot drafts with pagination and provenance for the workspace |
| `frontend/src/app/api.service.ts` | Typed clients for capture trash, conversation history, and typed bot draft collection |
| `frontend/src/app/captures/captures.ts/html/css` | Single-action capture list/detail and delete/undo flow |
| `frontend/src/app/agents/agents.ts/html/css` | Pipeline-first durable conversation monitor and exact usage display |
| `frontend/src/app/workflows/workflows.ts/html/css` | Combined pipeline-oriented Plans/Bots/History workspace |
| `frontend/src/app/app.routes.ts`, `frontend/src/app/layout/layout.ts/html/css` | One Workflows nav item and compatibility redirects |
| `frontend/src/app/automations/*`, `frontend/src/app/bots/*` | Redirect old routes and preserve query context; remove duplicate navigation entry points |
| `docs/api/frontend-workspace-openapi.yaml` | Keep the implemented API contract aligned and lintable |
| `docs/FRONTEND_AUDIT.md` | Record each real duplicate, stale, unsupported, or confusing control found and the disposition |

---

### Task 1: Recoverable capture-session deletion

**Files:**
- Create: `backend/app/captures/__init__.py`
- Create: `backend/app/captures/store.py`
- Create: `backend/app/captures/routes.py`
- Modify: `backend/app/db/memory_store.py`
- Modify: `backend/app/main.py`
- Modify: `backend/app/processing/pipeline_ingestion.py`
- Modify: `docs/api/frontend-workspace-openapi.yaml`

**Interfaces:**
- `capture_id_for_session(session_id: str) -> str` returns a stable URL-safe id derived from the validated root-relative session id.
- `trash_capture(capture_id: str) -> dict` moves the full capture directory and returns `capture_id`, `trash_id`, and `status`.
- `restore_capture(trash_id: str) -> dict` restores to its original location only when the destination is free.
- Both operations reject traversal, symlinks that escape the capture root, active recording, and active ingestion. Manual processing and the periodic ingestion worker use the same session lock.

- [x] **Step 1: Add trash metadata initialization.** Create table `capture_trash(id TEXT PRIMARY KEY, capture_id TEXT NOT NULL, session_id TEXT NOT NULL, moved_at TEXT NOT NULL, UNIQUE(capture_id))` with an index on `session_id`. Add `init_capture_trash()` to `memory_store.init_db()` after the existing extended-store initialization.
- [x] **Step 2: Add stable capture ids and path validation.** In `backend/app/captures/store.py`, resolve `~/.openadapt/captures`, join only a non-empty relative session id, resolve the candidate, and require `candidate.is_relative_to(captures_root)` and a `recording.db` file. Compute `capture_id` as the first 32 lowercase hex characters of SHA-256 over the normalized POSIX relative id.
- [x] **Step 3: Add the move-to-trash transaction.** Generate a UUID trash id, create `~/.pcos/trash/captures/<trash_id>`, atomically move the capture directory with `os.replace`, then commit the metadata row. On DB failure, move the directory back. Return a conflict when recording or pipeline processing owns the session.
- [x] **Step 4: Add restore.** Read the trash metadata by id, verify the saved target remains beneath the OpenAdapt root, refuse an existing destination, atomically move the directory back, and delete the metadata row only after the move succeeds. Preserve the metadata if restoring fails.
- [x] **Step 5: Add routes and compatibility fields.** Mount a capture router in `main.py`; add `capture_id` to each existing `/api/captures` item without removing `session_id` or `db_path`. Implement `DELETE /api/captures/{capture_id}` and `POST /api/capture-trash/{trash_id}/restore` with the documented status/error responses.
- [x] **Step 6: Protect all processing paths from deletion races.** Add a shared per-session operation-lock context manager in `captures/store.py`. Use it in `process_single_session`, `process_all_unprocessed_sessions` in `backend/app/processing/pipeline_ingestion.py`, and capture trashing. Hold the lock through load/ingest/mark or the directory move, release in `finally`, and return 409 when another operation owns it. Read active recording state and compare the resolved capture directory before moving.
- [x] **Step 7: Align and lint OpenAPI.** Confirm id format, success bodies, and 400/404/409/500 Problem schemas match the handlers. Run `npx --yes @redocly/cli lint docs/api/frontend-workspace-openapi.yaml`; expected: “valid” and no warnings.

### Task 2: Provider usage and durable pipeline conversations

**Files:**
- Create: `backend/app/workflows/conversations.py`
- Modify: `backend/app/workflows/ledger.py`
- Modify: `backend/app/workflows/routes.py`
- Modify: `backend/app/db/memory_store.py`
- Modify: `backend/app/db/automation_store.py`
- Modify: `backend/app/agents/base_agent.py`
- Modify: `backend/app/agents/pipeline_reader.py`
- Modify: `backend/app/executor/orchestrator.py`
- Modify: `backend/app/bots/store.py`
- Modify: `backend/app/bots/routes.py`
- Modify: `docs/api/frontend-workspace-openapi.yaml`

**Interfaces:**
- `create_pipeline_conversation(pipeline_id: str, goal: str | None) -> dict` creates a `running` conversation row and returns its id.
- `list_pipeline_conversations(pipeline_id: str, limit: int, cursor: str | None) -> dict` returns `{data, pagination}` newest first.
- `list_conversation_events(conversation_id: str, limit: int, cursor: str | None) -> dict` returns `{data, pagination}` ordered by ledger sequence.
- Conversation events are appended to the existing ledger with subject type `run` and subject id equal to `conversation_id`.
- Event payload usage fields are `input_tokens`, `output_tokens`, `total_tokens`, `usage_available`, and `model`; counts are integers or `null`.

- [x] **Step 1: Add conversation metadata storage.** Create `pipeline_conversations(id, pipeline_id, plan_id, goal, status, created_at, updated_at, input_tokens, output_tokens, total_tokens, usage_availability, error)` and indexes by `(pipeline_id, created_at, id)` and `status`. Initialize via `memory_store.init_db()`.
- [x] **Step 2: Add store operations.** Implement insert, atomic active-run conflict check, get by id, complete/fail/stop update, and keyset pagination. Encode cursors as URL-safe JSON containing both `created_at` and `id`; reject malformed cursors and limits outside 1-100. A conversation page defaults to 20 rows.
- [x] **Step 3: Add event pagination to the ledger.** Implement `list_events_page(subject_type, subject_id, limit, after_seq)` with `seq > after_seq`, ascending order, `limit + 1` fetch, and `next_cursor`/`has_more`. Preserve the existing `list_events()` behavior for its current route.
- [x] **Step 4: Safely accept token-count metadata.** Keep rejecting credential-shaped fields and credential values. Permit only exact usage field names (`input_tokens`, `output_tokens`, `total_tokens`) when each value is a non-negative integer or null; any string or other secret-like key remains rejected. Do not whitelist arbitrary keys containing “token”.
- [x] **Step 5: Capture provider usage per call.** In `BaseAgent.run`, after each successful response, read `response.usage.prompt_tokens`, `completion_tokens`, and `total_tokens` when present. Add the model and nullable values to a per-call `usage_trace` and emit an `agent_usage` callback event. For unsupported providers, emit `usage_available: false` and null counts. Do not store `messages`, raw responses, screenshot data, or private thoughts in usage records.
- [x] **Step 6: Persist pipeline and conversation provenance.** Add `conversation_id` and `token_usage_json` columns to `agent_runs`, retaining existing `pipeline_id`. Add optional `conversation_id` to `_log_agent_run` and pass both ids from `orchestrate_pipeline`. Associate the saved automation plan with its pipeline/conversation through the conversation row and event payload; preserve legacy plans without conversation ids.
- [x] **Step 7: Persist safe visible events.** For agent start/done/usage callbacks, append ordered ledger events containing status, agent label, safe 500-character input/output summaries, model and exact usage. Do not persist or emit `thought` as a conversation message. Append final plan link or error and update conversation status/totals transactionally.
- [x] **Step 8: Add conversation HTTP resources.** `POST /api/pipelines/{pipeline_id}/conversations` validates the pipeline, writes the conversation, queues the orchestration as a background task, and returns 202 with `conversation_id` and stream URL. Add paginated conversation-list, event-page, and SSE replay routes. The stream reads the ledger after the caller's sequence cursor and terminates only after a terminal conversation status. Keep the legacy stream endpoint unchanged.
- [x] **Step 9: Apply an optional goal.** Accept an optional trimmed goal of at most 2,000 characters. Include it in `run_pipeline_reader`'s user prompt as a user-provided planning constraint, and persist the same visible goal event. Empty/omitted goal preserves current pipeline-only behavior.
- [x] **Step 10: List typed bot drafts.** Add `list_bot_drafts(limit, cursor)` to `backend/app/bots/store.py` and `GET /api/typed-bots/drafts` with the shared cursor envelope. Show pipeline/conversation provenance only when it is bound by trusted server-side metadata; never treat user-supplied definition provenance as verified, and do not infer provenance from names or hard-coded ids.
- [x] **Step 11: Match the OpenAPI contract.** Add response/error examples and ensure method/path/schema names agree with the FastAPI routes. Run Redocly lint; expected: no errors and no warnings.

### Task 3: Capture session UI and single-action states

**Files:**
- Modify: `frontend/src/app/api.service.ts`
- Modify: `frontend/src/app/captures/captures.ts`
- Modify: `frontend/src/app/captures/captures.html`
- Modify: `frontend/src/app/captures/captures.css`

**Interfaces:**
- API client methods: `trashCapture(captureId: string)` and `restoreCapture(trashId: string)`.
- Component state: `pendingTrash`, `trashError`, and `undoTrashId`; selection uses `capture_id`, not filesystem path.

- [x] **Step 1: Add typed capture API shapes.** Define capture, trash, and restore response interfaces in `api.service.ts`; encode the opaque capture id as a path segment and preserve the current list/process methods.
- [x] **Step 2: Implement delete and restore state.** In `captures.ts`, add request/loading/error signals, selected-session guards, a `trashSession` method, and `undoTrash`. After success, remove the row locally and refresh from the API. Restore refreshes the list and restores selection when the capture is present.
- [x] **Step 3: Simplify row actions.** Keep one state-appropriate action per row: Process when unprocessed, View pipeline when a linked pipeline exists, otherwise show processed state. Remove the duplicated refresh button and remove the second process button from the detail section.
- [x] **Step 4: Add clear confirmation and undo.** Add an accessible confirmation dialog naming the session and explicitly stating that linked pipelines/history are retained. After moving to trash, show one Undo action using returned `trash_id`. On restore conflict/error, keep the session in trash and show an actionable message.
- [x] **Step 5: Improve details and states.** Replace raw database path as the default detail with stable session id and task/time/event details. Keep the existing API field intact. Provide visible labels and focusable controls for loading, empty, error, recording, processing, and selected states.
- [x] **Step 6: Review responsive behavior and keyboard path.** Ensure the detail panel stacks below the list on narrow widths, dialog traps/returns focus, Enter/Space activate rows through buttons rather than click-only containers, and reduced-motion preferences disable nonessential pulses.

### Task 4: Rebuild AI Monitor as durable pipeline conversation history

**Files:**
- Modify: `frontend/src/app/api.service.ts`
- Modify: `frontend/src/app/agents/agents.ts`
- Modify: `frontend/src/app/agents/agents.html`
- Modify: `frontend/src/app/agents/agents.css`

**Interfaces:**
- `PipelineConversation`: id, pipeline id, optional plan id/goal, status/timestamps, token totals, usage availability.
- `ConversationEvent`: sequence, actor, event type, safe payload, timestamp.
- Main screen state is selected pipeline, conversation page, selected conversation, ordered events, composer goal, and stream status.

- [x] **Step 1: Add client methods.** Add typed methods for start/list conversation, list event page, and SSE URL with an optional sequence cursor. Keep legacy agent-run methods for other existing routes.
- [x] **Step 2: Replace tab history with pipeline groups.** Load pipelines and their paginated conversations. Group history by pipeline and show conversation timestamp, outcome, plan link, and token-usage availability. Remove Runs/By Plan/Pipeline Creation tabs and hard-coded sample IDs.
- [x] **Step 3: Replace stream-only transcript.** Render persisted event pages in sequence with accessible role labels for user goal, agent status, safe result summary, plan result, errors, and model-call usage. Do not render the existing `thought` event fields.
- [x] **Step 4: Add explicit planning composer.** Require a selected pipeline; accept optional goal text; start only after the user activates New planning run. Load historical conversation when selected. Opening query params or legacy links must never auto-start; retain explicit `autostart=1` only for existing compatibility if the caller is a current in-app explicit start action.
- [x] **Step 5: Show token usage honestly.** For every model-call event display input/output values and model name when available. Show conversation totals; distinguish partial/unavailable counts with text and accessible labels. Never render null as zero or infer from text length.
- [x] **Step 6: Handle stream lifecycle.** Stream from the conversation id, deduplicate by event sequence, reconnect/reload from the last sequence after disconnect, stop reading on a terminal state, and refresh pipeline history when a plan is created. Stopping the view must not claim it cancelled backend work.
- [x] **Step 7: Retain useful navigation.** Add links from plan-complete messages to the matching plan in Workflows, and from a pipeline heading to its pipeline detail. Remove redundant Run Automation/New Run/Start Automation buttons; leave one primary start action.

### Task 5: Combine Automations and Bots in Workflows

**Files:**
- Create: `frontend/src/app/workflows/workflows.ts`
- Create: `frontend/src/app/workflows/workflows.html`
- Create: `frontend/src/app/workflows/workflows.css`
- Modify: `frontend/src/app/api.service.ts`
- Modify: `frontend/src/app/app.routes.ts`
- Modify: `frontend/src/app/layout/layout.ts`
- Modify: `frontend/src/app/automations/automations.ts`
- Modify: `frontend/src/app/bots/bots.ts`

**Interfaces:**
- Query selection: `view=plans|bots|history`, optional `pipeline` and `plan` identifiers.
- Workspace collections: existing automation plans, legacy bot registry, typed bot drafts, and per-plan simulation/history.

- [x] **Step 1: Add typed draft list client.** Add `getTypedBotDrafts(limit, cursor)` returning data and pagination; keep `getBotTools()` for the legacy script registry.
- [x] **Step 2: Build one workspace shell.** Add pipeline filter and Plans/Bots/History view controls, shared search where useful, and one consistent detail area. Ensure every row identifies whether it is a plan, typed draft, published revision, or legacy script record.
- [x] **Step 3: Reuse plan operations without duplicating state.** Move create/select/rename/delete/simulation/permission-review operations from the automation screen into the workspace service/component. Preserve simulation-only wording and the blocked live-execution readiness panel. Do not expose `runBot` or legacy execute URLs in the workspace.
- [x] **Step 4: Show bot provenance and safety status.** List typed drafts and legacy bot records separately. Show source pipeline/conversation only when backend provenance confirms it. Do not label legacy scripts as published typed bots or executable approved bots.
- [x] **Step 5: Consolidate navigation and route compatibility.** Add one `Workflows` nav item. Route `/automations` to `/workflows?view=plans` and `/bots` to `/workflows?view=bots`, preserving requested pipeline/plan query values. Update in-app links to canonical Workflows route.
- [x] **Step 6: Retire duplicate UI safely.** Remove old page navigation entry points and prevent old components from accidentally rendering as separate screens. Keep compatibility redirects; do not delete shared API methods still used elsewhere.

### Task 6: Whole-frontend UI operations audit

**Files:**
- Review and edit only proven affected component/template/style files under `frontend/src/app/{agent-builder,monitoring,pipelines,settings,desktop-access,layout}` plus the three areas above.
- Create: `docs/FRONTEND_AUDIT.md`

- [x] **Step 1: Inspect every routed page.** Walk Captures, Pipelines, Agent Builder, AI Monitor, Workflows, Monitoring, Settings, and Desktop Access. Record each interactive control, its API action, and whether it duplicates another action, has no implementation, or misstates behavior.
- [x] **Step 2: Correct only evidence-backed issues.** Remove or relabel only controls with absent handlers/API support or duplicated intent. Do not remove permission, safety, recovery, or navigation controls solely for visual simplicity.
- [x] **Step 3: Normalize common interaction states.** Align page title/action placement, loading/empty/error/retry presentation, keyboard-accessible click targets, visible focus, destructive confirmation, and button disabled states without replacing the app's existing theme or forms.
- [x] **Step 4: Document disposition.** In `docs/FRONTEND_AUDIT.md`, list route, observed control/problem, evidence (handler/API endpoint or component state), action taken, and retained behavior. Do not claim a page audited if it was not inspected.

### Task 7: Build and manual acceptance review

**Files:**
- Review all implementation files above.
- Review: `docs/superpowers/specs/2026-10-30-frontend-workspace-redesign-design.md`
- Review: `docs/api/frontend-workspace-openapi.yaml`

- [x] **Step 1: Build the Angular frontend.** Run `npm run build` from `frontend/`. Expected: Angular compilation succeeds without template or type errors.
- [x] **Step 2: Validate the API contract.** Run `npx --yes @redocly/cli lint docs/api/frontend-workspace-openapi.yaml`. Expected: valid contract with no errors or warnings.
- [ ] **Step 3: Review the rendered Capture flow manually.** Confirm one refresh control, one state-specific process/view action, delete confirmation, successful undo, disabled active-recording deletion, and useful loading/empty/error copy.
- [ ] **Step 4: Review AI Monitor manually.** Select a pipeline, start a planning conversation, reload the page, reopen history, inspect ordered messages and exact usage values, verify unavailable counts are explicit, and confirm private thoughts are not displayed.
- [x] **Step 5: Review Workflows manually.** Open legacy `/automations` and `/bots` paths, verify redirects retain selection, inspect Plans/Bots/History, and confirm simulation and legacy scripts are never presented as live desktop execution.
- [ ] **Step 6: Review all routes at desktop and narrow widths.** Check keyboard-only navigation, focus visibility, state messages, responsive overflow, contrast, and reduced-motion behavior. Record any remaining issue in the audit document; leave no known broken core interaction unreported.
- [x] **Step 7: Inspect final diff.** Use `git diff --check` and `git status --short`; verify unrelated user changes remain untouched and only task files are included in any commit.

## Plan self-review

- Every spec goal maps to Tasks 1-6; exact usage and historical-unavailable behavior map to Tasks 2 and 4.
- Capture recovery and pipeline retention map to Task 1 and the Captures UI task.
- Old paths remain redirects, while the primary nav has one Workflows destination.
- Token-count key allowlisting is constrained to numeric metadata and does not weaken secret rejection.
- Tests are intentionally absent because the task instructions prohibit adding or running them unless requested. Build, OpenAPI lint, and manual acceptance provide the planned validation.
- No placeholder task, unknown callback signature, or hard-coded sample identifier is left in the execution steps.
