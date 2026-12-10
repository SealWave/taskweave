# PCOS working runtime foundation

Date: 2026-10-28. Approved direction: browser execution first, backend first. This is the first delivery slice of the larger AWI objective, not a reduction of that objective.

## Product contract

The user owns the workflow and the final decision. A capture or AI inference produces a proposal. The user can edit the proposal, choose models and agents, inspect the messages and tool events that produced it, grant exact capabilities, approve consequential actions, stop a run, and inspect independent verification evidence. The UI may lag backend capability, but every control needs an API and persisted state.

The eventual system supports deterministic browser and desktop bots, single model calls, multiple collaborating agents with per-agent models, editable pipelines, reusable bots, and outcome verification. Work is delivered in independently testable stages so existing read and simulation flows continue while live capability grows.

## Architecture and boundaries

1. **Versioned workflow definition.** Store a typed workflow separately from the recorded `Pipeline` and legacy `AutomationPlan`. A workflow revision is immutable after publication. Steps identify inputs, outputs, dependencies, action kind, scoped target, timeout, retry and approval policy, and verifier. Editing creates a new revision. Legacy plans are import candidates, never automatically executable.
2. **Model and agent registry.** Store provider profiles and agent definitions separately. Each agent selects a model profile, prompt, tool allowlist, iteration/time budget, and output schema. A single model call uses the same model adapter without an agent loop. Secrets are references to OS environment or a future secret store, not API responses or trace payloads.
3. **Conversation ledger.** Record ordered, timestamped agent/model messages, tool requests and results, decisions, and errors, tied to pipeline, plan, workflow revision, and run. Persist exact user-visible messages and redacted tool data. Internal hidden reasoning is not claimed or exposed. User corrections become new ledger entries, preserving provenance.
4. **Execution coordinator.** Persist state transitions before external effects. Resolve dependencies, preconditions, and parameter bindings. Use bounded retries only for explicitly idempotent steps. An approval request pauses the run until a user decision bound to the workflow revision, step, action, target, and expiry. Cancel/revoke halts remaining work. Resumption checks current state and grants again.
5. **Action broker and isolated adapters.** Generated Python is never run by the API. The first live adapter accepts typed Playwright browser actions in a fresh browser context. The broker enforces exact HTTPS domain scope, rejects private/local targets and unexpected redirects, and gives the adapter no ambient browser profile or filesystem access. Desktop and arbitrary code workers require separately validated OS isolation and broker mediation before enablement.
6. **Independent verification.** A verifier reads the browser state or authorized API independently of the action's success return and persists evidence. A failed check moves the run to a terminal failure or a user-visible bounded recovery proposal. Posting, purchases, messages, account changes, and deletion require approval even if a verifier exists.

## Data flow

Capture events become a `Pipeline`. Inference agents append their exchanges to the ledger. The user edits the pipeline, then the compiler produces a draft workflow. Validation rejects cycles, unresolved inputs, missing verifiers for effectful actions, unknown capabilities, and unscoped targets. A user publishes a revision. A run snapshots that revision, asks for any required grants/approvals, executes through the broker, independently verifies effects, and records a final result with all events and evidence.

## Failure behavior

Invalid drafts remain editable but cannot be published or executed. Model failure records the failed call and permits manual correction. A worker crash or timeout stops the run; it does not mark the action successful. A disconnected UI can reconnect to the persisted run. Cancellation and approval denial leave an auditable terminal state. A non-idempotent effect is never retried automatically after an ambiguous outcome.

## Delivery sequence and proof

### A. Contract and provenance foundation

Add strict versioned workflow models, revision persistence, validation, and conversation ledger. Expose read/edit/publish and trace APIs. Prove invalid dependencies and scopes are rejected, revisions do not mutate under a run, and agent exchanges can be reconstructed in order. Keep existing simulation and disabled live routes intact.

### B. AI configuration and orchestration

Add model profiles and per-agent selections, single-call AI tasks, bounded multi-agent delegation, structured outputs, and human corrections. Prove different agents use their selected models and that tool/model events are persisted without secrets. Preserve the existing one-provider path during migration.

### C. Permissioned browser action slice

Add grants, approval requests, action broker, Playwright adapter, independent verifier, cancellation, and durable run state. Prove a local fixture workflow succeeds, wrong-domain/redirect/private-network actions fail, denial and cancellation stop effects, and verifier failure is reported. Only this typed browser action route may become live after those checks pass. Generated Python and desktop actions stay disabled.

### D. Reusable bots and broader adapters

Represent a bot as a versioned typed workflow fragment with declared inputs, outputs, tests, and provenance. Support composition and user approval. Add isolated desktop and code workers only after platform-specific confinement tests. Add recovery proposals, regression tests, consent/redaction, and benchmarks before broad release.

### E. UI and product usability

Connect backend controls to pipeline editing, model/agent setup, conversation timeline, grants and approvals, run status, stop/retry, and verification evidence. Prioritize functional controls and clear state before visual polish.

## Current-state constraints

Python 3.11+ and the current FastAPI/SQLite backend remain the initial runtime. Angular and Electron remain the user shell. Live generated-code execution remains blocked. Current `Pipeline`/`AutomationPlan` rows and user SQLite data must be preserved. Existing working-tree changes belong to the user unless directly changed for this design. No cloud provider is assumed local or private.
