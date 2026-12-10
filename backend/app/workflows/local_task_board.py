"""Offline provider for the one bundled task-board browser fixture."""

from pathlib import Path
from urllib.parse import urlsplit

from app.workflows.browser_adapter import BrowserSession
from app.workflows.fixture_constants import LOCAL_TASK_BOARD_DOMAIN

_FIXTURE_FILE = Path(__file__).with_name("fixtures") / "local-task-board" / "index.html"


def _fixture_response(url: str) -> dict | None:
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.hostname != LOCAL_TASK_BOARD_DOMAIN or
            parsed.port not in {None, 443} or parsed.path not in {"/", "/index.html"} or
            parsed.query or parsed.fragment):
        return None
    return {"status": 200, "content_type": "text/html; charset=utf-8",
            "body": _FIXTURE_FILE.read_text(encoding="utf-8")}


class LocalTaskBoardBrowserSession(BrowserSession):
    """Serve only the fixed HTML file and abort every other browser request."""

    def __init__(self, allowed_domain: str):
        if allowed_domain != LOCAL_TASK_BOARD_DOMAIN:
            raise ValueError("Local fixture session requires its reserved exact hostname")
        super().__init__(allowed_domain, resolver=lambda _host: [],
                         response_provider=_fixture_response, offline_fixture=True)
