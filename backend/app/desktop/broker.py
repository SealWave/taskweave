"""Trusted, typed desktop broker; never executes generated scripts or shells."""

import platform
import subprocess
import hashlib
import threading
from contextlib import contextmanager
from collections.abc import Callable

from app.desktop.contracts import DesktopAction
from app.desktop.coordinates import window_ratio_to_screen_ratio
from app.desktop.grants import authorize_persisted_desktop_action, revoke_desktop_grant
from app.desktop.runs import append_desktop_run_event, create_desktop_run, get_desktop_run
from app.desktop.wayland import capture_wayland_screenshot, execute_wayland_input
from app.desktop.windows import capture_windows_screenshot, execute_windows_input
from app.desktop.verify import verify_application_process


def firefox_argv(system: str | None = None) -> list[str]:
    """Return the fixed platform launcher vector for Firefox, without user arguments."""
    current = (system or platform.system()).lower()
    if current == "windows":
        return ["firefox.exe"]
    if current == "darwin":
        return ["open", "-a", "Firefox"]
    return ["firefox"]


class DesktopBroker:
    """Executes only already-authorized typed actions through fixed adapters."""

    def __init__(self, launcher: Callable[[list[str]], object] | None = None,
                 input_executor: Callable[..., None] | None = None,
                 screenshotter: Callable[[], bytes] | None = None,
                 application_verifier: Callable[[str], dict] | None = None,
                 system: Callable[[], str] = platform.system):
        self._launcher = launcher or self._launch_process
        self._system = system
        current_system = self._system().lower()
        self._input_executor = input_executor or (execute_windows_input if current_system == "windows" else execute_wayland_input)
        self._screenshotter = screenshotter or (capture_windows_screenshot if current_system == "windows" else capture_wayland_screenshot)
        self._application_verifier = application_verifier or (
            lambda application: verify_application_process(application, system=self._system()))
        self._processes: dict[str, object] = {}
        self._screenshots: dict[str, tuple[str, str, bytes]] = {}
        self._execution_lock = threading.RLock()
        self._cancellation_lock = threading.Lock()
        self._active_cancellations: dict[str, threading.Event] = {}
        self._native_input_executor = input_executor is None
        self._stop_epoch = 0

    @staticmethod
    def _launch_process(argv: list[str]):
        return subprocess.Popen(argv, close_fds=True, start_new_session=True)

    @contextmanager
    def emergency_stop_barrier(self):
        """Serialize global Stop against dispatch and invalidate queued actions."""
        with self._cancellation_lock:
            for cancellation in self._active_cancellations.values():
                cancellation.set()
        with self._execution_lock:
            self._stop_epoch += 1
            yield

    def _observe_stop_epoch(self) -> int:
        return self._stop_epoch

    def execute(self, workflow_revision_id: str, action: DesktopAction, grant_id: str,
                parent_agent_run_id: str | None = None,
                target_window_title: str | None = None) -> dict:
        observed_stop_epoch = self._observe_stop_epoch()
        with self._execution_lock:
            if observed_stop_epoch != self._stop_epoch:
                raise ValueError("Desktop action was interrupted by emergency stop")
            return self._execute_locked(workflow_revision_id, action, grant_id,
                                        parent_agent_run_id, target_window_title)

    def _execute_locked(self, workflow_revision_id: str, action: DesktopAction, grant_id: str,
                        parent_agent_run_id: str | None = None,
                        target_window_title: str | None = None) -> dict:
        authorize_persisted_desktop_action(workflow_revision_id, action, grant_id)
        run = create_desktop_run(workflow_revision_id, grant_id, action.operation, parent_agent_run_id)
        cancellation = threading.Event()
        with self._cancellation_lock:
            self._active_cancellations[run["id"]] = cancellation
        try:
            if action.operation == "launch_application" and action.application == "firefox":
                process = self._launcher(firefox_argv())
                self._processes[run["id"]] = process
                append_desktop_run_event(run["id"], "started", {"application": "firefox"})
                return {"run_id": run["id"], "status": "started", "operation": action.operation,
                        "application": "firefox"}
            append_desktop_run_event(run["id"], "started", {})
            if action.operation == "take_screenshot":
                image = self._screenshotter()
                details = {"bytes": len(image), "sha256": hashlib.sha256(image).hexdigest()}
                self._screenshots[run["id"]] = (workflow_revision_id, grant_id, image)
            else:
                runtime_action = self._runtime_coordinate_action(action, target_window_title)
                if action.operation == "mouse_drag" and self._native_input_executor:
                    self._input_executor(runtime_action, cancel_check=cancellation.is_set)
                else:
                    self._input_executor(runtime_action)
                if cancellation.is_set():
                    append_desktop_run_event(run["id"], "cancelled", {
                        "reason": "user_requested_emergency_stop",
                    })
                    return {"run_id": run["id"], "status": "cancelled", "operation": action.operation}
                details = {}
        except Exception as error:
            append_desktop_run_event(run["id"], "failed", {"reason": type(error).__name__})
            raise
        finally:
            with self._cancellation_lock:
                self._active_cancellations.pop(run["id"], None)
        append_desktop_run_event(run["id"], "completed", details)
        return {"run_id": run["id"], "status": "completed", "operation": action.operation}

    def _runtime_coordinate_action(self, action: DesktopAction,
                                   target_window_title: str | None) -> DesktopAction:
        """Resolve capture-relative pointer coordinates after grant validation."""
        if action.coordinate_space != "window_normalized":
            return action
        if not target_window_title:
            raise ValueError("Window-relative pointer action has no published target window")
        if action.operation not in {"mouse_move", "mouse_click", "mouse_drag", "mouse_scroll"}:
            raise ValueError("Window-relative coordinates are only valid for pointer actions")
        if action.operation == "mouse_scroll" and action.x_ratio is None:
            raise ValueError("Window-relative scrolling requires a recorded pointer target")
        if self._system().lower() != "linux":
            raise RuntimeError("Window-relative replay is currently supported only on Linux/KDE")
        from app.desktop.kde_window import require_active_target_window
        active = require_active_target_window(target_window_title)
        start_x, start_y = window_ratio_to_screen_ratio(
            action.x_ratio, action.y_ratio, active.window, active.screen)
        changes = {"coordinate_space": "screen_normalized", "x_ratio": start_x,
                   "y_ratio": start_y}
        if action.operation == "mouse_drag":
            changes["end_x_ratio"], changes["end_y_ratio"] = window_ratio_to_screen_ratio(
                action.end_x_ratio, action.end_y_ratio, active.window, active.screen)
        return action.model_copy(update=changes)

    def verify_application(self, run_id: str) -> dict:
        """Independently verify the outcome of an application-launch run."""
        run = get_desktop_run(run_id)
        if run is None:
            raise ValueError("Desktop run not found")
        if run["operation"] != "launch_application":
            raise ValueError("Desktop run does not support application verification")
        if run["status"] not in {"pending", "running"}:
            raise ValueError("Desktop run is terminal")
        evidence = self._application_verifier("firefox")
        if not isinstance(evidence, dict) or not isinstance(evidence.get("passed"), bool):
            raise ValueError("Desktop verifier returned invalid evidence")
        public_evidence = {
            "passed": evidence["passed"],
            "signal": "process_present",
            "application": "firefox",
        }
        event_type = "verified" if evidence["passed"] else "verification_failed"
        append_desktop_run_event(run_id, event_type, {"verification": public_evidence})
        if evidence["passed"]:
            self._processes.pop(run_id, None)
        return {"run_id": run_id, "status": event_type,
                "verification": public_evidence}

    def consume_screenshot(self, workflow_revision_id: str, run_id: str, grant_id: str) -> bytes:
        """Return a captured frame once, only while the same screen-read grant remains valid."""
        captured = self._screenshots.get(run_id)
        if captured is None:
            raise ValueError("Desktop screenshot is not available")
        captured_revision_id, captured_grant_id, image = captured
        if captured_revision_id != workflow_revision_id or captured_grant_id != grant_id:
            raise ValueError("Desktop screenshot grant does not match capture")
        authorize_persisted_desktop_action(
            workflow_revision_id, DesktopAction(operation="take_screenshot"), grant_id)
        del self._screenshots[run_id]
        return image

    def cancel(self, run_id: str, timeout_seconds: float = 5) -> bool:
        with self._cancellation_lock:
            cancellation = self._active_cancellations.get(run_id)
            if cancellation is not None:
                cancellation.set()
        with self._execution_lock:
            return self._cancel_locked(run_id, timeout_seconds)

    def _cancel_locked(self, run_id: str, timeout_seconds: float = 5) -> bool:
        """Emergency-stop a run, preserving durable owner policy grants."""
        run = get_desktop_run(run_id)
        if run is None:
            raise ValueError("Desktop run not found")
        was_active = run["status"] not in {"completed", "verified", "failed", "cancelled", "unknown_outcome"}
        from app.desktop.grants import is_persistent_agent_grant
        # Stop ends this run and its active process. A durable owner policy is
        # separate from run cancellation and remains until the owner revokes it.
        revoked = (False if is_persistent_agent_grant(run["grant_id"])
                   else revoke_desktop_grant(run["grant_id"]))
        process = self._processes.pop(run_id, None)
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=timeout_seconds)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=timeout_seconds)
        if run["status"] not in {"completed", "verified", "failed", "cancelled", "unknown_outcome"}:
            append_desktop_run_event(run_id, "cancelled", {"reason": "user_requested_emergency_stop"})
        return revoked or was_active
