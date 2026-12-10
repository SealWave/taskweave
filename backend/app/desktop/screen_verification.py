"""Fail-closed visual verification for desktop scroll steps."""

from io import BytesIO

from PIL import Image, ImageChops, ImageStat


def verify_screen_text(screenshot_png: bytes, expectation) -> dict:
    """Match an owner-selected complete visible line using bounded local OCR."""
    import shutil
    import subprocess
    result = {"passed": False, "operation": "screen_text_present"}
    geometry = verify_screen_geometry(screenshot_png, expectation.expected_width,
                                     expectation.expected_height)
    if not geometry["passed"]:
        return {**result, "reason": "screen_geometry_changed"}
    if (len(screenshot_png) > 8 * 1024 * 1024
            or expectation.expected_width * expectation.expected_height > 16_000_000):
        return {**result, "reason": "screenshot_too_large"}
    executable = shutil.which("tesseract")
    if not executable:
        return {**result, "reason": "local_text_recognition_unavailable"}
    try:
        response = subprocess.run([executable, "stdin", "stdout", "--psm", "11"],
                                  input=screenshot_png, capture_output=True, timeout=5, check=True)
        lines = response.stdout.decode("utf-8", errors="replace").splitlines()
    except (OSError, subprocess.SubprocessError):
        return {**result, "reason": "local_text_recognition_failed"}
    normalize = lambda text: " ".join(text.split()).casefold()
    expected = normalize(expectation.expected_text)
    passed = bool(expected) and any(normalize(line) == expected for line in lines)
    # Do not persist unrelated desktop text or the screenshot in the audit log.
    return {**result, "passed": passed,
            "reason": None if passed else "expected_result_text_not_found"}


def verify_screen_text_absent(screenshot_png: bytes, expectation) -> dict:
    """Require that the final success line is absent from the pre-action screen."""
    present = verify_screen_text(screenshot_png, expectation)
    if present.get("reason") in {"screen_geometry_changed", "screenshot_too_large",
                                  "local_text_recognition_unavailable",
                                  "local_text_recognition_failed"}:
        return {**present, "operation": "screen_text_absent", "passed": False}
    absent = present.get("passed") is False
    return {"passed": absent, "operation": "screen_text_absent",
            "reason": None if absent else "expected_result_already_visible"}


def verify_screen_geometry(screenshot_png: bytes, expected_width: int, expected_height: int) -> dict:
    """Check that the approved screenshot matches the capture's recorded coordinate frame."""
    try:
        with Image.open(BytesIO(screenshot_png)) as image:
            actual_width, actual_height = image.size
    except Exception:
        return {"passed": False, "operation": "screen_geometry_matches",
                "reason": "invalid_screenshot"}
    passed = (actual_width, actual_height) == (expected_width, expected_height)
    return {
        "passed": passed,
        "operation": "screen_geometry_matches",
        "expected_width": expected_width,
        "expected_height": expected_height,
        "actual_width": actual_width,
        "actual_height": actual_height,
        "reason": None if passed else "screen_geometry_changed",
    }


def verify_screen_changed(before_png: bytes, after_png: bytes) -> dict:
    """Require a visible screen change after a keyboard action; this is not semantic success."""
    try:
        with Image.open(BytesIO(before_png)) as image:
            before = image.convert("L")
        with Image.open(BytesIO(after_png)) as image:
            after = image.convert("L")
    except Exception:
        return {"passed": False, "operation": "screen_changed", "reason": "invalid_screenshot"}
    if before.size != after.size or before.width < 48 or before.height < 48:
        return {"passed": False, "operation": "screen_changed",
                "reason": "incompatible_screenshots"}

    before.thumbnail((320, 240), Image.Resampling.BILINEAR)
    after.thumbnail((320, 240), Image.Resampling.BILINEAR)
    difference = ImageChops.difference(before, after)
    mean_difference = ImageStat.Stat(difference).mean[0]
    changed_pixels = sum(count for value, count in enumerate(difference.histogram()) if value >= 20)
    changed_ratio = changed_pixels / (difference.width * difference.height)
    passed = mean_difference >= 1.0 and changed_ratio >= 0.002
    return {"passed": passed, "operation": "screen_changed",
            "mean_difference": round(mean_difference, 2),
            "changed_pixel_ratio": round(changed_ratio, 5),
            "reason": None if passed else "visible_screen_change_not_established"}


def _difference(before: Image.Image, after: Image.Image, dx: int, dy: int) -> float:
    width, height = before.size
    before_x, after_x = max(0, -dx), max(0, dx)
    before_y, after_y = max(0, -dy), max(0, dy)
    overlap_width, overlap_height = width - abs(dx), height - abs(dy)
    if overlap_width <= 0 or overlap_height <= 0:
        return 255.0
    before_crop = before.crop((before_x, before_y, before_x + overlap_width,
                               before_y + overlap_height))
    after_crop = after.crop((after_x, after_y, after_x + overlap_width,
                             after_y + overlap_height))
    return ImageStat.Stat(ImageChops.difference(before_crop, after_crop)).mean[0]


def verify_screen_scroll(before_png: bytes, after_png: bytes, direction: str) -> dict:
    """Look for visible image translation in the direction implied by scrolling.

    Scrolling down moves page content upward in the captured frame. Only a
    strong translation match passes; unknown, blank, resized, or changing screens
    fail closed. Screenshots are decoded and discarded in memory.
    """
    if direction not in {"up", "down", "left", "right"}:
        raise ValueError("Scroll direction must be up, down, left, or right")
    try:
        with Image.open(BytesIO(before_png)) as image:
            before = image.convert("L")
        with Image.open(BytesIO(after_png)) as image:
            after = image.convert("L")
    except Exception:
        return {"passed": False, "operation": "screen_scrolled", "reason": "invalid_screenshot"}
    if before.size != after.size or before.width < 48 or before.height < 48:
        return {"passed": False, "operation": "screen_scrolled", "reason": "incompatible_screenshots"}

    before.thumbnail((320, 240), Image.Resampling.BILINEAR)
    after.thumbnail((320, 240), Image.Resampling.BILINEAR)
    width, height = before.size
    vertical = direction in {"up", "down"}
    expected_sign = 1 if direction in {"up", "left"} else -1
    max_shift = max(2, (height if vertical else width) // 3)
    unshifted = _difference(before, after, 0, 0)
    directional_scores = {1: (256.0, 0), -1: (256.0, 0)}
    perpendicular_range = range(-2, 3)
    for sign in (1, -1):
        for magnitude in range(2, max_shift + 1):
            primary = sign * magnitude
            for perpendicular in perpendicular_range:
                dx, dy = ((perpendicular, primary) if vertical else (primary, perpendicular))
                score = _difference(before, after, dx, dy)
                if score < directional_scores[sign][0]:
                    directional_scores[sign] = (score, primary)

    best_score, best_shift = directional_scores[expected_sign]
    opposite_score = directional_scores[-expected_sign][0]
    improvement = unshifted - best_score
    directional_margin = opposite_score - best_score
    passed = (best_shift != 0 and best_score <= 32 and improvement >= 8
              and directional_margin >= 5)
    return {
        "passed": passed,
        "operation": "screen_scrolled",
        "expected_direction": direction,
        "estimated_content_shift": best_shift,
        "unshifted_difference": round(unshifted, 2),
        "matched_difference": round(best_score, 2),
        "directional_margin": round(directional_margin, 2),
        "reason": None if passed else "directional_screen_shift_not_established",
    }
