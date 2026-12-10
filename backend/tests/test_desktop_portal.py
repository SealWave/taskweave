import pytest


def test_portal_screenshot_response_requires_approved_local_file_uri():
    from app.desktop.portal import screenshot_uri_from_portal_response

    assert str(screenshot_uri_from_portal_response(0, {"uri": "file:///tmp/shot.png"})) == "/tmp/shot.png"
    with pytest.raises(PermissionError):
        screenshot_uri_from_portal_response(1, {"uri": "file:///tmp/shot.png"})
    with pytest.raises(ValueError, match="local file"):
        screenshot_uri_from_portal_response(0, {"uri": "https://example.com/shot.png"})
    with pytest.raises(ValueError, match="no URI"):
        screenshot_uri_from_portal_response(0, {})


@pytest.mark.asyncio
async def test_portal_screenshot_uses_noninteractive_request_after_app_consent(monkeypatch, tmp_path):
    from app.desktop import portal

    image = tmp_path / "approved-shot.png"
    image.write_bytes(b"PNG")

    class FakeBus:
        disconnected = False

        async def connect(self):
            return self

        def disconnect(self):
            self.disconnected = True

    bus = FakeBus()
    requested = {}

    async def fake_handle(received_bus, *args):
        requested["handle_args"] = args
        return "/org/freedesktop/portal/desktop/request/1_1/pcos_test"

    async def fake_request(received_bus, invoke, timeout_seconds):
        requested.update(bus=received_bus, timeout=timeout_seconds)
        await invoke()
        return 0, {"uri": image.as_uri()}

    monkeypatch.setattr(portal, "MessageBus", lambda: bus)
    monkeypatch.setattr(portal, "_request_handle", fake_handle)
    monkeypatch.setattr(portal, "_portal_request", fake_request)

    assert await portal.capture_portal_screenshot(timeout_seconds=7) == b"PNG"
    path, interface, member, signature, body = requested["handle_args"]
    assert path == "/org/freedesktop/portal/desktop"
    assert interface == "org.freedesktop.portal.Screenshot"
    assert member == "Screenshot"
    assert signature == "sa{sv}"
    assert body[0] == ""
    assert body[1]["interactive"].value is False
    assert requested["bus"] is bus
    assert requested["timeout"] == 7
    assert bus.disconnected is True
