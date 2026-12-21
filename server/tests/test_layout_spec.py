"""#1061: the screens a design ticket owns, the plan's `## Layout` section and the layout gap (pure)."""

from __future__ import annotations

from pathlib import Path

from mifal.design_finish import ticket_body
from mifal.runtime import layout_spec
from mifal.schemas.studio import SplitScreen

REF = "1014-add-repo-browse-folders-create-folders-s"
REPO = Path(__file__).resolve().parents[2]
DESIGN_PATH = f"docs/design/{REF}/"


def shots_of(*names: str) -> list[dict]:
    import json

    index = json.loads((REPO / "docs" / "design" / REF / "screenshots" / "index.json").read_text(encoding="utf-8"))
    return [s for s in index["shots"] if s["screen"] in names and s["theme"] == "light"]


def body_1014(*names: str) -> str:
    shots = shots_of(*names)
    screens = sorted({(s["screen"], s["state"]) for s in shots})
    return f"<!-- mifal:design {REF} -->\n" + ticket_body(
        goal="Browse folders", acceptance=["It works"], screens=[SplitScreen(screen=a, state=b) for a, b in screens],
        out_of_scope=[], decided=[], design_path=DESIGN_PATH, shots=shots, has_ui=True,
    )


def first_screen() -> str:
    return shots_of(*{s["screen"] for s in [x for x in __import__("json").loads(
        (REPO / "docs" / "design" / REF / "screenshots" / "index.json").read_text())["shots"]]})[0]["screen"]


def test_owned_screens_carry_the_light_desktop_and_360_shots_that_exist_on_disk() -> None:
    body = body_1014(first_screen())
    screens = layout_spec.owned_screens(body, REPO)
    assert screens and all(set(s["shots"]) <= {"desktop", "360"} for s in screens)
    for s in screens:
        for path in s["shots"].values():
            assert Path(path).is_file() and "-light/" in path
    assert any({"desktop", "360"} == set(s["shots"]) for s in screens)


def test_a_shot_missing_on_disk_is_dropped_and_without_a_worktree_the_paths_stay_relative(tmp_path: Path) -> None:
    body = body_1014(first_screen())
    assert layout_spec.owned_screens(body, tmp_path) == []
    rel = layout_spec.owned_screens(body)
    assert rel and all(p.startswith(DESIGN_PATH) for s in rel for p in s["shots"].values())


def test_an_old_body_without_a_screens_section_owns_no_screens() -> None:
    assert layout_spec.owned_screens(f"<!-- mifal:design {REF} -->\n## Goal\n\nx\n") == []
    assert layout_spec.owned_screens(None) == []


def test_layout_section_is_the_text_up_to_the_next_heading() -> None:
    plan = "## Goal\n\nx\n\n## Layout\n\nDesktop: one column per level.\n\n## Tests\n\ny\n"
    assert layout_spec.layout_section(plan) == "Desktop: one column per level."
    assert layout_spec.layout_section("## Layout\n\nlast one") == "last one"


def test_layout_section_is_none_when_absent_or_empty() -> None:
    assert layout_spec.layout_section("## Goal\n\nx\n") is None
    assert layout_spec.layout_section("## Layout\n\n\n## Tests\n\ny") is None
    assert layout_spec.layout_section("") is None and layout_spec.layout_section(None) is None


def test_the_gap_is_a_design_ticket_with_screens_and_no_layout() -> None:
    body = body_1014(first_screen())
    assert layout_spec.has_layout_gap("## Goal\n\nx\n", body) is True
    assert layout_spec.has_layout_gap("## Layout\n\nDesktop: x.\n", body) is False
    assert layout_spec.has_layout_gap("## Layout\n\n\n## Tests\n", body) is True


def test_a_non_design_ticket_or_one_without_screens_never_has_a_gap() -> None:
    plain = ticket_body(
        goal="g", acceptance=["a"], screens=[SplitScreen(screen="S")], out_of_scope=[], decided=[],
        design_path=DESIGN_PATH, shots=shots_of(first_screen()), has_ui=True,
    )
    assert layout_spec.has_layout_gap("## Goal\n", plain) is False  # no design marker
    assert layout_spec.has_layout_gap("## Goal\n", f"<!-- mifal:design {REF} -->\n## Goal\n\nx") is False  # no screens


def test_links_outside_the_design_folder_never_reach_a_brief(tmp_path) -> None:
    shot = tmp_path / "docs" / "design" / "x" / "screenshots" / "360-light" / "a.png"
    shot.parent.mkdir(parents=True)
    shot.write_bytes(b"png")
    (tmp_path / "secret.txt").write_text("s")
    body = "\n".join([
        "## Screens and states",
        "- Ok · default: [360](docs/design/x/screenshots/360-light/a.png)",
        "- Up · default: [360](docs/design/x/screenshots/360-light/../../../../secret.txt)",
        f"- Abs · default: [360]({tmp_path}/docs/design/x/screenshots/360-light/a.png)",
        "- Etc · default: [360](/etc/passwd-light/x)",
    ])
    got = layout_spec.owned_screens(body, tmp_path)
    assert [s["screen"] for s in got] == ["Ok"]


def _body_with(path: str) -> str:
    return f"<!-- mifal:design x -->\n## Screens and states\n\n- Home · Empty: [desktop]({path})\n"


def test_a_webp_inside_docs_design_reaches_the_briefs_and_a_png_still_does(tmp_path: Path) -> None:
    shots = tmp_path / "docs" / "design" / "x" / "screenshots" / "desktop-light"
    shots.mkdir(parents=True)
    for name in ("a.webp", "a.png"):
        (shots / name).write_bytes(b"x")
        out = layout_spec.owned_screens(_body_with(f"docs/design/x/screenshots/desktop-light/{name}"), tmp_path)
        assert out and Path(out[0]["shots"]["desktop"]).name == name


def test_a_webp_outside_docs_design_is_refused(tmp_path: Path) -> None:
    other = tmp_path / "elsewhere" / "desktop-light"
    other.mkdir(parents=True)
    (other / "a.webp").write_bytes(b"x")
    assert layout_spec.owned_screens(_body_with("elsewhere/desktop-light/a.webp"), tmp_path) == []


_TICKET_LINES = [
    ("Challenge card", "Closed: worked / did not work / dismissed / not proven"),
    ("Settings: Challenger section", "on"),
    ("Settings: Challenger section", "off"),
    ("Challenge detail", "applied: expected effect, deadline, standing, end result"),
]


def _links(n: int) -> str:
    base = f"docs/design/x/screenshots/%s-light/a{n}.png"
    return f"[360]({base % '360'}) · [desktop]({base % 'desktop'})"


def _colon_body() -> str:
    lines = [f"- {s} · {st}: {_links(i)}" for i, (s, st) in enumerate(_TICKET_LINES)]
    return "## Goal\n\nx\n\n## Screens and states\n\n" + "\n".join(lines) + "\n\n## Acceptance\n"


def test_a_colon_inside_a_screen_or_state_name_is_kept() -> None:
    got = [(s["screen"], s["state"]) for s in layout_spec.owned_screens(_colon_body())]
    assert got == _TICKET_LINES


def test_the_name_still_ends_at_the_first_colon_without_a_link_or_without_a_colon_before_it() -> None:
    body = "## Screens and states\n\n- Plain · on: [360](docs/design/x/screenshots/360-light/a.png)\n- Odd: x [360](docs/design/x/screenshots/360-light/b.png)\n- No colon [360](docs/design/x/screenshots/360-light/c.png)\n"
    got = [(s["screen"], s["state"]) for s in layout_spec.owned_screens(body)]
    assert got == [("Plain", "on"), ("Odd", "")]


def test_ticket_body_with_colons_in_names_is_read_back_with_the_same_names() -> None:
    shots = [
        {"screen": "Settings: Challenger section", "state": "on: with a cap", "viewport": vp, "theme": "light",
         "file": "a.png"}
        for vp in ("360", "desktop")
    ]
    body = ticket_body(
        goal="g", acceptance=["ok"], screens=[SplitScreen(screen="Settings: Challenger section", state="on: with a cap")],
        out_of_scope=[], decided=[], design_path=DESIGN_PATH, shots=shots, has_ui=True,
    )
    got = layout_spec.owned_screens(body)
    assert [(s["screen"], s["state"]) for s in got] == [("Settings: Challenger section", "on: with a cap")]
