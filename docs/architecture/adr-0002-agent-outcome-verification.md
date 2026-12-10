# ADR-0002: Keep agent action execution separate from goal verification

## Status
Accepted

## Context
Desktop agents receive per-action outcomes such as `executed` or `verified`.
A successful action call does not prove that the agent's goal was achieved.
The agent runtime only supports narrow independent pipeline verifiers:
the exact single-action Firefox launch workflow can check that Firefox exists,
and captured-scroll workflows can check the approved screenshot/action sequence,
screen geometry, and movement direction. Other workflow verifier graphs are not
yet run as overall agent-goal checks.

## Decision
For desktop-agent runs, retain the model result and sanitized action evidence.
Set `verified` only when the published workflow is bound to the agent's exact
pipeline and task and matches one supported graph: one approved Firefox launch
plus its dependent process-presence verifier, or one or more complete captured
scroll groups with approved before/after screenshots, a screen-size precondition,
and a matching direction verifier for every scroll. Match every desktop action
hash and independently check the evidence. All other desktop-agent runs finish
as `unknown_outcome` until their pipeline-bound final verifier is implemented.
Action-level `verified` remains evidence about that action only. Non-desktop
agent runs keep their existing `completed` status. The Agent Builder displays
the terminal status, result, error, and action record.

## Consequences

### Positive
- A successful click, key event, or action-level verifier cannot be mistaken
  for proof that an unsupported workflow's full goal succeeded.
- Exact Firefox-launch and captured-scroll workflows can finish with verified evidence.
- The user can inspect the model's result alongside the action evidence.
- Existing terminal-state handling can surface `unknown_outcome` without adding
  a competing status vocabulary.

### Negative
- Most desktop agents do not show overall success until their pipeline verifier
  is implemented, even when their actions appear to have worked.
- Users need to review the recorded result and action evidence in the meantime.

### Neutral
- Existing action-level verification and audit records remain unchanged.

## Alternatives Considered
- Keep `completed` and rely on the result text: rejected because the model's
  claim is not independent evidence.
- Mark all action-level `verified` results as overall `verified`: rejected
  because no typed success criterion is currently evaluated against the goal.

## References
- `docs/PROJECT_STATUS_MATRIX.md`
- `backend/app/ai/routes.py`
- `backend/app/ai/runs.py`
