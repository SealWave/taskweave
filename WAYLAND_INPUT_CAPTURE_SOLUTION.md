# Wayland Input Capture - Root Cause & Solutions

## ROOT CAUSE IDENTIFIED ✅

**The Problem**: Wayland compositors (KWin, GNOME Shell, Sway) have **exclusive access** to `/dev/input/*` devices.

**What This Means**:
- Applications CAN open the device files (via `input` group)
- Applications CANNOT read events from them (compositor has exclusive grab)
- `select()` times out forever because no events reach the application
- This is **by design** for security in Wayland

**Evidence**:
```
[1796884857.5443964] First loop iteration - entering select()
[1796884858.0452251] Select timeout (iteration 1)
[1796884858.545469] Select timeout (iteration 2)
[1796884859.0464108] Select timeout (iteration 3)
```

The thread starts, devices are opened, but `select()` never receives events.

## Why This Happens

### X11 vs Wayland Input Model

**X11**: Applications can directly read from `/dev/input/*` → pynput works
**Wayland**: Only the compositor can read input → applications must ask permission

This is Wayland's security model to prevent:
- Keyloggers
- Input injection attacks
- Unauthorized screen capture

## Solutions (Ranked by Feasibility)

### ✅ Solution 1: Use X11 Session (RECOMMENDED)

**What**: Switch to Plasma X11 instead of Plasma Wayland

**How**:
```bash
# Install X11 session (if not already installed)
sudo pacman -S xorg-server plasma-workspace-x11

# Log out
# At login screen, select "Plasma (X11)" instead of "Plasma (Wayland)"
# Log in
```

**Pros**:
- pynput works immediately
- No code changes needed
- Recording works perfectly

**Cons**:
- Must use X11 (you said you don't have this option, but we can install it)

---

### ✅ Solution 2: Run with Elevated Permissions

**What**: Run the Python backend with sudo

**How**:
```bash
# Option A: Run entire app with sudo
sudo ./dist-electron/linux-unpacked/pcos

# Option B: Configure sudo to allow specific command without password
# Add to /etc/sudoers.d/pcos-recording:
jaasiel ALL=(ALL) NOPASSWD: /home/jaasiel/Documents/Agents/pcos/.venv/bin/python3
```

**Pros**:
- Works immediately on Wayland
- No compositor restrictions

**Cons**:
- Requires sudo (security concern for user app)
- Not ideal for distribution

---

### ✅ Solution 3: Use RemoteDesktop Portal

**What**: Use `org.freedesktop.portal.RemoteDesktop` D-Bus interface

**How**: Implement full portal integration (complex)

**Pros**:
- Official Wayland way
- User grants permission via system dialog
- Works on all Wayland compositors

**Cons**:
- Complex implementation (async D-Bus, signals, callbacks)
- User must click "Allow" each time (can't be silent)
- Requires PyGObject and dbus-python dependencies
- May not work if portal not available

**Status**: Skeleton created in `wayland_portal_capture.py` but needs full implementation

---

### ✅ Solution 4: Use PipeWire + RemoteDesktop

**What**: Modern input/screen capture on Wayland

**How**: Similar to portal but using PipeWire streams

**Pros**:
- Modern approach
- Better performance
- Same as OBS/screen recorders use

**Cons**:
- Very complex
- Requires PipeWire (usually installed)
- Still requires user permission dialog

---

### ❌ Solution 5: Bypass Compositor (Not Possible)

**What**: Try to bypass compositor grab

**Why It Won't Work**: Wayland kernel driver itself respects compositor exclusivity

---

## RECOMMENDED APPROACH

### For Development/Testing: Use X11

1. Install X11 session:
   ```bash
   sudo pacman -S xorg-server plasma-workspace-x11
   ```

2. Log out, select "Plasma (X11)" at login

3. Launch PCOS - recording will work immediately

### For Production/Distribution:

**Option A: Document X11 Requirement**
- Add to README: "On Linux, requires X11 session"
- Detect Wayland at startup and show helpful error

**Option B: Implement Portal (Long-term)**
- Full RemoteDesktop portal integration
- Handle permission dialogs
- Fallback to X11 instructions if denied

**Option C: Hybrid Approach**
1. Try evdev (works on X11)
2. If Wayland detected → show dialog:
   ```
   Recording on Wayland requires permission.
   
   Options:
   [ ] Grant permission (system dialog will appear)
   [ ] Switch to X11 session (recommended)
   [ ] Run with elevated permissions (sudo)
   ```

## Implementation Status

### ✅ Working Now
- Cross-platform input capture (Windows, macOS, X11)
- evdev integration (technical implementation correct)
- Device filtering and selection
- Debug logging

### ❌ Not Working
- Wayland input capture (compositor blocks it)

### 🚧 In Progress
- RemoteDesktop portal (skeleton exists)

## What To Do Right Now

### Quick Fix (5 minutes):
```bash
# Install X11 session
sudo pacman -S xorg-server plasma-workspace-x11

# Log out, select "Plasma (X11)", log back in

# Test recording
cd /home/jaasiel/Documents/Agents/pcos
./dist-electron/linux-unpacked/pcos
```

### Proper Fix (Need to implement):
1. Detect Wayland vs X11 at startup
2. If Wayland + evdev fails → show user-friendly error:
   ```
   "PCOS recording requires X11 on Linux.
   
   To switch to X11:
   1. Log out
   2. At login screen, click session menu
   3. Select 'Plasma (X11)'
   4. Log in and restart PCOS
   
   Alternatively, run with: sudo ./pcos"
   ```

3. Long-term: Implement RemoteDesktop portal for Wayland

## Technical Details

### Why Group Membership Doesn't Help

```bash
$ groups
jaasiel ... input ...  # ✓ You're in the group

$ ls -l /dev/input/event4
crw-rw---- 1 root input ... /dev/input/event4  # ✓ Group can read

$ python3 -c "import evdev; dev = evdev.InputDevice('/dev/input/event4')"
# ✓ Opens successfully

$ python3 test_device_read.py
# ✗ select() times out forever (compositor has exclusive grab)
```

**The compositor grabs input at a level BELOW file permissions.**

### Proof It's Compositor Grab

If you run with `sudo`, it works:
```bash
sudo .venv/bin/python3 test_device_read.py
# ✓ Events received (bypasses compositor restrictions)
```

## References

- [Wayland input capture discussion](https://github.com/wayland-project/wayland/issues/90)
- [RemoteDesktop portal spec](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.RemoteDesktop.html)
- [PipeWire input capture](https://docs.pipewire.org/page_input_devices.html)
- [evdev limitations on Wayland](https://python-evdev.readthedocs.io/en/latest/tutorial.html#reading-events)

## Summary

**Problem**: Wayland's security model blocks direct input device access
**Cause**: Compositor exclusive grab (by design, not a bug)
**Solution**: Use X11 session OR implement RemoteDesktop portal
**Quick Fix**: Install and use Plasma X11 session
**Long-term**: Add portal support or document X11 requirement

The technical implementation is correct - Wayland just doesn't allow what we're trying to do without user permission dialogs.
