import json
import pytest

from app.desktop.coordinates import (
    Rectangle, capture_point_to_window_ratio, window_ratio_to_screen_ratio,
)


def test_capture_point_is_normalized_inside_recorded_window():
    point = capture_point_to_window_ratio(
        420, 320, Rectangle(left=320, top=120, width=400, height=400),
    )
    assert point == pytest.approx((100 / 399, 200 / 399))


def test_capture_point_outside_recorded_window_is_rejected():
    with pytest.raises(ValueError, match="falls outside"):
        capture_point_to_window_ratio(900, 900, Rectangle(320, 120, 400, 400))


def test_window_relative_point_maps_to_current_screen_after_window_moves_and_resizes():
    point = window_ratio_to_screen_ratio(
        0.5, 0.25,
        Rectangle(left=320, top=100, width=800, height=600),
        Rectangle(left=0, top=0, width=1920, height=1080),
    )
    assert point == pytest.approx((719.5 / 1919, 249.75 / 1079))


def test_point_outside_current_screen_is_rejected():
    with pytest.raises(ValueError, match="outside the current virtual screen"):
        window_ratio_to_screen_ratio(
            0.5, 0.5,
            Rectangle(left=1900, top=100, width=200, height=200),
            Rectangle(left=0, top=0, width=1920, height=1080),
        )


def test_broker_resolves_window_relative_click_only_for_active_exact_target(monkeypatch):
    from app.desktop import kde_window
    from app.desktop.broker import DesktopBroker
    from app.desktop.contracts import DesktopAction
    from app.desktop.kde_window import ActiveWindowGeometry

    monkeypatch.setattr(kde_window, "require_active_target_window", lambda title: (
        ActiveWindowGeometry(
            title=title,
            window=Rectangle(left=400, top=120, width=600, height=400),
            screen=Rectangle(left=0, top=0, width=1920, height=1080),
            screen_count=1,
        )
    ))
    action = DesktopAction(operation="mouse_click", coordinate_space="window_normalized",
                           x_ratio=0.5, y_ratio=0.5, button="left")
    mapped = DesktopBroker(system=lambda: "Linux")._runtime_coordinate_action(action, "Target")

    assert mapped.coordinate_space == "screen_normalized"
    assert mapped.x_ratio == pytest.approx(699.5 / 1919)
    assert mapped.y_ratio == pytest.approx(319.5 / 1079)


def test_kde_geometry_query_uses_temporary_dbus_reply_channel(monkeypatch):
    from app.desktop import kde_window
    from app.desktop.kde_window import query_active_window_geometry

    payload = {"active": True, "title": "Task board", "window_id": "kwin-test-id",
               "left": 320, "top": 40,
               "width": 1280, "height": 900, "screen_left": 0, "screen_top": 0,
               "screen_width": 1920, "screen_height": 1080, "screen_count": 1}
    calls = []

    def probe(marker, plugin, service):
        calls.append((marker, plugin, service))
        script = kde_window._kwin_script(
            marker, service, "/org/openadapt/pcos/WindowProbe", "org.openadapt.pcos.WindowProbe")
        assert "workspace.activeWindow" in script
        assert "frameGeometry" in script
        assert "callDBus(" in script
        assert "journalctl" not in script
        return kde_window._decode_geometry_payload(marker, marker, json.dumps(payload))

    geometry = query_active_window_geometry(probe=probe)

    assert geometry.title == "Task board"
    assert geometry.window_id == "kwin-test-id"
    assert geometry.window == Rectangle(320, 40, 1280, 900)
    assert geometry.screen == Rectangle(0, 0, 1920, 1080)
    assert calls[0][0].startswith("PCOS_WINDOW_")
    assert calls[0][1].startswith("pcos_window_")
    assert calls[0][2].startswith("org.openadapt.PCOS.WindowProbe.probe_")


def test_kde_target_lookup_requires_exact_active_title():
    from app.desktop.kde_window import (
        ActiveWindowGeometry, require_active_target_window,
    )

    active = ActiveWindowGeometry(
        "Game", Rectangle(0, 0, 100, 100), Rectangle(0, 0, 1920, 1080), 1, "game-id",
    )
    with pytest.raises(RuntimeError, match="not active"):
        require_active_target_window("Task board", query=lambda: active)
