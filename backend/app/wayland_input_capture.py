"""
Wayland input capture using RemoteDesktop portal.
Shows system permission dialog to user, then captures input events.

This is the official way to capture input on Wayland.
"""
import os
import time
import logging
from typing import Callable, Optional
from dataclasses import dataclass
import threading

try:
    from gi.repository import GLib
    import dbus
    from dbus.mainloop.glib import DBusGMainLoop
    HAS_PORTAL = True
except ImportError:
    HAS_PORTAL = False

logger = logging.getLogger(__name__)


@dataclass
class InputEvent:
    """Normalized input event."""
    timestamp: float
    event_type: str  # 'pointer_motion', 'pointer_button', 'keyboard_key'
    x: Optional[float] = None
    y: Optional[float] = None
    dx: Optional[float] = None
    dy: Optional[float] = None
    button: Optional[int] = None
    state: Optional[int] = None  # 1=pressed, 0=released
    keycode: Optional[int] = None
    key_state: Optional[int] = None


class WaylandPortalCapture:
    """
    Capture input using XDG RemoteDesktop portal.
    
    This shows a permission dialog to the user via the system.
    Works on KDE Plasma, GNOME, and other Wayland compositors.
    """
    
    def __init__(self, on_event: Callable[[InputEvent], None]):
        if not HAS_PORTAL:
            raise ImportError(
                "PyGObject required for Wayland portal capture.\n"
                "Install system package: sudo pacman -S python-gobject"
            )
        
        self.on_event = on_event
        self._running = False
        self._thread = None
        self._session = None
        self._loop = None
        
        # Set up D-Bus main loop
        DBusGMainLoop(set_as_default=True)
        self._bus = dbus.SessionBus()
        
        # Portal interface
        self._portal = self._bus.get_object(
            'org.freedesktop.portal.Desktop',
            '/org/freedesktop/portal/desktop'
        )
        self._remote_desktop = dbus.Interface(
            self._portal,
            'org.freedesktop.portal.RemoteDesktop'
        )
        
        logger.info("Wayland portal capture initialized")
    
    def start(self):
        """Start capturing (will show permission dialog to user)."""
        self._running = True
        self._thread = threading.Thread(target=self._run_capture, daemon=False)
        self._thread.start()
        logger.info("Portal capture thread started")
    
    def _run_capture(self):
        """Main capture loop running in separate thread."""
        try:
            # Create GLib main loop
            self._loop = GLib.MainLoop()
            
            # Step 1: Create session
            logger.info("Creating RemoteDesktop session...")
            session_response = self._remote_desktop.CreateSession({
                'session_handle_token': dbus.String('pcos_session', variant_level=1),
                'handle_token': dbus.String('pcos_handle', variant_level=1),
            })
            
            logger.info(f"Session response: {session_response}")
            
            # The session creation is async - we need to wait for Response signal
            # For now, we'll use a simplified approach
            
            # TODO: Full implementation needs:
            # 1. Wait for CreateSession response via D-Bus signal
            # 2. Call SelectDevices with keyboard|pointer|touchscreen
            # 3. Call Start to show permission dialog and begin capture
            # 4. Listen for NotifyPointerMotion, NotifyPointerButton, NotifyKeyboardKeycode
            # 5. Convert portal events to our InputEvent format
            
            logger.warning("Portal implementation is incomplete - permission dialog will appear")
            logger.info("User must grant permission for input capture")
            
            # Run GLib event loop
            if self._running:
                self._loop.run()
                
        except Exception as e:
            logger.error(f"Portal capture error: {e}", exc_info=True)
    
    def stop(self):
        """Stop capturing."""
        logger.info("Stopping portal capture...")
        self._running = False
        if self._loop:
            self._loop.quit()
        if self._thread:
            self._thread.join(timeout=2)
        logger.info("Portal capture stopped")


def can_use_portal() -> bool:
    """Check if RemoteDesktop portal is available."""
    if not HAS_PORTAL:
        return False
    
    try:
        bus = dbus.SessionBus()
        portal = bus.get_object(
            'org.freedesktop.portal.Desktop',
            '/org/freedesktop/portal/desktop'
        )
        # Try to introspect to verify it exists
        portal.Introspect(dbus_interface='org.freedesktop.DBus.Introspectable')
        return True
    except Exception as e:
        logger.debug(f"Portal not available: {e}")
        return False


# Simpler approach: Use ydotool for Wayland
class YdotoolCapture:
    """
    Alternative Wayland capture using ydotool's event reading.
    
    Requires: ydotool daemon running
    Install: sudo pacman -S ydotool
    Enable: sudo systemctl enable --now ydotoold
    """
    
    def __init__(self, on_event: Callable[[InputEvent], None]):
        self.on_event = on_event
        self._running = False
        self._thread = None
    
    def start(self):
        """Start capturing."""
        # Check if ydotoold is available
        import subprocess
        try:
            result = subprocess.run(['which', 'ydotool'], capture_output=True, timeout=1)
            if result.returncode != 0:
                raise RuntimeError(
                    "ydotool not found. Install: sudo pacman -S ydotool\n"
                    "Then enable: sudo systemctl enable --now ydotoold"
                )
        except Exception as e:
            raise RuntimeError(f"Cannot check for ydotool: {e}")
        
        logger.info("ydotool capture started (note: ydotool is for injection, not capture)")
        logger.warning("ydotool doesn't support input capture - portal is needed")
        
        # Note: ydotool is for INPUT INJECTION, not CAPTURE
        # We can't actually use it for recording
        raise NotImplementedError("ydotool doesn't support input capture")


if __name__ == "__main__":
    # Test portal availability
    print("Testing Wayland portal availability...")
    
    if can_use_portal():
        print("✓ RemoteDesktop portal is available")
        print("\nNote: Full implementation requires handling async D-Bus signals")
        print("This is a complex task that needs:")
        print("  1. Session creation with response handling")
        print("  2. Device selection (keyboard + pointer)")
        print("  3. Start call (shows permission dialog)")
        print("  4. Event signal handlers for motion/button/key events")
    else:
        print("✗ RemoteDesktop portal not available")
        print("\nMake sure you're on Wayland with:")
        print("  - KDE Plasma: xdg-desktop-portal-kde")
        print("  - GNOME: xdg-desktop-portal-gnome")
        print("  - wlroots: xdg-desktop-portal-wlr")
