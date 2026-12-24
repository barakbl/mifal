"""Feature design 6/8: the screenshot plan, the files and route, and (with Chromium) the real shots."""

from __future__ import annotations

import struct

import pytest
from api_helpers import R, app_client, ctx_of, stub_factory
from test_design_run import run
from test_design_serve import _parked, stub  # noqa: F401 - `stub` is a fixture

from mifal import design_shots as shots
from mifal.config import Project
from mifal.design_brief import parse_brief_markdown
from mifal.runtime import design_state as ds
from mifal.runtime.agent_fake import _FAKE_APP_JS
from mifal.runtime.paths import RuntimePaths
from mifal.smoke.flows import chromium_installed, node_available

needs_chromium = pytest.mark.skipif(
    not (node_available() and chromium_installed()), reason="Playwright driver or Chromium is not installed"
)

BRIEF = (
    "# Settings\n<!-- has-ui: true -->\n\n## Screens\n- **Main screen**: the list\n  - Empty\n  - Error\n- **Detail**: one item\n"
)


def test_the_plan_is_every_state_by_viewport_and_theme():
    items = shots.plan_shots(parse_brief_markdown(BRIEF))
    assert [i.file for i in items] == ["main-screen--empty.png", "main-screen--error.png", "detail--default.png"]
    assert [i.hash for i in items] == [
        "#screen=main-screen&state=empty", "#screen=main-screen&state=error", "#screen=detail",
    ]
    combos = shots.matrix(items)
    assert len(combos) == 3 * 5  # 360 and desktop in light and dark, the open iPhone in light only (#1377)
    assert {(v, t) for _, v, t in combos} == {
        ("360", "light"), ("360", "dark"), ("iphone-open", "light"), ("desktop", "light"), ("desktop", "dark"),
    }


def test_slugs_are_safe_and_names_that_collide_stay_apart():
    assert shots.slug("Main / Screen ../x") == "main-screen-x"
    assert shots.slug("???") == "x"
    brief = parse_brief_markdown("# T\n\n## Screens\n- **A b**\n- **A-b**\n")
    assert [i.file for i in shots.plan_shots(brief)] == ["a-b--default.png", "a-b-2--default.png"]
    assert shots.MAX_ITEMS == 150


def test_every_state_of_a_big_brief_is_planned(monkeypatch):
    brief = parse_brief_markdown(
        "# T\n\n## Screens\n" + "".join(f"- **S{i}**\n" + "".join(f"  - st{k}\n" for k in range(7)) for i in range(10))
    )
    assert len(shots.plan_shots(brief)) == 70 and len(shots.all_shot_items(brief)) == 70
    monkeypatch.setattr(shots, "MAX_ITEMS", 5)
    assert len(shots.plan_shots(brief)) == 5 and len(shots.all_shot_items(brief)) == 70


def test_a_brief_without_screens_still_gets_one_shot():
    items = shots.plan_shots(parse_brief_markdown("# T\n"))
    assert len(items) == 1 and items[0].hash == "" and items[0].file == "demo--default.png"


async def _fake_shooter(design, option, version, items, out):
    made = []
    for item, viewport, theme in shots.matrix(items):
        folder = out / f"{viewport}-{theme}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / item.file).write_bytes(shots.TINY_PNG)
        made.append({"screen": item.screen, "state": item.state, "viewport": viewport, "theme": theme, "file": item.file, "reached": True})
    return made


def test_unreached_is_none_without_shots_and_names_what_no_shot_reached():
    items = shots.plan_shots(parse_brief_markdown(BRIEF))
    assert shots.unreached({}, items) is None
    assert shots.unreached({"status": "unavailable"}, items) is None
    one = items[0]
    index = {"status": "ok", "shots": [
        {"screen": i.screen, "state": i.state, "viewport": "360", "theme": "light", "file": i.file, "reached": i is not one,
         "why": "showed Home" if i is one else ""}
        for i in items
    ]}
    assert shots.unreached(index, items) == [(one, "showed Home")]


def test_take_shots_writes_every_state_viewport_and_theme_to_the_index(tmp_path, monkeypatch):
    monkeypatch.setattr(shots, "SHOOTER", _fake_shooter)
    design = tmp_path / "design"
    index = run(shots.take_shots(design, "a", "v1", parse_brief_markdown(BRIEF)))
    assert index["status"] == "ok" and len(index["shots"]) == 15 and index["touch"] is True
    assert shots.read_index(design, "a", "v1")["shots"] == index["shots"]
    for s in index["shots"]:
        assert ds.shot_file(design, "a", "v1", s["viewport"], s["theme"], s["file"]) is not None


def test_no_chromium_is_unavailable_not_an_error(tmp_path, monkeypatch):
    async def missing(*_a):
        raise shots.ChromiumMissing(f"Chromium is not installed ({shots.INSTALL_HINT})")

    monkeypatch.setattr(shots, "SHOOTER", missing)
    index = run(shots.take_shots(tmp_path / "design", "a", "v1", parse_brief_markdown(BRIEF)))
    assert index["status"] == "unavailable" and "playwright install chromium" in index["error"] and index["shots"] == []


def test_another_failure_is_failed_with_the_message(tmp_path, monkeypatch):
    async def boom(*_a):
        raise RuntimeError("page crashed")

    monkeypatch.setattr(shots, "SHOOTER", boom)
    index = run(shots.take_shots(tmp_path / "design", "a", "v1", parse_brief_markdown(BRIEF)))
    assert index["status"] == "failed" and "page crashed" in index["error"]


# -- the route ---------------------------------------------------------------------------------------------

@pytest.fixture
def api(project: Project, web_dist, stub):  # noqa: F811
    with app_client(project, web_dist, runtime_factory=stub_factory(stub)) as c:
        _parked(project, ctx_of(c).engine)
        yield c


def _shots_dir(project: Project):
    return RuntimePaths(project).design_dir("5", 1) / "shots" / "a" / "v1"


def test_a_screenshot_is_served_as_a_png_and_nothing_else(api, project):
    folder = _shots_dir(project) / "360-light"
    folder.mkdir(parents=True)
    (folder / "main--default.png").write_bytes(shots.TINY_PNG)
    (folder / "notes.txt").write_text("x")
    url = f"{R}/issues/5/design/options/a/versions/v1/screenshots"
    ok = api.get(f"{url}/360/light/main--default.png")
    assert ok.status_code == 200 and ok.headers["content-type"] == "image/png" and ok.content == shots.TINY_PNG
    assert ok.headers["x-content-type-options"] == "nosniff"
    for bad in ("360/light/notes.txt", "360/light/%2e%2e%2fx.png", "999/light/main--default.png", "360/neon/main--default.png",
                "360/light/missing.png", "360/light/Main--default.png"):
        assert api.get(f"{url}/{bad}").status_code == 404, bad
    link = folder / "link--default.png"
    link.symlink_to(folder / "main--default.png")
    assert api.get(f"{url}/360/light/link--default.png").status_code == 404


def test_the_open_iphone_shot_is_served_in_light_and_there_is_none_in_dark(api, project):
    folder = _shots_dir(project) / "iphone-open-light"
    folder.mkdir(parents=True)
    (folder / "main--default.png").write_bytes(shots.TINY_PNG)
    url = f"{R}/issues/5/design/options/a/versions/v1/screenshots"
    ok = api.get(f"{url}/iphone-open/light/main--default.png")
    assert ok.status_code == 200 and ok.headers["content-type"] == "image/png" and ok.content == shots.TINY_PNG
    assert api.get(f"{url}/iphone-open/dark/main--default.png").status_code == 404
    assert api.get(f"{url}/iphone-closed/light/main--default.png").status_code == 404  # a Focus view size only: no shots


def test_the_shots_state_is_none_before_any_shot(api):
    r = api.get(f"{R}/issues/5/design/options/a/versions/v1/screenshots")
    assert r.status_code == 200 and r.json()["status"] == "none" and r.json()["shots"] == []


# -- the real browser ----------------------------------------------------------------------------------------

def _png_width(path) -> int:
    return struct.unpack(">I", path.read_bytes()[16:20])[0]


@needs_chromium
def test_the_demo_is_shot_at_360_iphone_open_and_desktop(tmp_path, monkeypatch):
    monkeypatch.setattr(shots, "SHOOTER", None)  # the real Chromium
    design = tmp_path / "design"
    v1 = design / "options" / "a" / "v1"
    v1.mkdir(parents=True)
    brief = parse_brief_markdown(BRIEF)
    body = "".join(
        f'<section data-screen="{s.name}"><h2>{s.name}</h2>'
        + "".join(f'<div data-state="{st}">{st}</div>' for st in s.states) + "</section>"
        for s in brief.screens
    )
    (v1 / "index.html").write_text(
        f'<!doctype html><html><head><meta charset="utf-8"><link rel="stylesheet" href="style.css"></head><body>{body}'
        '<script src="app.js"></script></body></html>', encoding="utf-8",
    )
    (v1 / "style.css").write_text("body{font-family:system-ui}@media (prefers-color-scheme:dark){body{background:#111;color:#eee}}")
    (v1 / "app.js").write_text(_FAKE_APP_JS)
    index = run(shots.take_shots(design, "a", "v1", brief))
    assert index["status"] == "ok", index["error"]
    assert len(index["shots"]) == 15 and all(s["reached"] for s in index["shots"])
    narrow = ds.shot_file(design, "a", "v1", "360", "light", "main-screen--empty.png")
    wide = ds.shot_file(design, "a", "v1", "desktop", "light", "main-screen--empty.png")
    assert narrow is not None and wide is not None and narrow.stat().st_size > 0
    assert _png_width(narrow) == 360 and _png_width(wide) == 1280
    assert ds.shot_file(design, "a", "v1", "360", "dark", "detail--default.png") is not None
    # a state the demo cannot show is still shot, and flagged
    again = run(shots.take_shots(design, "a", "v1", parse_brief_markdown("# T\n\n## Screens\n- **Detail**\n  - Nope\n")))
    assert again["status"] == "ok" and [s["reached"] for s in again["shots"]] == [False] * 5


def test_the_shot_script_hides_the_demos_state_switcher():
    import inspect

    assert "[data-mifal-scaffold]" in shots.SCAFFOLD_CSS and "display:none!important" in shots.SCAFFOLD_CSS
    source = inspect.getsource(shots._playwright_shooter)
    # injected before the reached check and the screenshot: the switcher is neither counted nor shown
    assert source.index("add_style_tag(content=SCAFFOLD_CSS)") < source.index("_REACHED_JS") < source.index("page.screenshot")


@needs_chromium
def test_a_switcher_marked_as_scaffold_is_hidden_and_does_not_make_a_state_reached(tmp_path, monkeypatch):
    monkeypatch.setattr(shots, "SHOOTER", None)  # the real Chromium
    design = tmp_path / "design"
    v1 = design / "options" / "a" / "v1"
    v1.mkdir(parents=True)
    (v1 / "index.html").write_text(
        '<!doctype html><html><body><nav data-mifal-scaffold style="height:300px"><button data-state="Nope">Nope</button></nav>'
        '<section data-screen="Detail"><div data-state="Default">Default</div></section></body></html>', encoding="utf-8",
    )
    brief = parse_brief_markdown("# T\n\n## Screens\n- **Detail**\n  - Default\n  - Nope\n")
    index = run(shots.take_shots(design, "a", "v1", brief))
    assert index["status"] == "ok", index["error"]
    assert {s["state"]: s["reached"] for s in index["shots"]} == {"Default": True, "Nope": False}  # only the switcher has Nope
    shot = ds.shot_file(design, "a", "v1", "360", "light", "detail--default.png")
    assert shot is not None and struct.unpack(">I", shot.read_bytes()[20:24])[0] <= 740  # the 300 px bar is not in the picture


def test_the_bulk_decision_route_validates_its_body(api):
    url = f"{R}/issues/5/design/options/a/versions/v1/review/decisions"
    assert api.post(url, json={"action": "reject", "pin_ids": [], "reason": "x"}).status_code == 422
    assert api.post(url, json={"action": "drop", "pin_ids": ["p1"]}).status_code == 422
    assert api.post(url, json={"action": "carry", "pin_ids": [f"p{i}" for i in range(101)]}).status_code == 422
    # one request decides what it can and names what it could not (here: no such pin), never a 4xx for the whole call
    ok = api.post(url, json={"action": "carry", "pin_ids": ["p1"]})
    assert ok.status_code == 200 and ok.json() == {"decided": [], "skipped": [{"id": "p1", "error": "no such change"}]}
    assert api.post(url, json={"action": "reject", "pin_ids": ["p1"], "reason": ""}).status_code == 422


def test_why_text_names_the_url_what_was_found_and_the_console_error():
    text = shots.why_text("http://demo.invalid/index.html#screen=a&state=b", ["a"], ["c"], ["boom", "later"])
    assert "index.html#screen=a&state=b" in text and "screen=[a]" in text and "state=[c]" in text
    assert "console error: boom" in text and "later" not in text
    assert "console error" not in shots.why_text("u", [], [], [])



def test_a_trailing_explanation_is_not_part_of_the_slug():
    assert shots.slug("no active agents (Start disabled, with explanation)") == "no-active-agents"
    assert shots.slug("Daily start (repo page)") == "daily-start"
    assert shots.slug("(all)") == "all"
    assert shots.slug("Step (1) of 2") == "step-1-of-2"


def test_states_that_share_a_slug_are_flagged():
    from mifal.schemas import BriefScreen, DesignBrief

    def brief(*states: str) -> DesignBrief:
        return DesignBrief(title="T", screens=[BriefScreen(name="List", states=list(states))])

    warnings = shots.duplicate_state_slugs(brief("empty (first run)", "empty (after delete)", "full"))
    assert len(warnings) == 1 and "empty (first run)" in warnings[0] and "empty (after delete)" in warnings[0]
    assert shots.duplicate_state_slugs(brief("empty", "full")) == []


@needs_chromium
def test_a_coarse_pointer_style_shows_at_360_and_iphone_open_but_not_on_desktop(tmp_path, monkeypatch):
    from PIL import Image

    monkeypatch.setattr(shots, "SHOOTER", None)  # the real Chromium
    design = tmp_path / "design"
    v1 = design / "options" / "a" / "v1"
    v1.mkdir(parents=True)
    (v1 / "index.html").write_text(
        '<!doctype html><html><head><meta charset="utf-8"><style>body{margin:0;background:#fff}'
        '@media (pointer: coarse){body{background:rgb(255,0,0)}}</style></head>'
        '<body><section data-screen="Detail"><p>Hi</p></section></body></html>', encoding="utf-8",
    )
    index = run(shots.take_shots(design, "a", "v1", parse_brief_markdown("# T\n\n## Screens\n- **Detail**\n")))
    assert index["status"] == "ok", index["error"]

    def corner(viewport: str) -> tuple[int, int, int]:
        path = ds.shot_file(design, "a", "v1", viewport, "light", "detail--default.png")
        assert path is not None
        with Image.open(path) as img:
            return img.convert("RGB").getpixel((img.width - 2, img.height - 2))

    assert corner("360") == (255, 0, 0) and corner("iphone-open") == (255, 0, 0)
    assert corner("desktop") == (255, 255, 255)
    wide = ds.shot_file(design, "a", "v1", "iphone-open", "light", "detail--default.png")
    assert wide is not None and _png_width(wide) == 951
    assert ds.shot_file(design, "a", "v1", "iphone-open", "dark", "detail--default.png") is None  # light only


def test_the_phone_sizes_are_one_list():
    """The studio's sizes and the phone audit's (web/e2e/phone-audit-rules.ts) come from layout_rules/sizes.json (#1377)."""
    import json
    import re
    from pathlib import Path

    from mifal import layout_rules, phone_audit

    sizes = layout_rules.sizes()
    assert shots.VIEWPORT_SIZES["iphone-open"] == sizes["iphone-open"] == (951, 669)
    assert sizes["iphone-closed"] == (466, 678)
    ts = (Path(__file__).resolve().parents[2] / "web" / "e2e" / "phone-audit-rules.ts").read_text(encoding="utf-8")
    for name, (w, h) in sizes.items():
        assert re.search(rf"name: '{name}', width: {w}, height: {h},", ts), name
    from_json = json.loads((Path(layout_rules.__file__).parent / "sizes.json").read_text(encoding="utf-8"))
    assert {k: (v["width"], v["height"]) for k, v in from_json.items()} == sizes
    assert set(phone_audit.IPHONE_SIZES) == set(sizes)
    assert {n: str(w) for n, (w, _) in sizes.items()} == phone_audit.IPHONE_WIDTHS
