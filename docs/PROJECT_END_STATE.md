# PCOS v1 end state

Last updated: 2026-12-04

This document puts a finite boundary around the existing project goal. PCOS v1 is complete
when each gate below has direct evidence in the status matrix and the fixed Linux and Windows
acceptance runs pass. Code presence, mocked services, and unit tests alone do not satisfy runtime
gates. Once these gates pass, v1 closes; new providers, platforms, integrations, action families,
or general-purpose automation requests require a separately scoped goal.

## Frozen v1 acceptance scope

V1 closes against one deterministic local acceptance scenario, not an open-ended catalogue of
apps, websites, or recordings:

1. Make one new OpenAdapt recording of a task on the local PCOS test board and ingest it without
   editing a database by hand.
2. Generate one validated, provenance-bound pipeline and one real structured plan with an allowed
   Gemini free-tier model;
   build one pipeline-bound task agent/bot from those artifacts.
3. Run one restricted Linux/KDE desktop task that exercises approved Firefox launch, keyboard
   input, pointer move/click/drag/scroll, screenshots, and independent visible-result checks.
4. Run one separate typed browser workflow against the local test page, with explicit per-step
   approval, verification, and cancellation.
5. Stop a second active run with the emergency control, then restart PCOS and inspect the linked
   audit history for both the verified run and the stopped run.
6. Verify Gemini model discovery and API-reported context using a user-entered key. The successful
   full-plan generation in item 2 also proves real generation; no extra throwaway request is needed.
7. Run one packaged Windows smoke acceptance using the same typed workflow contracts: install and
   start PCOS, exercise approved application launch, keyboard, pointer, screenshot, permission,
   cancellation, and audit behavior against the local fixture, and verify the visible result.

The full capture-to-verified-task scenario must pass in the packaged Linux/KDE app. The bounded
Windows smoke must pass in a real Windows environment; it does not repeat the OpenAdapt recording
or Gemini planning stages. Unit/contract/security checks cover the listed typed contracts and
failure cases; real-service checks cover the one recording, real model, local fixture, and packaged
runs above. No extra application catalog, production website, capture variant, or operating-system
runtime beyond Linux/KDE and Windows is required to close v1.

## v1 supported path

The release path is a real OpenAdapt recording, automatic ingestion, validated capture-derived
pipeline, real Gemini-generated plan using an allowed free-tier model, validated pipeline-bound
bot/agent, durable permission decision, supervised desktop or browser execution, independent
outcome verification, emergency stop, and one replayable audit trail. The path must work on the
current Linux/KDE platform. Keep LM Studio available for users with suitable local hardware, but
do not make device-dependent local inference a second end-to-end release gate. Keep provider
selection explicit and never substitute mock output for a requested real provider call.

Supported capture actions for v1 are approved Firefox launch, keyboard text and keys/hotkeys,
pointer movement/click/drag/scroll, screenshots, and separately supervised browser
navigation/interaction. Each compiled
action must have a typed schema, provenance back to the recording, bounded parameters, required
permissions, and a verifiable result. Unsupported or ambiguous recordings stop at review with a
clear reason. A captured drag is executable only when the recording provides a complete
button-bearing press/move/release sequence, screen geometry, and a duration within the action
limit; other pointer sequences remain review stops. V1 does not require converting every possible
OpenAdapt event into an executable action. Pointer coordinates must account for capture geometry
and the selected target window's current position and size. Preserve the laptop's display
resolution; if capture-to-window mapping is uncertain or the recording has no usable window
identity, stop at review instead of clicking the foreground desktop. Generated agents cannot
execute arbitrary shell commands, filesystem access, or network requests.

## Completion gates

1. **Capture and ingestion:** Create a recording through the supported OpenAdapt flow; PCOS
   discovers and ingests it without manual database edits. Preserve source IDs and provenance.
   Missing, malformed, unsupported, or partial events produce actionable review errors and do
   not become executable actions.
2. **Pipeline and planning:** Produce a versioned typed pipeline from that recording. A real
   allowed Gemini free-tier model generates a structured plan that covers the source tasks and
   valid input/output dependencies. Reject malformed, incomplete, ambiguous, or untrusted output. The UI shows
   provider, model, context, progress, validation, timeout, and failure state.
3. **Agent construction:** Generate a bot/agent from the validated pipeline, bind it to exact
   pipeline/workflow revisions, and show the task-specific agent, tools, model, and permission
   requirements. The user can reach review and creation without hidden setup or database edits.
4. **Permissions:** The owner can inspect, allow, deny, reset, and revoke each agent permission;
   persistent decisions apply to later runs. Explicit unrestricted access is visible, expires
   within its configured limit, and can be revoked. Approval requests use the trusted Electron
   authority path and reject untrusted IPC senders. Denials and malformed requests fail closed.
5. **Execution:** On Linux/KDE, exercise the recorded supported actions through the native
   desktop adapters, including keyboard, mouse, screenshot, and application launch. Exercise the
   separately supervised browser path on a local fixture. Bound each operation by typed grants,
   timeouts, cancellation, and visible progress. Do not claim a run succeeded from an API response
   or input event alone.
6. **Stop and verification:** The always-visible emergency stop cancels active agent, browser,
   and desktop work, halts owned input/application workers, revokes temporary grants, and leaves
   an audit event. Independent action-specific checks classify runs accurately as executed,
   completed, verified, failed, cancelled, or stopped.
7. **Audit and recovery:** A durable run ID links capture, pipeline, model plan, agent, permission
   decision, actions, verifier results, stop/failure events, and final status. The timeline can be
   inspected after app restart; it contains no screenshot bytes or model credentials.
8. **Frontend and accessibility:** Every action needed for the supported path has a working UI
   control or status. Review the path at normal and narrow window sizes. Real wheel and keyboard
   navigation reach the ends of every long primary tab and nested workflow view; loading, running,
   error, success, permission, and emergency-stop states are understandable and reduced-motion
   preferences are honored.
9. **Provider and cost behavior:** Gemini lists and accepts only model IDs currently designated
   for free Standard-tier use, obtains context limits from Google's API, and makes no paid-only
   feature calls. Provider/model choices remain explicit. PCOS cannot inspect the user's Google
   billing tier, so the UI must state that free model selection alone cannot prevent charges if
   the associated Google project has paid billing enabled. Verify real Gemini discovery, reported
   context, and the successful plan generation in gate 2 with a user-configured key; never copy a
   key from chat or logs. LM Studio remains available through its local OpenAI-compatible API.
10. **Packaged Linux acceptance:** Run the full capture-to-verified-task scenario in the packaged
    Linux/KDE app using temporary application data. Include the local browser workflow, permission
    decision, emergency stop of a second active run, restart, and linked audit replay.
11. **Windows support and final evidence:** Run the fixed Windows smoke in a real Windows
    environment. Run focused unit, contract, integration, frontend, and security-boundary checks
    in temporary data stores. Do not claim Windows support until its smoke evidence exists.

## Stop rule

After all eleven gates pass and the evidence is recorded, declare PCOS v1 complete and move the
goal to maintenance. Maintenance covers regressions, crashes, and security fixes. New providers,
platforms, action families, integrations, or broader automation behavior require a separately
scoped goal. Do not keep extending v1's action matrix after the listed supported path works.

## Explicitly outside the v1 completion claim

- Automatic execution of arbitrary or ambiguous recordings. They remain review stops.
- Windows runtime support before a real Windows acceptance run.
- Arbitrary or untyped browser calls, or automation against production websites; the v1 browser
  acceptance target is the local deterministic fixture.
- Automated extraction of responses from the ChatGPT website and automated creation of LinkedIn
  posts are excluded. OpenAI's individual Terms prohibit automatic or programmatic extraction of
  service output, and LinkedIn's User Agreement prohibits unauthorized bots from creating posts.
  A separately scoped follow-up could generate a draft through PCOS's configured model API and
  save it to one user-approved text file for manual review and posting.
- Arbitrary shell, filesystem, or network tools for generated agents.
- A guarantee that third-party provider billing can be controlled by PCOS. The user controls
  account billing and quota; the app restricts model IDs and features it requests.
