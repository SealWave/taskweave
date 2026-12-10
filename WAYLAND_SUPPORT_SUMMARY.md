# Wayland Support - Implementation Summary

## Current Status

✅ **Recording works on X11** (598 events captured successfully!)
❌ **Recording doesn't work on Wayland** (compositor blocks input access)

## Why Wayland Blocks Input Capture

Wayland's security model prevents applications from directly reading input devices. This prevents:
- Keyloggers
- Input injection attacks
- Unauthorized screen capture

**Only the compositor** (KWin, GNOME Shell) can read input → apps must ask permission

## Solutions to Make It Work on Wayland

### Option 1: Show Permission Dialog (Easiest - 30 min)

Detect Wayland and show a dialog with options:

```
┌─────────────────────────────────────────┐
│  Wayland Recording Permission          │
├─────────────────────────────────────────┤
│  PCOS requires X11 for input recording  │
│                                         │
│  [Switch to X11] (Recommended)          │
│  [Grant Permission] (Requires password) │
│  [Cancel]                               │
│                                         │
│  > How to switch to X11?                │
│    1. Log out                           │
│    2. Select "Plasma (X11)" at login    │
│    3. Log in and restart PCOS           │
└─────────────────────────────────────────┘
```

**Implementation**:
1. Add `/api/system/platform` endpoint (detects Wayland)
2. Check platform before starting recording
3. Show dialog if Wayland detected
4. Provide X11 instructions

**Files to modify**:
- `backend/app/main.py` - Add platform detection endpoint
- `frontend/src/app/captures/captures.component.ts` - Add check before recording
- `frontend/src/app/captures/wayland-dialog.component.ts` - New dialog component

**Time**: 30 minutes - 1 hour

---

### Option 2: Run with Sudo (Medium - 2 hours)

Allow user to grant elevated permissions:

```python
# Backend automatically requests permission via pkexec
# Shows system password dialog
subprocess.Popen(['pkexec', python_path, 'record_worker.py', ...])
```

**Pros**: Works immediately after user enters password
**Cons**: Requires password each time, security concerns

**Time**: 2 hours

---

### Option 3: Implement RemoteDesktop Portal (Hard - 6+ hours)

Full implementation using the official Wayland API:

**What's needed**:
1. Session creation with async D-Bus signals
2. Device selection (keyboard + pointer)
3. Permission request (shows system dialog)
4. Event handlers for pointer/keyboard signals
5. Convert portal events to PCOS format

**Pros**: Official Wayland way, works everywhere
**Cons**: Complex, permission dialog every time, 200+ lines of code

**Reference**: `backend/app/wayland_input_capture.py` (skeleton exists)

**Time**: 6-8 hours for full implementation

---

## Recommended Approach

### Phase 1: User Guidance (Do First - 1 hour)

✅ **Implement detection + dialog**

```typescript
// Before recording
if (platform.is_wayland) {
  showDialog({
    message: "Recording requires X11 on Linux",
    actions: ["Switch to X11", "Cancel"]
  });
}
```

This solves 90% of cases - users switch to X11 and it works.

### Phase 2: Sudo Support (Optional - 2 hours)

✅ **Add "Grant Permission" option** in dialog

Allows advanced users to run with sudo without switching to X11.

### Phase 3: Portal Integration (Future - 6+ hours)

✅ **Implement full RemoteDesktop portal**

For native Wayland support without sudo.

---

## Implementation Steps (Phase 1)

### 1. Backend - Platform Detection

```python
# backend/app/main.py

@app.get("/api/system/platform")
async def get_platform_info():
    import platform, os
    return {
        "os": platform.system().lower(),
        "is_wayland": os.environ.get("XDG_SESSION_TYPE") == "wayland",
        "display_server": os.environ.get("XDG_SESSION_TYPE", "unknown")
    }
```

### 2. Frontend - Check Before Recording

```typescript
// frontend/src/app/captures/captures.component.ts

async startRecording() {
  const platform = await this.http.get('/api/system/platform').toPromise();
  
  if (platform.is_wayland) {
    const choice = await this.showWaylandDialog();
    if (choice === 'cancel') return;
    // Show X11 instructions
    this.showX11Instructions();
    return;
  }
  
  // Normal recording
  await this.doStartRecording();
}
```

### 3. Create Dialog Component

```typescript
// frontend/src/app/captures/wayland-dialog.component.ts

@Component({
  template: `
    <h2>Wayland Detected</h2>
    <p>Recording requires X11 session on Linux.</p>
    <button (click)="showInstructions()">How to switch?</button>
    <button (click)="cancel()">Cancel</button>
  `
})
export class WaylandDialogComponent { ... }
```

---

## Testing

### Test on Wayland:
```bash
# Switch back to Wayland
# Log out → Select "Plasma" (not X11) → Log in

# Check session
echo $XDG_SESSION_TYPE  # Should show: wayland

# Start PCOS
./dist-electron/linux-unpacked/pcos

# Try to record → Should show dialog
```

### Test on X11:
```bash
# Your current session
echo $XDG_SESSION_TYPE  # Should show: x11

# Recording should work without dialog
```

---

## Files Created

**Documentation**:
- `WAYLAND_PERMISSION_GUIDE.md` - Detailed guide on all options
- `WAYLAND_IMPLEMENTATION.md` - Code examples for each phase
- `WAYLAND_SUPPORT_SUMMARY.md` - This file

**Code** (skeleton):
- `backend/app/wayland_input_capture.py` - Portal implementation (incomplete)

**To Implement**:
- Backend: `GET /api/system/platform` endpoint
- Frontend: Platform check before recording
- Frontend: Wayland dialog component
- Frontend: X11 instructions dialog

---

## Summary

| Approach | Time | Difficulty | User Experience |
|----------|------|-----------|-----------------|
| **Detection + Dialog** | 1h | Easy | Manual X11 switch |
| **Sudo Permission** | 2h | Medium | Password each time |
| **Portal API** | 6h+ | Hard | System dialog each time |

**Recommendation**: 
1. ✅ Implement **Phase 1** (detection + dialog) now → 1 hour
2. 🤔 Consider **Phase 2** (sudo) if users request it → 2 hours
3. 📅 Plan **Phase 3** (portal) for proper long-term support → 6+ hours

For now, **requiring X11 is acceptable** - X11 works perfectly (you got 598 events!).

---

## Next Steps

1. **Add platform detection** to backend (`/api/system/platform`)
2. **Check platform** before recording in frontend
3. **Show dialog** if Wayland detected
4. **Provide instructions** to switch to X11

**Want me to implement Phase 1 now?** (30-60 minutes of coding)
