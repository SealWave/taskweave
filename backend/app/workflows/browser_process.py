"""Linux browser process supervision, not an OS security sandbox.

Only the worker owns Playwright objects. The parent bounds every RPC and kills
the tracked process tree on cancellation, deadline, or context exit.
"""

import multiprocessing
import os
import select
import signal
import sys
import time
import threading
from pathlib import Path

from app.workflows.browser_adapter import BrowserSession
from app.workflows.schema import BrowserAction, Verification
from app.workflows.verify import verify_browser_state


class BrowserInterrupted(RuntimeError):
    pass


class BrowserDeadline(RuntimeError):
    pass


def _terminate_tree(root_pid):
    """Freeze descendants before walking them; pidfds prevent PID-reuse kills.

    Playwright launches Chromium in a separate process group. Walking children
    while each parent is stopped covers that group without killing by PGID.
    This handles trusted browser children, not hostile processes escaping a sandbox.
    """
    handles = []

    def freeze(pid, parent=None):
        descriptor = None
        try:
            before = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
            descriptor = os.pidfd_open(pid)
            after = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
            if before[19] != after[19] or (parent is not None and int(after[1]) != parent):
                os.close(descriptor)
                return
            handles.append(descriptor)
            descriptor = None
            signal.pidfd_send_signal(handles[-1], signal.SIGSTOP)
            stop_deadline = time.monotonic() + 1
            while Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] not in {"T", "t", "Z"}:
                if time.monotonic() >= stop_deadline:
                    # A process can be in an uninterruptible kernel wait briefly.
                    # Keep walking its current descendants so the final pidfd kills
                    # still cover the complete observed browser tree.
                    break
                time.sleep(0.005)
            # Children can be owned by any thread of Chromium/Node.
            children = set()
            for task in Path(f"/proc/{pid}/task").iterdir():
                try:
                    children.update(int(child) for child in (task / "children").read_text().split())
                except FileNotFoundError:
                    pass
            for child in children:
                freeze(child, pid)
        except (FileNotFoundError, ProcessLookupError):
            if descriptor is not None:
                os.close(descriptor)

    try:
        freeze(root_pid)
    finally:
        for handle in reversed(handles):
            try:
                signal.pidfd_send_signal(handle, signal.SIGKILL)
            except ProcessLookupError:
                pass
        # A successful kill request only queues signal delivery.  Wait for each
        # pidfd to become readable before returning so callers cannot observe a
        # still-running browser descendant immediately after cancellation.
        for handle in handles:
            try:
                select.select([handle], [], [], 1)
            finally:
                os.close(handle)


def _worker(pipe, domain, factory):
    os.setsid()
    # Group exists before the parent is allowed to send any browser work.
    pipe.send({"ready": True})
    try:
        # Parent must acknowledge the process group before any descendants start.
        # This closes the cancellation race between start() and setsid().
        if pipe.recv() != "start":
            return
        with factory(domain) as browser:
            pipe.send({"started": True})
            while True:
                command = pipe.recv()
                if command["kind"] == "action":
                    result = browser.execute(BrowserAction.model_validate(command["body"]),
                                             command["timeout"])
                else:
                    browser.page.set_default_timeout(command["timeout"] * 1000)
                    check = Verification.model_validate(command["body"])
                    result = (browser.verify(check, command["timeout"])
                              if hasattr(browser, "verify") else verify_browser_state(browser.page, check))
                pipe.send({"result": result})
    except Exception as exc:
        # Raw browser exceptions may contain input values or page data.
        try:
            pipe.send({"error": type(exc).__name__})
        except (BrokenPipeError, EOFError, OSError):
            pass
    finally:
        pipe.close()


class BrowserProcessSession:
    def __init__(self, domain, factory=BrowserSession, startup_timeout=30):
        self.domain = domain
        self.factory = factory
        self.startup_timeout = startup_timeout
        self.cancel_check = lambda: False
        self._process = None
        self._pipe = None
        self._group_ready = False
        self._termination_lock = threading.Lock()

    def set_cancel_check(self, check):
        self.cancel_check = check

    def __enter__(self):
        if sys.platform != "linux":
            raise RuntimeError("Browser process supervision currently requires Linux")
        context = multiprocessing.get_context("spawn")
        self._pipe, child_pipe = context.Pipe()
        self._process = context.Process(target=_worker, args=(child_pipe, self.domain, self.factory))
        self._process.start()
        child_pipe.close()
        try:
            # No browser can start until setsid has executed in the worker.
            first = self._receive(self.startup_timeout)
            self._group_ready = first.get("ready") is True
            if not self._group_ready:
                raise RuntimeError("Browser worker handshake failed")
            self._pipe.send("start")
            self._receive(self.startup_timeout)
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def _receive(self, timeout):
        deadline = time.monotonic() + timeout
        while True:
            if self.cancel_check():
                raise BrowserInterrupted("Browser operation cancelled")
            if time.monotonic() >= deadline:
                raise BrowserDeadline("Browser operation deadline exceeded")
            if self._pipe.poll(min(0.05, max(0, deadline - time.monotonic()))):
                try:
                    reply = self._pipe.recv()
                except EOFError as exc:
                    raise RuntimeError("Browser worker exited") from exc
                if "error" in reply:
                    raise RuntimeError(f"Browser worker failed:{reply['error']}")
                return reply

    def _call(self, kind, body, timeout):
        if self.cancel_check():
            raise BrowserInterrupted("Browser operation cancelled")
        self._pipe.send({"kind": kind, "body": body.model_dump(mode="json"), "timeout": timeout})
        return self._receive(timeout)["result"]

    def execute(self, action, timeout_seconds=30):
        return self._call("action", action, timeout_seconds)

    def verify(self, check, timeout_seconds=30):
        return self._call("verify", check, timeout_seconds)

    def cancel(self):
        """Kill the supervised browser tree immediately from an owner stop request."""
        with self._termination_lock:
            process = self._process
            if process is None or not process.is_alive():
                return False
            _terminate_tree(process.pid)
            return True

    def __exit__(self, *_args):
        process = self._process
        if process is not None:
            # The direct child cannot be PID-reused until joined/reaped.
            with self._termination_lock:
                if process.is_alive():
                    _terminate_tree(process.pid)
                process.join(timeout=5)
            if process.exitcode is None:
                raise RuntimeError("Browser worker did not terminate")
            self._process = None
        if self._pipe is not None:
            self._pipe.close()
            self._pipe = None
