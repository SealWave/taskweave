# PCOS Project Context — Adaptive Workflow Intelligence (AWI)

## Purpose and vision
AWI is a proposed serious open-source, local-first automation platform with future commercial potential. It observes consented human computer sessions, understands what work was performed and why, identifies recurring tasks, and synthesizes reusable, verified workflows combining deterministic bots with AI agents. The aim is to free people from repetitive low-value work, not merely replay mouse coordinates.

## Original concept
The user proposed using OpenAdapt or similar open-source recording software to capture computer activity (screens, keyboard and mouse events, window/application context). An AI interprets recordings to infer goals, meaningful task steps, decisions, and opportunities for automation. The platform builds pipelines from the demonstrations. Stable tasks (open Chrome, visit a URL, click predictable controls) should be delegated to cheap deterministic bots. Unfamiliar screens, decisions, research, and recovery should be handled by AI agents using bots as tools. Frontier AI may be called for difficult reasoning. The platform should learn from validated outcomes and repair workflows when minor conditions change.

Illustrative workflow: a person demonstrates asking ChatGPT for a LinkedIn post, editing it, optionally generating an image, then posting to LinkedIn. AWI identifies topic/tone/content as parameters, automates navigation and editing, calls an AI model for content, verifies results, and requires approval before publication. An API integration may be preferable to GUI interaction when authorized and available.

Illustrative research case: Warframe survival gameplay requires continuous perception and control of timer, enemy positions, equipment, abilities, health, and resources. This is substantially different from business workflow automation, requires low latency, and should be prototyped in an offline simulator or custom game; automated online gameplay can violate game rules.

## User intent and development strategy
- The user intends to BUILD AWI using ChatGPT and Codex, NOT to rely on local AI to write the project.
- Local AI is intended to RUN AWI's agents and routine reasoning at runtime. Cloud/frontier models are optional for hard tasks.
- The target is a serious open-source product with potential enterprise/commercial applications, not only a university FYP.
- User has previously described a Linux CachyOS/Arch-based environment, 16 GB RAM and 4 GB dedicated GPU; verify current hardware before performance claims.

## Core architectural principle
Observe -> normalize events -> segment meaningful actions -> infer task intent -> compile typed workflow -> route steps to deterministic bots or AI agents -> execute -> independently verify -> recover safely -> version validated skills.

Logical modules (start as modular monolith, not microservices):
1. Recorder: OpenAdapt adapter, screenshots, event timestamps, app/window context, accessibility metadata, visible consent and redaction.
2. Perception: screen/UI interpretation, event normalization, semantic element grounding.
3. Task discovery: event compression, segmentation, intent inference, recurring-task identification, demonstration comparison.
4. Workflow compiler: AWIR typed intermediate representation with inputs, outputs, permissions, dependencies, branches, preconditions, retries, postconditions, and verification.
5. Orchestrator/model router: delegate tasks according to cost, latency, confidence, risk, and available capabilities.
6. Execution adapters: Playwright browser, desktop accessibility APIs, approved keyboard/mouse automation, subprocess and APIs, MCP tools.
7. Verification/recovery: outcome checks, idempotency, UI change diagnosis, bounded retries, proposed repairs and regression tests.
8. Skill registry and memory: versioned skill packages, examples, tests, provenance, reliability, costs, execution histories and reusable subroutines.
9. Security/governance: permission scopes, application allowlists, approval gates, encryption, redaction, secrets isolation, audit logs, retention and emergency stop.

## Local AI runtime strategy
Use local-first, cloud-optional operation. Do not assume a small model can reliably reason over long recordings or control complex GUI tasks autonomously. Suggested experiments, not established benchmarks:
- Qwen3-1.7B or similar: event/task classification and simple routing.
- Qwen3-4B quantized: primary local tool-selection and simple planning agent.
- Qwen2.5-VL-3B quantized or suitable newer VLM: experimental screenshot interpretation.
- Larger cloud/frontier model: complex workflow synthesis, planning, difficult recovery, research and content generation.
- Local runtimes: Ollama or LM Studio. On 16 GB RAM / 4 GB VRAM, initially run one quantized model at a time; context and vision memory increase requirements.
- Multiple logical agents can share one physical model with distinct prompts, tools, and permissions. Deterministic execution should handle predictable steps.
- Offer three modes: fully local, hybrid (recommended default), cloud-powered.
- Always independently verify AI decisions and avoid silent escalation of permissions.

## Candidate stack
Python, FastAPI, Playwright, OpenAdapt, Linux AT-SPI / platform accessibility interfaces, optional PyAutoGUI where supported, React/TypeScript, PostgreSQL, Ollama/LM Studio, typed JSON/YAML AWIR, MCP, optional LangGraph, optional Temporal when durable orchestration is warranted, PM4Py for process mining experiments. Validate licenses, integration support and latest model versions before committing.

## AWIR workflow concept
A versioned, validated intermediate representation describes steps as deterministic browser/desktop/API actions, AI agent calls, conditions, human approvals, and outcome verifiers. Targets should use semantic locators/accessibility or DOM information rather than fixed screen coordinates where possible. The workflow must be editable and inspectable, with explicit permissions, timeouts, retries, and tests.

## Important product differentiators / research opportunities
- Discover automatable work from human demonstrations rather than manual workflow design.
- Multi-demonstration learning distinguishes invariants, variables, optional actions, and decision points.
- Hybrid compilation turns expensive AI solutions into cheap, reusable deterministic skills.
- Uncertainty-aware execution and independent verification.
- Self-repair with sandbox testing, human approval for risky changes, versioned skills.
- Model and execution strategy routing optimized for success, latency, cost and privacy.
- Skill composition, episodic execution memory, transfer across similar applications.
- Workflow digital twins / controlled test environments.
- Privacy-preserving collaborative sharing of skill templates.
- Automation opportunity ranking based on frequency, time saved, risk and feasibility.

## Research evaluation
Compare (1) traditional macro replay, (2) fully agentic computer use, and (3) AWI hybrid execution. Measure task segmentation F1, goal inference accuracy, end-to-end success, robustness under layout changes, recovery success, time to complete, cost per successful run, manual interventions, privacy/safety incidents and time saved. Central hypothesis: hybrid compiled workflows with AI exception handling achieve better reliability per unit cost than full AI control on repetitive computer tasks.

## Security rules
Recording must be visible, opt-in and consented; redact credentials and sensitive fields, encrypt local artifacts, keep raw sessions local by default, limit cloud transmission. Approval gates for publication, purchases, account changes and other consequential actions. Do not bypass CAPTCHAs/authentication. Check for duplicate completion before retrying non-idempotent actions. Use least-privilege tools, audit logs, bounded execution and emergency stop.

## Suggested repository layout
apps/{desktop,dashboard,cli}; packages/{recorder,events,perception,task-discovery,workflow-ir,compiler,orchestrator,model-router,skill-registry,verifier,recovery,policy,executors}; services/{api,worker}; skills/; benchmarks/; examples/; docs/; tests/.

## Roadmap (provisional)
Months 1-2: recorder adapter, event schema, simple browser replay and timeline UI.
Months 3-4: task segmentation, intent inference, AWIR synthesis, review UI.
Months 5-6: model routing, hybrid AI/bot execution, approval gates and verification.
Months 7-8: recovery engine, skill registry and regression tests.
Months 9-10: Linux desktop support, benchmarks and security hardening.
Months 11-12: open beta, plugin SDK, onboarding and early business pilots.

First 30 days: define schemas and permissions; test OpenAdapt capture; implement Playwright replay; build recording timeline; convert one recording into AWIR; add verification; prototype one recovery path; compare hybrid vs baselines.

## Commercialization
Open-source core could include local recording, workflow compiler, model runtime, executor adapters, skill SDK and tests. Commercial offering could add managed deployment, organization-wide discovery, fleet orchestration, private skill registries, RBAC, compliance reporting, support and SLAs. Potential customers: operations teams, agencies, back-office service providers, and businesses with repetitive cross-app workflows. Consider Apache-2.0 for core subject to dependency/license review. Sell measurable time savings and reliability rather than vague autonomous AI claims.

## Immediate next objective for Codex
Create a production-oriented, modular monorepo scaffold and deliver one complete vertical slice: record a consented browser demonstration, normalize events, generate an editable typed workflow, replay with Playwright, verify completion, log outcomes, and safely stop/escalate on failure. Include tests, fixtures, setup for current Linux environment, and a reproducible benchmark. Avoid premature multi-agent complexity and microservices.

## Open questions to resolve
Actual current OS/compositor and GPU; target desktop platforms; OpenAdapt capture APIs/license; model benchmarks on target hardware; first three supported workflows; data retention and consent UX; skill package format; cloud fallback policies; open-source license; commercial hosting architecture.
