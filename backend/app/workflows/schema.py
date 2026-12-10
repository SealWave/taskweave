"""Strict, non-executable workflow contract and publish-time graph checks."""

import ipaddress
import re
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.desktop.contracts import DesktopAction
from app.workflows.fixture_constants import LOCAL_TASK_BOARD_DOMAIN


_IDENTIFIER = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,63}\Z")
_DOMAIN = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+\Z")


class BrowserAction(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    operation: Literal["navigate", "click", "fill", "read", "scroll"]
    domain: str
    url: str | None = None
    locator: str | None = None
    value: str | None = None
    delta_x: float | None = Field(default=None, ge=-5000, le=5000)
    delta_y: float | None = Field(default=None, ge=-5000, le=5000)

    @model_validator(mode="after")
    def validate_target(self):
        if (not _DOMAIN.fullmatch(self.domain) or self.domain.endswith(".local") or
                (self.domain.endswith(".invalid") and self.domain != LOCAL_TASK_BOARD_DOMAIN)):
            raise ValueError("Browser domain must be an exact public hostname")
        try:
            ipaddress.ip_address(self.domain)
        except ValueError:
            pass
        else:
            raise ValueError("Browser domain cannot be an IP address")
        if self.url is not None:
            parsed = urlparse(self.url)
            if (parsed.scheme != "https" or parsed.hostname != self.domain or
                    parsed.username or parsed.password or not parsed.netloc):
                raise ValueError("Browser URL must be HTTPS on the exact declared domain")
        if self.operation == "navigate" and not self.url:
            raise ValueError("Navigate requires a URL")
        if self.operation == "navigate" and (self.value is not None or self.locator is not None):
            raise ValueError("Navigate accepts only a URL")
        if self.operation in {"click", "fill", "read"} and not self.locator:
            raise ValueError("Browser action requires a semantic locator")
        if self.operation == "fill" and self.value is None:
            raise ValueError("Fill requires a value")
        if self.operation == "scroll":
            if self.url is not None or self.value is not None:
                raise ValueError("Scroll cannot include a navigation URL or fill value")
            if self.delta_x is None and self.delta_y is None:
                raise ValueError("Scroll requires a horizontal or vertical delta")
            if self.delta_x == 0 and self.delta_y == 0:
                raise ValueError("Scroll deltas cannot both be zero")
        elif self.delta_x is not None or self.delta_y is not None:
            raise ValueError("Scroll deltas are only valid for a scroll action")
        elif self.operation in {"click", "read"} and (self.url is not None or self.value is not None):
            raise ValueError("Click and read actions cannot include a URL or fill value")
        elif self.operation == "fill" and self.url is not None:
            raise ValueError("Fill cannot include a navigation URL")
        return self


class Verification(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    operation: Literal["url_matches", "text_visible", "element_visible", "input_value_matches", "scroll_position_changed"]
    expected: str = Field(min_length=1, max_length=2048)
    locator: str | None = None

    @model_validator(mode="after")
    def validate_locator(self):
        if self.operation == "input_value_matches" and not self.locator:
            raise ValueError("Input value verification requires a locator")
        if self.operation == "scroll_position_changed" and self.expected not in {"up", "down", "left", "right"}:
            raise ValueError("Scroll verification expected direction must be up, down, left, or right")
        return self


class DesktopVerification(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    operation: Literal[
        "application_process_present", "screen_scrolled", "screen_geometry_matches", "screen_changed",
    ]
    application: Literal["firefox"] | None = None
    direction: Literal["up", "down", "left", "right"] | None = None
    before_screenshot_step_id: str | None = None
    after_screenshot_step_id: str | None = None
    screenshot_step_id: str | None = None
    expected_width: int | None = Field(default=None, ge=1, le=32768)
    expected_height: int | None = Field(default=None, ge=1, le=32768)

    @model_validator(mode="after")
    def validate_evidence_contract(self):
        if self.operation == "application_process_present":
            if self.application is None or any((self.direction, self.before_screenshot_step_id,
                                                 self.after_screenshot_step_id, self.screenshot_step_id,
                                                 self.expected_width, self.expected_height)):
                raise ValueError("Application verification requires only its application")
        elif self.operation == "screen_scrolled":
            if (self.application is not None or self.direction is None
                    or not self.before_screenshot_step_id or not self.after_screenshot_step_id
                    or self.before_screenshot_step_id == self.after_screenshot_step_id
                    or self.screenshot_step_id is not None or self.expected_width is not None
                    or self.expected_height is not None):
                raise ValueError("Screen scroll verification requires direction and two distinct screenshot steps")
        elif self.operation == "screen_changed":
            if (self.application is not None or self.direction is not None
                    or not self.before_screenshot_step_id or not self.after_screenshot_step_id
                    or self.before_screenshot_step_id == self.after_screenshot_step_id
                    or self.screenshot_step_id is not None or self.expected_width is not None
                    or self.expected_height is not None):
                raise ValueError("Screen change verification requires two distinct screenshot steps")
        elif (self.application is not None or self.direction is not None
              or self.before_screenshot_step_id is not None or self.after_screenshot_step_id is not None
              or not self.screenshot_step_id or self.expected_width is None or self.expected_height is None):
            raise ValueError("Screen geometry verification requires one screenshot and expected dimensions")
        return self


ValueType = Literal["string", "number", "boolean", "object", "array"]


class OutputSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    value_type: ValueType


class InputBinding(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    source_step_id: str
    output_key: str
    value_type: ValueType


class TargetWindowGeometry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal[1]
    coordinate_space: Literal["monitor_pixels"]
    title: str = Field(min_length=1, max_length=256)
    left: float = Field(ge=-32768, le=32768)
    top: float = Field(ge=-32768, le=32768)
    width: float = Field(gt=0, le=32768)
    height: float = Field(gt=0, le=32768)


class WorkflowStep(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str
    kind: Literal["browser_action", "desktop_action", "bot_call", "ai_call", "agent_call", "approval", "verification", "desktop_verification", "condition", "stop"]
    name: str = ""
    depends_on: list[str] = Field(default_factory=list)
    inputs: dict[str, InputBinding] = Field(default_factory=dict)
    outputs: dict[str, OutputSpec] = Field(default_factory=dict)
    timeout_seconds: int = Field(default=30, ge=1, le=300)
    max_retries: int = Field(default=0, ge=0, le=3)
    idempotent: bool = False
    approval_required: bool = False
    target_window_title: str | None = Field(default=None, min_length=1, max_length=256)
    target_window_geometry: TargetWindowGeometry | None = None
    verifier_step_id: str | None = None
    browser_action: BrowserAction | None = None
    desktop_action: DesktopAction | None = None
    verification: Verification | None = None
    desktop_verification: DesktopVerification | None = None
    prompt: str | None = None
    model_profile_id: str | None = None
    agent_id: str | None = None
    bot_id: str | None = None
    bot_revision_id: str | None = None

    @model_validator(mode="after")
    def validate_kind(self):
        if not _IDENTIFIER.fullmatch(self.id):
            raise ValueError("Step ID must be a short identifier")
        if self.target_window_title is not None or self.target_window_geometry is not None:
            if (self.kind != "desktop_action" or self.desktop_action is None
                    or self.desktop_action.operation not in {"mouse_move", "mouse_click", "mouse_drag", "mouse_scroll"}
                    or self.desktop_action.coordinate_space != "window_normalized"
                    or not self.target_window_title or not self.target_window_title.strip()
                    or self.target_window_geometry is None
                    or self.target_window_geometry.title != self.target_window_title
                    or any(ord(character) < 32 for character in self.target_window_title)):
                raise ValueError("Target window title is only valid for pointer desktop actions")
            if self.target_window_title.strip().casefold() in {"unknown window", "unknown", "n/a"}:
                raise ValueError("Pointer action requires a recorded target window identity")
        if (self.desktop_action is not None
                and self.desktop_action.coordinate_space == "window_normalized"
                and (self.target_window_title is None or self.target_window_geometry is None)):
            raise ValueError("Window-relative pointer actions require recorded target window bounds")
        if self.kind == "browser_action" and self.browser_action is None:
            raise ValueError("Browser action details are required")
        if self.kind == "desktop_action" and self.desktop_action is None:
            raise ValueError("Desktop action details are required")
        if self.kind == "verification" and self.verification is None:
            raise ValueError("Verification details are required")
        if self.kind == "desktop_verification" and self.desktop_verification is None:
            raise ValueError("Desktop verification details are required")
        if self.kind == "ai_call" and not self.prompt:
            raise ValueError("AI call requires a prompt")
        if self.kind == "agent_call" and not self.agent_id:
            raise ValueError("Agent call requires an agent ID")
        if self.kind == "bot_call" and (not self.bot_id or not self.bot_revision_id):
            raise ValueError("Bot call requires a bot ID and immutable bot revision ID")
        if self.max_retries and not self.idempotent:
            raise ValueError("Retries require an idempotent step")
        return self


class DesktopTextOutcome(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    baseline_screenshot_step_id: str
    screenshot_step_id: str
    expected_text: str = Field(min_length=1, max_length=200)
    expected_width: int = Field(ge=1, le=32768)
    expected_height: int = Field(ge=1, le=32768)


class WorkflowDocument(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal[1]
    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    provenance: dict[str, str] = Field(default_factory=dict)
    steps: list[WorkflowStep] = Field(default_factory=list)
    desktop_outcome: DesktopTextOutcome | None = None


def validate_graph(document: WorkflowDocument) -> None:
    """Reject incomplete or unsafe-to-publish graphs. Drafts may stay incomplete."""
    if not document.steps:
        raise ValueError("Workflow has no steps")
    ids = [step.id for step in document.steps]
    if len(ids) != len(set(ids)):
        raise ValueError("Workflow has duplicate step IDs")
    by_id = {step.id: step for step in document.steps}

    def depends_transitively(step_id: str, ancestor_id: str) -> bool:
        pending = list(by_id[step_id].depends_on)
        visited_steps: set[str] = set()
        while pending:
            current_id = pending.pop()
            if current_id == ancestor_id:
                return True
            if current_id not in visited_steps:
                visited_steps.add(current_id)
                pending.extend(by_id[current_id].depends_on)
        return False

    for step in document.steps:
        if (step.kind == "desktop_verification"
                and step.desktop_verification.operation == "screen_geometry_matches"):
            check = step.desktop_verification
            screenshot = by_id.get(check.screenshot_step_id)
            if (screenshot is None or screenshot.kind != "desktop_action"
                    or screenshot.desktop_action.operation != "take_screenshot"
                    or not depends_transitively(step.id, screenshot.id)):
                raise ValueError(f"Desktop geometry verifier {step.id} requires its approved screenshot")

    for step in document.steps:
        if len(step.depends_on) != len(set(step.depends_on)):
            raise ValueError(f"Step {step.id} has duplicate dependencies")
        for dep in step.depends_on:
            if dep not in by_id:
                raise ValueError(f"Step {step.id} has unknown dependency {dep}")
        for input_name, binding in step.inputs.items():
            source = by_id.get(binding.source_step_id)
            if source is None or binding.source_step_id not in step.depends_on:
                raise ValueError(f"Step {step.id} input {input_name} has an undeclared source dependency")
            output = source.outputs.get(binding.output_key)
            if output is None or output.value_type != binding.value_type:
                raise ValueError(f"Step {step.id} input {input_name} has a missing or mismatched output type")
        if step.kind == "browser_action":
            if not step.verifier_step_id:
                raise ValueError(f"Browser action {step.id} requires a verifier")
            verifier = by_id.get(step.verifier_step_id)
            if verifier is None or verifier.kind != "verification" or step.id not in verifier.depends_on:
                raise ValueError(f"Browser action {step.id} has an invalid verifier")
            if step.browser_action.operation in {"click", "fill"} and not step.approval_required:
                raise ValueError(f"Browser write {step.id} requires approval")
            verifier = by_id[step.verifier_step_id].verification
            if step.browser_action.operation == "scroll":
                if verifier is None or verifier.operation != "scroll_position_changed":
                    raise ValueError(f"Browser scroll {step.id} requires a scroll-position verifier")
                if step.browser_action.delta_y not in {None, 0}:
                    expected_direction = "down" if step.browser_action.delta_y > 0 else "up"
                else:
                    expected_direction = "right" if step.browser_action.delta_x > 0 else "left"
                if verifier.expected != expected_direction or verifier.locator != step.browser_action.locator:
                    raise ValueError(f"Browser scroll {step.id} verifier does not match its direction and target")
            elif verifier is not None and verifier.operation == "scroll_position_changed":
                raise ValueError(f"Non-scroll browser action {step.id} cannot use a scroll verifier")
        if step.kind == "desktop_action":
            if not step.approval_required:
                raise ValueError(f"Desktop action {step.id} requires approval")
            if step.desktop_action.operation == "take_screenshot":
                # Screenshot reads are evidence inputs to a separately verified
                # scroll action; they do not produce an effect requiring a verifier.
                if step.verifier_step_id is not None or step.inputs or step.outputs:
                    raise ValueError(
                        f"Screenshot step {step.id} cannot declare a verifier, inputs, or outputs")
                continue
            if not step.verifier_step_id:
                raise ValueError(f"Desktop action {step.id} requires a verifier")
            verifier_step = by_id.get(step.verifier_step_id)
            if (verifier_step is None or verifier_step.kind != "desktop_verification"
                    or step.id not in verifier_step.depends_on):
                raise ValueError(f"Desktop action {step.id} has an invalid verifier")
            verifier = verifier_step.desktop_verification
            if step.desktop_action.operation == "launch_application":
                if (verifier.operation != "application_process_present"
                        or verifier.application != step.desktop_action.application):
                    raise ValueError(f"Desktop action {step.id} verifier targets another application")
            elif step.desktop_action.operation == "mouse_scroll":
                if verifier.operation != "screen_scrolled":
                    raise ValueError(f"Desktop scroll {step.id} requires screen-scroll verification")
                if step.desktop_action.delta_y not in {None, 0}:
                    direction = "down" if step.desktop_action.delta_y > 0 else "up"
                else:
                    direction = "right" if step.desktop_action.delta_x > 0 else "left"
                if verifier.direction != direction:
                    raise ValueError(f"Desktop scroll {step.id} verifier direction does not match its action")
                before = by_id.get(verifier.before_screenshot_step_id)
                after = by_id.get(verifier.after_screenshot_step_id)
                if (before is None or before.kind != "desktop_action"
                        or before.desktop_action.operation != "take_screenshot"
                        or after is None or after.kind != "desktop_action"
                        or after.desktop_action.operation != "take_screenshot"):
                    raise ValueError(f"Desktop scroll {step.id} requires approved before and after screenshots")
                if not depends_transitively(step.id, before.id):
                    raise ValueError(f"Desktop scroll {step.id} must depend on its before screenshot")
                if not depends_transitively(after.id, step.id):
                    raise ValueError(f"Desktop scroll {step.id} must precede its after screenshot")
                if not depends_transitively(verifier_step.id, after.id):
                    raise ValueError(f"Desktop scroll verifier {verifier_step.id} must depend on its after screenshot")
                if step.desktop_action.x_ratio is not None:
                    geometry_checks = [candidate for candidate in document.steps
                                       if candidate.kind == "desktop_verification"
                                       and candidate.desktop_verification.operation == "screen_geometry_matches"
                                       and candidate.desktop_verification.screenshot_step_id == before.id]
                    if (not geometry_checks or not any(
                            depends_transitively(step.id, candidate.id)
                            for candidate in geometry_checks)):
                        raise ValueError(
                            f"Targeted desktop scroll {step.id} requires a passing screen geometry precondition")
            elif step.desktop_action.operation in {"key_press", "hotkey", "keyboard_type", "mouse_drag", "mouse_click"}:
                action_kind = ("drag" if step.desktop_action.operation == "mouse_drag" else
                               "click" if step.desktop_action.operation == "mouse_click" else "keyboard")
                if verifier.operation != "screen_changed":
                    raise ValueError(f"Desktop {action_kind} action {step.id} requires screen-change verification")
                before = by_id.get(verifier.before_screenshot_step_id)
                after = by_id.get(verifier.after_screenshot_step_id)
                if (before is None or before.kind != "desktop_action"
                        or before.desktop_action.operation != "take_screenshot"
                        or after is None or after.kind != "desktop_action"
                        or after.desktop_action.operation != "take_screenshot"):
                    raise ValueError(
                        f"Desktop {action_kind} action {step.id} requires approved before and after screenshots")
                if (not depends_transitively(step.id, before.id)
                        or not depends_transitively(after.id, step.id)
                        or not depends_transitively(verifier_step.id, after.id)):
                    raise ValueError(
                        f"Desktop {action_kind} action {step.id} must be between its screenshots and verifier")
                if action_kind in {"drag", "click"}:
                    geometry_checks = [candidate for candidate in document.steps
                                       if candidate.kind == "desktop_verification"
                                       and candidate.desktop_verification.operation == "screen_geometry_matches"
                                       and candidate.desktop_verification.screenshot_step_id == before.id]
                    if not geometry_checks or not any(
                            depends_transitively(step.id, candidate.id)
                            for candidate in geometry_checks):
                        raise ValueError(
                            f"Desktop {action_kind} {step.id} requires a passing screen geometry precondition")
            else:
                raise ValueError(f"Desktop action {step.id} has no supported independent verifier")

    used_screenshots = set()
    if document.desktop_outcome:
        outcome = document.desktop_outcome
        final = by_id.get(outcome.screenshot_step_id)
        baseline = by_id.get(outcome.baseline_screenshot_step_id)
        if (final is None or final.kind != "desktop_action"
                or final.desktop_action.operation != "take_screenshot"
                or not final.approval_required
                or any(step.kind not in {"desktop_action", "desktop_verification"} for step in document.steps)
                or any(not depends_transitively(final.id, step.id)
                       for step in document.steps if step.id != final.id)):
            raise ValueError("Desktop outcome requires an approved screenshot after every desktop step")
        if (baseline is None or baseline.kind != "desktop_action"
                or baseline.desktop_action.operation != "take_screenshot"
                or not baseline.approval_required
                or not depends_transitively(final.id, baseline.id)
                or any(not depends_transitively(step.id, baseline.id)
                       for step in document.steps if step.id != baseline.id)):
            raise ValueError("Desktop outcome requires a baseline screenshot before every desktop step")
        if baseline.id == final.id:
            raise ValueError("Desktop outcome baseline and final screenshots must differ")
        used_screenshots.add(baseline.id)
        used_screenshots.add(final.id)
    for step in document.steps:
        if step.kind == "desktop_verification" and step.desktop_verification.operation == "screen_scrolled":
            used_screenshots.update((step.desktop_verification.before_screenshot_step_id,
                                     step.desktop_verification.after_screenshot_step_id))
        elif step.kind == "desktop_verification" and step.desktop_verification.operation == "screen_changed":
            used_screenshots.update((step.desktop_verification.before_screenshot_step_id,
                                     step.desktop_verification.after_screenshot_step_id))
        elif (step.kind == "desktop_verification"
              and step.desktop_verification.operation == "screen_geometry_matches"):
            used_screenshots.add(step.desktop_verification.screenshot_step_id)
    for step in document.steps:
        if (step.kind == "desktop_action" and step.desktop_action.operation == "take_screenshot"
                and step.id not in used_screenshots):
            raise ValueError(f"Screenshot action {step.id} is not used by a desktop scroll verifier")
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(step_id: str) -> None:
        if step_id in visiting:
            raise ValueError("Workflow has a dependency cycle")
        if step_id in visited:
            return
        visiting.add(step_id)
        for dep in by_id[step_id].depends_on:
            visit(dep)
        visiting.remove(step_id)
        visited.add(step_id)

    for step_id in ids:
        visit(step_id)
