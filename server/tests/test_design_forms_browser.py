"""A demo's own `submit` handler runs under the demo route's headers (sandbox allow-scripts allow-forms), and a real
submission is still blocked by `form-action 'none'` (docs/design-studio.md, "Demos are untrusted")."""

from __future__ import annotations

import pytest

from mifal.api.design_routes import DEMO_HEADERS
from mifal.smoke.flows import chromium_installed, node_available

needs_chromium = pytest.mark.skipif(
    not (node_available() and chromium_installed()), reason="Playwright driver or Chromium is not installed"
)

URL = "http://demo.test/index.html"
APP_JS = """document.getElementById('a').addEventListener('submit', function (e) {
  e.preventDefault();
  document.getElementById('out').textContent = 'submitted';
});
"""
PAGE = """<!doctype html><html><body>
<form id="a"><input id="ia" name="q"></form>
<form id="b" action="http://elsewhere.test/post" method="post"><input id="ib" name="q"></form>
<p id="out"></p>
<script src="app.js"></script></body></html>"""


@needs_chromium
def test_the_demos_submit_handler_runs_and_a_real_submission_does_not_navigate():
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = browser.new_page()
            seen: list[str] = []

            def serve(route):
                seen.append(route.request.url)
                if route.request.url == URL:
                    route.fulfill(status=200, headers={**DEMO_HEADERS, "Content-Type": "text/html"}, body=PAGE)
                elif route.request.url == "http://demo.test/app.js":
                    route.fulfill(status=200, headers={**DEMO_HEADERS, "Content-Type": "text/javascript"}, body=APP_JS)
                else:
                    route.abort()

            page.route("**/*", serve)
            page.goto(URL)
            page.click("#ia")
            page.keyboard.press("Enter")
            expect(page.locator("#out")).to_have_text("submitted")

            page.click("#ib")
            page.keyboard.press("Enter")
            page.wait_for_timeout(0)  # one turn of the event loop: a navigation, if any, has started
            page.wait_for_load_state("load")
            assert page.url == URL
            assert not any("elsewhere.test" in u for u in seen)
        finally:
            browser.close()
