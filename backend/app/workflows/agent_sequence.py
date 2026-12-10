"""Enforce a published desktop graph during model-driven tool execution."""

import base64

from app.desktop.contracts import DesktopAction
from app.desktop.screen_verification import (
    verify_screen_changed, verify_screen_geometry, verify_screen_scroll,
)
from app.workflows.schema import WorkflowDocument, validate_graph


class DesktopAgentSequence:
    def __init__(self, document: dict):
        from app.workflows.runner import _ordered_steps
        typed = WorkflowDocument.model_validate(document)
        validate_graph(typed)
        self.steps = _ordered_steps(typed)
        if not self.steps or any(step.kind not in {"desktop_action", "desktop_verification"}
                                 for step in self.steps):
            raise ValueError("Agent execution requires a fully reviewed desktop workflow")
        pointer_steps = [step for step in self.steps if step.desktop_action and
                         step.desktop_action.operation in {"mouse_move", "mouse_click", "mouse_drag", "mouse_scroll"}]
        if any(not step.target_window_title or step.target_window_geometry is None
               or step.desktop_action.coordinate_space != "window_normalized"
               for step in pointer_steps):
            raise ValueError(
                "Published pointer workflow has no recorded target window geometry; rebuild it from a reviewed capture")
        self.position = 0
        self.images = {}
        self.results = {}
        self.failure = None
        self.pending_verifier = None
        self.outcome = typed.desktop_outcome
        self.outcome_result = None

    def instructions(self) -> str:
        return (
            "\nThis agent is bound to one reviewed, published capture workflow. "
            "Call desktop_control exactly once with "
            '{"operation":"execute_published_workflow"}. The app will replay the '
            "typed actions in their published order, check every declared verifier, and "
            "stop on a denied permission or failed check. Do not request individual "
            "desktop actions. Report success only when the tool returns verified."
        )

    def authorize(self, action: DesktopAction) -> None:
        if self.failure:
            raise ValueError(self.failure)
        if self.position >= len(self.steps):
            raise ValueError("Published workflow has no remaining actions")
        expected = self.steps[self.position]
        if expected.kind != "desktop_action" or expected.desktop_action != action:
            raise ValueError(f"Next published workflow action is {expected.id}; action is out of order")
        if self.pending_verifier is not None:
            verifier = next(step.desktop_verification for step in self.steps
                            if step.id == self.pending_verifier)
            if (action.operation != "take_screenshot"
                    or verifier.after_screenshot_step_id != expected.id):
                raise ValueError("Previous published action must pass verification before further input")

    def record(self, action: DesktopAction, result: dict) -> None:
        self.authorize(action)
        step = self.steps[self.position]
        if result.get("status") not in {"executed", "verified"}:
            self.failure = f"Published workflow action {step.id} was not executed"
            return
        self.results[step.id] = {"status": result.get("status"),
                                 "verification": result.get("verification") or {}}
        if action.operation != "take_screenshot":
            self.pending_verifier = step.verifier_step_id
        if action.operation == "take_screenshot":
            value = result.get("_agent_image_data_url")
            prefix = "data:image/png;base64,"
            try:
                if (not isinstance(value, str) or not value.startswith(prefix)
                        or len(value) > 12 * 1024 * 1024):
                    raise ValueError("missing image")
                image = base64.b64decode(value[len(prefix):], validate=True)
                if not 0 < len(image) <= 8 * 1024 * 1024:
                    raise ValueError("invalid image size")
                self.images[step.id] = image
            except (ValueError, TypeError):
                self.failure = "Published workflow screenshot evidence is missing or invalid"
                raise ValueError(self.failure)
            if self.outcome and step.id == self.outcome.baseline_screenshot_step_id:
                from app.desktop.screen_verification import verify_screen_text_absent
                baseline = verify_screen_text_absent(self.images[step.id], self.outcome)
                if not baseline["passed"]:
                    self.failure = "Final task result was already visible before execution"
                    raise ValueError(self.failure)
        self.position += 1
        self._verify_ready_steps()

    def _verify_ready_steps(self):
        while self.position < len(self.steps):
            step = self.steps[self.position]
            if step.kind != "desktop_verification":
                return
            check = step.desktop_verification
            if check.operation == "application_process_present":
                actions = [candidate for candidate in self.steps
                           if candidate.desktop_action and candidate.verifier_step_id == step.id]
                result = self.results.get(actions[0].id, {}) if len(actions) == 1 else {}
                passed = (result.get("status") == "verified" and
                          result.get("verification", {}).get("verification", {}).get("passed") is True)
            elif check.operation == "screen_geometry_matches":
                passed = verify_screen_geometry(self.images.get(check.screenshot_step_id, b""),
                                                check.expected_width, check.expected_height)["passed"]
            else:
                before = self.images.get(check.before_screenshot_step_id, b"")
                after = self.images.get(check.after_screenshot_step_id, b"")
                evidence = (verify_screen_scroll(before, after, check.direction)
                            if check.operation == "screen_scrolled" else
                            verify_screen_changed(before, after))
                passed = evidence["passed"]
            if not passed:
                self.failure = f"Published workflow verification failed at {step.id}"
                raise ValueError(self.failure)
            if self.pending_verifier == step.id:
                self.pending_verifier = None
            self.position += 1
            # Retain only images needed by checks still ahead of the cursor.
            needed = set()
            if self.outcome:
                needed.add(self.outcome.screenshot_step_id)
            for remaining in self.steps[self.position:]:
                if remaining.desktop_verification:
                    verifier = remaining.desktop_verification
                    needed.update((verifier.screenshot_step_id, verifier.before_screenshot_step_id,
                                   verifier.after_screenshot_step_id))
            self.images = {key: image for key, image in self.images.items() if key in needed}

    def require_complete(self):
        if self.failure or self.position != len(self.steps):
            self.failure = self.failure or "Agent stopped before completing its published workflow"
            raise ValueError(self.failure)
        if self.outcome:
            from app.desktop.screen_verification import verify_screen_text
            self.outcome_result = verify_screen_text(
                self.images.pop(self.outcome.screenshot_step_id, b""), self.outcome)
            if not self.outcome_result["passed"]:
                self.failure = "Final task result could not be verified: " + self.outcome_result["reason"]
                raise ValueError(self.failure)
