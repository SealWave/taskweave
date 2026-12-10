"""Real Chromium calls can be interrupted by their supervising process."""

from functools import partial
from threading import Event, Timer
import sys
import time
import subprocess
from pathlib import Path

import pytest

from app.workflows.browser_adapter import BrowserSession
from app.workflows.browser_process import BrowserProcessSession, BrowserInterrupted, BrowserDeadline
from app.workflows.schema import BrowserAction, Verification

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux process group supervisor")


def public(_host):
    return ["93.184.215.14"]


def fixture(_url):
    return {"status": 200, "content_type": "text/html", "body": "<p>Ready</p>"}


def session():
    return BrowserProcessSession("example.com", factory=partial(
        BrowserSession, resolver=public, response_provider=fixture))


def test_process_can_execute_and_verify():
    with session() as browser:
        browser.execute(BrowserAction(operation="navigate", domain="example.com", url="https://example.com/"))
        assert browser.verify(Verification(operation="text_visible", expected="Ready"))["passed"]


def test_cancel_interrupts_inflight_playwright_call_and_reaps_worker():
    cancel = Event()
    browser = session()
    browser.set_cancel_check(cancel.is_set)
    process = None
    started = None
    with pytest.raises(BrowserInterrupted):
        with browser:
            process = browser._process
            browser.execute(BrowserAction(operation="navigate", domain="example.com", url="https://example.com/"))
            process_rows = subprocess.check_output(["ps", "-eo", "pid=,ppid="], text=True)
            parents = {int(pid): int(parent) for pid, parent in
                       (line.split() for line in process_rows.splitlines())}
            group_pids = {process.pid}
            while True:
                expanded = group_pids | {pid for pid, parent in parents.items() if parent in group_pids}
                if expanded == group_pids:
                    break
                group_pids = expanded
            assert len(group_pids) >= 3  # worker, Playwright driver, Chromium
            timer = Timer(0.2, cancel.set)
            started = time.monotonic()
            timer.start()
            try:
                browser.execute(BrowserAction(operation="click", domain="example.com",
                                               locator="text:Missing button"), timeout_seconds=30)
            finally:
                timer.cancel()
    assert time.monotonic() - started < 5
    assert process.exitcode is not None
    assert browser._pipe is None
    for pid in group_pids:
        try:
            # Orphans can briefly remain as zombies awaiting the system reaper.
            state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
        except (FileNotFoundError, ProcessLookupError):
            # Either errno is possible when procfs races a successfully reaped
            # process; absence is the desired post-cancellation result.
            continue
        assert state == "Z", f"Browser process {pid} survived cancellation: {state}"


def test_owner_cancel_kills_inflight_browser_process_immediately():
    browser = session()
    process = None
    timer = None
    with pytest.raises(RuntimeError, match="Browser worker exited"):
        with browser:
            process = browser._process
            browser.execute(BrowserAction(operation="navigate", domain="example.com", url="https://example.com/"))
            timer = Timer(0.2, browser.cancel)
            timer.start()
            browser.execute(BrowserAction(operation="click", domain="example.com",
                                          locator="text:Missing button"), timeout_seconds=30)
    if timer is not None:
        timer.cancel()
    assert process is not None and process.exitcode is not None
    assert browser._pipe is None


def test_parent_deadline_bounds_blocking_verification():
    browser = session()
    with pytest.raises((BrowserDeadline, RuntimeError)):
        with browser:
            process = browser._process
            browser.execute(BrowserAction(operation="navigate", domain="example.com", url="https://example.com/"))
            browser.verify(Verification(operation="input_value_matches", locator="label:Missing", expected="value"), 1)
    assert process.exitcode is not None
