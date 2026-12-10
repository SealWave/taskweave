# Permissioned Browser Execution Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Execute a published typed browser workflow with exact grants, user approval, independent verification, and durable events after the safety gate passes.

**Architecture:** A broker validates each typed action and request against an independently stored grant bound to a workflow revision and step digest. A fresh Playwright browser context uses a request interceptor to enforce exact HTTPS domain and public-address scope. A coordinator persists state and asks for approval before writes. A verifier observes browser state independently of the action return. Generated Python and legacy plan execution remain disabled.

**Tech Stack:** Python 3.11+, FastAPI, SQLite, Playwright 1.62, Pydantic 2.13.4, pytest.

## Global Constraints

- No generated Python execution in the API process.
- Existing `/api/automations/{id}/execute` and bot-run routes remain 403.
- No grant is derived from AI output, a plan, a manifest draft, or a localhost request alone.
- Every effectful action needs a grant bound to revision, step digest, operation, exact domain, expiry, and approving user.
- Verifier results are recorded independently; a bot return value does not prove completion.
- Host network, desktop, filesystem, and cancellation boundaries must be exercised before a live route is enabled.

## File map

- `backend/app/workflows/browser_policy.py`: URL, hostname, DNS, and grant-scope checks.
- `backend/app/workflows/grants.py`: grant and approval persistence with revision/digest binding.
- `backend/app/workflows/browser_adapter.py`: fresh Playwright context and request routing.
- `backend/app/workflows/verify.py`: independent URL/text/element verification.
- `backend/app/workflows/runner.py`: durable run state, dependency order, cancellation, and failure propagation.
- `backend/app/workflows/routes.py`: read-only review and, after all gates pass, an opt-in typed-run endpoint.
- `backend/tests/test_browser_policy.py`: exact scope, private address, redirect, and stale grant tests.
- `backend/tests/test_browser_runner.py`: real browser fixture, approval denial, verifier failure, cancellation, and persistence.

### Task 1: Exact browser policy

- [ ] Test HTTPS exact-host acceptance; subdomain, HTTP, localhost, private DNS, IP literal, and redirect rejection.
- [ ] Run `../.venv/bin/python -m pytest tests/test_browser_policy.py -q` from `backend`; expect missing module.
- [ ] Implement `validate_browser_request(url: str, allowed_domain: str, resolver: Callable) -> None`. Validate URL syntax, reject credentials and nonstandard schemes, resolve the hostname at request time, and require every address to be globally routable. Reject DNS failures.
- [ ] Run focused tests; expect pass.

### Task 2: Revision-bound grants

- [ ] Test that a grant for one revision/step/digest/domain cannot authorize any other tuple and expires.
- [ ] Implement `BrowserGrant` persistence and `authorize_step(revision, step, grant)`. Store grant source and approval event separately from AI-authored workflow JSON.
- [ ] Run focused tests; expect pass.

### Task 3: Browser adapter and verifier

- [ ] Run a local fixture through Playwright request fulfillment with real Chromium, then prove a redirect to another host is aborted.
- [ ] Implement fresh context, exact-host request interception, semantic locators, browser actions, and separate verifier functions. Do not import generated bot code.
- [ ] Run browser fixture tests; expect pass.

### Task 4: Durable coordinator and approval state

- [ ] Test dependency order, deny/pause, stale grant, cancellation, timeout, verifier failure, and saved event replay.
- [ ] Implement coordinator state transitions and an approval queue. Require an authenticated local user decision before a write. A request to stop must end the browser process and prevent remaining steps.
- [ ] Run focused and full backend tests; expect pass.

### Task 5: Release gate and API

- [ ] Exercise hostile content, redirects, private address resolution, scope changes, process crash, timeout, and cancellation on the packaged runtime.
- [ ] Verify the approval source is authenticated and cannot be forged by another local process.
- [ ] Only then expose an opt-in typed workflow execution API. Keep legacy and generated-code routes at 403.
- [ ] Run packaged UI smoke and browser fixture suites, and document supported platforms and limits.

## Current state

This plan is the next execution milestone. Model profiles and agent teams are implemented separately. No live route is enabled by creating this plan.
