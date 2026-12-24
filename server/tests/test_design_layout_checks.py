"""#1377: layout checks of a demo without a model (`off-center`, `overlap`, `popup-outside`), with the real Chromium."""

from __future__ import annotations

import pytest
from test_design_run import run

from mifal import design_facts as facts
from mifal import design_layout_checks as checks
from mifal import layout_rules
from mifal.design_brief import parse_brief_markdown
from mifal.smoke.flows import chromium_installed, node_available

needs_chromium = pytest.mark.skipif(
    not (node_available() and chromium_installed()), reason="Playwright driver or Chromium is not installed"
)

BRIEF = parse_brief_markdown("# T\n\n## Screens\n- **Main**\n  - Empty\n")

_PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<style>
body {{ margin: 0; font: 16px/1.2 sans-serif }}
.wide {{ position: absolute; left: 10px; top: 10px; width: 200px; height: 60px; padding: 0; {wide} }}
.a, .b {{ position: absolute; width: 120px; height: 48px; display: flex; align-items: center; justify-content: center }}
.a {{ left: 10px; top: 120px }}
.b {{ left: {b_left}px; top: {b_top}px }}
#menu {{ position: fixed; top: 200px; left: {menu_left}px; width: 200px; background: #eee }}
#menu[hidden] {{ display: none }}
#opener {{ position: absolute; left: 10px; top: 300px; height: 48px; display: flex; align-items: center; justify-content: center }}
</style></head><body>
<section data-screen="Main"><div data-state="Empty">
<button class="wide">Save changes</button>
<button class="a">First</button><button class="b">Second</button>
<button id="opener" aria-haspopup="menu" aria-expanded="false">Open</button>
<div id="menu" role="menu" hidden><div role="menuitem" tabindex="0">One</div></div>
</div></section>
<script src="app.js"></script></body></html>"""

_APP_JS = '''const opener = document.getElementById('opener'), menu = document.getElementById('menu');
opener.addEventListener('click', () => { menu.hidden = !menu.hidden; opener.setAttribute('aria-expanded', String(!menu.hidden)); });
'''

FAULTY = _PAGE.format(
    wide="display: flex; align-items: flex-start; justify-content: center", b_left=60, b_top=130, menu_left=900,
)
FIXED = _PAGE.format(
    wide="display: flex; align-items: center; justify-content: center", b_left=150, b_top=120, menu_left=10,
)


def _facts_of(tmp_path, html: str) -> dict:
    design = tmp_path / "design"
    v1 = design / "options" / "a" / "v1"
    v1.mkdir(parents=True)
    (v1 / "index.html").write_text(html, encoding="utf-8")
    (v1 / "app.js").write_text(_APP_JS, encoding="utf-8")  # the demo's CSP allows no inline script
    return run(facts.extract_facts(design, "a", "v1", BRIEF))


@needs_chromium
def test_a_demo_with_three_faults_gets_one_finding_for_each(tmp_path):
    found = _facts_of(tmp_path, FAULTY)["checks"]
    assert sorted(c["rule"] for c in found) == ["off-center", "overlap", "popup-outside"], found
    for c in found:
        assert (c["screen"], c["state"]) == ("Main", "Empty")
        assert c["size"] == "360" and c["element"] and c["detail"]  # the first place: 360 comes before iphone-open
    by_rule = {c["rule"]: c for c in found}
    assert "Save changes" in by_rule["off-center"]["element"]
    assert "First" in by_rule["overlap"]["element"] and "Second" in by_rule["overlap"]["element"]
    assert "Open" in by_rule["popup-outside"]["element"] or "Open" in by_rule["popup-outside"]["detail"]
    assert all(c["rule"] in c["detail"] or c["detail"] for c in found)
    assert len(facts.check_warnings({"checks": found})) == 3


@needs_chromium
def test_the_same_demo_without_the_faults_gets_none(tmp_path):
    assert _facts_of(tmp_path, FIXED)["checks"] == []


def test_a_check_names_screen_state_size_and_element():
    line = checks.describe({"rule": "overlap", "screen": "Main", "state": "Empty", "size": "360", "element": "a|b", "detail": "a and b overlap"})
    assert "overlap" in line and "Main · Empty" in line and "360" in line and "a and b overlap" in line


def test_the_collector_keeps_the_first_place_of_a_rule_and_element():
    c = checks.Collector()
    item = {"rule": "overlap", "element": "a|b", "detail": "d"}
    c.add("Main", "Empty", "360", [item])
    c.add("Main", "Empty", "iphone-open", [item])
    c.add("Other", "", "360", [{"rule": "off-center", "element": "a", "detail": "d"}])
    assert [(f["rule"], f["size"]) for f in c.findings()] == [("overlap", "360"), ("off-center", "360")]


def test_the_rules_are_the_audits_rules():
    """One source (#1377): the studio runs the module the phone audit imports; the selectors are the audit's too."""
    src = layout_rules.rules_source()
    assert "function measureLayout" in src and "function measurePopups" in src and "export " not in src
    control, popup = layout_rules.selectors()
    assert '[role="menuitem"]' in control and '[role="menu"]' in popup
    assert set(checks.SIZES) == {"360", "iphone-open"}
