"""Consent-mediated KDE/XDG screenshot portal adapter.

The response parser is deliberately separate from portal transport so it can be
tested without contacting the desktop portal or causing a consent prompt.
"""

from pathlib import Path
from urllib.parse import unquote, urlparse
from dbus_next import Variant
from dbus_next.aio import MessageBus

from app.desktop.remote_desktop import _portal_request, _request_handle


_PORTAL_PATH = "/org/freedesktop/portal/desktop"
_SCREENSHOT_INTERFACE = "org.freedesktop.portal.Screenshot"


def screenshot_uri_from_portal_response(response_code: int, results: dict) -> Path:
    """Return a local screenshot path only for an approved portal response."""
    if response_code != 0:
        raise PermissionError("Desktop portal screenshot request was not approved")
    uri = results.get("uri")
    if not isinstance(uri, str):
        raise ValueError("Desktop portal screenshot response has no URI")
    parsed = urlparse(uri)
    if parsed.scheme != "file" or parsed.netloc not in {"", "localhost"}:
        raise ValueError("Desktop portal screenshot URI must be a local file URI")
    path = Path(unquote(parsed.path))
    if not path.is_absolute():
        raise ValueError("Desktop portal screenshot path must be absolute")
    return path


async def capture_portal_screenshot(timeout_seconds: float = 30) -> bytes:
    """Request a Screenshot portal capture after PCOS has authorized this read.

    ``interactive`` controls whether KDE offers screenshot customization; it is
    not the agent permission gate. PCOS performs that gate before calling the
    broker, so keep the portal request non-interactive to avoid opening a
    chooser for every baseline, checkpoint, and final screenshot. KDE's portal
    remains authoritative and any denied/cancelled response still fails closed.
    """
    bus = await MessageBus().connect()
    try:
        code, results = await _portal_request(
            bus,
            lambda: _request_handle(bus, _PORTAL_PATH, _SCREENSHOT_INTERFACE, "Screenshot", "sa{sv}",
                                    ["", {"interactive": Variant("b", False)}]),
            timeout_seconds,
        )
        image_path = screenshot_uri_from_portal_response(code, results)
        return image_path.read_bytes()
    finally:
        bus.disconnect()
