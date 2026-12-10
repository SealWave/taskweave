"""One-action KDE/XDG Remote Desktop portal adapter.

The portal, rather than a synthetic ``uinput`` mouse, owns the coordinate
system. Each invocation asks KDE for a short-lived keyboard/pointer session,
performs exactly one already-authorized action, then closes the session.
"""

import asyncio
import secrets
from dataclasses import dataclass
from typing import Any

from dbus_next import Message, MessageType, Variant
from dbus_next.aio import MessageBus

from app.desktop.contracts import DesktopAction


_PORTAL_BUS = "org.freedesktop.portal.Desktop"
_PORTAL_PATH = "/org/freedesktop/portal/desktop"
_REQUEST_INTERFACE = "org.freedesktop.portal.Request"
_SESSION_INTERFACE = "org.freedesktop.portal.Session"
_REMOTE_INTERFACE = "org.freedesktop.portal.RemoteDesktop"
_SCREENCAST_INTERFACE = "org.freedesktop.portal.ScreenCast"
_KEYBOARD = 1
_POINTER = 2
_BUTTON_CODES = {"left": 0x110, "right": 0x111, "middle": 0x112}
_KEYSYMS = {
    "backspace": 0xFF08, "tab": 0xFF09, "enter": 0xFF0D, "return": 0xFF0D,
    "escape": 0xFF1B, "esc": 0xFF1B, "delete": 0xFFFF, "insert": 0xFF63,
    "home": 0xFF50, "end": 0xFF57, "pageup": 0xFF55, "pagedown": 0xFF56,
    "left": 0xFF51, "up": 0xFF52, "right": 0xFF53, "down": 0xFF54,
    "shift": 0xFFE1, "ctrl": 0xFFE3, "control": 0xFFE3, "alt": 0xFFE9,
    "super": 0xFFEB, "meta": 0xFFEB,
}
_KEYSYMS.update({f"f{number}": 0xFFBD + number for number in range(1, 13)})


class RemoteDesktopPortalError(RuntimeError):
    """The desktop portal declined or could not establish a control session."""


def _token(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(12)}"


def _unwrap(value: Any) -> Any:
    if isinstance(value, Variant):
        return _unwrap(value.value)
    if isinstance(value, dict):
        return {key: _unwrap(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(_unwrap(item) for item in value)
    return value


@dataclass(frozen=True)
class RemoteDesktopGrant:
    """The only portal data needed to issue a bounded pointer operation."""

    session_handle: str
    stream_id: int | None
    devices: int
    logical_width: int | None = None
    logical_height: int | None = None

    @classmethod
    def from_start_response(cls, session_handle: str, response_code: int,
                            results: dict[str, Any], *, required_devices: int = _POINTER,
                            requires_stream: bool = True) -> "RemoteDesktopGrant":
        if response_code != 0:
            raise PermissionError("KDE Remote Desktop permission was not approved")
        decoded = _unwrap(results)
        devices = decoded.get("devices")
        if not isinstance(devices, int) or devices & required_devices != required_devices:
            raise PermissionError("KDE did not grant the requested input device")
        streams = decoded.get("streams")
        if not requires_stream:
            return cls(session_handle=session_handle, stream_id=None, devices=devices)
        if not isinstance(streams, (list, tuple)) or not streams:
            raise RemoteDesktopPortalError("KDE did not provide a screen stream for pointer coordinates")
        stream = streams[0]
        if not isinstance(stream, (list, tuple)) or not stream or not isinstance(stream[0], int):
            raise RemoteDesktopPortalError("KDE returned an invalid screen stream")
        properties = stream[1] if len(stream) > 1 else {}
        logical_size = properties.get("logical_size") or properties.get("size") if isinstance(properties, dict) else None
        if (not isinstance(logical_size, (list, tuple)) or len(logical_size) != 2
                or any(not isinstance(value, int) or isinstance(value, bool) or value <= 0
                       for value in logical_size)):
            raise RemoteDesktopPortalError("KDE did not provide valid logical screen dimensions")
        return cls(session_handle=session_handle, stream_id=stream[0], devices=devices,
                   logical_width=logical_size[0], logical_height=logical_size[1])


def _keysym(key: str) -> int:
    """Map a validated PCOS key name or one Unicode character to an X11 keysym."""
    normalized = key.lower().replace("-", "_")
    if normalized in _KEYSYMS:
        return _KEYSYMS[normalized]
    if len(key) != 1:
        raise ValueError(f"Unsupported desktop key: {key}")
    codepoint = ord(key)
    # ASCII keysyms are their codepoint. X11 Unicode keysyms carry this prefix.
    return codepoint if codepoint <= 0xFF else 0x01000000 | codepoint


async def _wait_for_response(bus: MessageBus, request_handle: str,
                             response_future: asyncio.Future[tuple[int, dict]],
                             timeout_seconds: float) -> tuple[int, dict]:
    """Wait for the portal's one-shot Request::Response signal."""
    try:
        return await asyncio.wait_for(response_future, timeout_seconds)
    except TimeoutError as error:
        raise RemoteDesktopPortalError("Timed out waiting for KDE portal permission") from error


async def _portal_request(bus: MessageBus, invoke, timeout_seconds: float = 60,
                          stage: str = "request") -> tuple[int, dict]:
    """Subscribe before invoking so an immediate portal reply cannot be lost."""
    loop = asyncio.get_running_loop()
    response_future: asyncio.Future[tuple[int, dict]] = loop.create_future()
    early: dict[str, tuple[int, dict]] = {}

    request_handle: str | None = None

    def receive(message):
        if (message.message_type == MessageType.SIGNAL and message.interface == _REQUEST_INTERFACE
                and message.member == "Response" and message.path and len(message.body) == 2):
            code, results = message.body
            decoded = _unwrap(results)
            if isinstance(code, int) and isinstance(decoded, dict):
                early[message.path] = (code, decoded)
                if request_handle is not None and message.path == request_handle and not response_future.done():
                    response_future.set_result((code, decoded))

    bus.add_message_handler(receive)
    request_handle = await invoke()
    if request_handle in early:
        return early[request_handle]
    # A handler registered before the call may receive the signal after `handle`
    # is known. Add a small task that resolves the future in that case.
    async def resolve_early():
        while not response_future.done():
            if request_handle in early:
                response_future.set_result(early[request_handle])
                return
            await asyncio.sleep(0)
    resolver = asyncio.create_task(resolve_early())
    try:
        return await _wait_for_response(bus, request_handle, response_future, timeout_seconds)
    except RemoteDesktopPortalError as error:
        if str(error).startswith("Timed out waiting for KDE portal permission"):
            raise RemoteDesktopPortalError(
                f"Timed out waiting for KDE's {stage} approval response") from error
        raise
    finally:
        resolver.cancel()


async def _close_session(bus: MessageBus, session_handle: str) -> None:
    try:
        await _call(bus, session_handle, _SESSION_INTERFACE, "Close")
    except Exception:
        # The portal may already have closed a rejected or expired session.
        pass


async def _call(bus: MessageBus, path: str, interface: str, member: str,
                signature: str = "", body: list[Any] | None = None) -> list[Any]:
    """Call only the portal method PCOS needs, without parsing all KDE XML.

    KDE's portal object currently advertises an unrelated property name that is
    invalid under dbus-next's strict introspection parser. Raw typed calls avoid
    that fragile global introspection step while retaining D-Bus signatures.
    """
    reply = await bus.call(Message(destination=_PORTAL_BUS, path=path, interface=interface,
                                   member=member, signature=signature, body=body or []))
    if reply.message_type == MessageType.ERROR:
        detail = reply.body[0] if reply.body and isinstance(reply.body[0], str) else reply.error_name
        raise RemoteDesktopPortalError(f"KDE portal {member} failed: {detail}")
    return reply.body


async def _request_handle(bus: MessageBus, path: str, interface: str, member: str,
                          signature: str, body: list[Any]) -> str:
    response = await _call(bus, path, interface, member, signature, body)
    if len(response) != 1 or not isinstance(response[0], str) or not response[0].startswith("/"):
        raise RemoteDesktopPortalError(f"KDE portal {member} returned an invalid request handle")
    return response[0]


async def execute_remote_desktop_action(action: DesktopAction, timeout_seconds: float = 60,
                                        cancel_check=None) -> None:
    """Use an ephemeral, user-consented portal session for one typed input action."""
    pointer_action = action.operation in {"mouse_move", "mouse_click", "mouse_drag", "mouse_scroll"}
    pointer_position_action = (action.operation in {"mouse_move", "mouse_click", "mouse_drag"}
                               or (action.operation == "mouse_scroll" and action.x_ratio is not None))
    keyboard_action = action.operation in {"keyboard_type", "key_press", "hotkey"}
    if not pointer_action and not keyboard_action:
        raise ValueError("Remote Desktop portal only handles typed input actions")
    requested_devices = _POINTER if pointer_action else _KEYBOARD
    bus = await MessageBus().connect()
    session_handle: str | None = None
    try:
        create_options = {
            "handle_token": Variant("s", _token("pcos_create")),
            "session_handle_token": Variant("s", _token("pcos_session")),
        }
        code, results = await _portal_request(
            bus, lambda: _request_handle(bus, _PORTAL_PATH, _REMOTE_INTERFACE, "CreateSession",
                                          "a{sv}", [create_options]), timeout_seconds, "Remote Desktop session")
        if code != 0:
            raise PermissionError("KDE did not create a Remote Desktop session")
        session_handle = _unwrap(results).get("session_handle")
        if not isinstance(session_handle, str) or not session_handle.startswith("/"):
            raise RemoteDesktopPortalError("KDE returned an invalid Remote Desktop session")

        device_options = {"types": Variant("u", requested_devices)}
        code, _ = await _portal_request(
            bus, lambda: _request_handle(bus, _PORTAL_PATH, _REMOTE_INTERFACE, "SelectDevices",
                                          "oa{sv}", [session_handle, device_options]), timeout_seconds,
            "keyboard or pointer permission")
        if code != 0:
            raise PermissionError("KDE did not approve the requested input device")

        if pointer_position_action:
            source_options = {
                "types": Variant("u", 1),  # monitor
                "multiple": Variant("b", False),
                "cursor_mode": Variant("u", 2),  # embedded cursor
            }
            code, _ = await _portal_request(
                bus, lambda: _request_handle(bus, _PORTAL_PATH, _SCREENCAST_INTERFACE, "SelectSources",
                                              "oa{sv}", [session_handle, source_options]), timeout_seconds,
                "screen source selection")
            if code != 0:
                raise PermissionError("KDE did not approve a screen source for pointer coordinates")

        code, results = await _portal_request(
            bus, lambda: _request_handle(bus, _PORTAL_PATH, _REMOTE_INTERFACE, "Start",
                                          "osa{sv}", [session_handle, "", {}]), timeout_seconds,
            "Remote Desktop start")
        grant = RemoteDesktopGrant.from_start_response(
            session_handle, code, results, required_devices=requested_devices, requires_stream=pointer_position_action)
        if pointer_position_action:
            if grant.stream_id is None:
                raise RemoteDesktopPortalError("KDE did not provide coordinates for pointer control")
            if action.x_ratio is None or action.y_ratio is None:
                raise ValueError("Normalized pointer actions require x_ratio and y_ratio")
            if action.operation == "mouse_drag" and cancel_check is not None and cancel_check():
                return
            await _call(bus, _PORTAL_PATH, _REMOTE_INTERFACE, "NotifyPointerMotionAbsolute", "oa{sv}udd",
                        [grant.session_handle, {}, grant.stream_id,
                         action.x_ratio * max(grant.logical_width - 1, 0),
                         action.y_ratio * max(grant.logical_height - 1, 0)])
        if action.operation == "mouse_click":
            button = _BUTTON_CODES[action.button]
            await _call(bus, _PORTAL_PATH, _REMOTE_INTERFACE, "NotifyPointerButton", "oa{sv}iu",
                        [grant.session_handle, {}, button, 1])
            await _call(bus, _PORTAL_PATH, _REMOTE_INTERFACE, "NotifyPointerButton", "oa{sv}iu",
                        [grant.session_handle, {}, button, 0])
        elif action.operation == "mouse_drag":
            button = _BUTTON_CODES[action.button]
            release_needed = True
            current_x, current_y = action.x_ratio, action.y_ratio
            try:
                await _call(bus, _PORTAL_PATH, _REMOTE_INTERFACE, "NotifyPointerButton", "oa{sv}iu",
                            [grant.session_handle, {}, button, 1])
                segments = 30
                duration = (action.duration_ms or 250) / 1000
                for index in range(1, segments + 1):
                    if cancel_check is not None and cancel_check():
                        break
                    fraction = index / segments
                    current_x = action.x_ratio + (action.end_x_ratio - action.x_ratio) * fraction
                    current_y = action.y_ratio + (action.end_y_ratio - action.y_ratio) * fraction
                    await _call(bus, _PORTAL_PATH, _REMOTE_INTERFACE, "NotifyPointerMotionAbsolute", "oa{sv}udd",
                                [grant.session_handle, {}, grant.stream_id,
                                 current_x * max(grant.logical_width - 1, 0),
                                 current_y * max(grant.logical_height - 1, 0)])
                    if index < segments:
                        await asyncio.sleep(duration / segments)
            finally:
                if release_needed:
                    await _call(bus, _PORTAL_PATH, _REMOTE_INTERFACE, "NotifyPointerButton", "oa{sv}iu",
                                [grant.session_handle, {}, button, 0])
        elif action.operation == "mouse_scroll":
            await _call(bus, _PORTAL_PATH, _REMOTE_INTERFACE, "NotifyPointerAxis", "oa{sv}dd",
                        [grant.session_handle, {"finish": Variant("b", True)},
                         float(action.delta_x or 0), float(action.delta_y or 0)])
        elif keyboard_action:
            keys = list(action.text) if action.operation == "keyboard_type" else ([action.key] if action.operation == "key_press" else action.keys)
            assert keys is not None
            keysyms = [_keysym(key) for key in keys]
            for keysym in keysyms:
                await _call(bus, _PORTAL_PATH, _REMOTE_INTERFACE, "NotifyKeyboardKeysym", "oa{sv}iu",
                            [grant.session_handle, {}, keysym, 1])
            for keysym in reversed(keysyms):
                await _call(bus, _PORTAL_PATH, _REMOTE_INTERFACE, "NotifyKeyboardKeysym", "oa{sv}iu",
                            [grant.session_handle, {}, keysym, 0])
    finally:
        if session_handle is not None:
            await _close_session(bus, session_handle)
        bus.disconnect()


def execute_portal_desktop_action(action: DesktopAction, cancel_check=None) -> None:
    """Synchronous broker adapter; the portal work owns its short async loop."""
    asyncio.run(execute_remote_desktop_action(action, cancel_check=cancel_check))


def execute_portal_pointer_action(action: DesktopAction, cancel_check=None) -> None:
    """Compatibility wrapper for callers limited to pointer operations."""
    if action.operation not in {"mouse_move", "mouse_click", "mouse_drag", "mouse_scroll"}:
        raise ValueError("Portal pointer adapter only handles pointer actions")
    execute_portal_desktop_action(action, cancel_check=cancel_check)
