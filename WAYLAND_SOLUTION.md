# Wayland Input Capture - Root Cause Analysis

## Problem Summary
Recording on Wayland creates sessions but captures 0 events. The process starts but doesn't receive any input events.

## Root Cause
**Wayland's security model prevents direct input device access by applications.**

### Why pkexec/sudo doesn't work:
1. Even running as root, the process cannot access the user's Wayland session
2. Wayland compositor (KWin) has **exclusive** access to `/dev/input/*` devices
3. The compositor uses device grabbing - even with `input` group membership, `select()` returns nothing
4. Running as root breaks session context (database owned by root, $XDG_RUNTIME_DIR mismatch)

### Why evdev doesn't work:
- `/dev/input/event*` devices are readable (user is in `input` group)
- BUT: KWin/compositor has grabbed them exclusively
- `select()` will never return readable events because compositor intercepts ALL input
- This is intentional Wayland security: prevent keyloggers

## Technical Details

### Test Results:
```bash
# User is in input group ✓
$ groups
jaasiel ... input ...

# Devices are accessible ✓  
$ ls -la /dev/input/event0
crw-rw---- root input /dev/input/event0

# But compositor has exclusive grab ✗
$ evtest /dev/input/event0
# Returns 0 events even when typing/clicking
```

### Process Analysis (session_1796902916):
```bash
# Process still running as root
$ ps aux | grep 49098
root  49098  ... python record_worker.py ...

# Database owned by root
$ ls -la ~/.openadapt/captures/session_1796902916/
-rw-r--r-- root recording.db

# 0 events captured
$ sqlite3 recording.db "SELECT COUNT(*) FROM action_event"
0

# Status stuck at "recording"
$ cat session_1796902916_status.json
{"status": "recording", ...}
```

## Solutions

### Option 1: X11 Session (WORKS NOW ✓)
**Status**: Successfully tested - 598 events captured
```bash
# Log out, select "Plasma (X11)" at login screen
# Launch PCOS
# Record normally - pynput works on X11
```

### Option 2: Wayland RemoteDesktop Portal (Proper Solution)
**Status**: Not implemented yet
- Uses `org.freedesktop.portal.RemoteDesktop` D-Bus interface
- Standard way to capture screen + input on Wayland
- Requires user consent dialog on each recording start
- Portable across all Wayland compositors

**Implementation needed:**
1. Install portal dependencies: `python-dbus`, `pygobject`
2. Create `wayland_portal_capture.py` using RemoteDesktop portal
3. Request screen + input capture via portal
4. User approves via system dialog (shows once per recording)
5. Portal provides PipeWire stream with input events
6. Parse events and store in OpenAdapt format

### Option 3: Custom Compositor Module
**Status**: Not practical
- Requires patching KWin or running custom compositor
- Too complex for end users

### Option 4: Input Synthesis Only (No Capture)
**Status**: Not useful for PCOS
- Can inject events (libei, ydotool) but cannot capture them
- PCOS needs to record user actions, not just replay

## Recommended Path Forward

1. **Short term**: Document X11 requirement for recording
   - Add banner in UI: "Recording requires X11 session on Linux"
   - Provide instructions for switching to X11

2. **Medium term**: Implement RemoteDesktop portal
   - Proper Wayland support with user consent
   - Works on all Wayland compositors (KDE, GNOME, Sway, etc.)
   - Standard security model

3. **Long term**: Consider alternative approaches
   - Browser extension for web-based workflows
   - Screen recording + OCR + AI for event inference
   - Accessibility API hooks (if available)

## Current Implementation Issues

### Files to Update:
1. `backend/app/main.py` - Remove pkexec option (doesn't work)
2. `backend/app/record_worker.py` - Add portal support
3. `frontend/src/app/captures/captures.ts` - Update warnings
4. `backend/app/input_capture.py` - Implement portal backend

### Remove These:
- `use_sudo` parameter
- `pkexec` command construction
- Misleading "enter password" flow that doesn't actually work

## References
- https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.RemoteDesktop.html
- https://github.com/emersion/xdg-desktop-portal-wlr/wiki/FAQ
- https://wayland.freedesktop.org/security.html
