from io import BytesIO

import pytest
from PIL import Image, ImageDraw


def _png(image):
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def _page():
    image = Image.new("RGB", (320, 240), "#f8f8f8")
    draw = ImageDraw.Draw(image)
    # Fixed header plus dense page content gives the matcher a real viewport
    # transition while preserving a stable region like a browser toolbar.
    draw.rectangle((0, 0, 319, 19), fill="#333333")
    for y in range(32, 240, 24):
        draw.rectangle((20, y, 280, y + 10), fill=(y % 255, (y * 3) % 255, (y * 7) % 255))
    return image


def test_screen_geometry_verifier_requires_exact_dimensions():
    from app.desktop.screen_verification import verify_screen_geometry

    image = _png(Image.new("RGB", (1920, 1080), "#123456"))

    assert verify_screen_geometry(image, 1920, 1080)["passed"] is True
    mismatch = verify_screen_geometry(image, 2880, 1800)
    assert mismatch["passed"] is False
    assert mismatch["reason"] == "screen_geometry_changed"
    assert verify_screen_geometry(b"bad png", 1920, 1080)["reason"] == "invalid_screenshot"


def test_screen_verifier_finds_down_scroll_content_translation():
    from app.desktop.screen_verification import verify_screen_scroll

    before = _page()
    after = Image.new("RGB", before.size, "#f8f8f8")
    after.paste(before.crop((0, 40, 320, 240)), (0, 20))
    after.paste(before.crop((0, 0, 320, 20)), (0, 0))

    evidence = verify_screen_scroll(_png(before), _png(after), "down")

    assert evidence["passed"] is True
    assert evidence["estimated_content_shift"] < 0
    assert evidence["operation"] == "screen_scrolled"


def test_screen_verifier_rejects_wrong_direction_and_unchanged_screen():
    from app.desktop.screen_verification import verify_screen_scroll

    before = _page()
    after = Image.new("RGB", before.size, "#f8f8f8")
    after.paste(before.crop((0, 40, 320, 240)), (0, 20))
    after.paste(before.crop((0, 0, 320, 20)), (0, 0))

    assert verify_screen_scroll(_png(before), _png(after), "up")["passed"] is False
    unchanged = verify_screen_scroll(_png(before), _png(before), "down")
    assert unchanged["passed"] is False
    assert unchanged["reason"] == "directional_screen_shift_not_established"


def test_screen_changed_verifier_passes_visible_change_and_rejects_no_change():
    from app.desktop.screen_verification import verify_screen_changed

    before = _page()
    after = before.copy()
    ImageDraw.Draw(after).rectangle((40, 80, 180, 112), fill="#e0e0e0")

    changed = verify_screen_changed(_png(before), _png(after))
    unchanged = verify_screen_changed(_png(before), _png(before))

    assert changed["passed"] is True
    assert changed["operation"] == "screen_changed"
    assert unchanged["passed"] is False
    assert unchanged["reason"] == "visible_screen_change_not_established"


def test_screen_changed_fails_closed_on_incompatible_screenshots():
    from app.desktop.screen_verification import verify_screen_changed

    result = verify_screen_changed(_png(Image.new("RGB", (320, 240))),
                                   _png(Image.new("RGB", (640, 480))))

    assert result["passed"] is False
    assert result["reason"] == "incompatible_screenshots"


@pytest.mark.parametrize("before,after", [(b"bad png", b"bad png"), (b"", b"")])
def test_screen_verifier_fails_closed_on_invalid_screenshots(before, after):
    from app.desktop.screen_verification import verify_screen_scroll

    result = verify_screen_scroll(before, after, "down")

    assert result["passed"] is False
    assert result["reason"] == "invalid_screenshot"
