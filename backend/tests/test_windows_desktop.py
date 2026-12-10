from app.desktop.contracts import DesktopAction
import pytest


def test_windows_unicode_typing_uses_utf16_units():
    from app.desktop.windows import _unicode_units

    assert _unicode_units("A😀") == [0x41, 0xD83D, 0xDE00]


def test_windows_virtual_key_mapping_is_bounded():
    from app.desktop.windows import _virtual_key

    assert _virtual_key("ctrl") == 0x11
    assert _virtual_key("F12") == 0x7B
    assert _virtual_key("a") == 0x41


def test_windows_input_normalizes_virtual_desktop_and_sends_click():
    import ctypes

    from app.desktop.windows import (
        _INPUT,
        _MOUSEEVENTF_ABSOLUTE,
        _MOUSEEVENTF_LEFTDOWN,
        _MOUSEEVENTF_LEFTUP,
        _MOUSEEVENTF_MOVE,
        _MOUSEEVENTF_VIRTUALDESK,
        execute_windows_input,
    )

    class FakeUser32:
        def __init__(self):
            self.inputs = []

        def GetSystemMetrics(self, index):
            return {76: -100, 77: 0, 78: 200, 79: 100}[index]

        def SendInput(self, count, pointer, size):
            inputs = ctypes.cast(pointer, ctypes.POINTER(_INPUT * count)).contents
            self.inputs.append([(item.mi.dx, item.mi.dy, item.mi.dwFlags) for item in inputs])
            return count

    user32 = FakeUser32()
    execute_windows_input(
        DesktopAction(operation="mouse_move", x_ratio=0.5, y_ratio=0.25),
        user32=user32,
    )
    execute_windows_input(
        DesktopAction(operation="mouse_click", x_ratio=0.5, y_ratio=0.25, button="left"),
        user32=user32,
    )

    assert user32.inputs == [[
        (32768, 16384, _MOUSEEVENTF_MOVE | _MOUSEEVENTF_ABSOLUTE | _MOUSEEVENTF_VIRTUALDESK),
    ], [
        (32768, 16384, _MOUSEEVENTF_MOVE | _MOUSEEVENTF_ABSOLUTE | _MOUSEEVENTF_VIRTUALDESK),
        (32768, 16384, _MOUSEEVENTF_LEFTDOWN),
        (32768, 16384, _MOUSEEVENTF_LEFTUP),
    ]]


def test_windows_drag_moves_while_button_is_held_then_releases(monkeypatch):
    import ctypes
    from app.desktop import windows

    class FakeUser32:
        def __init__(self):
            self.inputs = []
        def GetSystemMetrics(self, index):
            return {76: 0, 77: 0, 78: 101, 79: 101}[index]
        def SendInput(self, count, pointer, size):
            values = ctypes.cast(pointer, ctypes.POINTER(windows._INPUT * count)).contents
            self.inputs.extend([(item.mi.dx, item.mi.dy, item.mi.dwFlags) for item in values])
            return count

    monkeypatch.setattr(windows.time, "sleep", lambda _seconds: None)
    user32 = FakeUser32()
    windows.execute_windows_input(DesktopAction(
        operation="mouse_drag", x_ratio=0.1, y_ratio=0.2,
        end_x_ratio=0.9, end_y_ratio=0.8, button="left", duration_ms=10,
    ), user32)

    flags = [item[2] for item in user32.inputs]
    assert flags[1] == windows._MOUSEEVENTF_LEFTDOWN
    assert flags[-1] == windows._MOUSEEVENTF_LEFTUP
    assert len(user32.inputs) == 33
    assert user32.inputs[2][:2] != user32.inputs[-2][:2]


def test_windows_drag_releases_button_when_pointer_move_fails(monkeypatch):
    import ctypes
    from app.desktop import windows

    class FakeUser32:
        def __init__(self):
            self.calls = 0
            self.flags = []
        def GetSystemMetrics(self, index):
            return {76: 0, 77: 0, 78: 100, 79: 100}[index]
        def SendInput(self, count, pointer, size):
            self.calls += 1
            values = ctypes.cast(pointer, ctypes.POINTER(windows._INPUT * count)).contents
            self.flags.extend(item.mi.dwFlags for item in values)
            if self.calls == 4:
                return 0
            return count

    monkeypatch.setattr(windows.time, "sleep", lambda _seconds: None)
    user32 = FakeUser32()
    with pytest.raises(OSError, match="SendInput failed"):
        windows.execute_windows_input(DesktopAction(
            operation="mouse_drag", x_ratio=0.1, y_ratio=0.2,
            end_x_ratio=0.9, end_y_ratio=0.8, button="right", duration_ms=10,
        ), user32)
    assert user32.flags[-1] == windows._MOUSEEVENTF_RIGHTUP


def test_windows_drag_releases_button_when_cancelled(monkeypatch):
    import ctypes
    from app.desktop import windows

    class FakeUser32:
        def __init__(self): self.flags = []
        def GetSystemMetrics(self, index):
            return {76: 0, 77: 0, 78: 100, 79: 100}[index]
        def SendInput(self, count, pointer, size):
            values = ctypes.cast(pointer, ctypes.POINTER(windows._INPUT * count)).contents
            self.flags.extend(item.mi.dwFlags for item in values)
            return count

    checks = iter([False, True])
    monkeypatch.setattr(windows.time, "sleep", lambda _seconds: None)
    user32 = FakeUser32()
    windows.execute_windows_input(DesktopAction(
        operation="mouse_drag", x_ratio=0.1, y_ratio=0.2,
        end_x_ratio=0.9, end_y_ratio=0.8, button="middle", duration_ms=3000,
    ), user32, cancel_check=lambda: next(checks))
    assert user32.flags.count(windows._MOUSEEVENTF_MOVE | windows._MOUSEEVENTF_ABSOLUTE
                              | windows._MOUSEEVENTF_VIRTUALDESK) == 2
    assert user32.flags[-1] == windows._MOUSEEVENTF_MIDDLEUP


def test_windows_mouse_scroll_maps_vertical_and_horizontal_axes():
    import ctypes
    from app.desktop.windows import (_INPUT, _MOUSEEVENTF_HWHEEL, _MOUSEEVENTF_WHEEL,
                                     execute_windows_input)

    class FakeUser32:
        def __init__(self):
            self.inputs = []
        def SendInput(self, count, pointer, size):
            values = ctypes.cast(pointer, ctypes.POINTER(_INPUT * count)).contents
            self.inputs.append([(item.mi.mouseData, item.mi.dwFlags) for item in values])
            return count

    user32 = FakeUser32()
    execute_windows_input(DesktopAction(operation="mouse_scroll", delta_x=120, delta_y=240), user32)
    execute_windows_input(DesktopAction(operation="mouse_scroll", delta_y=-120), user32)

    assert user32.inputs == [[(0xFFFFFF10, _MOUSEEVENTF_WHEEL),
                              (120, _MOUSEEVENTF_HWHEEL)],
                             [(120, _MOUSEEVENTF_WHEEL)]]


def test_windows_mouse_scroll_moves_to_its_normalized_target_first():
    import ctypes
    from app.desktop.windows import (_INPUT, _MOUSEEVENTF_MOVE, _MOUSEEVENTF_ABSOLUTE,
                                     _MOUSEEVENTF_VIRTUALDESK, _MOUSEEVENTF_WHEEL,
                                     execute_windows_input)

    class FakeUser32:
        def __init__(self):
            self.inputs = []
        def GetSystemMetrics(self, index):
            return {76: -100, 77: 0, 78: 200, 79: 100}[index]
        def SendInput(self, count, pointer, size):
            values = ctypes.cast(pointer, ctypes.POINTER(_INPUT * count)).contents
            self.inputs.append([(item.mi.dx, item.mi.dy, item.mi.mouseData, item.mi.dwFlags)
                                for item in values])
            return count

    user32 = FakeUser32()
    execute_windows_input(DesktopAction(operation="mouse_scroll", x_ratio=0.5, y_ratio=0.25,
                                        delta_y=120), user32)
    assert user32.inputs == [[
        (32768, 16384, 0, _MOUSEEVENTF_MOVE | _MOUSEEVENTF_ABSOLUTE | _MOUSEEVENTF_VIRTUALDESK),
        (0, 0, 0xFFFFFF88, _MOUSEEVENTF_WHEEL),
    ]]


def test_broker_selects_windows_adapters_without_changing_grant_checks():
    from app.desktop.broker import DesktopBroker

    broker = DesktopBroker(system=lambda: "Windows")

    assert broker._input_executor.__name__ == "execute_windows_input"
    assert broker._screenshotter.__name__ == "capture_windows_screenshot"
