# Per-agent permission management

## Requirements

- Show each saved agent's required desktop actions inside that agent's card.
- Let the owner accept or deny each exact permission once and retain that choice for the agent revision.
- Show permission state, use count, and last-used time.
- Let the owner revoke/reset an accepted permission in the same agent card.
- Bind grants to the agent revision, published workflow revision, and exact typed action.
- Keep decisions behind Electron's trusted IPC and authority-token boundary.
- Do not add a task-specific permission tab or let one agent inherit another agent's grants.

## Architecture

```mermaid
flowchart LR
  Builder[Agent Builder: saved agent card] -->|trusted IPC| Electron[Electron main process]
  Electron -->|authority token| API[Desktop permission API]
  API --> Store[(Per-agent permission decisions)]
  API --> Grants[(Exact-action desktop grants)]
  Agent[Agent runtime] --> Action{Exact action in published workflow?}
  Action -->|yes| Decision{Saved decision for this agent revision?}
  Decision -->|allowed| Grant[Use that agent's exact grant]
  Decision -->|denied| Stop[Return denied; do not execute]
  Decision -->|unset| Ask[Create owner approval request]
  Ask -->|owner accepts| Store
  Ask -->|owner denies| Store
  Grant --> Broker[Desktop broker and verifier]
  Broker --> Store
```

## Decision record

An owner decision is keyed by `(agent_id, agent_revision, workflow_revision_id,
action_sha256)`. An accepted decision creates a persistent exact-action grant with
no expiry; the owner can revoke it from the agent card. Denials are retained and
prevent future execution until changed. Updating an agent revision does not copy
permission decisions forward. Updating its published workflow changes the action
hashes and requires review of the new actions.

## Trust boundary

The renderer calls named preload methods. Electron main verifies the renderer and
adds its private authority token. The backend validates that the requested action
is present in the agent's immutable published workflow before saving a decision.
The agent runtime checks the agent-specific record and exact grant; workflow-wide
grants are not inherited by other agents. All execution still passes through the
typed desktop broker and its action verifier.

## Consequences and limits

- Accepting a permission in the agent card avoids approval prompts on later runs
  of that same agent revision until it is revoked.
- The saved-agent allow/deny controls cover typed desktop actions exposed through
  `desktop_control`. Typed bot drafts now show their declared desktop/browser
  requirements inside each bot card, but bot execution is not enabled, so those
  displayed requirements cannot yet be accepted or enforced. Browser permissions
  for executable agents remain a separate unfinished path.
- Emergency Stop cancels the active run and process. It revokes temporary grants,
  while accepted agent permission grants remain active until explicitly reset or
  denied from the agent card.
- Older one-off approvals are not automatically treated as permission decisions
  for every agent sharing a workflow.

## Status

Implemented in the agent card and Electron-authorized backend path. Final packaged
accept/deny, persistence across restarts, revocation, denial behavior, and emergency
stop interaction still require acceptance verification.
