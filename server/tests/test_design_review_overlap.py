"""The review bar takes its own strip: no control of a published demo sits under it (seeds/design-kit/review.js)."""

from __future__ import annotations

from pathlib import Path

import pytest

from mifal import design_package as dp
from mifal.smoke.flows import chromium_installed, node_available

needs_chromium = pytest.mark.skipif(
    not (node_available() and chromium_installed()), reason="Playwright driver or Chromium is not installed"
)

IDENT = dp.Identity(repo="r1", issue=12, slug="12-x", option="a", version=1, title="X", published_at="2026-12-19T10:00:00Z")
FIXED = ('<!doctype html><html><head><meta charset="utf-8"></head><body style="margin:0">'
         '<header style="position:fixed;top:0;left:0;right:0;height:50px;background:#eee">'
         '<button id="go" style="position:absolute;right:4px;top:8px;width:70px;height:32px">+ Idea</button></header>'
         '<main style="padding:80px 8px"><p>hello</p></main></body></html>')
FLOW = FIXED.replace("position:fixed;top:0;left:0;right:0;height:50px", "height:50px;position:relative").replace("<main", "<main")


def package(tmp_path: Path, html: str) -> str:
    src = tmp_path / "v1"
    src.mkdir()
    (src / "index.html").write_text(html, encoding="utf-8")
    out = tmp_path / "out"
    dp.build_package(src, out, IDENT, csp=False)
    return (out / "index.html").as_uri()


HIT = """() => {
  const b = document.getElementById('go'); const r = b.getBoundingClientRect();
  return document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2) === b;
}"""


@needs_chromium
@pytest.mark.parametrize("html", [FIXED, FLOW], ids=["fixed-header", "flow-header"])
@pytest.mark.parametrize("size", [(1280, 800), (360, 740)], ids=["desktop", "phone"])
def test_the_demos_button_stays_clickable_with_the_bar_open_and_collapsed(tmp_path, html, size):
    from playwright.sync_api import sync_playwright

    url = package(tmp_path, html)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": size[0], "height": size[1]})
            page.goto(url)
            page.wait_for_selector(".mifal-review-bar")
            assert page.evaluate(HIT) is True
            page.click("[aria-label='Collapse the review bar']")
            page.wait_for_selector(".mifal-review-tab")
            assert page.evaluate(HIT) is True
            page.click(".mifal-review-tab")
            assert page.evaluate(HIT) is True
        finally:
            browser.close()


@needs_chromium
def test_a_marker_on_the_shifted_button_records_that_button(tmp_path):
    from playwright.sync_api import sync_playwright

    url = package(tmp_path, FIXED)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.goto(url)
            page.click("[aria-label='Comment mode']")
            page.click("#go")
            page.fill("textarea[aria-label='Comment text']", "this one")
            page.click("[aria-label='Save comment']")
            data = page.evaluate("JSON.parse(localStorage.getItem(window.__mifalReview.key))")
            c = data["comments"][0]
            assert c["selector"] == "#go"
            assert page.evaluate("(s) => window.__mifalReview.resolve(s) === document.getElementById('go')", c["selector"])
            marker = page.locator(".mifal-review-marker").bounding_box()
            button = page.locator("#go").bounding_box()
            assert marker is not None and button is not None
            assert abs((marker["y"] + 14) - (button["y"] + button["height"] * c["ry"])) <= 2
        finally:
            browser.close()
