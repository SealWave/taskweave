"""Wayland desktop adapters used only by the trusted, grant-gated broker."""

import subprocess
import asyncio
from collections.abc import Callable

from app.desktop.contracts import DesktopAction


def ydotool_commands(action: DesktopAction) -> list[list[str]]:
    """Return legacy keyboard commands; production mouse input never uses ydotool."""
    if action.operation in {"mouse_move", "mouse_click", "mouse_drag", "mouse_scroll"}:
        raise ValueError("ydotool is not a supported production pointer adapter")
    if action.operation == "keyboard_type":
        return [["type", "--", action.text]]
    raise ValueError(f"Wayland input adapter does not support {action.operation}")


def execute_wayland_input(action: DesktopAction,
                          runner: Callable[..., object] = subprocess.run,
                          cancel_check=None) -> None:
    """Use KDE's consent-mediated portal for every real desktop input action."""
    if action.operation in {"mouse_move", "mouse_click", "mouse_drag", "mouse_scroll", "keyboard_type", "key_press", "hotkey"} and runner is subprocess.run:
        from app.desktop.remote_desktop import execute_portal_desktop_action
        return execute_portal_desktop_action(action, cancel_check=cancel_check)
    """Issue fixed ydotool calls; input values never enter a shell."""
    for command in ydotool_commands(action):
        runner(["ydotool", *command], check=True, timeout=5, capture_output=True)


def capture_wayland_screenshot(runner: Callable[..., object] = subprocess.run) -> bytes:
    """Capture in memory; KDE falls back to its consent-mediated portal."""
    try:
        result = runner(["grim", "-"], check=True, timeout=5, capture_output=True)
    except subprocess.CalledProcessError:
        from app.desktop.portal import capture_portal_screenshot
        return asyncio.run(capture_portal_screenshot())
    image = result.stdout
    if not isinstance(image, bytes) or not image:
        raise RuntimeError("Wayland screenshot adapter returned no image")
    return image
