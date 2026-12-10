"""
SubtaskGrouper — groups PipelineSteps into PipelineSubtasks using heuristic rules.

No LLM. Purely rule-based segmentation on step metadata.
"""
from app.models.pipeline import PipelineStep, PipelineSubtask

# App categories — switching between categories triggers a subtask boundary
APP_CATEGORIES: dict[str, list[str]] = {
    "browser":  ["Chrome", "Firefox", "Safari", "Edge", "Chromium", "Brave"],
    "editor":   ["Visual Studio Code", "Cursor", "PyCharm", "Vim", "Neovim", "Sublime"],
    "terminal": ["Terminal", "iTerm", "Alacritty", "Warp", "Konsole", "Gnome-terminal"],
    "comms":    ["Slack", "Discord", "Teams", "Telegram", "Signal", "WhatsApp"],
    "docs":     ["Notion", "Obsidian", "Google Docs", "Word", "LibreOffice"],
    "design":   ["Figma", "Photoshop", "GIMP", "Canva", "Inkscape"],
    "social":   ["LinkedIn", "Twitter", "Instagram", "Facebook"],
    "ai":       ["LM Studio", "ChatGPT", "Claude", "Gemini", "Ollama"],
}

# Within-segment subtask break thresholds
INTRA_SUBTASK_PAUSE_SECONDS = 30.0


def _get_app_category(window_title: str) -> str:
    """Return the category for a window title, or 'other'."""
    for category, apps in APP_CATEGORIES.items():
        for app in apps:
            if app.lower() in window_title.lower():
                return category
    return "other"


def _is_form_submit(step: PipelineStep) -> bool:
    """Heuristic: Enter key in a form or click on something that looks like a submit."""
    if step.action_type == "type" and step.value and "\n" in step.value:
        return True
    target_lower = (step.target or "").lower()
    submit_keywords = ["submit", "send", "post", "publish", "save", "login", "sign in"]
    if step.action_type == "click" and any(k in target_lower for k in submit_keywords):
        return True
    return False


def group_into_subtasks(steps: list[PipelineStep]) -> list[PipelineSubtask]:
    """
    Split steps into subtasks based on:
    1. App category switch (major context change)
    2. Pause > INTRA_SUBTASK_PAUSE_SECONDS between steps
    3. Form submission (end of a sub-goal)
    """
    if not steps:
        return []

    subtasks: list[PipelineSubtask] = []
    current_steps: list[PipelineStep] = [steps[0]]
    current_category = _get_app_category(steps[0].target)

    for i in range(1, len(steps)):
        prev = steps[i - 1]
        curr = steps[i]

        new_category = _get_app_category(curr.target)
        time_gap = curr.timestamp - prev.timestamp if prev.timestamp and curr.timestamp else 0
        boundary = False

        # Category switch
        if new_category != current_category and new_category != "other":
            boundary = True

        # Pause within same context
        elif time_gap > INTRA_SUBTASK_PAUSE_SECONDS:
            boundary = True

        # Form submit ends current subtask
        elif _is_form_submit(prev):
            boundary = True

        if boundary and current_steps:
            subtask = _make_subtask(current_steps)
            subtasks.append(subtask)
            current_steps = [curr]
            current_category = new_category
        else:
            current_steps.append(curr)

    # Flush remaining steps
    if current_steps:
        subtask = _make_subtask(current_steps)
        subtasks.append(subtask)

    return subtasks


def _make_subtask(steps: list[PipelineStep]) -> PipelineSubtask:
    """Create a PipelineSubtask from a list of steps."""
    if not steps:
        return PipelineSubtask()

    duration = 0.0
    if len(steps) >= 2:
        duration = steps[-1].timestamp - steps[0].timestamp

    # Infer dominant app/context from most common window title
    window_counts: dict[str, int] = {}
    for s in steps:
        base = s.target.split(" @ ")[0].strip()
        if base:
            window_counts[base] = window_counts.get(base, 0) + 1
    dominant_window = max(window_counts, key=window_counts.get) if window_counts else ""

    # Detect whether web agent might be needed
    requires_web = any(
        cat in _get_app_category(s.target)
        for s in steps
        for cat in ["browser", "social"]
    )

    # Detect if LLM needed (typing into an AI tool)
    requires_llm = any(
        _get_app_category(s.target) == "ai" for s in steps
    )

    return PipelineSubtask(
        name=f"Actions in: {dominant_window[:50]}" if dominant_window else "Unknown context",
        description="",  # filled in by IntentInferenceEngine
        steps=steps,
        estimated_duration_s=duration,
        is_deterministic=not requires_llm,
        requires_llm=requires_llm,
        requires_web_agent=requires_web,
    )
