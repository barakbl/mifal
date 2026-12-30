"""#1416: the Finish list. mifal places the requirements by what the criteria name, repairs what it can, says what is left in
three groups, writes a carried finding into one ticket, understands "not a modal" and notices a list that is out of date."""

from __future__ import annotations

import pytest
from test_design_finish import NO_UI, Calls, no_ui, ready
from test_design_review import dismiss, fake_shots  # noqa: F401  (autouse fixture)
from test_design_run import run

from mifal import design_changes as dc
from mifal import design_finish as df
from mifal import design_spec as spec
from mifal.design_layout_check import screen_problems
from mifal.schemas import ApproveBriefRequest, Flow, FinishRequest, FinishTicket, Requirement, SplitDraft, SplitScreen

SCREENS = ["Experiment list", "New experiment form", "Plan step", "Verdict", "Attention entry", "Lab page", "Progress"]
KEYS = ["list", "form", "before", "verdict", "attention", "lab", "progress"]

BRIEF = (
    "# Lab experiments\n<!-- has-ui: true -->\n\n## Goals\n- Run experiments\n\n## Screens\n"
    + "".join(f"- **{s}**: {s.lower()}\n" for s in SCREENS)
    + "\n## Data shown\n- Hypothesis, metric and stop rule\n- Verdict wording for each outcome\n- Cost estimate of a run\n"
    "\n## Constraints\n- Mobile\n\n## Carry into implementation\n"
    "- Experiment list rows jump when a run finishes\n- Verdict buttons are too small to tap\n"
)
R_HYPOTHESIS, R_WORDING, R_COST = "R8", "R9", "R10"
R_LIST_NEW, R_ANY_VERDICT, R_ANY_PLAN = "R12", "R13", "R14"
R_JUMP, R_SMALL = "R15", "R16"


def flows() -> list[Flow]:
    def f(fid: str, frm: str, to: str, label: str) -> Flow:
        return Flow.model_validate({"id": fid, "from": {"screen": frm, "element": {"label": label}}, "to": {"screen": to}})

    return [
        f("f1", "Experiment list", "New experiment form", "New"),
        f("f2", "", "Verdict", "Open the verdict"),  # any screen
        f("f3", "", "Plan step", "Open the plan"),  # any screen
    ]


def lay(name: str, interactions: list[str] | None = None) -> dict:
    return {
        "screen": name, "surface": "full-window page", "desktop": f"{name}: one column", "phone": f"{name}: one list",
        "look": [], "interactions": interactions or [],
    }


def agent_split() -> dict:
    """What the split agent answers: criteria that name requirements it did not list as its own, and Out of scope lines that
    share words with other tickets' requirements."""
    tickets = []
    for key, screen in zip(KEYS, SCREENS):
        t = {
            "key": key, "title": f"Build {screen}", "goal": f"Build the {screen.lower()}", "acceptance": ["It works"],
            "screens": [{"screen": screen, "state": ""}], "layout": [lay(screen)], "out_of_scope": [], "blocked_by": [],
        }
        tickets.append(t)
    by = {t["key"]: t for t in tickets}
    by["list"]["layout"] = [lay("Experiment list", ["A long list of ended experiments scrolls and the New button opens the new form"])]
    by["list"]["out_of_scope"] = ["The new experiment form"]
    by["attention"]["layout"] = [lay("Attention entry", ["The entry's button opens the experiment's Lab page"])]
    by["attention"]["out_of_scope"] = ["The Lab pages themselves"]
    by["verdict"]["goal"] = "Verdict, hypothesis, metric and stop rule"
    by["before"]["acceptance"] = [f"The Plan step shows [{R_HYPOTHESIS}] and [{R_COST}]"]
    by["verdict"]["acceptance"] = [f"The verdict shows [{R_WORDING}]"]
    return {"tickets": tickets}


@pytest.fixture
def lab(tmp_path, monkeypatch):
    """A design of seven screens, the split agent's answer above, the demo's flow map above, and two carried findings."""
    async def make(**kw):
        h, studio, rv, fin, n = await ready(tmp_path, brief=BRIEF, **kw)

        async def extract(*_a):
            return flows(), ""

        monkeypatch.setattr(df, "extract", extract)
        real = studio.execute_job

        async def execute(*a, **k):
            done, result = await real(*a, **k)
            if result is not None:
                result.structured = agent_split()
            return done, result

        monkeypatch.setattr(studio, "execute_job", execute)
        return h, studio, rv, fin, n

    return make


def as_request(prop, **kw) -> FinishRequest:
    return FinishRequest(tickets=[FinishTicket(**t.model_dump()) for t in prop.tickets], fingerprint=prop.fingerprint, **kw)


def owner_of(prop, rid: str) -> str:
    return next(t.key for t in prop.tickets if rid in t.requirements)


def kinds(check) -> list[str]:
    return [b.kind for b in check.blockers]


# -- the #1408 proposal -----------------------------------------------------------------------------------------

def test_the_1408_shaped_proposal_has_no_ownership_error_and_each_requirement_is_where_its_criterion_puts_it(tmp_path, lab):
    async def main():
        h, studio, rv, fin, n = await lab()
        prop = await fin.propose(n)
        assert [t.key for t in prop.tickets] == KEYS and not prop.fallback
        # a requirement the agent did not list goes to the ticket whose criterion names it, not where the words fit
        assert owner_of(prop, R_HYPOTHESIS) == "before" and owner_of(prop, R_COST) == "before"
        assert owner_of(prop, R_WORDING) == "verdict"
        # a transition nobody names: the builder of its `from` screen, else the builder of the screen it opens
        assert owner_of(prop, R_LIST_NEW) == "list"
        assert owner_of(prop, R_ANY_VERDICT) == "verdict" and owner_of(prop, R_ANY_PLAN) == "before"
        assert [t.key for t in prop.tickets if "f2" in t.flows] == ["verdict"]
        assert [t.key for t in prop.tickets if "f3" in t.flows] == ["before"]
        check = await fin.check_split_for(n, as_request(prop))
        assert [b for b in check.blockers if b.kind in ("owner", "scope", "criteria", "flow")] == []
        assert not check.stale
        assert not any("error:" in w for w in prop.warnings)
        await h.rt.stop()

    run(main())


def test_two_carried_findings_are_each_in_exactly_one_of_seven_bodies(tmp_path, lab):
    async def main():
        h, studio, rv, fin, n = await lab()
        prop = await fin.propose(n)
        assert len(prop.tickets) == 7
        for text, rid in (("Experiment list rows jump when a run finishes", R_JUMP), ("Verdict buttons are too small to tap", R_SMALL)):
            holders = [t for t in prop.tickets if text in t.body]
            assert [t.key for t in holders] == [owner_of(prop, rid)]
            body = holders[0].body
            assert body.count(text) == 3  # its requirement, the `Address:` criterion and the section
            assert f"- Address: {text}" in body.split("## Acceptance criteria")[1].split("\n## ")[0]
            assert text in body.split("## Carry into implementation")[1]
        for t in prop.tickets:
            assert t.body.count("## Carry into implementation") == (1 if any("Address:" in x for x in t.body.splitlines()) else 0)
        await h.rt.stop()

    run(main())


def test_moving_a_carried_requirement_moves_the_finding_at_finish(tmp_path, lab):
    async def main():
        h, studio, rv, fin, n = await lab()
        prop = await fin.propose(n)
        req = as_request(prop)
        text = "Verdict buttons are too small to tap"
        src = next(t for t in req.tickets if R_SMALL in t.requirements)
        dst = next(t for t in req.tickets if t.key == "progress")
        src.requirements.remove(R_SMALL)
        dst.requirements.append(R_SMALL)
        calls = Calls(h.gh)
        res = await fin.finish(n, req, create_tickets=calls, end_run=h.rt.finish_design)
        assert res.closed
        bodies = {t.key: t.body for t in calls.calls[0][0]}
        assert [k for k, b in bodies.items() if text in b] == ["progress"]
        await h.rt.stop()

    run(main())


# -- placement ------------------------------------------------------------------------------------------------------

def drafts_for(*keys: str) -> list[SplitDraft]:
    return [
        SplitDraft(key=k, title=k, screens=[SplitScreen(screen=k.title())], body="## Goal\n\ng\n\n## Acceptance criteria\n\n- It works\n")
        for k in keys
    ]


def req(rid: str, text: str, kind: str = "data", screen: str | None = None, source: str = "") -> Requirement:
    return Requirement(id=rid, text=text, kind=kind, screen=screen, source=source)  # type: ignore[arg-type]


def test_a_requirement_named_by_one_criterion_is_owned_by_that_ticket_and_by_the_screen_builder_among_several():
    a, b, c = drafts_for("a", "b", "c")
    reqs = [req("R1", "Something about nothing"), req("R2", "Another thing", screen="C")]
    got = spec.default_req_owners([a, b, c], reqs, {}, {"R1": ["b"], "R2": ["a", "c"]})
    assert got == [] and b.requirements == ["R1"] and c.requirements == ["R2"] and a.requirements == []
    # a requirement the agent listed keeps the agent's choice
    spec.default_req_owners([a, b, c], reqs, {"R1": "a"}, {"R1": ["b"]})
    assert a.requirements == ["R1"]


def test_a_transition_from_any_screen_goes_to_the_builder_of_the_screen_it_opens_not_the_first_ticket():
    a, b = drafts_for("a", "b")
    flows_ = [
        Flow.model_validate({"id": "f1", "from": {"screen": ""}, "to": {"screen": "B"}}),
        Flow.model_validate({"id": "f2", "from": {"screen": "A"}, "to": {"screen": "B"}}),
        Flow.model_validate({"id": "f3", "from": {"screen": ""}, "to": {"screen": "Nowhere"}}),
        Flow.model_validate({"id": "f4", "from": {"screen": ""}, "to": {"screen": "A"}}),
    ]
    df.default_owners([a, b], flows_)
    assert (a.flows, b.flows) == (["f2", "f3", "f4"], ["f1"])
    df.default_owners([a, b], flows_, {"f2": ["b"], "f3": ["b"]})  # a criterion that names it wins
    assert (a.flows, b.flows) == (["f4"], ["f1", "f2", "f3"])


def test_repair_gives_a_requirement_to_the_one_ticket_that_names_it_and_takes_its_transition_along():
    a, b = drafts_for("a", "b")
    b.body = b.body.replace("It works", "It works [R1]")
    a.requirements, b.requirements = ["R1", "R2"], []
    a.flows = ["f1"]
    reqs = [req("R1", "Opens it", kind="flow", source="flow f1"), req("R2", "Other")]
    notes = df.repair_owners(reqs, [a, b], ["A", "B"])
    assert a.requirements == ["R2"] and b.requirements == ["R1"] and a.flows == [] and b.flows == ["f1"]
    assert len(notes) == 1 and "criterion names it" in notes[0]
    assert df.criteria_problems(reqs, [a, b]) == []


def test_repair_leaves_what_has_no_clear_answer_to_the_person():
    a, b, c = drafts_for("a", "b", "c")
    for t in (b, c):
        t.body = t.body.replace("It works", "It works [R1]")
    a.requirements = ["R1"]
    df.repair_owners([req("R1", "Other")], [a, b, c], ["A", "B", "C"])
    assert a.requirements == ["R1"]  # two tickets name it and none builds its screen
    assert len(df.criteria_problems([req("R1", "Other")], [a, b, c])) == 2


def test_a_criterion_naming_what_the_owner_names_too_is_a_reference_not_an_error():
    a, b = drafts_for("a", "b")
    for t in (a, b):
        t.body = t.body.replace("It works", "It works [R1]")
    a.requirements = ["R1"]
    assert df.criteria_problems([req("R1", "Other")], [a, b]) == []
    a.body = a.body.replace("[R1]", "")  # the owner does not name it, the other ticket does
    assert len(df.criteria_problems([req("R1", "Other")], [a, b])) == 1


# -- false conflicts -----------------------------------------------------------------------------------------------

def test_common_words_of_the_design_are_not_an_overlap_and_a_real_overlap_still_is():
    reqs = [req(f"R{i}", t) for i, t in enumerate([
        "Experiment list: rows", "New experiment form: fields", "Lab page shows the experiment", "Verdict of the experiment",
    ], 1)]
    common = spec.common_words("Lab experiments", ["Experiment list", "New experiment form"], reqs)
    assert {"experiment", "lab", "page"} <= common
    # "The Lab pages themselves" says nothing once lab and page are the design's own words
    assert spec.overlap("The entry's button opens the experiment's Lab page", "The Lab pages themselves")
    assert not spec.overlap("The entry's button opens the experiment's Lab page", "The Lab pages themselves", common)
    # a real scope line still matches: its own words
    assert spec.overlap("Export the verdict as a PDF file", "Exporting a verdict as a PDF file", common)
    assert not spec.overlap("Anything", "The experiment", common)  # nothing left to match


def test_a_requirement_about_a_screen_the_ticket_builds_is_not_out_of_its_scope_but_one_about_another_screen_is():
    t = FinishTicket(
        key="list", title="List", requirements=["R1", "R2"], body=(
            "## Screens and states\n\n- Experiment list: x\n\n## Out of scope\n\n- The new experiment form\n"
        ),
    )
    names = ["Experiment list", "New experiment form"]
    own = req("R1", "Experiment list interactions: the New button opens the new experiment form", kind="layout", source="layout: Experiment list (list)")
    other = req("R2", "New experiment form: the new experiment form has a title field", screen="New experiment form")
    assert df.scope_problems([own], [t.model_copy(update={"requirements": ["R1"]})], names) == []
    got = df.scope_problems([other], [t.model_copy(update={"requirements": ["R2"]})], names)
    assert len(got) == 1 and "R2" in got[0] and "next:" in got[0]


def test_a_criterion_that_shares_its_words_with_the_fix_only_is_not_a_restatement():
    text = "The browser's Back button closes the form and the typed text is lost"
    fix = "Ask before closing when the form has changes"
    crit = "The form opens from the list and asks before closing when it has changes"
    assert df.restating(crit, f"{text} {fix}") >= df.RESTATE_THRESHOLD  # what it used to say
    assert df.restating(crit, f"{text} {fix}", text=text) == 0.0
    assert df.restating(f"{text} and the typed text is kept", f"{text} {fix}", text=text) >= df.RESTATE_THRESHOLD  # a real one


# -- "not a modal" --------------------------------------------------------------------------------------------------

def test_not_a_modal_is_no_error_and_a_modal_for_a_screen_without_a_dialog_still_is():
    cell = {"columns": [], "tabs": [], "panes": [], "dialogs": [], "draggable": 0}
    facts = {"version": 1, "screens": {"Form": {"states": {"Open": {"desktop": cell, "phone": cell}}}}}

    def entry(surface: str) -> dict[str, str]:
        return {"surface": surface, "desktop": "a box under the list", "phone": "a box under the list"}

    for ok in ("an inline box, not a modal", "no drawer, no dialog", "inline, without a modal", "a non-modal box"):
        assert screen_problems(facts, "Form", entry(ok)) == [], ok
    bad = screen_problems(facts, "Form", entry("a modal over the list"))
    assert len(bad) == 1 and "modal" in bad[0]
    assert screen_problems(facts, "Form", entry("not a modal, a drawer from the right"))  # it still names the drawer


# -- an out-of-date list --------------------------------------------------------------------------------------------

def test_a_finding_decided_after_the_list_was_made_marks_it_out_of_date_and_finish_refuses_it(tmp_path, lab):
    async def main():
        h, studio, rv, fin, n = await lab(dismiss_all=False)
        prop = await fin.propose(n)
        assert prop.fingerprint
        assert not (await fin.check_split_for(n, as_request(prop))).stale
        pin = rv.review_state(n, "a", "v1").findings[0]
        dismiss(rv, n, pin.id, "fine as it is")
        assert (await fin.check_split_for(n, as_request(prop))).stale
        assert fin.saved_split(n).fingerprint == prop.fingerprint  # the saved list is the old one
        calls = Calls(h.gh)
        with pytest.raises(df.StaleSplit, match="make the list again") as err:
            await fin.finish(n, as_request(prop), create_tickets=calls, end_run=h.rt.finish_design)
        assert err.value.status == 409 and err.value.reason == "stale_split"
        assert calls.calls == [] and not h.gh._state.prs  # nothing was made
        again = await fin.propose(n)
        assert again.fingerprint != prop.fingerprint
        assert not (await fin.check_split_for(n, as_request(again))).stale
        await h.rt.stop()

    run(main())


def test_a_finding_decided_while_the_split_runs_marks_the_list_out_of_date(tmp_path, lab, monkeypatch):
    async def main():
        h, studio, rv, fin, n = await lab(dismiss_all=False)
        pin = rv.review_state(n, "a", "v1").findings[0]
        real = studio.execute_job

        async def execute(*a, **k):
            dismiss(rv, n, pin.id, "fine as it is")  # decided after the brief was read, before the agent answered
            return await real(*a, **k)

        monkeypatch.setattr(studio, "execute_job", execute)
        prop = await fin.propose(n)
        assert (await fin.check_split_for(n, as_request(prop))).stale
        with pytest.raises(df.StaleSplit):
            await fin.finish(n, as_request(prop), create_tickets=Calls(h.gh), end_run=h.rt.finish_design)
        await h.rt.stop()

    run(main())


def test_a_carried_finding_after_the_list_was_made_marks_it_out_of_date(tmp_path, lab):
    async def main():
        h, studio, rv, fin, n = await lab()
        prop = await fin.propose(n)
        studio.add_decisions(n, ["- A new carried finding"], "## Carry into implementation")
        assert (await fin.check_split_for(n, as_request(prop))).stale
        with pytest.raises(df.StaleSplit):
            await fin.finish(n, as_request(prop), create_tickets=Calls(h.gh), end_run=h.rt.finish_design)
        # a request that carries no fingerprint is compared with the saved list
        req = as_request(prop)
        req.fingerprint = None
        assert (await fin.check_split_for(n, req)).stale
        await h.rt.stop()

    run(main())


def test_a_design_without_ui_is_refused_by_finish_when_its_brief_changed_after_the_list_was_made(tmp_path):
    async def main():
        h, fin, n = await no_ui(tmp_path)
        prop = await fin.propose(n)
        assert prop.fingerprint and not prop.has_ui
        assert not (await fin.check_split_for(n, as_request(prop))).stale
        fin.studio.approve_brief(n, ApproveBriefRequest(markdown=NO_UI + "\n## Constraints\n- Keep the old name working\n", has_ui=False))
        assert (await fin.check_split_for(n, as_request(prop))).stale
        calls = Calls(h.gh)
        with pytest.raises(df.StaleSplit) as err:
            await fin.finish(n, as_request(prop, docs_pr=False), create_tickets=calls, end_run=h.rt.finish_design)
        assert err.value.status == 409 and err.value.reason == "stale_split"
        assert calls.calls == [] and not h.gh._state.prs
        again = await fin.propose(n)
        res = await fin.finish(n, as_request(again, docs_pr=False), create_tickets=calls, end_run=h.rt.finish_design)
        assert res.closed
        await h.rt.stop()

    run(main())


def test_the_check_reads_what_is_saved_and_never_starts_a_walk(tmp_path, lab, monkeypatch):
    async def main():
        h, studio, rv, fin, n = await lab()
        prop = await fin.propose(n)
        assert prop.flows  # made from the walked flows
        walks: list[str] = []

        async def no_walk(*_a, **_k):
            walks.append("walk")
            raise AssertionError("the check must not walk the demo")

        monkeypatch.setattr(df, "extract", no_walk)
        monkeypatch.setattr(df, "load_facts", no_walk)
        check = await fin.check_split_for(n, as_request(prop))
        assert walks == []
        # the transitions are known from the list that was saved, so none is reported as unknown or unowned
        assert not [b for b in check.blockers if b.kind == "flow"]
        await h.rt.stop()

    run(main())


def test_finish_settles_the_proposed_findings_itself_and_a_retry_is_not_refused(tmp_path, lab):
    async def main():
        h, studio, rv, fin, n = await lab(dismiss_all=False)
        prop = await fin.propose(n)
        bad = as_request(prop)
        bad.tickets[0].body = "## Goal\n\nx\n"  # no state line: refused after the findings were settled
        with pytest.raises(df.BadSplit):
            await fin.finish(n, bad, create_tickets=Calls(h.gh), end_run=h.rt.finish_design)
        assert fin.saved_split(n).fingerprint != prop.fingerprint  # the settle changed the design: the saved list says so
        # the same list, sent again after the fix: mifal's own settle is not "the design changed"
        res = await fin.finish(n, as_request(prop), create_tickets=Calls(h.gh), end_run=h.rt.finish_design)
        assert res.closed
        await h.rt.stop()

    run(main())


def test_a_retry_after_a_partial_failure_is_not_refused(tmp_path, lab):
    async def main():
        h, studio, rv, fin, n = await lab()
        prop = await fin.propose(n)
        res = await fin.finish(n, as_request(prop), create_tickets=Calls(h.gh, fail_keys={"verdict"}), end_run=h.rt.finish_design)
        assert not res.closed
        design = fin._ctx(n, "a", None, gate=False).design
        data = dc.read(design)
        data["a"][0]["reason"] = "decided again meanwhile"
        dc.write(design, data)
        assert (await fin.check_split_for(n, as_request(prop))).stale is False  # the docs PR exists: the list is finished as it was
        res = await fin.finish(n, as_request(prop), create_tickets=Calls(h.gh), end_run=h.rt.finish_design)
        assert res.closed  # the docs PR and some tickets exist: the person's list is finished as it was
        await h.rt.stop()

    run(main())


# -- the check lists what Finish refuses ----------------------------------------------------------------------------

def test_the_check_lists_each_thing_finish_refuses_and_finish_refuses_the_same(tmp_path, lab):
    async def main():
        h, studio, rv, fin, n = await lab()
        prop = await fin.propose(n)
        good = as_request(prop)
        assert (await fin.check_split_for(n, good)).blockers == []
        # a requirement nobody owns, one owned twice, a transition nobody wires
        bad = as_request(prop)
        bad.tickets[0].requirements.remove("R1")
        bad.tickets[1].requirements.append(R_WORDING)
        bad.tickets[0].flows.remove("f1")
        check = await fin.check_split_for(n, bad)
        owner = {b.requirement: b for b in check.blockers if b.kind == "owner"}
        assert set(owner) == {"R1", R_WORDING} and owner["R1"].suggest == "list"  # it builds the screen
        assert owner[R_WORDING].suggest == "verdict"  # its criterion names it
        flow = [b for b in check.blockers if b.kind == "flow"]
        assert [(b.flow, b.suggest) for b in flow] == [("f1", "list")]
        with pytest.raises(df.FinishError):
            await fin.finish(n, bad, create_tickets=Calls(h.gh), end_run=h.rt.finish_design)
        # a criterion that names a requirement the owner does not name, an owner whose scope excludes it
        crit = as_request(prop)
        crit.tickets[1].body = crit.tickets[1].body.replace("It works", f"It works [{R_JUMP}]")
        check = await fin.check_split_for(n, crit)
        got = [b for b in check.blockers if b.kind == "criteria"]
        assert [(b.ticket, b.requirement, b.suggest) for b in got] == [("form", R_JUMP, "form")] and "next:" in got[0].message
        with pytest.raises(df.OutOfScopeOwned):
            await fin.finish(n, crit, create_tickets=Calls(h.gh), end_run=h.rt.finish_design)
        # a missing state, a missing title word list
        nolayout = as_request(prop)
        nolayout.tickets[2].body = nolayout.tickets[2].body.replace("### Plan step", "### Somewhere else")
        check = await fin.check_split_for(n, nolayout)
        assert [(b.kind, b.ticket, b.screen) for b in check.blockers if b.kind == "layout"] == [("layout", "before", "Plan step")]
        with pytest.raises(df.BadLayout):
            await fin.finish(n, nolayout, create_tickets=Calls(h.gh), end_run=h.rt.finish_design)
        # a split problem comes alone
        dup = as_request(prop)
        dup.tickets[1].key = dup.tickets[0].key
        check = await fin.check_split_for(n, dup)
        assert kinds(check) == ["split"]
        # nothing was made by any of these
        assert not h.gh._state.prs
        await h.rt.stop()

    run(main())


# -- #1573: what the owner wrote is not removed by Finish -----------------------------------------------------------

CARRY_BODY = "## Goal\n\ng\n\n## Acceptance criteria\n\n- It works\n\n## Out of scope\n\n- Nothing\n\n<!-- mifal:requirements -->\n"


def test_apply_carry_twice_is_the_same_and_keeps_the_owners_own_lines():
    from mifal.design_finish import apply_carry

    both = ["Rows jump", "Buttons are small"]
    once = apply_carry(CARRY_BODY, both, both)
    lines = once.replace("- It works\n", "- It works\n- Address: my own note\n").split("\n")
    i = lines.index("## Carry into implementation")
    lines[i + 1:i + 1] = ["", "My own paragraph."]
    own = "\n".join(lines)
    twice = apply_carry(own, ["Rows jump", "Buttons are small"], ["Rows jump", "Buttons are small"])
    assert twice == apply_carry(twice, ["Rows jump", "Buttons are small"], ["Rows jump", "Buttons are small"])
    assert "- Address: my own note" in twice
    assert "My own paragraph." in twice
    assert twice.count("Rows jump") == 2 and twice.count("Buttons are small") == 2  # the criterion and the section bullet


def test_apply_carry_takes_a_moved_finding_out_and_leaves_an_unmarked_old_line_single():
    from mifal.design_finish import apply_carry

    old = CARRY_BODY.replace("- It works\n", "- It works\n- Address: Rows jump\n")  # a body from before the marks
    again = apply_carry(old, ["Rows jump"], ["Rows jump"])
    assert again.count("- Address: Rows jump") == 1
    gone = apply_carry(again, [], ["Rows jump"])  # the finding now belongs to another ticket
    assert "Rows jump" not in gone and "## Carry into implementation" not in gone


def test_apply_carry_keeps_a_marked_line_the_owner_edited():
    from mifal.design_finish import apply_carry

    once = apply_carry(CARRY_BODY, ["Rows jump"], ["Rows jump"])
    edited = once.replace("- Address: Rows jump", "- Address: Rows jump, but only on phones")
    after = apply_carry(edited, ["Rows jump"], ["Rows jump"])
    assert "Rows jump, but only on phones" in after
    assert apply_carry(CARRY_BODY, [], []) == CARRY_BODY
