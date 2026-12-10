# Wayland Input Capture - User Permission Implementation

## The Challenge

Wayland requires **explicit user permission** to capture input (security feature to prevent keyloggers).

## Solutions (Ranked by Difficulty)

### 🟢 Solution 1: Detect Wayland & Show Instructions (EASIEST)

When user tries to record on Wayland, show a friendly message:

```
"Input recording requires X11 on Linux"

Options:
1. Switch to X11 session (recommended)
   - Log out
   - Select "Plasma (X11)" at login
   - Restart PCOS

2. Use PCOS on Windows (works natively)

Wayland support coming soon via RemoteDesktop portal.
```

**Implementation**: Add detection in frontend before starting recording.

---

### 🟡 Solution 2: Run Backend with Elevated Permissions (MEDIUM)

Allow user to grant one-time permission for the session:

```typescript
// In Electron main process
if (isWayland()) {
  // Show dialog
  const result = await dialog.showMessageBox({
    type: 'question',
    buttons: ['Grant Permission', 'Cancel'],
    title: 'Recording Permission Required',
    message: 'PCOS needs permission to record input on Wayland.\n\n' +
             'You will be asked for your password to grant temporary access.'
  });
  
  if (result.response === 0) {
    // Run Python backend with pkexec (shows system password dialog)
    spawn('pkexec', [pythonPath, 'record_worker.py', ...args]);
  }
}
```

**Pros**: Works immediately after user grants permission
**Cons**: Requires password each time, security concerns

---

### 🔴 Solution 3: Implement Full RemoteDesktop Portal (HARD)

Complete implementation of the portal API with async D-Bus handling.

**What's needed**:

1. **Session Creation** (async)
```python
def create_session(self):
    response = self._remote_desktop.CreateSession({...})
    # Wait for Response signal on D-Bus
    # Extract session_handle from response
```

2. **Device Selection** (async)
```python
def select_devices(self, session_handle):
    response = self._remote_desktop.SelectDevices(
        session_handle,
        {
            'types': dbus.UInt32(7),  # keyboard | pointer | touchscreen
            'handle_token': dbus.String('pcos_devices', variant_level=1)
        }
    )
    # Wait for Response signal
```

3. **Start Capture** (shows system permission dialog)
```python
def start_capture(self, session_handle):
    response = self._remote_desktop.Start(
        session_handle,
        '',  # parent window
        {}
    )
    # This shows the system permission dialog to user
    # User must click "Allow"
```

4. **Event Handlers**
```python
# Listen for signals
self._remote_desktop.connect_to_signal(
    'NotifyPointerMotion',
    self._on_pointer_motion
)
self._remote_desktop.connect_to_signal(
    'NotifyPointerButton', 
    self._on_pointer_button
)
self._remote_desktop.connect_to_signal(
    'NotifyKeyboardKeycode',
    self._on_keyboard_key
)

def _on_pointer_motion(self, session_handle, options, dx, dy):
    self.on_event(InputEvent(
        timestamp=time.time(),
        event_type='pointer_motion',
        dx=dx, dy=dy
    ))
```

**Pros**: Official Wayland way, works on all compositors
**Cons**: Complex, 200+ lines of async D-Bus code, permission dialog every time
**Time**: 4-6 hours to implement correctly

---

### 🟣 Solution 4: Polkit Rules (AUTOMATED PERMISSION)

Create system rules to allow PCOS without password prompt:

```bash
# /etc/polkit-1/rules.d/50-pcos-input.rules
polkit.addRule(function(action, subject) {
    if (action.id == "org.freedesktop.portal.RemoteDesktop" &&
        subject.user == "jaasiel") {
        return polkit.Result.YES;
    }
});
```

**Pros**: No dialog after setup
**Cons**: Requires system configuration, security risk

---

## Recommended Implementation Path

### Phase 1: Detection & Guidance (1 hour)

Add Wayland detection and show helpful UI:

```typescript
// frontend/src/app/captures/capture.component.ts

async startRecording() {
  const platform = await this.electronService.getPlatformInfo();
  
  if (platform.os === 'linux' && platform.displayServer === 'wayland') {
    // Show dialog
    const choice = await this.showWaylandDialog();
    
    if (choice === 'cancel') return;
    if (choice === 'instructions') {
      this.showX11Instructions();
      return;
    }
    if (choice === 'sudo') {
      // Proceed with elevated permissions
      await this.startRecordingWithSudo();
    }
  } else {
    // X11 or Windows - works normally
    await this.startRecordingNormal();
  }
}

showWaylandDialog() {
  return this.dialog.open(WaylandPermissionDialog, {
    data: {
      title: 'Wayland Input Capture',
      message: 'Recording on Wayland requires permission.',
      options: [
        { id: 'sudo', label: 'Grant Permission (requires password)', icon: 'shield' },
        { id: 'instructions', label: 'Show X11 Instructions', icon: 'info' },
        { id: 'cancel', label: 'Cancel', icon: 'close' }
      ]
    }
  });
}
```

### Phase 2: Sudo Permission (2 hours)

Implement elevated backend launch:

```typescript
// electron/main.ts

async startRecordingWithSudo(taskDescription: string, captureDir: string) {
  const pythonPath = path.join(__dirname, '../.venv/bin/python3');
  const workerPath = path.join(__dirname, '../backend/app/record_worker.py');
  
  // Show system password dialog via pkexec
  const child = spawn('pkexec', [
    pythonPath,
    workerPath,
    taskDescription,
    captureDir,
    statusPath
  ]);
  
  return child;
}
```

### Phase 3: Portal Implementation (6+ hours)

Full RemoteDesktop portal with:
- Async D-Bus signal handling
- Session lifecycle management  
- Event conversion to PCOS format
- Error handling and fallbacks

---

## Quick Start: Phase 1 (Detection)

1. **Add platform detection API**:
```typescript
// electron/main.ts
ipcMain.handle('get-platform-info', () => ({
  os: process.platform,
  displayServer: process.env.XDG_SESSION_TYPE || 'unknown'
}));
```

2. **Check before recording**:
```typescript
// capture.component.ts
const platform = await electron.invoke('get-platform-info');
if (platform.displayServer === 'wayland') {
  // Show warning/options
}
```

3. **Show dialog** with options (X11 instructions, sudo, cancel)

---

## Testing Portal Availability

```bash
# Check if portal is available
busctl --user introspect org.freedesktop.portal.Desktop /org/freedesktop/portal/desktop

# Check which portal backend is installed
pacman -Q | grep xdg-desktop-portal
# Should show: xdg-desktop-portal-kde (for KDE)
```

---

## Summary

| Solution | Difficulty | Time | User Experience |
|----------|-----------|------|-----------------|
| Detection + Instructions | Easy | 1h | Manual (switch to X11) |
| Sudo Permission | Medium | 2h | Password prompt each time |
| Full Portal | Hard | 6h+ | System dialog each time |
| Polkit Rules | Medium | 2h | No prompts (security risk) |

**Recommendation**: Start with **Phase 1** (detection + instructions) today, add **Phase 2** (sudo) if needed, implement **Phase 3** (portal) for proper long-term Wayland support.

For now, **requiring X11 session is acceptable** - many pro applications (OBS, etc.) still require X11 for input capture.
