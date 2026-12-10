# ADR-0004: Freeze a finite PCOS v1 acceptance boundary

## Status

Accepted

## Context

PCOS began as a broad desktop-agent goal spanning OpenAdapt capture, AI planning, generated
agents, desktop and browser control, permissions, verification, user experience, Linux, and
Windows. Without a fixed acceptance boundary, adding more applications, models, operating
systems, and action types could keep the project open indefinitely.

The user asked to continue toward the capture-to-agent-run workflow and explicitly requested a
finite project end state. Later project direction prioritizes a real Gemini free-tier planning
path because local-model context and device limits made the full workflow difficult to validate.
The original cross-platform requirement still calls for Windows support alongside Linux.

## Decision

Use `docs/PROJECT_END_STATE.md` as the authoritative v1 scope and completion checklist.

V1 is limited to:

- One local PCOS task-board fixture and one fresh OpenAdapt recording.
- One provenance-bound pipeline, one real Gemini free-tier structured plan, and one task-bound
  typed bot/agent.
- One full packaged Linux/KDE acceptance run covering the recorded desktop path, separate typed
  browser path, permissions, verification, emergency stop, restart, and audit replay.
- One packaged Windows smoke run against the same local fixture covering the platform adapter,
  application launch, keyboard, pointer, screenshot, permission, cancellation, and audit behavior.
- The listed frontend, provider, failure, and security-boundary checks in the end-state document.

After these gates pass, close v1 and move to maintenance. Maintenance is limited to regressions,
crashes, and security fixes. Any new model provider as a required acceptance path, operating
system, application/site catalog, action family, or broad automation feature needs a new goal.
LM Studio remains available as a local provider, but device-dependent LM Studio planning is not a
second v1 end-to-end release gate.

## Consequences

### Positive

- The project has a verifiable completion point and a clear maintenance phase.
- The complete capture-to-run path remains the Linux release gate, matching the current working
  environment and the user's Gemini-first validation direction.
- Windows is included through one finite real-runtime smoke rather than being silently claimed
  from source code or unit tests.
- New feature ideas cannot expand v1 without an explicit rescope.

### Negative

- V1 does not prove arbitrary recordings, production websites, or arbitrary application support.
- Windows receives a bounded platform smoke, not a second full capture-to-agent acceptance run.
- LM Studio remains supported but is not required to pass the full v1 plan-building workflow.

### Neutral

- Unsupported or ambiguous capture events remain visible manual-review stops.
- The laptop display resolution remains unchanged; uncertain target-window mapping blocks input.

## Alternatives Considered

- **Keep the project open-ended:** rejected because the user explicitly asked for a finite end
  state.
- **Require identical full end-to-end runs on Linux and Windows:** rejected for v1 because the
  capture and Gemini planning path can be proved once on Linux, while Windows needs a bounded real
  runtime check to support the cross-platform claim.
- **Require both Gemini and LM Studio for full release acceptance:** rejected because the user
  prioritized Gemini for the full workflow due to local model context and hardware constraints;
  LM Studio remains an optional local provider.
- **Ship Linux and label Windows unverified:** rejected because the user asked for Windows support.

## References

- `docs/PROJECT_END_STATE.md`
- `docs/PROJECT_STATUS_MATRIX.md`
- Original task brief: `/home/jaasiel/.codex/attachments/01a05dcb-214a-45d6-98b9-4ae495e1db75/pasted-text-1.txt`
