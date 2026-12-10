"""
Cross-platform input capture adapter.
Automatically detects OS and display server, uses appropriate backend.

Supports:
- Windows: pynput
- Linux X11: pynput  
- Linux Wayland: evdev
- macOS: pynput
"""
import sys
import os
import platform
import threading
import time
from typing import Callable, Optional
from dataclasses import dataclass


@dataclass
class InputEvent:
    """Normalized input event across all platforms."""
    timestamp: float
    event_type: str  # 'mouse_move', 'mouse_click', 'key_press', 'key_release'
    x: Optional[int] = None
    y: Optional[int] = None
    button: Optional[str] = None
    key: Optional[str] = None
    pressed: Optional[bool] = None


def detect_platform() -> tuple[str, str]:
    """
    Detect OS and display server.
    Returns: (os_type, display_server)
    os_type: 'windows', 'linux', 'darwin'
    display_server: 'win32', 'x11', 'wayland', 'quartz', 'unknown'
    """
    os_type = platform.system().lower()
    
    if os_type == 'windows':
        return ('windows', 'win32')
    elif os_type == 'darwin':
        return ('darwin', 'quartz')
    elif os_type == 'linux':
        # Check if Wayland or X11
        session_type = os.environ.get('XDG_SESSION_TYPE', '').lower()
        wayland_display = os.environ.get('WAYLAND_DISPLAY', '')
        
        if session_type == 'wayland' or wayland_display:
            return ('linux', 'wayland')
        else:
            return ('linux', 'x11')
    
    return (os_type, 'unknown')


class WaylandEvdevListener:
    """Input listener using evdev for Wayland (Linux only)."""
    
    def __init__(self, on_event: Callable[[InputEvent], None]):
        self.on_event = on_event
        self._running = False
        self._thread = None
        self._debug_log = None
        
    def _log(self, msg: str):
        """Log to file for debugging."""
        try:
            if self._debug_log is None:
                log_path = os.path.expanduser("~/.openadapt/evdev_debug.log")
                self._debug_log = open(log_path, "a")
            self._debug_log.write(f"[{time.time()}] {msg}\n")
            self._debug_log.flush()
        except:
            pass
        
    def start(self):
        """Start listening for input events."""
        import evdev
        from evdev import InputDevice, categorize, ecodes
        
        self._log("=== START called ===")
        
        # CRITICAL: On Wayland, the compositor has exclusive access to input devices.
        # Even with 'input' group membership, select() will not receive events
        # because KWin/GNOME Shell/Sway grab the devices exclusively.
        #
        # Solutions:
        # 1. Run with elevated permissions (sudo) - works but not ideal
        # 2. Use RemoteDesktop portal - complex, requires user dialog each time
        # 3. Use libinput + group permissions - compositor still blocks
        # 4. Switch to X11 session - pynput works
        #
        # For now, we'll document this limitation and suggest X11 or Windows.
        
        try:
            # Try to open devices
            devices = [InputDevice(path) for path in evdev.list_devices()]
            self._log(f"Found {len(devices)} total devices")
        except PermissionError as e:
            self._log(f"Permission denied: {e}")
            raise RuntimeError(
                "Cannot access input devices. On Wayland, the compositor blocks direct device access.\n"
                "Solutions:\n"
                "  1. Use an X11 session instead (log out, select 'Plasma (X11)' at login)\n"
                "  2. Run PCOS with elevated permissions: sudo ./pcos\n"
                "  3. Use PCOS on Windows (pynput works natively)"
            )
        
        if not devices:
            self._log("ERROR: No devices found!")
            raise RuntimeError("No input devices found.")
        
        # Filter to only keyboard and mouse devices
        input_devices = []
        for dev in devices:
            caps = dev.capabilities(verbose=False)
            has_keys = 1 in caps  # EV_KEY
            has_rel = 2 in caps   # EV_REL (mouse movement)
            if has_keys or has_rel:
                input_devices.append(dev)
                self._log(f"  Selected: {dev.path} - {dev.name} (keys={has_keys}, rel={has_rel})")
        
        if not input_devices:
            self._log("ERROR: No keyboard/mouse devices found after filtering!")
            raise RuntimeError("No keyboard or mouse devices found")
        
        self._log(f"Using {len(input_devices)} filtered devices")
        self._log("NOTE: On Wayland, compositor may block events even though devices are accessible")
        
        self._running = True
        self._thread = threading.Thread(target=self._listen_loop, args=(input_devices,), daemon=False)
        self._thread.start()
        self._log(f"Thread started (daemon={self._thread.daemon}, alive={self._thread.is_alive()})")
    
    def _listen_loop(self, devices):
        """Listen for events from all devices."""
        import evdev
        from evdev import categorize, ecodes
        import select
        
        self._log(f"=== LISTEN LOOP started with {len(devices)} devices ===")
        
        device_map = {dev.fd: dev for dev in devices}
        mouse_x, mouse_y = 0, 0
        event_count = 0
        loop_iterations = 0
        
        while self._running:
            loop_iterations += 1
            if loop_iterations == 1:
                self._log("First loop iteration - entering select()")
            
            # Wait for events from any device
            try:
                readable, _, _ = select.select(device_map.values(), [], [], 0.5)
            except Exception as e:
                self._log(f"Select error: {e}")
                continue
            
            if not readable:
                if loop_iterations <= 3:
                    self._log(f"Select timeout (iteration {loop_iterations})")
                continue  # Timeout, no events
            
            self._log(f"Select returned {len(readable)} readable devices")
            
            for dev in readable:
                try:
                    for event in dev.read():
                        event_count += 1
                        if event_count <= 10:  # Log first 10 events
                            self._log(f"Event #{event_count}: type={event.type} code={event.code} value={event.value}")
                        
                        timestamp = time.time()
                        
                        # Mouse movement (REL_X, REL_Y)
                        if event.type == ecodes.EV_REL:
                            if event.code == ecodes.REL_X:
                                mouse_x += event.value
                            elif event.code == ecodes.REL_Y:
                                mouse_y += event.value
                            self.on_event(InputEvent(
                                timestamp=timestamp,
                                event_type='mouse_move',
                                x=mouse_x,
                                y=mouse_y
                            ))
                        
                        # Mouse clicks
                        elif event.type == ecodes.EV_KEY:
                            if event.code in (ecodes.BTN_LEFT, ecodes.BTN_RIGHT, ecodes.BTN_MIDDLE):
                                button_map = {
                                    ecodes.BTN_LEFT: 'left',
                                    ecodes.BTN_RIGHT: 'right',
                                    ecodes.BTN_MIDDLE: 'middle'
                                }
                                self.on_event(InputEvent(
                                    timestamp=timestamp,
                                    event_type='mouse_click',
                                    x=mouse_x,
                                    y=mouse_y,
                                    button=button_map.get(event.code),
                                    pressed=event.value == 1
                                ))
                            
                            # Keyboard
                            else:
                                try:
                                    key_name = ecodes.KEY[event.code]
                                except (KeyError, ValueError):
                                    key_name = f"unknown_{event.code}"
                                
                                event_type = 'key_press' if event.value == 1 else 'key_release'
                                self.on_event(InputEvent(
                                    timestamp=timestamp,
                                    event_type=event_type,
                                    key=key_name,
                                    pressed=event.value == 1
                                ))
                
                except OSError:
                    # Device disconnected
                    continue
    
    def stop(self):
        """Stop listening."""
        if self._debug_log:
            self._log("=== STOP called ===")
        self._running = False
        if self._thread:
            self._thread.join(timeout=2)
        if self._debug_log:
            self._debug_log.close()
            self._debug_log = None


class PynputListener:
    """Input listener using pynput for X11/Windows/macOS."""
    
    def __init__(self, on_event: Callable[[InputEvent], None]):
        self.on_event = on_event
        self._mouse_listener = None
        self._keyboard_listener = None
    
    def start(self):
        """Start listening for input events."""
        from pynput import mouse, keyboard
        
        def on_move(x, y):
            self.on_event(InputEvent(
                timestamp=time.time(),
                event_type='mouse_move',
                x=int(x),
                y=int(y)
            ))
        
        def on_click(x, y, button, pressed):
            button_name = str(button).split('.')[-1].lower()
            self.on_event(InputEvent(
                timestamp=time.time(),
                event_type='mouse_click',
                x=int(x),
                y=int(y),
                button=button_name,
                pressed=pressed
            ))
        
        def on_press(key):
            try:
                key_name = key.char if hasattr(key, 'char') else str(key).split('.')[-1]
            except AttributeError:
                key_name = str(key)
            
            self.on_event(InputEvent(
                timestamp=time.time(),
                event_type='key_press',
                key=key_name,
                pressed=True
            ))
        
        def on_release(key):
            try:
                key_name = key.char if hasattr(key, 'char') else str(key).split('.')[-1]
            except AttributeError:
                key_name = str(key)
            
            self.on_event(InputEvent(
                timestamp=time.time(),
                event_type='key_release',
                key=key_name,
                pressed=False
            ))
        
        self._mouse_listener = mouse.Listener(on_move=on_move, on_click=on_click)
        self._keyboard_listener = keyboard.Listener(on_press=on_press, on_release=on_release)
        
        self._mouse_listener.start()
        self._keyboard_listener.start()
    
    def stop(self):
        """Stop listening."""
        if self._mouse_listener:
            self._mouse_listener.stop()
        if self._keyboard_listener:
            self._keyboard_listener.stop()


def create_input_listener(on_event: Callable[[InputEvent], None]):
    """
    Create the appropriate input listener for the current platform.
    
    Args:
        on_event: Callback function that receives InputEvent objects
    
    Returns:
        Listener object with start() and stop() methods
    
    Raises:
        RuntimeError: If platform is not supported or dependencies are missing
    """
    os_type, display_server = detect_platform()
    
    print(f"[InputCapture] Detected: {os_type} / {display_server}")
    
    if display_server == 'wayland':
        try:
            return WaylandEvdevListener(on_event)
        except ImportError:
            raise RuntimeError(
                "evdev is required for Wayland support. Install: pip install evdev\n"
                "Also ensure you're in the 'input' group: sudo usermod -a -G input $USER"
            )
        except RuntimeError as e:
            raise RuntimeError(
                f"Cannot access input devices: {e}\n"
                "Ensure you're in the 'input' group: sudo usermod -a -G input $USER\n"
                "Then log out and log back in."
            )
    
    elif display_server in ('win32', 'x11', 'quartz'):
        try:
            return PynputListener(on_event)
        except ImportError:
            raise RuntimeError(
                "pynput is required for X11/Windows/macOS support. Install: pip install pynput"
            )
    
    else:
        raise RuntimeError(f"Unsupported platform: {os_type} / {display_server}")


if __name__ == "__main__":
    # Test the input capture
    os_type, display_server = detect_platform()
    print(f"Platform: {os_type}")
    print(f"Display Server: {display_server}")
    
    events_captured = []
    
    def handle_event(event: InputEvent):
        events_captured.append(event)
        if len(events_captured) <= 10:  # Print first 10 events
            print(f"  {event.event_type}: {event}")
    
    print("\nStarting input capture... (move mouse and type for 5 seconds)")
    listener = create_input_listener(handle_event)
    listener.start()
    
    time.sleep(5)
    
    listener.stop()
    print(f"\n✓ Captured {len(events_captured)} events")
    print(f"Platform support: {'✓ WORKING' if events_captured else '✗ NOT WORKING'}")
