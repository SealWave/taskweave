# ADR-0003: Recover abandoned execution runs with renewable leases

## Status

Accepted for agent and typed workflow runs. Packaged process-kill verification remains pending.

## Context

Agent and workflow execution is persisted separately from FastAPI background workers. A process
restart can kill a worker after its run was stored as `pending` or `running`, leaving the UI with a
state that never changes. Desktop input may have reached the operating system before the worker
lost its ability to save the result, so startup recovery must not claim that the task definitely
failed or succeeded.

## Decision

Persist a 90-second lease for pending and running runs. Agent workers claim a run once and renew the
lease every 30 seconds while model or desktop work continues. Workflow progress renews its lease.
On startup and every 10 seconds, the backend settles expired leases. Never rewrite terminal runs.
Use `unknown_outcome` if a lost agent run had desktop capability or a lost workflow recorded an
unverified side effect; use `failed` when no side effect could have occurred, and preserve a user
cancel as `cancelled` when the outcome is known. Commit workflow status, run snapshot, and recovery
event in one transaction. Backfill missing leases on legacy active rows from their last update.

## Alternatives considered

- Mark every abandoned run `failed`: rejected because it can hide a desktop action that actually
  happened.
- Replay the task automatically after restart: rejected because input may not be idempotent.
- Depend on in-memory worker state: rejected because it disappears with the crashed process.

## Consequences

- Runs no longer remain active forever after a worker disappears.
- Desktop runs may require review because `unknown_outcome` is intentionally conservative.
- Leases are liveness hints, not proof that a process is dead. The 90-second expiry avoids
  immediately classifying a temporarily delayed worker as lost.
- Backend tests cover expired and legacy leases; packaged restart and process-kill checks remain
  required before release.
