# PCOS/AWI task hierarchy

Status as of 2026-10-27. Product intent: `PCOS_AWI_Project_Context.md`. A checked item means its stated prototype code and tests exist, **not** that the AWI product requirement is complete. See `docs/RECONNAISSANCE_AND_BUG_MAP.md` for the original gap review. No commit is implied by a checkbox.

## Delivered prototype foundation

- [x] Pipeline and task-tree models, SQLite pipeline/plan stores, model/store tests (`backend/tests/test_models.py`, `test_db_stores.py`).
- [x] OpenAdapt-style event loading, normalization, step annotation, and associated unit tests (`test_event_loader.py`, `test_step_annotator.py`).
- [x] Heuristic subtask grouping and no-drop tests (`test_subtask_grouper.py`).
- [x] Pipeline ingestion and LLM annotation fallback at unit/integration-fixture level (`test_pipeline_ingestion.py`). Real consented-capture validation remains open.
- [x] BaseAgent, Pipeline Reader, Bot Planner, Bot Builder, orchestration, and trace persistence at prototype level (`test_base_agent.py`, `test_pipeline_reader.py`, `test_bot_planner.py`, `test_bot_builder.py`, `test_orchestrator.py`). Generated bots are **not** safe for live execution.
- [x] FastAPI routes for pipeline, automation, agent-run, and bot registry reads exist. Contract and end-to-end coverage is still limited.

## P0 — Visible, safe Electron demo

- [x] Stable, repeatable YouTube seed with sample planning traces; no executable bot registered. Test two seed runs against isolated SQLite.
- [x] Safe simulation endpoint, persisted ordered events/result/history, dependency validation, failed-prerequisite skips, and SSE replay. Test round-trip and failure cases.
- [x] Disable live plan execution, direct bot running, and legacy dry-run/approval at API and runner boundaries. Test 403 and fail-closed behavior.
- [x] Replace broken GET-EventSource/live-POST UI pairing with POST simulation + GET event replay. Show simulated/not-verified labels and saved history.
- [x] Preserve pipeline/plan selection across existing tabs; distinguish offline, empty, loading, and detail errors; repair stale frontend test.
- [x] Repair Electron status IPC, retry sequence, writable packaged DB, resource layout, and app-owned UI origin with web security enabled.
- [x] Build Angular, run backend and frontend tests, and smoke-launch packaged Linux directory under `xvfb-run`.
- [x] Verify the complete visual flow in the KDE Wayland desktop session using packaged Electron: pipeline → plan → simulation, history after restart, and blocked-SSE disconnect state with replay. App-only screenshot captured through Chromium DevTools.
- [x] Add and run packaged-UI smoke test (`electron/smoke-ui.mjs`) asserting rendered pipeline, plan, ordered simulation replay, and saved result under `xvfb-run`.

## P1 — Permissioned live execution (must precede re-enabling any live route)

- [x] Add a read-only, deny-by-default review of AI-declared per-step capabilities, app/domain targets, approval/consent needs, and blockers. Expose it in the API and Automations tab; test malformed metadata and continued 403 live routes. **This is not permission enforcement.**
- [ ] **Next recommended implementation:** define a versioned, validated capability manifest with explicit app/domain/file allowlists and provenance. Store it separately from AI-generated bot code. Reject missing, wildcard, and unverifiable scopes.
- [ ] Build a structured-action broker between the API and any worker; generated code must never directly receive desktop, network, secrets, or arbitrary host-file access.
- [ ] Add an OS-isolated worker with narrow IPC, timeouts, cancellation, resource limits, revocation, and worker/process audit. `bwrap` is available on this host, but capability mediation and portability remain unresolved.
- [ ] Add approval requests for consequential actions and durable audit of who approved what scope, when, and for which workflow version.
- [ ] Test hostile scripts, denied capability, timeout, cancellation, crash containment, scope escalation, and bypass attempts.
- [ ] Only after P1 and a minimal independent outcome verifier pass, expose an opt-in live-execution path with explicit UI mode and policy checks.

## P2 — Typed AWIR and reliable outcomes

- [ ] Define versioned workflow IR with typed inputs/outputs, semantic targets, preconditions, branches, retries, postconditions, and provenance.
- [ ] Add independent outcome verification (not the executing bot's own success claim).
- [ ] Add bounded recovery and escalation after verification failure; test cycles, partial results, retries, and idempotency.
- [ ] Migrate stored prototype plans without silently upgrading coordinate replays to semantic actions.

## P3 — Real capture, privacy, and reproducibility

- [ ] Add explicit capture consent and per-app/surface exclusions before collection; prove credential redaction and artifact-retention behavior.
- [ ] Encrypt sensitive local artifacts and define key management, export, and deletion semantics.
- [ ] Version skills/bots and record source, model, prompt, review, approval, and execution provenance.
- [ ] Build a reproducible vertical-slice benchmark versus a macro baseline and an AI-agent baseline; include safety and recovery metrics.

## Cross-cutting quality debt

- [ ] Split `backend/app/main.py` into typed request/response routers and explicit lifecycle management.
- [ ] Add browser-level frontend tests for offline, malformed-plan, stream disconnect, and restart persistence.
- [ ] Make backend port ownership and packaged runtime behavior robust when another process already owns port 8000.
- [ ] Remove or clearly label remaining legacy dashboard endpoints and stale docs without deleting user data.
