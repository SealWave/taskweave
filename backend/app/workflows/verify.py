"""Postcondition checks read browser state separately from action returns."""

from app.workflows.browser_adapter import semantic_locator
from app.workflows.schema import Verification


def verify_browser_state(page, check: Verification, *,
                         before_scroll_position: tuple[float, float] | None = None) -> dict:
    if check.operation == "url_matches":
        actual = page.url
        return {"passed": actual == check.expected, "operation": check.operation,
                "expected": check.expected, "actual": actual}
    if check.operation == "text_visible":
        passed = page.get_by_text(check.expected, exact=True).is_visible()
        return {"passed": passed, "operation": check.operation,
                "expected": check.expected}
    if check.operation == "element_visible":
        passed = semantic_locator(page, check.expected).is_visible()
        return {"passed": passed, "operation": check.operation,
                "expected": check.expected}
    if check.operation == "input_value_matches":
        actual = semantic_locator(page, check.locator).input_value()
        return {"passed": actual == check.expected, "operation": check.operation,
                "expected": check.expected, "actual": actual}
    if check.operation == "scroll_position_changed":
        if before_scroll_position is None:
            return {"passed": False, "operation": check.operation,
                    "expected": check.expected, "reason": "before_position_missing"}
        actual = (semantic_locator(page, check.locator).evaluate(
            "element => [element.scrollLeft, element.scrollTop]") if check.locator else
            page.evaluate("() => [window.scrollX, window.scrollY]"))
        dx = float(actual[0]) - before_scroll_position[0]
        dy = float(actual[1]) - before_scroll_position[1]
        passed = {"down": dy > 0, "up": dy < 0,
                  "right": dx > 0, "left": dx < 0}[check.expected]
        return {"passed": passed, "operation": check.operation,
                "expected": check.expected, "delta_x": dx, "delta_y": dy}
    raise ValueError("Unknown verification operation")
