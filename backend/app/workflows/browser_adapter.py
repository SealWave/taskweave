"""Fresh Chromium context for typed browser actions, with request interception.

This adapter is not exposed as a live API until network isolation, grants,
approval authentication, cancellation, and verifier gates are complete.
"""

from collections.abc import Callable, Iterable
from urllib.parse import urljoin

from playwright.sync_api import sync_playwright

from app.workflows.browser_policy import resolve_addresses, validate_browser_request
from app.workflows.schema import BrowserAction


def semantic_locator(page, description: str):
    parts = description.split(":", 2)
    if len(parts) == 2 and parts[0] == "label" and parts[1]:
        return page.get_by_label(parts[1], exact=True)
    if len(parts) == 2 and parts[0] == "text" and parts[1]:
        return page.get_by_text(parts[1], exact=True)
    if len(parts) == 3 and parts[0] == "role" and parts[1] and parts[2]:
        return page.get_by_role(parts[1], name=parts[2], exact=True)
    raise ValueError("Locator must be label:Name, text:Text, or role:role:Name")


class BrowserSession:
    def __init__(self, allowed_domain: str,
                 resolver: Callable[[str], Iterable[str]] = resolve_addresses,
                 response_provider: Callable[[str], dict | None] | None = None,
                 *, offline_fixture: bool = False):
        self.allowed_domain = allowed_domain
        self.resolver = resolver
        self.response_provider = response_provider
        self.offline_fixture = offline_fixture
        self.blocked_urls: list[str] = []
        self.page = None
        self._scroll_positions: dict[str, tuple[float, float]] = {}
        self._playwright = None
        self._browser = None
        self._context = None

    def __enter__(self):
        self._playwright = sync_playwright().start()
        try:
            self._browser = self._playwright.chromium.launch(headless=True)
            self._context = self._browser.new_context(accept_downloads=False,
                                                      service_workers="block")
            self._context.route("**/*", self._route_request)
            if hasattr(self._context, "route_web_socket"):
                self._context.route_web_socket("**/*", lambda websocket: websocket.close())
            self.page = self._context.new_page()
            return self
        except Exception:
            self.__exit__(None, None, None)
            raise

    def __exit__(self, _exc_type, _exc, _tb):
        if self._context is not None:
            self._context.close()
        if self._browser is not None:
            self._browser.close()
        if self._playwright is not None:
            self._playwright.stop()
        self.page = None

    def _route_request(self, route):
        url = route.request.url
        try:
            validate_browser_request(url, self.allowed_domain, self.resolver,
                                     allow_local_fixture=self.offline_fixture)
        except ValueError:
            self.blocked_urls.append(url)
            route.abort()
            return
        response = self.response_provider(url) if self.response_provider else None
        if response is not None:
            if self._blocked_redirect(url, response.get("headers", {})):
                route.abort()
                return
            route.fulfill(**response)
        else:
            if self.offline_fixture:
                self.blocked_urls.append(url)
                route.abort()
                return
            fetched = route.fetch(max_redirects=0)
            if self._blocked_redirect(url, fetched.headers):
                route.abort()
                return
            route.fulfill(response=fetched)

    def _blocked_redirect(self, source_url: str, headers: dict) -> bool:
        location = next((value for key, value in headers.items()
                         if key.lower() == "location"), None)
        if not location:
            return False
        target = urljoin(source_url, location)
        try:
            validate_browser_request(target, self.allowed_domain, self.resolver,
                                     allow_local_fixture=self.offline_fixture)
        except ValueError:
            self.blocked_urls.append(target)
            return True
        return False

    def execute(self, action: BrowserAction, timeout_seconds: int = 30) -> dict:
        if self.page is None:
            raise RuntimeError("Browser session is not open")
        if action.domain != self.allowed_domain:
            raise ValueError("Browser action domain is outside session scope")
        timeout_ms = timeout_seconds * 1000
        if action.operation == "navigate":
            validate_browser_request(action.url, self.allowed_domain, self.resolver,
                                     allow_local_fixture=self.offline_fixture)
            self.page.goto(action.url, wait_until="domcontentloaded", timeout=timeout_ms)
            validate_browser_request(self.page.url, self.allowed_domain, self.resolver,
                                     allow_local_fixture=self.offline_fixture)
            return {"url": self.page.url}
        if action.operation == "scroll":
            validate_browser_request(self.page.url, self.allowed_domain, self.resolver,
                                     allow_local_fixture=self.offline_fixture)
            key = action.locator or ""
            if action.locator:
                locator = semantic_locator(self.page, action.locator)
                before = locator.evaluate("element => [element.scrollLeft, element.scrollTop]",
                                          timeout=timeout_ms)
                locator.evaluate("(element, delta) => element.scrollBy(delta[0], delta[1])",
                                 [action.delta_x or 0, action.delta_y or 0], timeout=timeout_ms)
            else:
                before = self.page.evaluate("() => [window.scrollX, window.scrollY]")
                self.page.evaluate("delta => window.scrollBy(delta[0], delta[1])",
                                   [action.delta_x or 0, action.delta_y or 0])
            self._scroll_positions[key] = (float(before[0]), float(before[1]))
            return {"scroll_requested": True}
        validate_browser_request(self.page.url, self.allowed_domain, self.resolver,
                                 allow_local_fixture=self.offline_fixture)
        locator = semantic_locator(self.page, action.locator)
        if action.operation == "click":
            locator.click(timeout=timeout_ms)
            return {"clicked": True}
        if action.operation == "fill":
            locator.fill(action.value, timeout=timeout_ms)
            return {"filled": True}
        if action.operation == "read":
            return {"text": locator.inner_text(timeout=timeout_ms)}
        raise ValueError("Unknown browser action")

    def verify(self, check, timeout_seconds: int = 30) -> dict:
        """Verify page state, carrying the before-scroll position across the action boundary."""
        from app.workflows.schema import Verification
        from app.workflows.verify import verify_browser_state
        check = Verification.model_validate(check)
        before = None
        if check.operation == "scroll_position_changed":
            before = self._scroll_positions.pop(check.locator or "", None)
        return verify_browser_state(self.page, check, before_scroll_position=before)
