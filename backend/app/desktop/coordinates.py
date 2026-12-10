"""Pure coordinate transforms for capture-relative pointer actions."""

from dataclasses import dataclass
import math


@dataclass(frozen=True)
class Rectangle:
    left: float
    top: float
    width: float
    height: float

    def validate(self) -> "Rectangle":
        values = (self.left, self.top, self.width, self.height)
        if any(not isinstance(value, (int, float)) or isinstance(value, bool)
               or not math.isfinite(value) for value in values):
            raise ValueError("Window coordinates must be finite numbers")
        if self.width < 2 or self.height < 2:
            raise ValueError("Window and screen dimensions must be at least two pixels")
        return self


def capture_point_to_window_ratio(x: float, y: float, window: Rectangle) -> tuple[float, float]:
    """Convert a captured monitor pixel into a normalized point inside its window."""
    window.validate()
    if any(not isinstance(value, (int, float)) or isinstance(value, bool)
           or not math.isfinite(value) for value in (x, y)):
        raise ValueError("Captured pointer coordinates must be finite numbers")
    right, bottom = window.left + window.width, window.top + window.height
    if x < window.left or y < window.top or x >= right or y >= bottom:
        raise ValueError("Captured pointer point falls outside its recorded target window")
    return ((x - window.left) / (window.width - 1),
            (y - window.top) / (window.height - 1))


def window_ratio_to_screen_ratio(x_ratio: float, y_ratio: float,
                                 window: Rectangle, screen: Rectangle) -> tuple[float, float]:
    """Map a window-relative point to normalized virtual-screen coordinates."""
    window.validate()
    screen.validate()
    for value in (x_ratio, y_ratio):
        if (not isinstance(value, (int, float)) or isinstance(value, bool)
                or not math.isfinite(value) or value < 0 or value > 1):
            raise ValueError("Window-relative pointer ratios must be between zero and one")
    x = window.left + x_ratio * (window.width - 1)
    y = window.top + y_ratio * (window.height - 1)
    if (x < screen.left or y < screen.top
            or x > screen.left + screen.width - 1
            or y > screen.top + screen.height - 1):
        raise ValueError("Target window point falls outside the current virtual screen")
    return ((x - screen.left) / (screen.width - 1),
            (y - screen.top) / (screen.height - 1))
