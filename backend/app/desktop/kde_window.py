"""Read-only active-window geometry lookup for Linux/KDE Wayland."""

from __future__ import annotations

import asyncio
import json
import math
import queue
import secrets
import tempfile
import threading
from dataclasses import dataclass

from dbus_next import BusType, Message, MessageType
from dbus_next.aio import MessageBus
from dbus_next.constants import RequestNameReply
from dbus_next.service import ServiceInterface, method

from app.desktop.coordinates import Rectangle


@dataclass(frozen=True)
class ActiveWindowGeometry:
    title: str
    window: Rectangle
    screen: Rectangle
    screen_count: int
    window_id: str = ""


def _kwin_script(marker: str, service: str, path: str, interface: str) -> str:
    # The script reads only active-window metadata. It never focuses, resizes,
    # moves, or sends input to a window.
    return f'''\
var w = workspace.activeWindow;
var s = workspace.virtualScreenGeometry;
var result = {{active: false}};
if (w) {{
  var r = w.frameGeometry;
  result = {{
    active: w.active === true,
    title: w.caption || "",
    window_id: String(w.internalId),
    left: r.x, top: r.y, width: r.width, height: r.height,
    screen_left: s.x, screen_top: s.y,
    screen_width: s.width, screen_height: s.height,
    screen_count: workspace.screens.length
  }};
}}
callDBus({json.dumps(service)}, {json.dumps(path)}, {json.dumps(interface)},
         "Receive", {json.dumps(marker)}, JSON.stringify(result));
'''


def _decode_geometry_payload(token: str, received_token: str, payload: str) -> dict:
    if received_token != token or not isinstance(payload, str) or len(payload) > 4096:
        raise RuntimeError("KWin returned an invalid active-window geometry response")
    try:
        decoded = json.loads(payload)
    except json.JSONDecodeError as error:
        raise RuntimeError("KWin returned malformed active-window geometry") from error
    if not isinstance(decoded, dict):
        raise RuntimeError("KWin returned invalid active-window geometry")
    return decoded


async def _run_kwin_geometry_probe(marker: str, plugin: str, service: str) -> dict:
    """Receive a one-shot KWin result over a private, short-lived session-bus name."""
    path = "/org/openadapt/pcos/WindowProbe"
    interface = "org.openadapt.pcos.WindowProbe"
    loop = asyncio.get_running_loop()
    response: asyncio.Future[dict] = loop.create_future()

    class Reply(ServiceInterface):
        def __init__(self):
            super().__init__(interface)

        @method()
        def Receive(self, token: "s", payload: "s") -> "b":
            if response.done():
                return False
            try:
                response.set_result(_decode_geometry_payload(marker, token, payload))
            except RuntimeError as error:
                response.set_exception(error)
            return True

    bus = await MessageBus(bus_type=BusType.SESSION).connect()
    script_id: str | None = None
    try:
        name_reply = await bus.request_name(service)
        if name_reply != RequestNameReply.PRIMARY_OWNER:
            raise RuntimeError("PCOS could not reserve its private KDE geometry reply channel")
        bus.export(path, Reply())

        async def kwin_call(object_path: str, method_name: str,
                            signature: str = "", body: list | None = None):
            reply = await bus.call(Message(
                destination="org.kde.KWin", path=object_path,
                interface=("org.kde.kwin.Scripting" if object_path == "/Scripting"
                           else "org.kde.kwin.Script"),
                member=method_name, signature=signature, body=body or [],
            ))
            if reply.message_type == MessageType.ERROR:
                detail = reply.body[0] if reply.body and isinstance(reply.body[0], str) else reply.error_name
                raise RuntimeError(f"KWin {method_name} failed: {detail}")
            return reply.body

        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".js") as script:
            script.write(_kwin_script(marker, service, path, interface))
            script.flush()
            loaded = await asyncio.wait_for(kwin_call(
                "/Scripting", "loadScript", "ss", [script.name, plugin]), timeout=3)
            script_id_value = loaded[0] if len(loaded) == 1 else None
            if isinstance(script_id_value, bool) or not isinstance(script_id_value, int) or script_id_value < 0:
                raise RuntimeError("KWin refused the read-only window geometry script")
            script_id = str(script_id_value)
            await asyncio.wait_for(kwin_call(
                f"/Scripting/Script{script_id}", "run"), timeout=3)
            return await asyncio.wait_for(response, timeout=2)
    except asyncio.TimeoutError as error:
        raise RuntimeError("Timed out querying active KDE window geometry") from error
    finally:
        if script_id is not None and script_id.isdigit():
            try:
                await asyncio.wait_for(kwin_call(
                    "/Scripting", "unloadScript", "s", [plugin]), timeout=2)
            except (asyncio.TimeoutError, OSError, RuntimeError):
                pass
        bus.disconnect()


def _run_probe_in_thread(marker: str, plugin: str, service: str) -> dict:
    """Keep the synchronous desktop broker independent from any caller event loop."""
    result_queue: queue.Queue[tuple[bool, object]] = queue.Queue(maxsize=1)

    def worker():
        try:
            result_queue.put((True, asyncio.run(
                _run_kwin_geometry_probe(marker, plugin, service))))
        except Exception as error:
            result_queue.put((False, error))

    thread = threading.Thread(target=worker, name="pcos-kwin-window-query", daemon=True)
    thread.start()
    thread.join(timeout=12)
    if thread.is_alive():
        raise RuntimeError("Timed out querying active KDE window geometry")
    succeeded, result = result_queue.get_nowait()
    if not succeeded:
        if isinstance(result, RuntimeError):
            raise result
        if isinstance(result, OSError):
            raise RuntimeError("Could not connect to the KDE session bus") from result
        raise RuntimeError("KDE could not query active window geometry") from result
    return result


def query_active_window_geometry(*, probe=None) -> ActiveWindowGeometry:
    """Query the active KWin window through a short-lived, fixed JS script.

    This is metadata-only; it does not raise or activate windows. All executable
    arguments are fixed, and any missing/ambiguous result fails closed.
    """
    marker = "PCOS_WINDOW_" + secrets.token_hex(12)
    plugin = "pcos_window_" + secrets.token_hex(8)
    service = "org.openadapt.PCOS.WindowProbe.probe_" + secrets.token_hex(8)
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        data = (probe or _run_kwin_geometry_probe)(marker, plugin, service)
        if asyncio.iscoroutine(data):
            data = asyncio.run(data)
    else:
        data = (probe or _run_probe_in_thread)(marker, plugin, service)

    title = data.get("title")
    if data.get("active") is not True or not isinstance(title, str) or not title.strip():
        raise RuntimeError("There is no identifiable active KDE window")
    screen_count = data.get("screen_count")
    if isinstance(screen_count, bool) or not isinstance(screen_count, int) or screen_count != 1:
        raise RuntimeError("Pointer replay currently requires exactly one active display")
    window_id = data.get("window_id")
    if not isinstance(window_id, str) or not window_id.strip():
        raise RuntimeError("KWin returned no stable active-window identity")
    try:
        window = Rectangle(data["left"], data["top"], data["width"], data["height"]).validate()
        screen = Rectangle(data["screen_left"], data["screen_top"],
                           data["screen_width"], data["screen_height"]).validate()
    except (KeyError, TypeError, ValueError) as error:
        raise RuntimeError("KWin returned invalid window or screen bounds") from error
    if any(not math.isfinite(value) for value in
           (window.left, window.top, window.width, window.height,
            screen.left, screen.top, screen.width, screen.height)):
        raise RuntimeError("KWin returned non-finite window bounds")
    return ActiveWindowGeometry(title=title, window=window, screen=screen,
                                screen_count=screen_count, window_id=window_id)


def require_active_target_window(expected_title: str, query=query_active_window_geometry) -> ActiveWindowGeometry:
    """Require the requested window to be foreground without changing focus."""
    geometry = query()
    if geometry.title != expected_title:
        raise RuntimeError("The recorded target window is not active; bring it forward and retry")
    return geometry
