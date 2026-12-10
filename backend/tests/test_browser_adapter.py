"""Typed actions and independent checks run in a fresh scoped Chromium context."""

import pytest


def _public(_host: str):
    return ["93.184.215.14"]


def _fixture(url: str):
    if url == "https://example.com/form":
        return {"status": 200, "content_type": "text/html", "body": """
            <html><body><label for="name">Name</label><input id="name">
            <button onclick="document.querySelector('#out').textContent =
              document.querySelector('#name').value">Save</button><p id="out"></p></body></html>
        """}
    if url == "https://example.com/redirect":
        return {"status": 302, "headers": {"location": "https://evil.example.net/"}, "body": ""}
    return None


def _scroll_fixture(url: str):
    if url == "https://example.com/long":
        return {"status": 200, "content_type": "text/html", "body": """
            <html><body style="height:3000px"><main>Long page</main></body></html>
        """}
    return None


def test_real_browser_actions_and_independent_verification():
    from app.workflows.browser_adapter import BrowserSession
    from app.workflows.schema import BrowserAction, Verification
    from app.workflows.verify import verify_browser_state

    with BrowserSession("example.com", resolver=_public, response_provider=_fixture) as session:
        session.execute(BrowserAction(operation="navigate", domain="example.com",
                                      url="https://example.com/form"))
        session.execute(BrowserAction(operation="fill", domain="example.com",
                                      locator="label:Name", value="Ada"))
        session.execute(BrowserAction(operation="click", domain="example.com",
                                      locator="role:button:Save"))
        evidence = verify_browser_state(session.page, Verification(operation="text_visible", expected="Ada"))
        assert evidence["passed"] is True
        assert session.page.locator("#out").inner_text() == "Ada"


def test_cross_domain_redirect_is_aborted():
    from app.workflows.browser_adapter import BrowserSession
    from app.workflows.schema import BrowserAction

    with BrowserSession("example.com", resolver=_public, response_provider=_fixture) as session:
        with pytest.raises(Exception) as error:
            session.execute(BrowserAction(operation="navigate", domain="example.com",
                                          url="https://example.com/redirect"))
        assert any("evil.example.net" in url for url in session.blocked_urls), str(error.value)


def test_browser_scroll_is_verified_against_before_and_after_position():
    from app.workflows.browser_adapter import BrowserSession
    from app.workflows.schema import BrowserAction, Verification

    with BrowserSession("example.com", resolver=_public,
                        response_provider=_scroll_fixture) as session:
        session.execute(BrowserAction(operation="navigate", domain="example.com",
                                      url="https://example.com/long"))
        session.execute(BrowserAction(operation="scroll", domain="example.com", delta_y=320))
        verified = session.verify(Verification(operation="scroll_position_changed",
                                               expected="down"))

    assert verified["passed"] is True
    assert verified["delta_y"] > 0
