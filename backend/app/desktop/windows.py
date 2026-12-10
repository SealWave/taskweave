"""Typed Windows desktop adapters used only by the authorised PCOS broker.

This module uses the documented ``SendInput`` API directly. It deliberately
does not evaluate a script, spawn a shell, or accept Win32 messages from an
agent. Windows' normal desktop/UAC integrity boundaries still apply.
"""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

from app.desktop.contracts import DesktopAction


_INPUT_MOUSE = 0
_INPUT_KEYBOARD = 1
_MOUSEEVENTF_MOVE = 0x0001
_MOUSEEVENTF_LEFTDOWN = 0x0002
_MOUSEEVENTF_LEFTUP = 0x0004
_MOUSEEVENTF_RIGHTDOWN = 0x0008
_MOUSEEVENTF_RIGHTUP = 0x0010
_MOUSEEVENTF_MIDDLEDOWN = 0x0020
_MOUSEEVENTF_MIDDLEUP = 0x0040
_MOUSEEVENTF_ABSOLUTE = 0x8000
_MOUSEEVENTF_VIRTUALDESK = 0x4000
_MOUSEEVENTF_WHEEL = 0x0800
_MOUSEEVENTF_HWHEEL = 0x1000
_WHEEL_DELTA = 120
_KEYEVENTF_KEYUP = 0x0002
_KEYEVENTF_UNICODE = 0x0004

_SM_XVIRTUALSCREEN = 76
_SM_YVIRTUALSCREEN = 77
_SM_CXVIRTUALSCREEN = 78
_SM_CYVIRTUALSCREEN = 79

_MOUSE_BUTTON_FLAGS = {
    "left": (_MOUSEEVENTF_LEFTDOWN, _MOUSEEVENTF_LEFTUP),
    "right": (_MOUSEEVENTF_RIGHTDOWN, _MOUSEEVENTF_RIGHTUP),
    "middle": (_MOUSEEVENTF_MIDDLEDOWN, _MOUSEEVENTF_MIDDLEUP),
}
_VIRTUAL_KEYS = {
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "return": 0x0D,
    "escape": 0x1B, "esc": 0x1B, "space": 0x20, "pageup": 0x21,
    "pagedown": 0x22, "end": 0x23, "home": 0x24, "left": 0x25,
    "up": 0x26, "right": 0x27, "down": 0x28, "insert": 0x2D,
    "delete": 0x2E, "shift": 0x10, "ctrl": 0x11, "control": 0x11,
    "alt": 0x12, "super": 0x5B, "meta": 0x5B,
}
_VIRTUAL_KEYS.update({f"f{number}": 0x6F + number for number in range(1, 13)})


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT)]


class _INPUT(ctypes.Structure):
    _anonymous_ = ("data",)
    _fields_ = [("type", wintypes.DWORD), ("data", _INPUTUNION)]


def _user32():
    try:
        return ctypes.windll.user32
    except AttributeError as error:  # Keeps accidental non-Windows calls fail-closed.
        raise RuntimeError("Windows desktop adapter is only available on Windows") from error


def _virtual_key(key: str) -> int:
    normalized = key.lower().replace("-", "_")
    if normalized in _VIRTUAL_KEYS:
        return _VIRTUAL_KEYS[normalized]
    if len(key) == 1 and key.isascii() and key.isalnum():
        return ord(key.upper())
    raise ValueError(f"Unsupported Windows desktop key: {key}")


def _unicode_units(text: str) -> list[int]:
    encoded = text.encode("utf-16-le")
    return [int.from_bytes(encoded[index:index + 2], "little") for index in range(0, len(encoded), 2)]


def _mouse_input(x: int, y: int, flags: int = _MOUSEEVENTF_MOVE | _MOUSEEVENTF_ABSOLUTE | _MOUSEEVENTF_VIRTUALDESK) -> _INPUT:
    return _INPUT(type=_INPUT_MOUSE, mi=_MOUSEINPUT(dx=x, dy=y, mouseData=0, dwFlags=flags, time=0, dwExtraInfo=0))


def _key_input(vk: int = 0, scan: int = 0, flags: int = 0) -> _INPUT:
    return _INPUT(type=_INPUT_KEYBOARD, ki=_KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0))


def _send(user32, inputs: list[_INPUT]) -> None:
    array = (_INPUT * len(inputs))(*inputs)
    if user32.SendInput(len(inputs), ctypes.byref(array), ctypes.sizeof(_INPUT)) != len(inputs):
        get_last_error = getattr(ctypes, "get_last_error", lambda: 0)
        raise OSError(get_last_error(), "Windows SendInput failed")


def execute_windows_input(action: DesktopAction, user32=None, cancel_check=None) -> None:
    """Issue one typed broker action with Windows' native input API."""
    user32 = user32 or _user32()
    if action.operation == "mouse_drag":
        left = user32.GetSystemMetrics(_SM_XVIRTUALSCREEN)
        top = user32.GetSystemMetrics(_SM_YVIRTUALSCREEN)
        width = user32.GetSystemMetrics(_SM_CXVIRTUALSCREEN)
        height = user32.GetSystemMetrics(_SM_CYVIRTUALSCREEN)
        if width <= 0 or height <= 0:
            raise RuntimeError("Windows returned an invalid virtual desktop size")

        def position(x_ratio: float, y_ratio: float) -> tuple[int, int]:
            x = left + x_ratio * max(width - 1, 0)
            y = top + y_ratio * max(height - 1, 0)
            return (round((x - left) * 65535 / max(width - 1, 1)),
                    round((y - top) * 65535 / max(height - 1, 1)))

        start_x, start_y = position(action.x_ratio, action.y_ratio)
        end_x, end_y = position(action.end_x_ratio, action.end_y_ratio)
        down, up = _MOUSE_BUTTON_FLAGS[action.button]
        _send(user32, [_mouse_input(start_x, start_y)])
        button_may_be_down = True
        current_x, current_y = start_x, start_y
        try:
            _send(user32, [_mouse_input(start_x, start_y, down)])
            segments = 30
            delay = (action.duration_ms or 250) / 1000 / segments
            for index in range(1, segments + 1):
                if cancel_check is not None and cancel_check():
                    break
                fraction = index / segments
                current_x = round(start_x + (end_x - start_x) * fraction)
                current_y = round(start_y + (end_y - start_y) * fraction)
                _send(user32, [_mouse_input(current_x, current_y)])
                if index < segments:
                    time.sleep(delay)
        finally:
            if button_may_be_down:
                _send(user32, [_mouse_input(current_x, current_y, up)])
        return
    if action.operation in {"mouse_move", "mouse_click"}:
        left = user32.GetSystemMetrics(_SM_XVIRTUALSCREEN)
        top = user32.GetSystemMetrics(_SM_YVIRTUALSCREEN)
        width = user32.GetSystemMetrics(_SM_CXVIRTUALSCREEN)
        height = user32.GetSystemMetrics(_SM_CYVIRTUALSCREEN)
        if width <= 0 or height <= 0:
            raise RuntimeError("Windows returned an invalid virtual desktop size")
        if action.x_ratio is None or action.y_ratio is None:
            raise ValueError("Windows mouse actions require normalized coordinates")
        desktop_x = left + action.x_ratio * max(width - 1, 0)
        desktop_y = top + action.y_ratio * max(height - 1, 0)
        absolute_x = round((desktop_x - left) * 65535 / max(width - 1, 1))
        absolute_y = round((desktop_y - top) * 65535 / max(height - 1, 1))
        inputs = [_mouse_input(absolute_x, absolute_y)]
        if action.operation == "mouse_click":
            down, up = _MOUSE_BUTTON_FLAGS[action.button]
            inputs.extend([_mouse_input(absolute_x, absolute_y, down), _mouse_input(absolute_x, absolute_y, up)])
        _send(user32, inputs)
        return
    if action.operation == "mouse_scroll":
        inputs = []
        if action.x_ratio is not None or action.y_ratio is not None:
            if action.x_ratio is None or action.y_ratio is None:
                raise ValueError("Windows mouse scroll target requires both normalized coordinates")
            left = user32.GetSystemMetrics(_SM_XVIRTUALSCREEN)
            top = user32.GetSystemMetrics(_SM_YVIRTUALSCREEN)
            width = user32.GetSystemMetrics(_SM_CXVIRTUALSCREEN)
            height = user32.GetSystemMetrics(_SM_CYVIRTUALSCREEN)
            if width <= 0 or height <= 0:
                raise RuntimeError("Windows returned an invalid virtual desktop size")
            desktop_x = left + action.x_ratio * max(width - 1, 0)
            desktop_y = top + action.y_ratio * max(height - 1, 0)
            absolute_x = round((desktop_x - left) * 65535 / max(width - 1, 1))
            absolute_y = round((desktop_y - top) * 65535 / max(height - 1, 1))
            inputs.append(_mouse_input(absolute_x, absolute_y))
        if action.delta_y:
            # Windows uses positive wheel data for scrolling up; PCOS stores
            # positive screen deltas as down, matching browser/OpenAdapt Y.
            inputs.append(_INPUT(type=_INPUT_MOUSE, mi=_MOUSEINPUT(
                dx=0, dy=0, mouseData=round(-action.delta_y * _WHEEL_DELTA / 120) & 0xFFFFFFFF,
                dwFlags=_MOUSEEVENTF_WHEEL, time=0, dwExtraInfo=0)))
        if action.delta_x:
            inputs.append(_INPUT(type=_INPUT_MOUSE, mi=_MOUSEINPUT(
                dx=0, dy=0, mouseData=round(action.delta_x * _WHEEL_DELTA / 120) & 0xFFFFFFFF,
                dwFlags=_MOUSEEVENTF_HWHEEL, time=0, dwExtraInfo=0)))
        _send(user32, inputs)
        return
    if action.operation == "keyboard_type":
        inputs: list[_INPUT] = []
        for unit in _unicode_units(action.text):
            inputs.extend([_key_input(scan=unit, flags=_KEYEVENTF_UNICODE),
                           _key_input(scan=unit, flags=_KEYEVENTF_UNICODE | _KEYEVENTF_KEYUP)])
        _send(user32, inputs)
        return
    if action.operation in {"key_press", "hotkey"}:
        keys = [action.key] if action.operation == "key_press" else action.keys
        assert keys is not None
        virtual_keys = [_virtual_key(key) for key in keys]
        inputs = ([_key_input(vk=key) for key in virtual_keys]
                  + [_key_input(vk=key, flags=_KEYEVENTF_KEYUP) for key in reversed(virtual_keys)])
        _send(user32, inputs)
        return
    raise ValueError(f"Windows input adapter does not support {action.operation}")


def capture_windows_screenshot() -> bytes:
    """Capture the virtual desktop to PNG bytes without writing a user-visible file."""
    try:
        import mss
        import mss.tools
    except ImportError as error:
        raise RuntimeError("Windows screenshot support requires mss") from error
    with mss.mss() as capture:
        image = capture.grab(capture.monitors[0])
        return mss.tools.to_png(image.rgb, image.size)
