import pytest

from app.record_worker import _cached_kde_window_reader, _window_event_from_kde
from app.desktop.coordinates import Rectangle
from app.desktop.kde_window import ActiveWindowGeometry


def _geometry(left=320, top=40, width=1280, height=900):
    return ActiveWindowGeometry(
        title="Firefox — Local Task Board",
        window=Rectangle(left, top, width, height),
        screen=Rectangle(0, 0, 1920, 1080),
        screen_count=1,
        window_id="kwin-window-uuid",
    )


def test_kde_bounds_are_converted_to_openadapt_window_event_shape():
    event = _window_event_from_kde(_geometry())

    assert event["title"] == "Firefox — Local Task Board"
    assert (event["left"], event["top"], event["width"], event["height"]) == (320, 40, 1280, 900)
    assert event["window_id"] == "kwin-window-uuid"
    assert event["state"]["meta"]["window_id"] == "kwin-window-uuid"


def test_kde_window_reader_reuses_fresh_bounds_without_mutable_cache_leaks():
    calls = []
    reader = _cached_kde_window_reader(lambda: (calls.append(True) or _geometry()))

    first = reader()
    first["state"]["title"] = "tampered"
    second = reader()

    assert len(calls) == 1
    assert second["title"] == "Firefox — Local Task Board"
    assert second["state"]["title"] == "Firefox — Local Task Board"


def test_kde_window_reader_fails_closed_when_geometry_is_unavailable():
    reader = _cached_kde_window_reader(lambda: (_ for _ in ()).throw(RuntimeError("no geometry")))

    assert reader() == {}


def test_fractional_window_geometry_is_rejected_instead_of_rounded():
    fractional = _geometry(left=320.5)

    with pytest.raises(ValueError, match="fractional"):
        _window_event_from_kde(fractional)
