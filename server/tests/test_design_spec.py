"""#605: the spec of a design (`spec.json`, requirement ids, one owner each), open questions answered before Finish,
and findings kept whole."""

from __future__ import annotations

import json
import subprocess

import pytest
from test_design_build import BRIEF
from test_design_finish import Calls, own_requirements, ready  # noqa: F401  (autouse fixture)
from test_design_review import fake_shots  # noqa: F401  (autouse fixture)
from test_design_run import run

from mifal import design_brief as brief_md
from mifal import design_finish as df
from mifal import design_review as dr
from mifal import design_spec as sp
from mifal.schemas import AnswerItem, BriefScreen, DesignBrief, FinishRequest, FinishTicket, Flow, SplitDraft, SplitScreen

QUESTION = "Should Detail show one record only?"
OTHER = "Which colour is the badge?"
ASKED = BRIEF + f"\n## Open questions\n- {QUESTION}\n- {OTHER}\n"


def _brief() -> DesignBrief:
    return DesignBrief(
        title="Triage", has_ui=True,
        screens=[BriefScreen(name="Triage list", purpose="the queue", states=["Empty", "Loaded"]), BriefScreen(name="Settings")],
        data_shown=["Untriaged count"],
        constraints=["Nav entry shows the untriaged count on Triage list", "Only admins may edit: permission check"],
    )


def _flow(i: str, frm: str, to: str) -> Flow:
    return Flow(**{
        "id": i, "from": {"screen": frm, "state": "", "element": {"selector": "#go", "label": "Go"}}, "to": {"screen": to, "state": ""},
    })


# -- the requirement list --------------------------------------------------------------------------------------

def test_every_item_of_the_brief_becomes_a_requirement_with_a_stable_id():
    flows = [_flow("f1", "Triage list", "Settings")]
    reqs = sp.build_requirements(_brief(), flows, ["Fix the topbar — fix: make it sticky"])
    assert [r.id for r in reqs] == [f"R{i}" for i in range(1, 9)]
    assert [(r.kind, r.verify) for r in reqs] == [
        ("state", "screenshot"), ("state", "screenshot"), ("screen", "screenshot"), ("data", "screenshot"),
        ("constraint", "e2e"), ("constraint", "unit"), ("flow", "e2e"), ("carry", "screenshot"),
    ]
    assert reqs[0].screen == "Triage list" and reqs[0].state == "Empty" and reqs[0].source == "brief: Screens (Triage list)"
    assert reqs[4].source == "brief: Constraints #1" and reqs[4].screen == "Triage list"  # a constraint names its screen
    assert reqs[6].source == "flow f1" and reqs[7].source == "brief: Carry into implementation #1"
    assert [r.id for r in sp.build_requirements(_brief(), flows, ["x"])] == [r.id for r in reqs]  # stable


def test_a_requirement_defaults_to_the_ticket_that_owns_its_screen():
    reqs = sp.build_requirements(_brief(), [_flow("f1", "Triage list", "Settings")], [])
    drafts = [
        SplitDraft(key="t1", title="List", screens=[SplitScreen(screen="Triage list", state="Empty"), SplitScreen(screen="Triage list", state="Loaded")]),
        SplitDraft(key="t2", title="Settings", screens=[SplitScreen(screen="Settings", state="")], flows=["f1"]),
    ]
    sp.default_req_owners(drafts, reqs)
    by = {r.text: r.id for r in reqs}
    assert by["Triage list: Empty"] in drafts[0].requirements and by["Settings"] in drafts[1].requirements
    nav = next(r.id for r in reqs if r.kind == "constraint" and "Nav entry" in r.text)
    assert nav in drafts[0].requirements  # spans screens, names Triage list
    flow = next(r.id for r in reqs if r.kind == "flow")
    assert flow in drafts[1].requirements  # the ticket that wires the flow
    owned = [i for d in drafts for i in d.requirements]
    assert sorted(owned) == sorted(r.id for r in reqs) and len(owned) == len(set(owned))  # exactly one owner each


def test_the_requirements_block_is_replaced_never_doubled():
    reqs = sp.build_requirements(_brief(), [], [])
    body = "## Goal\n\nx\n\n## Acceptance criteria\n\n- first\n\n## Out of scope\n\n- y\n"
    once = sp.apply_requirements(body, reqs[:2], [("Q?", "A")])
    twice = sp.apply_requirements(once, reqs[:2], [("Q?", "A")])
    assert once == twice
    assert once.count(sp.REQ_OPEN) == 1 and once.count("Every requirement under Requirements is met") == 1
    assert "- [R1] Triage list: Empty (verify: screenshot)" in once and "- Q? → A" in once
    assert once.index("Every requirement") < once.index("## Out of scope")  # in the acceptance criteria
    swapped = sp.apply_requirements(twice, reqs[2:3], None)
    assert "- [R1]" not in swapped and "- [R3]" in swapped and sp.DEC_OPEN not in swapped


# -- ownership, spec.json, the tickets -------------------------------------------------------------------------

def _req(*owners: list[str]) -> FinishRequest:
    return FinishRequest(tickets=[
        FinishTicket(key=f"t{i}", title=f"Ticket {i}", body="## Goal\n\nx\n\n## Screens and states\n\n- Other: state\n", requirements=ids) for i, ids in enumerate(owners, 1)
    ])


def test_unassigned_doubled_and_unknown_requirements_are_refused_before_anything_is_made(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        prop = await fin.propose(n)
        ids = [r.id for r in prop.requirements]
        assert len(ids) >= 3
        calls = Calls(h.gh)
        for req, text in (
            (_req(ids[:-1]), f"no ticket owns [{ids[-1]}]"),
            (_req(ids, ids[:1]), f"more than one ticket owns [{ids[0]}]"),
            (_req([*ids, "R99"]), "unknown requirement 'R99'"),
        ):
            with pytest.raises(df.BadRequirements) as err:
                await fin.finish(n, req, create_tickets=calls, end_run=h.rt.finish_design)
            assert err.value.status == 422 and err.value.reason == "bad_requirements" and text in str(err.value)
        assert calls.calls == [] and h.gh._state.prs == []
        await h.rt.stop()

    run(main())


def _git_show(h, head: str, path: str) -> str:
    subprocess.run(["git", "fetch", "origin", head], cwd=h.root, check=True, capture_output=True)
    return subprocess.run(["git", "show", f"origin/{head}:{path}"], cwd=h.root, capture_output=True, text=True, check=True).stdout


def test_spec_json_is_in_the_docs_pr_with_the_owner_and_the_ticket_lists_what_it_owns(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        prop = await fin.propose(n)
        ids = [r.id for r in prop.requirements]
        assert "spec.json" in prop.files and [d.requirements for d in prop.tickets] == [ids]
        calls = Calls(h.gh)
        res = await fin.finish(n, _req(ids[:2], ids[2:]), create_tickets=calls, end_run=h.rt.finish_design)
        assert res.closed and res.pr is not None
        pr = next(p for p in h.gh._state.prs if p.number == res.pr.number)
        spec = json.loads(_git_show(h, pr.head, f"docs/design/{n}-settings/spec.json"))["requirements"]
        assert [r["id"] for r in spec] == ids
        assert {r["ticket"] for r in spec[:2]} == {"t1"} and {r["ticket"] for r in spec[2:]} == {"t2"}
        assert set(spec[0]) == {"id", "text", "kind", "screen", "state", "source", "ticket", "verify", "split_check"}
        bodies = {t.key: t.body for t in calls.calls[0][0]}
        assert bodies["t1"].count(sp.REQ_OPEN) == 1
        assert f"- [{ids[0]}] " in bodies["t1"] and f"- [{ids[2]}] " not in bodies["t1"] and f"- [{ids[2]}] " in bodies["t2"]
        assert f"[{ids[0]}] [{ids[1]}]" in bodies["t1"]  # the acceptance criteria refer to the ids
        await h.rt.stop()

    run(main())


# -- open questions --------------------------------------------------------------------------------------------

def _brief_text(h, studio, n) -> str:
    rec = h.record(n)
    return (studio.paths.design_dir(rec.ticket, rec.seq) / "brief.md").read_text()


def test_open_questions_block_until_each_is_answered_or_left_to_the_coder(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path, brief=ASKED)
        gate = rv.finish_gate(n, "a")
        assert not gate.can_finish and gate.open_questions == 2 and "2 open questions are unanswered" in " ".join(gate.blockers)
        with pytest.raises(df.GateBlocked, match="open questions"):
            await fin.finish(n, _req(["R1"]), create_tickets=Calls(h.gh), end_run=h.rt.finish_design)
        studio.save_answers(n, [AnswerItem(question=QUESTION, answer="Yes, one")])
        assert rv.finish_gate(n, "a").open_questions == 1
        studio.save_answers(n, [AnswerItem(question=OTHER, coder_decides=True, constraint="stay on the palette")])
        gate = rv.finish_gate(n, "a")
        assert gate.can_finish and gate.open_questions == 0 and gate.blockers == []
        text = _brief_text(h, studio, n)
        assert f"- {QUESTION} → Yes, one" in text and f"- {OTHER} → Coder decides: stay on the palette" in text
        studio.save_answers(n, [AnswerItem(question=QUESTION, answer="No, many")])  # an answer is replaced, not doubled
        text = _brief_text(h, studio, n)
        assert text.count(QUESTION + " →") == 1 and "No, many" in text and "Yes, one" not in text
        await h.rt.stop()

    run(main())


def test_a_brief_without_open_questions_is_not_blocked(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        gate = rv.finish_gate(n, "a")
        assert gate.can_finish and gate.open_questions == 0
        await h.rt.stop()

    run(main())


def test_an_answer_for_something_that_is_not_an_open_question_is_refused(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path, brief=ASKED)
        with pytest.raises(Exception, match="not an open question") as err:
            studio.save_answers(n, [AnswerItem(question="Nope?", answer="x")])
        assert err.value.status == 422
        with pytest.raises(Exception, match="leave it to the designer") as err:
            studio.save_answers(n, [AnswerItem(question=QUESTION)])
        assert err.value.status == 422
        await h.rt.stop()

    run(main())


def test_the_answers_reach_the_brief_snapshots_and_the_tickets_that_own_a_related_requirement(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path, brief=ASKED)
        studio.save_answers(n, [AnswerItem(question=QUESTION, answer="Yes, one"), AnswerItem(question=OTHER, coder_decides=True)])
        rec = h.record(n)
        snaps = sorted((studio.paths.design_dir(rec.ticket, rec.seq) / "briefs").glob("*.md"))
        assert snaps and all("## Answers" in s.read_text() and "Yes, one" in s.read_text() for s in snaps)
        prop = await fin.propose(n)
        detail = next(r.id for r in prop.requirements if r.text.startswith("Detail"))
        others = [r.id for r in prop.requirements if r.id != detail]
        calls = Calls(h.gh)
        res = await fin.finish(n, _req(others, [detail]), create_tickets=calls, end_run=h.rt.finish_design)
        assert res.closed
        bodies = {t.key: t.body for t in calls.calls[0][0]}
        assert f"- {QUESTION} → Yes, one" in bodies["t2"] and QUESTION not in bodies["t1"]  # the Detail ticket owns it
        assert f"- {OTHER} → Coder decides" in bodies["t1"]  # related to nothing: the first ticket
        assert bodies["t2"].count(sp.DEC_OPEN) == 1
        pr = next(p for p in h.gh._state.prs if p.number == res.pr.number)
        assert f"- {QUESTION} → Yes, one" in _git_show(h, pr.head, f"docs/design/{n}-settings/brief.md")
        await h.rt.stop()

    run(main())


# -- no truncation ---------------------------------------------------------------------------------------------

def test_clip_cuts_at_a_word_with_an_ellipsis_only_above_the_cap():
    assert brief_md.clip("a  b\nc") == "a b c"
    out = brief_md.clip(" ".join(["word"] * 400))
    assert len(out) <= 1000 and out.endswith("word…")
    assert brief_md.clip("x" * 50, 10) == "x" * 9 + "…"
    assert brief_md.clip("the sticky topbar and the wizard header overlap", 30) == "the sticky topbar and the…"


def test_a_long_finding_reaches_the_brief_and_the_ticket_whole():
    text = "Sticky topbar and the wizard header cannot be seen without scrolling. " * 8
    fix = "Make the header static so it is always visible and give the wizard room. " * 6
    line = dr._carry_line({"text": text, "fix": fix})
    assert text.strip() in line and fix.strip() in line and not line.endswith("…") and len(line) > 600
    body = df.ticket_body(
        goal="g", acceptance=[], screens=[], out_of_scope=[], decided=[], design_path="docs/design/1-x/", shots=[], has_ui=False,
        carry=[line],
    )
    assert line in body


def test_the_dismiss_reason_is_still_cut_at_200_characters():
    assert len(dr._one_line("r " * 300, 200)) == 200


def test_a_hebrew_question_matches_the_ticket_that_owns_its_requirements():
    from mifal.schemas import Requirement

    q = "האם הרשימה מציגה רשומה אחת בלבד?"
    reqs = [Requirement(id="R1", text="הרשימה מציגה רשומה אחת", kind="screen"), Requirement(id="R2", text="Other thing", kind="screen")]
    md = f"# T\n\n## Answers\n- {q} → כן\n"
    got = sp.decisions_by_ticket(md, [q], reqs, {"a": ["R2"], "b": ["R1"]}, "a")
    assert got == {"b": [(q, "כן")]}  # matched by words, not sent to the first ticket


# -- #1060: no requirement marked verify: screenshot without a shot -------------------------------------------------

def _spec_1014():
    from pathlib import Path

    from mifal.schemas import Requirement

    path = next((Path(__file__).resolve().parents[2] / "docs" / "design").glob("1014-*/spec.json"))
    return [Requirement.model_validate(r) for r in json.loads(path.read_text(encoding="utf-8"))["requirements"]]


def _shots_but(reqs, skip: set[str]):
    return [
        {"screen": r.screen, "state": r.state or "", "viewport": "desktop", "theme": "light", "file": "x.png", "reached": True}
        for r in reqs if r.screen and r.screen not in skip
    ]


def test_design_1014_has_no_shot_for_progress_and_kickoff_and_shotless_names_exactly_those_states():
    reqs = _spec_1014()
    lacking = sp.shotless(reqs, _shots_but(reqs, {"Progress", "Kickoff"}))
    assert [r.id for r in lacking] == [f"R{i}" for i in range(32, 39)]
    assert sp.shotless_message(lacking).startswith("[R32] Progress · running, [R33] Progress · step failed with Retry")
    assert sp.shotless(reqs, _shots_but(reqs, set())) == []  # every state has a shot


def test_an_override_a_missing_screen_and_a_non_screenshot_requirement_are_not_shotless():
    reqs = _spec_1014()
    shots = _shots_but(reqs, {"Progress", "Kickoff"})
    over = {"Progress::running": "no UI yet"}
    assert "R32" not in [r.id for r in sp.shotless(reqs, shots, over)]
    assert all(r.verify == "screenshot" and r.screen for r in sp.shotless(reqs, shots))
    unreached = [{**s, "reached": False} for s in _shots_but(reqs, set())]
    assert sp.shotless(reqs, unreached)  # a shot that did not reach its state is no shot


def test_the_gate_names_the_requirement_states_that_have_no_shot_and_finish_refuses_them(tmp_path, monkeypatch):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        assert rv.finish_gate(n, "a").can_finish
        real = df.DesignFinisher._use_approved_shots

        def lose_detail(self, c):
            real(self, c)
            c.shots[:] = [s for s in c.shots if s["screen"] != "Detail"]

        monkeypatch.setattr(df.DesignFinisher, "_use_approved_shots", lose_detail)
        with pytest.raises(df.GateBlocked, match=r"\[R\d+\] Detail") as err:
            await fin.finish(n, FinishRequest(tickets=[FinishTicket(key="t1", title="T", body="## Goal\n\nx\n\n## Screens and states\n\n- Other: state\n")]), create_tickets=Calls(h.gh), end_run=h.rt.finish_design)
        assert "verify: screenshot" in str(err.value)
        await h.rt.stop()

    run(main())


# -- #1060: the surface is a design decision ------------------------------------------------------------------------

SURFACE_Q = "Modal or a full page for Detail?"
SURFACE_BRIEF = BRIEF + f"\n## Open questions\n- {SURFACE_Q}\n"


def test_coder_decides_is_refused_for_the_surface_and_an_old_answer_blocks_the_gate(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path, brief=SURFACE_BRIEF)
        with pytest.raises(Exception, match="design decision") as err:
            studio.save_answers(n, [AnswerItem(question=SURFACE_Q, coder_decides=True)])
        assert err.value.status == 422
        studio.save_answers(n, [AnswerItem(question=SURFACE_Q, answer="A full-window page")])
        assert rv.finish_gate(n, "a").can_finish
        rec = h.record(n)
        file = studio.paths.design_dir(rec.ticket, rec.seq) / "brief.md"
        file.write_text(file.read_text().replace("A full-window page", "Coder decides"))  # a brief answered before the rule
        gate = rv.finish_gate(n, "a")
        assert not gate.can_finish and "design decision" in " ".join(gate.blockers)
        await h.rt.stop()

    run(main())


# -- #1181: the owner is the subject, not a passing mention ----------------------------------------------------

R85 = "The Idea + run button shows the board and its expected cost. An idea that should become a ticket without running goes through its own Move to Triage."
R86 = "Move to Triage: the dialog asks for the board and the autonomy; the run side of it is built (#1128)."
R90 = "Build ticket order at Finish: data model, API, CLI, page; Move to Triage; Surprise me."
ONE = "Move to Triage: the dialog keeps the title the person typed."


def _split_brief() -> DesignBrief:
    return DesignBrief(
        title="Ideas", has_ui=True,
        screens=[BriefScreen(name="Move to Triage"), BriefScreen(name="Surprise me")],
    )


def _split_drafts() -> list[SplitDraft]:
    return [
        SplitDraft(
            key="t1", title="Move to Triage", screens=[SplitScreen(screen="Move to Triage", state="")],
            body="## Goal\n\nMove an idea to Triage.\n\n## Out of scope\n\n- Surprise me Idea + run\n",
        ),
        SplitDraft(
            key="t2", title="Surprise me", screens=[SplitScreen(screen="Surprise me", state="")],
            body="## Goal\n\nSurprise me picks an idea and runs it.\n\n## Out of scope\n\n- the board picker of the dialog\n",
        ),
    ]


def _split_reqs() -> dict[str, str]:
    reqs = sp.build_requirements(_split_brief(), [], [R85, R86, R90, ONE])
    return {r.text: r.id for r in reqs}, reqs  # type: ignore[return-value]


def test_a_passing_mention_does_not_pick_the_owner_and_the_split_requirement_goes_to_no_ticket():
    ids, reqs = _split_reqs()
    by = {r.id: r for r in reqs}
    assert by[ids[R90]].split_check and not by[ids[R85]].split_check and by[ids[R90]].screen is None
    assert by[ids[R85]].screen is None  # named late in the text: not its subject
    assert by[ids[R86]].screen == "Move to Triage" and by[ids[ONE]].screen == "Move to Triage"
    drafts = _split_drafts()
    unclear = sp.default_req_owners(drafts, reqs, {ids[R85]: "t2"})
    t1, t2 = drafts[0].requirements, drafts[1].requirements
    assert ids[R85] in t2 and ids[R85] not in t1
    assert ids[R90] not in t1 + t2
    assert ids[ONE] in t1 and ids[R86] in t1  # one screen as the subject: the old rule
    assert unclear == []
    assert "already built in #1128" in sp.apply_requirements("## Goal\n\nx\n", [by[ids[R86]]])


def test_a_requirement_with_no_agent_choice_avoids_the_ticket_that_excludes_it_and_is_reported():
    ids, reqs = _split_reqs()
    drafts = _split_drafts()
    unclear = sp.default_req_owners(drafts, reqs)
    assert ids[R85] in drafts[1].requirements and ids[R85] not in drafts[0].requirements
    assert unclear == [ids[R85]]


def test_dump_spec_marks_the_split_requirement_as_split():
    ids, reqs = _split_reqs()
    data = json.loads(sp.dump_spec(reqs, {ids[R85]: "t2"}))["requirements"]
    assert {d["id"]: d["ticket"] for d in data}[ids[R90]] == "split"


def _ft(key: str, body: str, reqs: list[str]) -> FinishTicket:
    return FinishTicket(key=key, title=key, body=body, requirements=reqs)


def test_finish_refuses_a_ticket_that_owns_what_its_own_out_of_scope_excludes():
    ids, reqs = _split_reqs()
    t1 = _ft("t1", _split_drafts()[0].body, [ids[R85]])
    with pytest.raises(df.OutOfScopeOwned) as err:
        df.check_scope(reqs, [t1])
    msg = str(err.value)
    assert err.value.status == 422 and f"[{ids[R85]}]" in msg and "Surprise me Idea + run" in msg and "error:" in msg and "next:" in msg
    df.check_scope(reqs, [_ft("t2", _split_drafts()[1].body, [ids[R85]])])  # its scope does not exclude it


def test_a_criterion_that_names_a_requirement_another_ticket_owns_is_flagged():
    ids, reqs = _split_reqs()
    a, b = ids[R85], ids[ONE]
    body = "## Goal\n\nx\n\n## Acceptance criteria\n\n- The cost shows [%s]\n- Every requirement under Requirements is met: [%s] <!-- mifal:requirements-met -->\n"
    t1 = _ft("t1", body.replace("The cost shows [%s]", "The cost shows") % (b,), [b])  # the owner's criteria do not name it
    t2 = _ft("t2", body % (b, a), [a])
    with pytest.raises(df.OutOfScopeOwned) as err:
        df.check_criteria_refs(reqs, [t1, t2])
    assert f"[{b}]" in str(err.value) and "'t1'" in str(err.value) and "next:" in str(err.value)
    df.check_criteria_refs(reqs, [t1, _ft("t2", body % (a, a), [a])])
    # #1416: when the owner's own criteria name it too, the other ticket's criterion is a reference, not an error
    df.check_criteria_refs(reqs, [_ft("t1", body % (b, b), [b]), t2])


def test_a_split_requirement_is_recorded_as_checked_and_owned_by_no_ticket():
    ids, reqs = _split_reqs()
    t1 = _ft("t1", "x", [ids[ONE]])
    t2 = FinishTicket(key="t2", title="t2", body="x", blocked_by=["t1"])
    lines = df.split_checked_lines(reqs, [t2, t1])
    assert len(lines) == 1 and lines[0].startswith(f"- [{ids[R90]}]") and "holds" in lines[0] and "t1, t2" in lines[0]
    with pytest.raises(df.BadRequirements):
        df.check_requirements(reqs, [_ft("t1", "x", [ids[R90]])])


def test_a_product_requirement_that_mentions_finish_or_the_split_in_passing_is_not_a_split_check():
    texts = [
        "Move to Triage is available at Finish.",
        "Move to Triage: the dialog shows the build ticket the idea became, after the split.",
        "The Surprise me page shows a link back to the design, and the build order it came from.",
    ]
    reqs = sp.build_requirements(_split_brief(), [], texts)
    mine = [r for r in reqs if r.text in texts]
    assert len(mine) == 3 and not any(r.split_check for r in mine)
    assert sp.is_split_text(R90)
