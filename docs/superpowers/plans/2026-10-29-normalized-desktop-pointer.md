# Normalized Desktop Pointer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make consented KDE pointer actions use normalized coordinates that land on the portal-selected screen.

**Architecture:** The strict `DesktopAction` model accepts bounded ratios rather than caller-provided pixels. KDE retains the selected portal stream's dimensions and converts ratios immediately before the one typed portal input call. The Desktop Access diagnostic submits the normalized centre.

**Tech Stack:** Python 3.14, Pydantic v2, dbus-next, Angular 22, pytest, Vitest.

## Global Constraints

- Never execute model-produced Python, `pyautogui`, shell strings, `ydotool`, raw desktop sockets, or untrusted desktop programs.
- Only Electron-main authority may approve or execute desktop actions.
- Preserve Firefox-only launch, short-lived grants, audit events, and Emergency Stop.
- Invalid portal stream metadata must fail before sending input.
- Automated tests must not cause a real portal prompt or move a real pointer.

---

### Task 1: Define the normalized pointer contract

**Files:**
- Modify: `backend/app/desktop/contracts.py:16-59`
- Modify: `backend/app/desktop/agent_control.py:109-120`
- Modify: `backend/tests/test_desktop_contracts.py:16-58`

**Interfaces:**
- Produces `DesktopAction(operation="mouse_move" | "mouse_click", x_ratio: float, y_ratio: float, button?: str)`.
- Removes `x` and `y` from public pointer-action input.

- [ ] **Step 1: Write failing contract tests.**

```python
def test_mouse_actions_require_normalized_coordinates():
    from app.desktop.contracts import DesktopAction
    action = DesktopAction(operation="mouse_click", x_ratio=0.5, y_ratio=1.0,
                           button="left")
    assert (action.x_ratio, action.y_ratio) == (0.5, 1.0)


@pytest.mark.parametrize("payload", [
    {"operation": "mouse_move", "x": 960, "y": 540},
    {"operation": "mouse_move", "x_ratio": -0.01, "y_ratio": 0.5},
    {"operation": "mouse_click", "x_ratio": 0.5, "y_ratio": 1.01, "button": "left"},
    {"operation": "mouse_click", "x_ratio": 0.5, "y_ratio": 0.5},
])
def test_mouse_contract_rejects_pixels_invalid_ratios_or_missing_button(payload):
    from app.desktop.contracts import DesktopAction
    with pytest.raises(ValidationError):
        DesktopAction.model_validate(payload)
```

- [ ] **Step 2: Confirm the tests fail before code changes.**

Run: `.venv/bin/python -m pytest backend/tests/test_desktop_contracts.py -q`

Expected: failure because `x_ratio` and `y_ratio` do not yet exist.

- [ ] **Step 3: Implement the strict Pydantic shape and tool schema.**

Replace pointer coordinates in `DesktopAction` with:

```python
x_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
y_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
```

For pointer actions, require both ratios and reject all unrelated fields. Keep
the click button mandatory. In `desktop_control_tool`, publish only
`x_ratio`/`y_ratio` number properties with `minimum: 0` and `maximum: 1`.

- [ ] **Step 4: Fail closed for test-injected legacy pointer adapters.**

Make `ydotool_commands` raise `ValueError("ydotool is not a supported production pointer adapter")` for mouse operations. Do not convert normalized coordinates into legacy commands.

- [ ] **Step 5: Verify contract and tool coverage.**

Run: `.venv/bin/python -m pytest backend/tests/test_desktop_contracts.py backend/tests/test_agent_tool_images.py -q`

Expected: PASS after fixture conversion to ratios.

### Task 2: Translate normalized ratios in the Windows adapter

**Files:**
- Modify: `backend/app/desktop/windows.py:104-123`
- Modify: `backend/tests/test_windows_desktop.py:1-55`

**Interfaces:**
- Consumes a normalized pointer action and Windows virtual-desktop metrics
  `(left, top, width, height)`.
- Produces the existing absolute `SendInput` range from a virtual-desktop
  coordinate calculated from the ratios.

- [ ] **Step 1: Write failing Windows conversion tests.**

Use a fake `user32` that returns a negative virtual origin and a known desktop
size. Execute `DesktopAction(operation="mouse_move", x_ratio=0.5,
y_ratio=0.25)` and assert the `MOUSEEVENTF_ABSOLUTE` input encodes the point at
half width and quarter height of that virtual desktop. Add a click assertion
that still emits exactly one left-down and one left-up event after the move.

- [ ] **Step 2: Confirm Windows tests fail before implementation.**

Run: `.venv/bin/python -m pytest backend/tests/test_windows_desktop.py -q`

Expected: failure because the adapter reads removed `action.x`/`action.y`.

- [ ] **Step 3: Convert ratios through the existing virtual desktop.**

After validating positive `width` and `height`, calculate:

```python
desktop_x = left + action.x_ratio * max(width - 1, 0)
desktop_y = top + action.y_ratio * max(height - 1, 0)
absolute_x = round((desktop_x - left) * 65535 / max(width - 1, 1))
absolute_y = round((desktop_y - top) * 65535 / max(height - 1, 1))
```

Reject absent ratios before creating an input structure. Preserve all existing
Windows integrity/UAC boundaries and the click press/release event ordering.

- [ ] **Step 4: Run focused Windows tests.**

Run: `.venv/bin/python -m pytest backend/tests/test_windows_desktop.py -q`

Expected: PASS on Linux because the tests inject the fake Windows API and do
not call the host desktop.

### Task 3: Translate ratios inside the KDE portal adapter

**Files:**
- Modify: `backend/app/desktop/remote_desktop.py:45-75,177-244`
- Modify: `backend/tests/test_remote_desktop.py:25-71`

**Interfaces:**
- Consumes a normalized pointer action and `RemoteDesktop.Start` stream metadata.
- Produces `NotifyPointerMotionAbsolute(session, {}, stream_id, ratio * width, ratio * height)`.

- [ ] **Step 1: Write failing stream-metadata tests.**

```python
def test_remote_desktop_start_response_retains_stream_size():
    from app.desktop.remote_desktop import RemoteDesktopGrant
    grant = RemoteDesktopGrant.from_start_response(
        "/session", 0, {"devices": 2, "streams": [(42, {"size": (2560, 1440)})]})
    assert (grant.stream_id, grant.width, grant.height) == (42, 2560, 1440)


@pytest.mark.parametrize("stream", [
    (42, {}), (42, {"size": (0, 1080)}), (42, {"size": (1920, -1)}),
    (42, {"size": (1920.0, 1080)}), (42, {"size": (1920,)}),
])
def test_remote_desktop_pointer_stream_requires_positive_integer_size(stream):
    from app.desktop.remote_desktop import RemoteDesktopGrant
    with pytest.raises(RuntimeError):
        RemoteDesktopGrant.from_start_response("/session", 0, {"devices": 2, "streams": [stream]})
```

Add an async fake-bus test for ratios `0.5, 0.25` with a `2560 × 1440` stream;
assert the portal receives `(1280.0, 360.0)` and stream ID `42`.

- [ ] **Step 2: Confirm portal tests fail.**

Run: `.venv/bin/python -m pytest backend/tests/test_remote_desktop.py -q`

Expected: failure because `RemoteDesktopGrant` does not retain dimensions.

- [ ] **Step 3: Implement stream validation and translation.**

Extend `RemoteDesktopGrant` with `width: int | None` and `height: int | None`.
For pointer sessions require metadata `size` to be two positive plain integers;
keyboard-only sessions keep both dimensions `None`. Before
`NotifyPointerMotionAbsolute`, reject absent ratios/dimensions and calculate:

```python
absolute_x = float(action.x_ratio * grant.width)
absolute_y = float(action.y_ratio * grant.height)
```

Preserve the current portal session-close `finally` block and exact
press/release behavior for clicks.

- [ ] **Step 4: Run focused portal tests.**

Run: `.venv/bin/python -m pytest backend/tests/test_remote_desktop.py -q`

Expected: PASS with no portal connection attempted by tests.

### Task 4: Update Desktop Access and verify the full product

**Files:**
- Modify: `frontend/src/app/desktop-access/desktop-access.ts:20-34`
- Create: `frontend/src/app/desktop-access/desktop-access.spec.ts`
- Modify: `docs/superpowers/specs/tasks.md:36-48` only after human proof.

**Interfaces:**
- Produces the exact manual request action `{ operation: 'mouse_move', x_ratio: 0.5, y_ratio: 0.5 }`.

- [ ] **Step 1: Add a failing Angular component test.**

Stub `window.pcos` with `getDesktopOwner`, `createDesktopApprovalRequest`, and
the list methods. Call `requestPointerCenterTest()` and assert the captured
payload contains exactly `{ operation: 'mouse_move', x_ratio: 0.5, y_ratio: 0.5 }`.

- [ ] **Step 2: Update the diagnostic UI.**

Change the button label to `Request selected-screen centre test`. In
`requestPointerCenterTest`, submit the normalized action above. Add text that
KDE selects the monitor and the pointer moves only after both PCOS and KDE
approvals.

- [ ] **Step 3: Run frontend checks.**

Run: `cd frontend && npm test -- --watch=false && npm run build`

Expected: all tests pass and `dist/frontend` is emitted without Angular errors.

- [ ] **Step 4: Run all backend regressions.**

Run: `.venv/bin/python -m pytest backend/tests -q`

Expected: PASS; existing deprecation warnings may remain.

- [ ] **Step 5: Perform the user-consented KDE proof.**

Rebuild/restart PCOS Electron, request the selected-screen centre test in
Desktop Access, approve the PCOS request and native execution dialog, then
approve KDE's Remote Desktop prompt and select one monitor. Confirm visually
that the pointer reaches that monitor's centre. On denial or failure, retain
the audit event and do not automatically retry.

- [ ] **Step 6: Record only observed evidence and commit narrowly.**

After an observed successful centre move, write a dated note in `tasks.md`.
Stage only the files named by this plan; run `git diff --cached --check`; commit
with `fix: normalize KDE desktop pointer coordinates`. Never stage, reset, or
discard unrelated user changes.
