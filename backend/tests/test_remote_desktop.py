import pytest


@pytest.mark.asyncio
async def test_portal_request_waits_on_the_handle_returned_by_the_portal(monkeypatch):
    """A portal response must be associated with the actual request path.

    This guards the live NameError caused by referring to an obsolete local
    variable after the raw D-Bus request helper was refactored.
    """
    from app.desktop import remote_desktop

    class FakeBus:
        def add_message_handler(self, handler):
            self.handler = handler

    observed = {}

    async def fake_wait(bus, request_handle, response_future, timeout_seconds):
        observed["handle"] = request_handle
        observed["timeout"] = timeout_seconds
        response_future.set_result((0, {}))
        return await response_future

    monkeypatch.setattr(remote_desktop, "_wait_for_response", fake_wait)
    result = await remote_desktop._portal_request(FakeBus(), lambda: _request_path(), timeout_seconds=7)

    assert result == (0, {})
    assert observed == {"handle": "/org/freedesktop/portal/desktop/request/test", "timeout": 7}


@pytest.mark.asyncio
async def test_portal_timeout_names_the_stage_waiting_for_owner_response(monkeypatch):
    from app.desktop import remote_desktop

    class FakeBus:
        def add_message_handler(self, handler):
            self.handler = handler

    async def fake_wait(_bus, _request_handle, _response_future, _timeout):
        raise remote_desktop.RemoteDesktopPortalError(
            "Timed out waiting for KDE portal permission")

    monkeypatch.setattr(remote_desktop, "_wait_for_response", fake_wait)
    with pytest.raises(remote_desktop.RemoteDesktopPortalError,
                       match="Remote Desktop start approval response"):
        await remote_desktop._portal_request(
            FakeBus(), lambda: _request_path(), timeout_seconds=0.01,
            stage="Remote Desktop start")


@pytest.mark.asyncio
async def test_mouse_scroll_uses_consent_mediated_pointer_axis_without_screen_stream(monkeypatch):
    from app.desktop import remote_desktop
    from app.desktop.contracts import DesktopAction

    calls = []
    responses = iter([
        (0, {"session_handle": "/session"}),
        (0, {}),
        (0, {"devices": remote_desktop._POINTER}),
    ])

    class FakeBus:
        def disconnect(self):
            calls.append(("disconnect",))

    async def fake_connect(self):
        return FakeBus()

    async def fake_request(_bus, _start, _timeout, _stage=None):
        return next(responses)

    async def fake_call(_bus, _path, interface, member, signature="", body=None):
        calls.append((interface, member, signature, body))
        return []

    async def fake_close(_bus, session_handle):
        calls.append(("close", session_handle))

    monkeypatch.setattr(remote_desktop.MessageBus, "connect", fake_connect)
    monkeypatch.setattr(remote_desktop, "_portal_request", fake_request)
    monkeypatch.setattr(remote_desktop, "_call", fake_call)
    monkeypatch.setattr(remote_desktop, "_close_session", fake_close)

    await remote_desktop.execute_remote_desktop_action(
        DesktopAction(operation="mouse_scroll", delta_x=-80, delta_y=240))

    axis = next(call for call in calls if len(call) > 1 and call[1] == "NotifyPointerAxis")
    assert axis[2] == "oa{sv}dd"
    assert axis[3][0] == "/session"
    assert axis[3][1]["finish"].value is True
    assert axis[3][2:] == [-80.0, 240.0]
    assert ("close", "/session") in calls


@pytest.mark.asyncio
async def test_normalized_pointer_and_scroll_targets_use_portal_logical_coordinates(monkeypatch):
    from app.desktop import remote_desktop
    from app.desktop.contracts import DesktopAction

    calls = []
    responses = iter([
        (0, {"session_handle": "/session-move"}), (0, {}), (0, {}),
        (0, {"devices": remote_desktop._POINTER,
             "streams": [(42, {"logical_size": (1920, 1080)})]}),
        (0, {"session_handle": "/session-scroll"}), (0, {}), (0, {}),
        (0, {"devices": remote_desktop._POINTER,
             "streams": [(43, {"logical_size": (1280, 720)})]}),
    ])

    class FakeBus:
        def disconnect(self):
            calls.append(("disconnect",))

    async def fake_connect(self):
        return FakeBus()

    async def fake_request(_bus, _start, _timeout, _stage=None):
        return next(responses)

    async def fake_call(_bus, _path, interface, member, signature="", body=None):
        calls.append((interface, member, signature, body))
        return []

    async def fake_close(_bus, session_handle):
        calls.append(("close", session_handle))

    monkeypatch.setattr(remote_desktop.MessageBus, "connect", fake_connect)
    monkeypatch.setattr(remote_desktop, "_portal_request", fake_request)
    monkeypatch.setattr(remote_desktop, "_call", fake_call)
    monkeypatch.setattr(remote_desktop, "_close_session", fake_close)

    await remote_desktop.execute_remote_desktop_action(
        DesktopAction(operation="mouse_move", x_ratio=0.5, y_ratio=0.25))
    await remote_desktop.execute_remote_desktop_action(
        DesktopAction(operation="mouse_scroll", x_ratio=0.25, y_ratio=0.75, delta_y=120))

    motion_calls = [call for call in calls if len(call) > 1 and call[1] == "NotifyPointerMotionAbsolute"]
    assert motion_calls[0][3][2:] == [42, 0.5 * 1919, 0.25 * 1079]
    assert motion_calls[1][3][2:] == [43, 0.25 * 1279, 0.75 * 719]
    assert any(call[1] == "NotifyPointerAxis" for call in calls if len(call) > 1)


@pytest.mark.asyncio
async def test_portal_drag_moves_between_points_and_releases_button(monkeypatch):
    from app.desktop import remote_desktop
    from app.desktop.contracts import DesktopAction

    calls = []
    responses = iter([
        (0, {"session_handle": "/session-drag"}), (0, {}), (0, {}),
        (0, {"devices": remote_desktop._POINTER,
             "streams": [(55, {"logical_size": (1000, 500)})]}),
    ])

    class FakeBus:
        def disconnect(self):
            calls.append(("disconnect",))

    async def fake_connect(self): return FakeBus()
    async def fake_request(_bus, _start, _timeout, _stage=None): return next(responses)
    async def fake_call(_bus, _path, _interface, member, _signature="", body=None):
        calls.append((member, body))
        return []
    async def fake_close(_bus, session_handle): calls.append(("close", session_handle))
    async def no_sleep(_seconds): pass

    monkeypatch.setattr(remote_desktop.MessageBus, "connect", fake_connect)
    monkeypatch.setattr(remote_desktop, "_portal_request", fake_request)
    monkeypatch.setattr(remote_desktop, "_call", fake_call)
    monkeypatch.setattr(remote_desktop, "_close_session", fake_close)
    monkeypatch.setattr(remote_desktop.asyncio, "sleep", no_sleep)

    await remote_desktop.execute_remote_desktop_action(DesktopAction(
        operation="mouse_drag", x_ratio=0.1, y_ratio=0.2,
        end_x_ratio=0.9, end_y_ratio=0.8, button="left", duration_ms=12,
    ))

    button_events = [item[1][2:] for item in calls
                     if len(item) == 2 and item[0] == "NotifyPointerButton"]
    motion_events = [item[1][2:] for item in calls
                     if len(item) == 2 and item[0] == "NotifyPointerMotionAbsolute"]
    assert button_events == [[remote_desktop._BUTTON_CODES["left"], 1],
                             [remote_desktop._BUTTON_CODES["left"], 0]]
    assert len(motion_events) == 31  # initial point plus thirty held-button path points
    assert motion_events[0] == [55, 0.1 * 999, 0.2 * 499]
    assert motion_events[-1] == [55, 0.9 * 999, 0.8 * 499]


@pytest.mark.asyncio
async def test_portal_drag_releases_button_after_motion_error(monkeypatch):
    from app.desktop import remote_desktop
    from app.desktop.contracts import DesktopAction

    calls = []
    responses = iter([
        (0, {"session_handle": "/session-drag-error"}), (0, {}), (0, {}),
        (0, {"devices": remote_desktop._POINTER,
             "streams": [(56, {"logical_size": (100, 100)})]}),
    ])
    class FakeBus:
        def disconnect(self): pass
    async def fake_connect(self): return FakeBus()
    async def fake_request(_bus, _start, _timeout, _stage=None): return next(responses)
    async def fake_call(_bus, _path, _interface, member, _signature="", body=None):
        calls.append((member, body))
        if member == "NotifyPointerMotionAbsolute" and len(calls) > 4:
            raise RuntimeError("simulated pointer failure")
        return []
    async def fake_close(_bus, _session_handle): pass
    async def no_sleep(_seconds): pass
    monkeypatch.setattr(remote_desktop.MessageBus, "connect", fake_connect)
    monkeypatch.setattr(remote_desktop, "_portal_request", fake_request)
    monkeypatch.setattr(remote_desktop, "_call", fake_call)
    monkeypatch.setattr(remote_desktop, "_close_session", fake_close)
    monkeypatch.setattr(remote_desktop.asyncio, "sleep", no_sleep)

    with pytest.raises(RuntimeError, match="simulated pointer failure"):
        await remote_desktop.execute_remote_desktop_action(DesktopAction(
            operation="mouse_drag", x_ratio=0.1, y_ratio=0.2,
            end_x_ratio=0.9, end_y_ratio=0.8, button="left", duration_ms=12,
        ))
    assert calls[-1][0] == "NotifyPointerButton"
    assert calls[-1][1][3] == 0


async def _request_path() -> str:
    return "/org/freedesktop/portal/desktop/request/test"


def test_remote_desktop_start_response_requires_pointer_and_stream():
    from app.desktop.remote_desktop import RemoteDesktopGrant

    grant = RemoteDesktopGrant.from_start_response(
        "/org/freedesktop/portal/desktop/session/test", 0,
        {"devices": 3, "streams": [(42, {"size": (1920, 1080)})]},
    )

    assert grant.stream_id == 42
    assert grant.devices == 3
    assert (grant.logical_width, grant.logical_height) == (1920, 1080)


def test_remote_desktop_keyboard_session_does_not_require_a_screen_stream():
    from app.desktop.remote_desktop import RemoteDesktopGrant

    grant = RemoteDesktopGrant.from_start_response("/session", 0, {"devices": 1},
                                                   required_devices=1, requires_stream=False)

    assert grant.devices == 1
    assert grant.stream_id is None


@pytest.mark.parametrize(("key", "keysym"), [("a", 0x61), ("é", 0xE9), ("☃", 0x01002603),
                                                ("enter", 0xFF0D), ("ctrl", 0xFFE3)])
def test_remote_desktop_keysyms_are_typed_and_bounded(key, keysym):
    from app.desktop.remote_desktop import _keysym

    assert _keysym(key) == keysym


def test_remote_desktop_rejects_unknown_named_key():
    from app.desktop.remote_desktop import _keysym

    with pytest.raises(ValueError, match="Unsupported"):
        _keysym("totally_unknown_key")


@pytest.mark.parametrize("response_code,results,error", [
    (1, {"devices": 2, "streams": [(1, {})]}, PermissionError),
    (0, {"devices": 1, "streams": [(1, {})]}, PermissionError),
    (0, {"devices": 2, "streams": []}, RuntimeError),
])
def test_remote_desktop_start_response_fails_closed(response_code, results, error):
    from app.desktop.remote_desktop import RemoteDesktopGrant

    with pytest.raises(error):
        RemoteDesktopGrant.from_start_response("/session", response_code, results)
