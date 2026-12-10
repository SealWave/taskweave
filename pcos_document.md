# Personal Cognitive Operating System (PCOS)

## Vision

Build a fully local AI system that continuously observes computer usage, converts raw activity into structured knowledge, learns long-term habits and workflows, and enables intelligent automation. Targets both personal use (my own machine) and enterprise use (a company deploying it across employee workflows to build AI agents from how work actually gets done).

The initial goal is **observation and understanding**; automation is gated by evidence, not by a fixed timeline (see Bot / Agent Routing Layer below).

---

## Core Principles

- Everything runs locally.
- The observed person (or, in enterprise mode, the employer under applicable law) owns the collected data — ownership must be explicit, not assumed.
- Raw observations are preserved.
- Higher-level interpretations can be regenerated as models improve.
- Separate data collection from reasoning.
- Separate reasoning from automation.

---

## Project Goals

The system should:

- Observe everything I do on my computer.
- Build a timeline of activity.
- Detect meaningful actions.
- Group actions into tasks.
- Infer likely intent with confidence scores.
- Build long-term memory.
- Discover repeated workflows.
- Recommend automation opportunities.
- Eventually provide structured knowledge to future AI agents.

---

## Data Collection Layer

Primary collector:

- OpenAdapt

Collected information includes:

- Screenshots
- OCR
- Active application
- Window titles
- Keyboard events
- Mouse clicks
- Clipboard events
- Scroll events
- Timestamps

No reasoning occurs here.

---

## Event Processing Layer

Convert raw observations into structured events.

Examples:

- Opened Chrome
- Switched to VS Code
- Opened terminal
- Downloaded file
- Started video
- Opened project

---

## World State Layer

Build the current world state.

Possible fields:

- Active application
- Open windows
- Current document
- Current browser tab
- Current project
- Recent clipboard
- Current task candidates

---

## Task Segmentation

Detect:

- Task started
- Task paused
- Task resumed
- Task finished
- Task switched

Tasks should contain:

- Start time
- End time
- Applications
- Files
- Websites
- Events
- Confidence

---

## Task Decomposition

Break a detected Task into an ordered or branching set of Subtasks.

Each Subtask should contain:

- Parent task ID
- Description
- Estimated intent
- Confidence
- Dependencies (what must happen before/after)
- Required inputs / outputs

Decomposition sources:

- **Known templates** — matched from Procedural memory / Pattern Discovery when a similar task shape has been seen before.
- **Ad-hoc decomposition** — when no template matches, propose a plausible breakdown; if that breakdown recurs, promote it to a template.

This layer also runs in reverse: given an in-progress action, infer which larger Task it likely belongs to. Subtask-level inference reuses the same confidence + evidence structure as task-level inference, just one level down.

---

## Intent Inference

This layer is performed by AI reasoning, not fixed rules or a lookup table. A model (local for personal use; local or hosted for enterprise use, depending on data-governance requirements) is given the World State plus the recent Event/Task history and is asked to produce the structured judgment below. Rules and heuristics are allowed elsewhere in the pipeline (segmentation boundaries, event normalization) — but "what is this person trying to do" is treated as a judgment call for the model to make, every time, not a pattern to hardcode.

Infer:

- What is the user trying to accomplish?
- Why was this action performed?
- Is the task complete?
- What evidence supports this conclusion?

Every inference should include:

- Confidence
- Supporting observations
- Alternative hypotheses if applicable

Example:

```json
{
  "task": "Research Python package",
  "estimated_intent": "Evaluate library for current project",
  "confidence": 0.76,
  "evidence": [
    "Visited project homepage",
    "Read documentation",
    "Opened GitHub repository",
    "Installed package in test environment"
  ]
}
```

This same schema applies per-Subtask as well as per-Task, with an added `parent_task_id` field, so an in-progress action can be attributed to a specific step of a larger goal.

---

## Memory

Maintain multiple levels of memory.

### Raw

Every observation.

### Episodic

Individual tasks.

### Semantic

Learned facts.

### Procedural

Repeated workflows.

---

## Pattern Discovery

Find:

- Frequently repeated tasks
- Daily routines
- Weekly routines
- Common application sequences
- Candidate automations

---

## Bot / Agent Routing Layer

This supersedes the original "not implemented initially" scope for automation. It is the mechanism that decides, per Subtask, whether execution is handed to a **Bot** (a generated, deterministic script) or to the **Agent** (live reasoning). Future AI agents should consume structured memories rather than raw screenshots — bots and the agent both read from the same memory layers described above.

For every Subtask, compute:

- **Repetition count** — how many times this subtask shape has appeared, from Procedural memory / Pattern Discovery.
- **Determinism score** — how mechanical the action sequence is (fixed steps, no ambiguous decision points) vs. how much in-the-moment judgment it requires.

Routing rule:

- High repetition + high determinism → candidate for a **Bot**.
- Novel, ambiguous, or judgment-heavy → routed to the **Agent**.

### Bot Synthesis

1. Pull several historical episodes of the matching subtask from Procedural memory.
2. Generalize the action sequence into a parameterized script — separate fixed steps from variable parts (filenames, recipients, values, dates).
3. Dry-run / sandbox the generated bot; require explicit user confirmation before it is allowed to run unsupervised.
4. Register it in a **Bot Registry**: trigger preconditions, parameters, action sequence, success criteria, version, last-validated date.

### Runtime Dispatch

1. Main Task decomposed into Subtasks (Task Decomposition layer).
2. For each Subtask, check the Bot Registry for a match (embedding similarity + precondition match).
3. Match found, confidence above threshold → dispatch to the bot/script executor.
4. No match, low confidence, or bot failure at runtime → falls back to the Agent, which handles it live.
5. Agent-handled subtasks that recur get logged back to Procedural memory, becoming candidates for a new Bot — closing the loop.

### Safety Boundaries

- Every bot execution is logged: inputs, outputs, success/failure.
- Bots that fail repeatedly are demoted back to Agent-handled and flagged for review.
- Destructive or externally visible actions (sending messages, deleting files, purchases, etc.) always require explicit confirmation, or are excluded from bot-eligibility entirely — regardless of determinism score.

---

## Important Design Principle

The passive collector should never attempt to automate on its own — capture and reasoning stay separate from execution.

Automation itself does not need to wait for a calendar-based "phase 2." It's gated per-Subtask by evidence instead: a Bot only becomes eligible once its repetition count and determinism score cross a set threshold, and even then it starts in dry-run/confirm mode before running unsupervised. This means automation can go live from day one for any subtask that already meets the bar, while low-evidence or judgment-heavy subtasks stay with the Agent regardless of how long the system has been running. The gate is evidence, not time.

---

## Enterprise / Team Deployment Mode

Applied to a company's employees instead of a single person, this architecture is a form of **task mining** — an established enterprise category (Celonis, UiPath, Automation Anywhere, IBM, KYP.ai, Mimica, and others already do observe-desktop-activity → reconstruct-workflow → generate-automation-bot). That's a good sign: there's proven demand and reference architectures to learn from. It also means the personal version and the enterprise version are not the same product with a different install target — moving to employee data changes the trust model, since the person being observed is no longer the person the tool serves.

Requirements specific to this mode:

- **Legal basis & notice.** Employee monitoring law is jurisdiction-specific, not a single global policy. In the US it's a state-by-state patchwork — several states require written or advance notice before electronic monitoring, and screenshot-level capture specifically is getting extra scrutiny in some places (justification requirements for why screen capture, versus something less invasive, is necessary). The EU/GDPR requires a lawful basis, proportionality, and often works-council consultation. This needs real legal review per market before rollout, not a single consent checkbox.
- **Transparency by default.** A visible indicator that monitoring is active, plus an employee-facing dashboard showing exactly what's collected, satisfies notice requirements in most places and matters for trust and honest behavior (a monitored employee who feels surveilled in secret will work around the tool).
- **Data minimization for this mode.** Default to structured interaction data (app, window, action type, duration) rather than raw screenshots; reserve screenshot+OCR for cases that genuinely need it. This also reduces legal exposure substantially compared to always-on screen capture.
- **Ownership & IP.** Decide upfront who owns a Bot synthesized from one employee's captured workflow — the employee, the employer, or the platform — since it affects contracts, adoption, and whether employees have any incentive to route around the system.
- **Aggregation option.** Build workflow templates from patterns aggregated across multiple employees so a Bot can be derived without retaining any one person's raw activity indefinitely.

---

## Task Segmentation & Determinism — Concrete Approach

The previous version left segmentation, determinism scoring, and bot synthesis as open questions. Concrete first-pass answers:

**Boundary detection is cheap and mechanical; labeling what happened is the AI's job.** Don't run inference continuously — that's expensive and unnecessary. Generate candidate task boundaries from cheap signals only: idle-time threshold, app/window switch, explicit signal (closing an app, switching git branch, opening a new project folder). Call the model only at those candidate points, to confirm, merge, or split. This keeps inference cost bounded regardless of how much raw activity is happening.

**Determinism score**, computed per Subtask from its matched historical episodes:

- *Structural variance* — sequence similarity across episodes (edit distance / dynamic time warping over the normalized action sequence). Low variance → high determinism.
- *Branching frequency* — how often, at the same step, historical episodes diverged into different next actions. Frequent divergence → low determinism, since it signals a judgment call happens there.
- *Parameter stability* — how much of the sequence is byte-identical across episodes vs. varying inputs (filenames, values, targets).

**Repetition count** = number of episodes above a similarity threshold within a lookback window (e.g., last 90 days).

**Bot synthesis**, concretely: align the matched episodes, extract the common action skeleton, and templatize the steps that differ as parameters. Where the target application exposes a real API or CLI, compile the bot against that instead of replaying screen coordinates or OCR'd click targets — API-level automation is far more robust and safer to run unsupervised than pixel-replay, and should be preferred whenever available.

---

## Privacy-by-Design Architecture

This is promoted from a footnote to a first-class layer, because it's the difference between a legal product and a liability — especially in Enterprise mode.

- **Two-tier capture.** Raw screenshots live only in a short-lived, encrypted, auto-purging buffer (hours, not months) — long enough for OCR/segmentation to run, then discarded. Only derived structured events persist long-term. This alone removes most of the legal exposure that comes from indefinitely retained raw screen captures.
- **Pre-capture exclusion, not post-capture redaction.** Password managers, banking/health domains, and private/incognito windows are excluded *before* a frame is ever captured, enforced at the OS/browser level — not filtered out afterward, when the sensitive data has already been written to disk.
- **Jurisdiction config.** A per-employee/per-org config (notice required? consent type? max retention? is screenshot capture allowed at all?) drives what the collector is permitted to do automatically, rather than relying on one global policy that's wrong for at least one jurisdiction.
- **Employee-visible dashboard + audit log** as a core product surface, not an admin-only backend feature — what's collected, what's been inferred, and every bot execution, visible to the person being observed.

---

## Go-to-Market / Differentiation

Incumbents (Celonis, UiPath, Automation Anywhere) sell top-down: IT procures the tool, it's installed as a monitoring mandate, and the trust deficit is a permanent tax on adoption. A structurally different path:

- **Personal-first.** Ship as an individual tool people install on their own machine because it's genuinely useful to *them* — the second-brain / personal-automation use case this document started from. That's real usage, real validation of the pipeline, and no trust problem to overcome.
- **Bottom-up enterprise entry.** An employee who's already using it personally can choose to promote a Bot they've built to a shared team library — opt-in, not installed on them by IT. This is a different trust model from the incumbents' motion, not just a cheaper version of it.
- **On-device inference as a real differentiator**, not just a privacy nicety — for regulated or security-sensitive industries (healthcare, finance, defense), the inability to send screen data to any vendor's cloud is disqualifying for the incumbents and a selling point here.

---

## Example Pipeline

```
OpenAdapt
→ Raw Events
→ Event Normalization
→ World State
→ Task Segmentation
→ Task Decomposition (Main Task → Subtasks)
→ Intent Inference (task + subtask level)
→ Long-Term Memory
→ Pattern Discovery
→ Bot / Agent Routing
    ├─ Bot Registry   (repetitive, deterministic subtasks)
    └─ Agent          (novel, judgment-required subtasks)
→ Execution & Feedback → back into Long-Term Memory
```

---

## Questions for Architecture Design

This document provides enough context to generate a detailed technical design and implementation plan. Key areas for design include:

1. Overall software architecture.
2. Component interactions.
3. Database schema.
4. Event schema.
5. Memory model.
6. Knowledge graph design.
7. Task segmentation algorithm.
8. Intent inference pipeline.
9. Model selection for local execution.
10. Storage strategy.
11. Performance considerations.
12. Privacy and security considerations.
13. API design.
14. Plugin architecture for adding new sensors.
15. Testing strategy.
16. Scalability for months or years of continuous usage.
17. Roadmap from MVP to production-quality system.
18. Determinism / repetition scoring method for subtasks.
19. Bot synthesis approach (program-by-demonstration, template-fill, etc.).
20. Bot Registry schema, versioning, and matching strategy.
21. Safety and consent model for autonomous bot execution.
22. Jurisdiction-by-jurisdiction legal/consent framework for enterprise deployment.
23. Data minimization strategy (structured events vs. raw screenshots) for monitored employees.
