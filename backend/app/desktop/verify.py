"""Independent, read-only evidence for trusted desktop outcomes."""

from __future__ import annotations

import csv
import io
import platform
from pathlib import Path
import subprocess
from collections.abc import Callable


_FIREFOX_PROCESS_NAMES = {"firefox", "firefox-bin", "firefox.exe"}


def verify_application_process(
    application: str,
    *,
    system: str | None = None,
    proc_root: Path = Path("/proc"),
    runner: Callable[..., object] = subprocess.run,
) -> dict:
    """Return bounded evidence that an allow-listed application process exists.

    This does not trust the launched process' return value and does not expose
    process identifiers or command lines to agents or the renderer.
    """
    if application != "firefox":
        raise ValueError("Only Firefox process verification is currently supported")
    current = (system or platform.system()).lower()
    if current == "windows":
        result = runner(
            ["tasklist", "/FI", "IMAGENAME eq firefox.exe", "/FO", "CSV", "/NH"],
            check=False, timeout=5, capture_output=True, text=True,
        )
        output = getattr(result, "stdout", "")
        rows = list(csv.reader(io.StringIO(output if isinstance(output, str) else "")))
        passed = any(row and row[0].strip().lower() == "firefox.exe" for row in rows)
    elif current == "darwin":
        result = runner(["pgrep", "-x", "Firefox"], check=False, timeout=5,
                        capture_output=True)
        passed = getattr(result, "returncode", 1) == 0
    else:
        passed = False
        try:
            for candidate in proc_root.iterdir():
                if not candidate.name.isdigit():
                    continue
                try:
                    name = (candidate / "comm").read_text(encoding="utf-8").strip().lower()
                except (OSError, UnicodeError):
                    continue
                if name in _FIREFOX_PROCESS_NAMES:
                    passed = True
                    break
        except OSError:
            passed = False
    return {"passed": passed, "signal": "process_present", "application": application}

