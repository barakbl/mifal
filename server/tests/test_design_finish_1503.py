"""#1503: Finish lists only what needs the person. The shared frame is not reported as missing on the other screens, a
criterion that names a requirement of another ticket is repaired in mifal's own draft, and a demo with its own theme file
says so instead of "neutral"."""

from __future__ import annotations

from types import SimpleNamespace

from mifal import design_finish as df
from mifal.design_finish import facts_problems, repair_criteria
from mifal.design_profile import NEUTRAL_CSS, own_theme
from mifal.schemas import Requirement

SCREENS = [f"Screen {i}" for i in range(1, 9)]  # Screen 1 is the frame's
FRAME_TEXT = "the sidebar on the left (Dashboard, Plans) and the bottom tabs Home and Plans"


def _cell(panes=(), tabs=()):
    return {
        "desktop": {"columns": [], "tabs": [], "panes": [{"side": "left", "width": 240, "label": p} for p in panes], "dialogs": []},
        "phone": {"columns": [], "tabs": list(tabs), "panes": [], "dialogs": []},
    }


def facts(n_with_frame: int = 8):
    screens = {}
    for i, name in enumerate(SCREENS):
        shown = i < n_with_frame
        screens[name] = {"states": {"": _cell(["Menu 3"] if shown else [], ["Home", "Plans"] if shown else [])}}
    return {"screens": screens}


def ticket(key, title, screen, desktop, phone="one column", body_extra=""):
    body = (
        f"## Acceptance criteria\n\n- It works\n\n## Screens and states\n\n- {screen}: [desktop](x.webp)\n\n## Layout\n\n"
        f"### {screen}\n\n- Surface: page\n- Desktop: {desktop}\n- Phone (360): {phone}\n{body_extra}"
    )
    return SimpleNamespace(key=key, title=title, body=body, backend=False, requirements=[])


def tickets(frame_title="Frame and navigation", frame_desktop=FRAME_TEXT):
    out = [ticket("t1", frame_title, SCREENS[0], frame_desktop, "the bottom tabs Home and Plans")]
    out += [ticket(f"t{i + 1}", f"Build {s}", s, "a list") for i, s in enumerate(SCREENS) if i > 0]
    return out


def reported(ts, fx=None, overrides=None):
    return facts_problems(fx or facts(), ts, SCREENS)


def test_the_frame_ticket_describes_the_sidebar_and_tabs_once():
    got = reported(tickets())
    assert got == {}


def test_without_a_frame_ticket_every_screen_is_still_reported():
    got = reported(tickets(frame_title="Build Screen 1"))
    # Screen 1 describes the frame too, but its title is no frame: the others are reported
    assert set(got) >= set(SCREENS[1:])
    assert any("left pane" in p for p in got["Screen 2"]) and any("tabs Home, Plans" in p for p in got["Screen 2"])


def test_a_frame_layout_that_leaves_out_the_sidebar_and_tabs_does_not_excuse_them():
    got = reported(tickets(frame_desktop="a header and a list"))
    assert set(got) == set(SCREENS)


def test_a_pane_that_is_not_the_frame_is_still_reported():
    fx = facts()
    fx["screens"]["Screen 3"]["states"][""]["desktop"]["panes"].append({"side": "right", "width": 300, "label": "Details"})
    got = reported(tickets(), fx)
    assert list(got) == ["Screen 3"] and "right pane" in got["Screen 3"][0]


def test_a_right_pane_on_every_screen_is_not_excused_by_a_navigation_word():
    fx = facts()
    for name in SCREENS:
        fx["screens"][name]["states"][""]["desktop"]["panes"].append({"side": "right", "width": 300, "label": "Details"})
    got = reported(tickets(), fx)
    assert set(got) == set(SCREENS[1:]) and all("right pane" in got[s][0] for s in got)
    # the frame naming it by its label excuses it
    got = reported(tickets(frame_desktop=FRAME_TEXT + " and the Details pane on the right"), fx)
    assert got == {}


def test_a_tab_on_half_of_the_screens_or_fewer_is_not_the_frame():
    got = reported(tickets(), facts(n_with_frame=4))
    assert set(got) == set(SCREENS[1:4])  # only the screens that show the parts are reported
    assert "Screen 5" not in got


def reqs():
    return [Requirement(id=f"R{i}", text=f"Requirement {i} says [R1] too" if i == 5 else f"Requirement {i}", kind="data") for i in range(1, 7)]


def draft(key, owns, criteria):
    body = "## Goal\n\nx\n\n## Acceptance criteria\n\n" + "".join(f"- {c}\n" for c in criteria) + "\n## Out of scope\n\n- none\n"
    return SimpleNamespace(key=key, title=key, body=body, backend=False, requirements=list(owns), screens=[], flows=[])


def test_a_foreign_reference_in_a_draft_is_replaced_by_the_requirements_words():
    rs = reqs()
    drafts = [draft("a", ["R1", "R2"], ["Shows [R1]", "Shows [R3] and [R5]"]), draft("b", ["R3", "R4", "R5"], ["Shows [R4]"])]
    notes = repair_criteria(rs, drafts)
    assert len(notes) == 2 and all("replaced by the requirement's words" in n for n in notes)
    a = drafts[0].body
    assert "- Shows [R1]" in a  # its own
    assert "- Shows “Requirement 3” and “Requirement 5 says R1 too”" in a
    assert "[R3]" not in a and "[R5]" not in a
    assert df.criteria_conflicts(rs, drafts) == []


def test_a_reference_the_person_writes_is_still_refused():
    rs = reqs()
    drafts = [draft("a", ["R1"], ["Shows [R3]"]), draft("b", ["R3"], ["Shows [R3]"][:0])]
    assert len(df.criteria_problems(rs, drafts)) == 1  # repair_criteria is only called on mifal's own draft


def test_a_reference_the_owner_names_too_stays():
    rs = reqs()
    drafts = [draft("a", ["R1"], ["Shows [R3]"]), draft("b", ["R3"], ["Shows [R3]"])]
    assert repair_criteria(rs, drafts) == []


def test_own_theme(tmp_path):
    demo = tmp_path / "demo"
    demo.mkdir()
    (demo / "style.css").write_text("body { color: red; }")
    assert own_theme(demo, NEUTRAL_CSS) is None  # a style.css alone is not a theme file
    (demo / "theme.css").write_text(NEUTRAL_CSS)
    assert own_theme(demo, NEUTRAL_CSS) is None  # a copy of the neutral css
    (demo / "theme.css").write_text(":root { --brand: #e11d48; font-family: Fraunces; }")
    assert own_theme(demo, NEUTRAL_CSS) == "theme.css"
    assert own_theme(demo, ":root { --brand: #e11d48; font-family: Fraunces; }") is None  # it is the repo's own look
    assert own_theme(tmp_path / "missing", NEUTRAL_CSS) is None


def test_own_theme_ignores_a_symlink_and_reads_a_changed_design_profile(tmp_path):
    demo = tmp_path / "demo"
    demo.mkdir()
    real = tmp_path / "outside.css"
    real.write_text(":root { --brand: #e11d48; }")
    (demo / "theme.css").symlink_to(real)
    assert own_theme(demo, NEUTRAL_CSS) is None
    (demo / "design-profile.css").write_text(":root { --brand: #0ea5e9; }")
    assert own_theme(demo, NEUTRAL_CSS) == "design-profile.css"
    assert own_theme(demo, ":root { --other: #000; }") is None  # the repo has a real look: neutral does not apply


def test_the_look_line_names_the_theme_path():
    assert df.OWN_LOOK.format(path="docs/design/1-x/demo/theme.css").count("demo/theme.css") == 1
    body = df.ticket_body(
        goal="g", acceptance=[], screens=[df.SplitScreen(screen="S", state="")], out_of_scope=[], decided=[],
        design_path="docs/design/1-x/", shots=[], has_ui=True, look=df.OWN_LOOK.format(path="docs/design/1-x/demo/theme.css"),
    )
    assert "`docs/design/1-x/demo/theme.css`" in body and df.NEUTRAL_LOOK not in body


# -- a saved proposal of the reported shape, opened later ------------------------------------------------------

def test_a_saved_list_is_repaired_when_opened_and_the_file_stays_as_it_was(tmp_path):
    import hashlib
    import json

    from test_design_finish import Calls, ready  # noqa: F401
    from test_design_finish_1416 import KEYS, R_WORDING, agent_split, as_request, flows, BRIEF
    from test_design_run import run

    from mifal import design_finish as dfin

    async def main(monkeypatch):
        h, studio, rv, fin, n = await ready(tmp_path, brief=BRIEF)

        async def extract(*_a):
            return flows(), ""

        monkeypatch.setattr(dfin, "extract", extract)
        real = studio.execute_job

        async def execute(*a, **k):
            done, result = await real(*a, **k)
            if result is not None:
                result.structured = agent_split()
            return done, result

        monkeypatch.setattr(studio, "execute_job", execute)
        prop = await fin.propose(n)
        c = fin._ctx(n, "a", None, gate=False)
        # the list as an older mifal saved it: the neutral sentence, and a criterion that names another ticket's requirement
        path = c.design / dfin.SPLIT_JSON
        data = json.loads(path.read_text())
        for t in data["tickets"]:
            t["body"] = t["body"].replace(dfin.OWN_LOOK.format(path=""), "")
            t["body"] += "\n" + dfin.NEUTRAL_LOOK + "\n"
            if t["key"] == "verdict":
                t["body"] = t["body"].replace(f"[{R_WORDING}]", "the wording")  # its owner no longer names it
            if t["key"] == "before":
                t["body"] = t["body"].replace("## Acceptance criteria\n\n", f"## Acceptance criteria\n\n- Shows [{R_WORDING}] too\n", 1)
        path.write_text(json.dumps(data))
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        demo = fin.b._version_dir(c.design, c.option, c.version)
        (demo / "theme.css").write_text(":root { --brand: #e11d48; font-family: Fraunces; }")

        saved = fin.saved_split(n)
        assert saved is not None
        assert any("a criterion named [R9]" in x and "replaced by the requirement's words" in x for x in saved.notes)
        own = f"{c.path}demo/theme.css"
        assert all(own in t.body and dfin.NEUTRAL_LOOK not in t.body for t in saved.tickets)
        assert "[R9]" not in next(t for t in saved.tickets if t.key == "before").body
        check = await fin.check_split_for(n, as_request(saved))
        assert [b for b in check.blockers if b.kind in ("owner", "scope", "criteria", "flow", "facts")] == []
        assert hashlib.sha256(path.read_bytes()).hexdigest() == before and saved.fingerprint == prop.fingerprint
        # a real gap is still refused: a requirement no ticket owns
        gap = as_request(saved)
        for t in gap.tickets:
            t.requirements = [r for r in t.requirements if r != R_WORDING]
        assert any(b.kind == "owner" for b in (await fin.check_split_for(n, gap)).blockers)
        await h.rt.stop()
        assert KEYS

    import pytest as _pt
    mp = _pt.MonkeyPatch()
    try:
        run(main(mp))
    finally:
        mp.undo()


# -- the reported shape: 140 requirements, a frame, 3 foreign references, a demo with its own theme ---------------

FRAME_SCREEN = "Frame"
BIG_SCREENS = [FRAME_SCREEN, "Experiment list", "New experiment form", "Plan step", "Verdict", "Attention entry", "Lab page", "Progress"]
BIG_KEYS = ["frame", "list", "form", "before", "verdict", "attention", "lab", "progress"]
BIG_BRIEF = (
    "# Lab experiments\n<!-- has-ui: true -->\n\n## Goals\n- Run experiments\n\n## Screens\n"
    + "".join(f"- **{s}**: {s.lower()}\n" for s in BIG_SCREENS)
    + "\n## Data shown\n" + "".join(f"- Item {i} of the lab data\n" for i in range(1, 41))
    + "\n## Constraints\n" + "".join(f"- Constraint {i} of the lab\n" for i in range(1, 31))
)
FRAME_DESKTOP = "the sidebar on the left (Menu) and the bottom tabs Home and Plans"


def _big_facts():
    return {"screens": {n: {"states": {"": _cell(["Menu 3"], ["Home", "Plans"])}} for n in BIG_SCREENS}}  # on every screen


def _big_split(frame_layout=True):
    from test_design_finish_1416 import lay

    tickets = []
    for key, screen in zip(BIG_KEYS, BIG_SCREENS):
        title = "Frame and navigation" if key == "frame" else f"Build {screen}"
        entry = lay(screen)
        entry["look"] = [f"Row {i} of {screen} has a thin divider" for i in range(1, 11)]  # 80 layout requirements
        if key == "frame" and frame_layout:
            entry["desktop"], entry["phone"] = FRAME_DESKTOP, "the bottom tabs Home and Plans"
        tickets.append({
            "key": key, "title": title, "goal": f"Build the {screen.lower()}", "acceptance": ["It works"],
            "screens": [{"screen": screen, "state": ""}], "layout": [entry], "out_of_scope": [], "blocked_by": [],
        })
    # the owner of the Plan step builds the Experiment list screen (R2); the Verdict ticket's criterion names it too
    by = {t["key"]: t for t in tickets}
    by["list"]["requirements"] = ["R2"]
    by["verdict"]["acceptance"] = ["It works", "Shows [R2]"]  # R2: the Experiment list screen, built by the list ticket
    return {"tickets": tickets}


def test_a_saved_list_of_140_requirements_with_a_frame_is_clean_and_loses_the_frame_when_its_text_goes(tmp_path):
    import json

    from test_design_finish import ready
    from test_design_finish_1416 import as_request
    from test_design_run import run

    from mifal import design_finish as dfin

    async def main(monkeypatch):
        h, studio, rv, fin, n = await ready(tmp_path, brief=BIG_BRIEF)
        c = fin._ctx(n, "a", None, gate=False)
        demo = fin.b._version_dir(c.design, c.option, c.version)
        (demo / "theme.css").write_text(":root { --brand: #e11d48; font-family: Fraunces; }")  # before propose
        monkeypatch.setattr(dfin, "read_facts", lambda *_a: _big_facts())

        async def load(*_a):
            return _big_facts()

        monkeypatch.setattr(dfin, "load_facts", load)

        async def extract(*_a):
            return [], ""

        monkeypatch.setattr(dfin, "extract", extract)
        real = studio.execute_job

        async def execute(*a, **k):
            done, result = await real(*a, **k)
            if result is not None:
                result.structured = _big_split()
            return done, result

        monkeypatch.setattr(studio, "execute_job", execute)
        prop = await fin.propose(n)
        own = f"{c.path}demo/theme.css"
        assert len(prop.requirements) >= 140
        # a new proposal says to use the demo's theme, not the neutral sentence
        assert all(own in t.body and dfin.NEUTRAL_LOOK not in t.body for t in prop.tickets)
        assert prop.layout_problems == {}
        # the draft's foreign reference is repaired before the person sees the list, and the list says so
        assert any("a criterion named [R2]" in x for x in prop.notes)
        assert "[R2]" not in next(t for t in prop.tickets if t.key == "verdict").body.split("## Acceptance criteria")[1].split("\n## ")[0]

        # the list as an older mifal saved it: the neutral sentence, and three criteria that name another ticket's requirement
        path = c.design / dfin.SPLIT_JSON
        data = json.loads(path.read_text())
        by = {t["key"]: t for t in data["tickets"]}
        foreign = [(k, r) for k in ("form", "before", "verdict") for r in [next(r for t in data["tickets"] if t["key"] != k for r in t["requirements"])]]
        assert len(foreign) == 3
        for t in data["tickets"]:
            t["body"] = t["body"].replace(own, "").replace(dfin.OWN_LOOK.format(path=""), "") + "\n" + dfin.NEUTRAL_LOOK + "\n"
        owners = {k: t["requirements"] for k, t in by.items()}
        picked = []
        for key, _ in foreign:
            rid = next(r for k, rs in owners.items() if k != key for r in rs if r not in picked)
            picked.append(rid)
            by[key]["body"] = by[key]["body"].replace("## Acceptance criteria\n\n", f"## Acceptance criteria\n\n- Shows [{rid}] too\n", 1)
        path.write_text(json.dumps(data))

        saved = fin.saved_split(n)
        assert saved is not None and len(saved.requirements) >= 140
        repairs = [x for x in saved.notes if "replaced by the requirement's words" in x]
        assert len(repairs) == 1 + 3  # the draft's own note (kept in the file) and the 3 references added above
        for (key, _), rid in zip(foreign, picked):  # the criterion of the referring ticket holds words now, not the id
            crit = next(t for t in saved.tickets if t.key == key).body.split("## Acceptance criteria", 1)[1].split("\n## ", 1)[0]
            assert f"[{rid}]" not in crit
        check = await fin.check_split_for(n, as_request(saved))
        assert [b for b in check.blockers if b.kind in ("owner", "scope", "criteria", "facts")] == []

        # the frame text goes: the 7 other screens are reported again
        bare = as_request(saved)
        frame = next(t for t in bare.tickets if t.key == "frame")
        frame.body = frame.body.replace(FRAME_DESKTOP, "a plain page").replace("the bottom tabs Home and Plans", "one column")
        again = await fin.check_split_for(n, bare)
        assert sorted({b.screen for b in again.blockers if b.kind == "facts"}) == sorted(BIG_SCREENS)  # the 7 reports, and the frame itself
        await h.rt.stop()

    import pytest as _pt
    mp = _pt.MonkeyPatch()
    try:
        run(main(mp))
    finally:
        mp.undo()
