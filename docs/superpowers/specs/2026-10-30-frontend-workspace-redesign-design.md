# Frontend Workspace Redesign

**Status:** Approved design, pending written-spec review  
**Date:** 2026-10-30  
**Scope:** PCOS desktop frontend, with additive backend support for capture lifecycle and pipeline conversation history

## Design read

PCOS is a local desktop control panel for people creating and supervising computer-using agents. The UI should feel like a restrained, high-trust operations workspace: pipeline ownership is visible, consequential actions are clear, and live work is easy to follow. Preserve the existing dark theme and established route compatibility while simplifying the information architecture.

## Problem statement

The frontend currently separates closely related Automations and Bots work, offers repeated controls in Captures, and presents AI Monitor history as unrelated run/plan/pipeline tabs. A live orchestration looks chat-like but is not a durable conversation, is not grouped by originating pipeline, and exposes internal “thought” trace fields. Capture sessions cannot be deleted. Run persistence stores summaries and LLM-call counts but not provider-reported input/output token usage.

The checkout already contains an append-only conversation event ledger, typed workflow drafts and revisions, typed bot drafts, and a permission-review boundary. The design extends those foundations and does not create a second generic conversation store or treat a simulation as real execution.

## Goals

1. Make the primary navigation and affected workflows easier to understand across the whole app.
2. Remove duplicate, stale, misleading, or unsupported controls found by a system-wide navigation and interaction audit.
3. Add safe, recoverable deletion for capture sessions without deleting derived pipelines or their history.
4. Rebuild AI Monitor around durable conversations grouped under their source pipeline, with ordered agent activity and exact per-call provider token usage where available.
5. Place automation plans, generated bot records, and their history in one pipeline-oriented workspace.
6. Preserve the distinct permissioned agent execution flow. Planning, draft creation, and simulation must never be presented as desktop execution.
7. Keep existing API consumers working while adding the data and endpoints the new UI requires.

## Non-goals

- Enabling live execution for legacy generated scripts or changing the desktop permission model.
- Showing hidden model reasoning as conversation content.
- Replacing the Angular stack or introducing a new component library.
- Replacing every page with a new visual language. Other screens receive focused consistency and interaction fixes only where the audit demonstrates a real issue.
- Inventing token counts for old runs or providers that return no usage metadata.

## Alternatives considered

1. **Keep separate pages and patch each one.** Lowest migration effort, but leaves duplicated navigation and pipeline context fragmented.
2. **Use one pipeline-oriented Workflows workspace and durable pipeline conversations. Recommended.** It joins plans and bots while preserving distinct resource types, and makes the pipeline the shared origin for conversation history. It requires additive storage/API work but gives the user one coherent place to understand what was created and why.
3. **Replace the application with a single all-purpose dashboard.** Could reduce navigation further, but would combine capture, authoring, planning, permissions, and monitoring into one surface and risk hiding distinct safety boundaries.

## Information architecture and visual language

- Consolidate Automations and Bots under one **Workflows** navigation item. Keep `/automations` and `/bots` as compatibility redirects into the relevant Workflows view.
- Keep Captures, Pipelines, Agent Builder, AI Monitor, Monitoring, Settings, and Desktop Access as separate destinations because they represent different lifecycle stages or permissions.
- Preserve the existing dark visual foundation and restrained purple accent. Use consistent status colors only where they carry real state. Prefer grouped sections and clear hierarchy over decorative cards, redundant toolbars, and repeated primary actions.
- Make loading, empty, error, disabled, and confirmation states explicit. Ensure keyboard operation, visible focus, readable contrast, responsive layout, and reduced-motion behavior.
- Audit each active route for repeated actions, controls without a real backend operation, sample data presented as live state, unclear labels, and broken empty/error states. Remove or relabel only controls whose behavior is demonstrably unsupported or duplicated; preserve working user operations.

## Captures

- Keep recording controls and the session list together. Show one refresh/retry affordance per relevant state.
- Each session has one primary action based on state: **Process** for unprocessed sessions; **View pipeline** for processed sessions when a linked pipeline exists. Keep details available without duplicating the same action in both row and detail panel.
- Add **Move to trash** with a confirmation that names the selected session and states that its derived pipelines and conversation history remain.
- The backend moves the complete session directory under a PCOS-managed trash location, recording a restorable trash id. It refuses deletion while the session is being recorded or processed, validates the resolved path is inside OpenAdapt's capture root, and refuses restore if the original destination already exists.
- Offer a short-lived **Undo** affordance after deletion and a trash restore operation. No hard-delete UI is in this scope.
- Hide raw filesystem paths from the ordinary session detail view; retain the existing API path field for compatibility and offer copy-path only if the audit confirms it is useful.

## AI Monitor and pipeline conversations

- Replace the Runs / By Plan / Pipeline Creation tabs with a pipeline-first history rail. Pipelines are the top-level groups; each group contains conversations/runs in reverse chronological order. Opening a conversation restores its ordered activity in the main transcript.
- Keep explicit **New planning run** and **Stop viewing** actions. Starting work is a user-initiated operation. Opening old history must never start a new run.
- Render user-visible prompts, agent start/completion/error states, safe tool/action summaries, the final plan result, and links to its generated plan/bots as chronological messages. Do not render private chain-of-thought. Existing trace thought fields are not conversation messages.
- Record each model call's `input_tokens`, `output_tokens`, optional `total_tokens`, model identifier, and usage availability. Counts are provider-reported values, not tokenizer estimates. Store only sanitized user-visible request/result summaries needed for audit; do not persist hidden reasoning or raw image payloads.
- Display per-call counts and conversation totals. A missing provider count is shown as **Usage unavailable**, never zero. Pre-existing runs without usage data remain readable and explicitly unavailable.
- Associate every orchestration agent run with both `pipeline_id` and `conversation_id`; associate its resulting plan and created bot records with the same pipeline/conversation. Include pipeline annotation exchanges in that pipeline's history where ledger data exists.
- Keep historical sample/demo records clearly distinguished from actual model runs using provenance from data, not hard-coded identifiers in the component.

## Unified Workflows workspace

- The consolidated page is pipeline-oriented, with a searchable/selectable pipeline and views for **Plans**, **Bots**, and **History**. Plans and bots show their source pipeline and originating conversation when known.
- Preserve current plan capabilities: create from a selected pipeline, inspect steps, rename/delete, view planning traces, review permission-readiness blockers, and inspect saved simulation history.
- Preserve simulation labeling: it previews ordered steps and does not open applications, run generated scripts, or verify task outcomes.
- Show typed bot drafts and immutable published revisions as distinct from the legacy script registry. Do not imply legacy script records are safe, published, or executable. The new workspace must not add a run action for them.
- Keep old routes as redirects with query state so existing links continue to reach the correct view.

## Data and API design

Existing API base `/api` stays in place. New endpoints are additive; current SSE, CRUD, and list routes remain compatible during this work. The OpenAPI 3.1 design companion is `docs/api/frontend-workspace-openapi.yaml`.

| Resource | Relationship | Important data |
|---|---|---|
| Capture session | May produce one or more pipelines | Stable capture id, root-relative session id, status |
| Pipeline conversation | Belongs to one pipeline; may create one plan | Conversation id, pipeline id, status, timestamps, plan id, token totals |
| Conversation event | Belongs to one conversation; ordered by sequence | actor, event kind, safe content summary, usage counts/model when applicable |
| Automation plan | Belongs to one pipeline and conversation when created by a run | plan id, pipeline id, conversation id, status |
| Bot draft/revision | Derived from a plan/conversation when provenance is available | typed definition, draft version, immutable revision id |
| Capture trash item | Refers to one moved capture directory | trash id, original capture id, moved/expiry timestamps |

### Endpoint contract

- `GET /api/captures` remains compatible and may add a stable `capture_id` field.
- `DELETE /api/captures/{capture_id}` moves the capture to managed trash and returns `trash_id`; it preserves generated pipelines.
- `POST /api/capture-trash/{trash_id}/restore` restores the directory when the original path is still available.
- `POST /api/pipelines/{pipeline_id}/conversations` starts a planning run and returns `202 Accepted` plus a conversation id and stream URL.
- `GET /api/pipelines/{pipeline_id}/conversations?limit=&cursor=` lists pipeline conversations, newest first, with cursor pagination.
- `GET /api/pipeline-conversations/{conversation_id}/events?limit=&cursor=` returns ordered, paginated conversation events.
- `GET /api/pipeline-conversations/{conversation_id}/stream` streams live events as `text/event-stream`.
- `GET /api/typed-bots/drafts?limit=&cursor=` lists typed bot drafts for the unified workspace; provenance links a draft to its source pipeline/conversation when present.
- Existing `GET /api/automations/create/{pipeline_id}/stream` remains available as a compatibility route while the UI migrates.

Use snake_case JSON field names to match the current Python API. Collection responses use `{data, pagination}`. Cursor pagination is stable by creation timestamp plus unique id for conversation lists and by sequence for events. Defaults: 20 conversations and 50 events; maximum 100 per page. Invalid limits/cursors produce actionable client errors.

New endpoints document RFC 7807 Problem Details for 400/404/409/422/500/503 errors. Do not globally change legacy error bodies in this additive release. New destructive and model-start operations remain limited to the existing local desktop API boundary; they do not create remote access or broaden permissions. Rate/concurrency limits are local: at most one active planning conversation per pipeline and bounded event-page size.

### Compatibility and evolution

- Treat `/api` as the current local API major version. Add new endpoints and optional response fields only; do not remove or rename existing fields/routes in this change.
- Keep old stream behavior reachable until all app clients use the conversation resource. Mark it deprecated in docs only after migration is complete and provide a successor link.
- No version bump is needed for additive changes. Any future breaking change requires a new major path and a migration period.

## Failure and privacy behavior

- Capture deletion returns conflict if recording or processing is active, not found for an unknown capture, and a validation error for invalid ids or paths. Failed moves leave the original untouched.
- Restore returns conflict when the destination exists and not found when the trash item has expired or is missing.
- A conversation that fails still has a durable status and error event. Partial model runs remain visible, with no fake plan/bot success.
- Usage counts are nullable and include source availability. Secret-shaped fields and credential values continue to be rejected/redacted by the existing ledger. Token-count field names must be explicitly recognized as numeric usage metadata, not credential values.
- Conversation content is local, user-visible orchestration data. Do not store hidden chain-of-thought, screenshots, or raw provider payloads in the event ledger.

## Acceptance criteria

1. No duplicate session refresh or duplicated process action remains; selection, processing, view-pipeline, and deletion work from a single clear state-specific action.
2. A capture deletion can be undone, refuses unsafe state/path cases, and leaves derived pipeline data intact.
3. AI Monitor history is grouped by pipeline, shows each conversation in chronological order, and restores persisted history after reload.
4. New conversations show provider-reported input/output token counts per model call and total. Old or unsupported usage is explicitly unavailable.
5. Internal model reasoning is absent from the user-facing conversation transcript.
6. Workflows is the only primary navigation item for Automations/Bots; legacy links redirect and preserve context.
7. Plans, typed bot drafts/revisions, legacy registry items, and simulation are clearly differentiated; no unsupported live-execution action is added.
8. Every active route has understandable loading, error, and empty states; the keyboard and visible-focus path remains usable.
9. The frontend audit records each removed or relabeled control and why its behavior was duplicate, stale, or unsupported.
10. OpenAPI lint reports no errors. No test suite is run unless the user asks for tests.

## Design self-review

- No placeholders remain. The concepts pipeline, conversation, plan, bot draft/revision, and simulation are distinct throughout.
- The route consolidation does not remove legacy routes; it redirects them.
- The UI transcript does not expose internal reasoning, while token counts remain available as usage metadata.
- Capture deletion and pipeline retention are consistent: only the capture directory is moved; its derived artifacts remain.
- Implementation is decomposed in the plan into capture lifecycle, conversation persistence/API, AI Monitor, Workflows consolidation, then cross-route UI audit and OpenAPI validation.
