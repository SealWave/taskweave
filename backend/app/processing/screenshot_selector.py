"""
Smart screenshot selection based on event significance.

Only selects screenshots for major events (clicks, form submissions, etc.)
to reduce LLM costs and improve processing speed.
"""
from typing import Optional


def is_major_event(event: dict, prev_event: Optional[dict]) -> tuple[bool, str]:
    """
    Determine if an event is significant enough to warrant a screenshot.
    
    Args:
        event: Current event
        prev_event: Previous event (for context)
    
    Returns:
        Tuple of (is_major, reason)
    """
    action = event.get("action_name", "").lower()
    key_name = str(event.get("key_name", "")).lower()
    
    # 1. Mouse clicks are always major events
    if event.get("mouse_button"):
        if "press" in action or "click" in action:
            button = event.get("mouse_button")
            if button == "right":
                return (True, "right_click")
            elif button == "middle":
                return (True, "middle_click")
            else:
                return (True, "left_click")
    
    # 2. Double-click detection
    if prev_event and event.get("mouse_button"):
        if event.get("mouse_button") == prev_event.get("mouse_button"):
            time_diff = event["timestamp"] - prev_event["timestamp"]
            # Double-click is typically < 500ms
            if 0.1 < time_diff < 0.5:
                return (True, "double_click")
    
    # 3. Enter/Return key (form submission, command execution)
    if "enter" in key_name or "return" in key_name:
        return (True, "enter_key")
    
    # 4. Tab key (form field navigation)
    if "tab" in key_name:
        return (True, "tab_navigation")
    
    # 5. Escape key (cancel, close dialog)
    if "esc" in key_name or "escape" in key_name:
        return (True, "escape_key")
    
    # 6. Function keys (F1-F12 - shortcuts, special actions)
    if key_name.startswith("key.f") and len(key_name) <= 6:
        return (True, "function_key")
    
    # 7. Backspace/Delete after typing (error correction is interesting)
    if "backspace" in key_name or "delete" in key_name:
        # Only if there was recent typing
        if prev_event and prev_event.get("key_char"):
            time_diff = event["timestamp"] - prev_event["timestamp"]
            if time_diff < 2.0:
                return (True, "text_deletion")
    
    # 8. Window/application change
    if prev_event:
        prev_window = prev_event.get("window_title", "")
        curr_window = event.get("window_title", "")
        if prev_window and curr_window and prev_window != curr_window:
            return (True, "window_change")
    
    # 9. First typing after mouse movement (clicked into a field)
    if prev_event:
        prev_mouse_moved = "move" in prev_event.get("action_name", "")
        curr_typing = event.get("key_char") is not None
        if prev_mouse_moved and curr_typing:
            # Check if significant mouse movement (not just small jitter)
            if prev_event.get("mouse_x") and event.get("mouse_x"):
                dx = abs(event.get("mouse_x", 0) - prev_event.get("mouse_x", 0))
                dy = abs(event.get("mouse_y", 0) - prev_event.get("mouse_y", 0))
                if dx > 50 or dy > 50:  # Significant movement
                    return (True, "click_then_type")
    
    # 10. Ctrl/Cmd/Alt key press (keyboard shortcuts)
    modifier_keys = ["ctrl", "control", "cmd", "command", "alt", "option", "shift"]
    if any(mod in key_name for mod in modifier_keys):
        # Only if next event is another key (actual shortcut)
        return (True, "keyboard_shortcut")
    
    return (False, "")


def find_screenshot_at_timestamp(
    screenshots: list[dict],
    timestamp: float,
    tolerance: float = 1.0
) -> Optional[dict]:
    """
    Find screenshot closest to target timestamp within tolerance.
    
    Args:
        screenshots: List of screenshot dicts with 'timestamp' key
        timestamp: Target timestamp
        tolerance: Maximum time difference allowed (seconds)
    
    Returns:
        Screenshot dict or None if none within tolerance
    """
    if not screenshots:
        return None
    
    best = None
    best_diff = float('inf')
    
    for screenshot in screenshots:
        ss_timestamp = screenshot.get("timestamp")
        if ss_timestamp is None:
            continue
        
        diff = abs(ss_timestamp - timestamp)
        if diff < tolerance and diff < best_diff:
            best = screenshot
            best_diff = diff
    
    return best


def select_major_event_screenshots(
    events: list[dict],
    screenshots: list[dict],
    max_screenshots: int = 10
) -> list[dict]:
    """
    Select screenshots corresponding to major events only.
    
    Args:
        events: All captured events
        screenshots: All captured screenshots
        max_screenshots: Maximum screenshots to return
    
    Returns:
        List of selected screenshots with metadata:
        {
            "screenshot": <screenshot dict>,
            "event": <associated event>,
            "event_index": <index in events list>,
            "significance": <reason string>,
            "priority_score": <int>
        }
    """
    if not screenshots:
        print("  No screenshots available for selection")
        return []
    
    selected = []
    prev_event = None
    
    for i, event in enumerate(events):
        # Check if this is a major event
        is_major, reason = is_major_event(event, prev_event)
        
        if is_major:
            # Find closest screenshot
            screenshot = find_screenshot_at_timestamp(
                screenshots,
                event["timestamp"],
                tolerance=1.5  # Allow up to 1.5 seconds difference
            )
            
            if screenshot:
                # Calculate priority score
                priority_score = _calculate_priority_score(event, reason)
                
                selected.append({
                    "screenshot": screenshot,
                    "event": event,
                    "event_index": i,
                    "significance": reason,
                    "priority_score": priority_score,
                })
        
        prev_event = event
    
    # If we have too many, prioritize
    if len(selected) > max_screenshots:
        selected = _prioritize_screenshots(selected, max_screenshots)
    
    # Sort by event order for coherent narrative
    selected.sort(key=lambda x: x["event_index"])
    
    return selected


def _calculate_priority_score(event: dict, reason: str) -> int:
    """
    Calculate priority score for an event.
    
    Higher scores = more important events.
    """
    score = 0
    
    # Base scores by event type
    priority_map = {
        "right_click": 10,
        "double_click": 9,
        "enter_key": 8,
        "window_change": 8,
        "left_click": 7,
        "click_then_type": 7,
        "middle_click": 6,
        "function_key": 6,
        "keyboard_shortcut": 5,
        "tab_navigation": 4,
        "escape_key": 4,
        "text_deletion": 3,
    }
    
    score = priority_map.get(reason, 1)
    
    # Bonus: clicks in specific UI regions (heuristic)
    mouse_y = event.get("mouse_y", 0)
    if mouse_y < 100:  # Top of screen (menu bar, toolbar)
        score += 2
    
    # Bonus: window title contains important keywords
    window_title = event.get("window_title", "").lower()
    important_keywords = ["settings", "preferences", "dialog", "confirm", "save", "open"]
    if any(keyword in window_title for keyword in important_keywords):
        score += 1
    
    return score


def _prioritize_screenshots(screenshots: list[dict], max_count: int) -> list[dict]:
    """
    Further prioritize screenshots if we still have too many.
    
    Args:
        screenshots: List of screenshot selection dicts
        max_count: Maximum to keep
    
    Returns:
        Top max_count screenshots by priority
    """
    # Sort by priority score (descending)
    sorted_screenshots = sorted(
        screenshots,
        key=lambda x: x["priority_score"],
        reverse=True
    )
    
    # Take top N
    return sorted_screenshots[:max_count]


def get_screenshot_selection_summary(selected: list[dict]) -> dict:
    """
    Generate summary statistics for screenshot selection.
    
    Args:
        selected: List of selected screenshots
    
    Returns:
        Summary dict with counts by significance type
    """
    summary = {
        "total_selected": len(selected),
        "by_significance": {},
        "avg_priority": 0.0,
    }
    
    if not selected:
        return summary
    
    # Count by significance type
    for item in selected:
        sig = item["significance"]
        summary["by_significance"][sig] = summary["by_significance"].get(sig, 0) + 1
    
    # Calculate average priority
    total_priority = sum(item["priority_score"] for item in selected)
    summary["avg_priority"] = total_priority / len(selected)
    
    return summary


def print_selection_summary(
    total_screenshots: int,
    total_events: int,
    selected: list[dict]
):
    """Print a human-readable summary of screenshot selection."""
    summary = get_screenshot_selection_summary(selected)
    
    print(f"\n{'='*70}")
    print("Screenshot Selection Summary")
    print(f"{'='*70}")
    print(f"  Total Events:           {total_events}")
    print(f"  Total Screenshots:      {total_screenshots}")
    print(f"  Selected Screenshots:   {summary['total_selected']}")
    
    if total_screenshots > 0:
        reduction = (1 - summary['total_selected'] / total_screenshots) * 100
        print(f"  Reduction:              {reduction:.1f}%")
    
    if summary['by_significance']:
        print(f"\n  Breakdown by Type:")
        for sig_type, count in sorted(
            summary['by_significance'].items(),
            key=lambda x: x[1],
            reverse=True
        ):
            print(f"    - {sig_type:20s}: {count}")
    
    if summary['total_selected'] > 0:
        print(f"\n  Average Priority:       {summary['avg_priority']:.1f}")
    
    print(f"{'='*70}\n")


if __name__ == "__main__":
    # Demo/test
    print("Screenshot Selector Demo\n")
    
    # Create fake events
    events = [
        {"timestamp": 1.0, "action_name": "move", "mouse_x": 100, "mouse_y": 100},
        {"timestamp": 2.0, "action_name": "press", "mouse_button": "left", "mouse_x": 200, "mouse_y": 150},
        {"timestamp": 2.5, "action_name": "press", "key_char": "h"},
        {"timestamp": 2.6, "action_name": "press", "key_char": "i"},
        {"timestamp": 3.0, "action_name": "press", "key_name": "Key.enter"},
        {"timestamp": 4.0, "action_name": "press", "mouse_button": "right", "mouse_x": 300, "mouse_y": 200},
        {"timestamp": 5.0, "action_name": "move", "mouse_x": 400, "mouse_y": 250, "window_title": "New Window"},
    ]
    
    # Create fake screenshots
    screenshots = [
        {"timestamp": 1.5, "png_data": b"fake1"},
        {"timestamp": 2.1, "png_data": b"fake2"},
        {"timestamp": 3.0, "png_data": b"fake3"},
        {"timestamp": 4.1, "png_data": b"fake4"},
        {"timestamp": 5.0, "png_data": b"fake5"},
    ]
    
    # Select
    selected = select_major_event_screenshots(events, screenshots, max_screenshots=10)
    
    # Print summary
    print_selection_summary(len(screenshots), len(events), selected)
    
    # Print details
    print("Selected Screenshots:")
    for item in selected:
        print(f"  - Event {item['event_index']}: {item['significance']} "
              f"(priority: {item['priority_score']})")
