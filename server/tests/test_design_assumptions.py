"""#1414: the designer reads the documents the brief names, its guesses reach the owner, the review checks the rules, and the
guesses nobody answered end up in the build tickets as "Not checked". The agents are fakes; the example is #1408 (an
experiment takes 6 to 60 tickets in the demo, 10 to 60 in docs/lab.md)."""

from __future__ import annotations

import subprocess

import pytest
from test_design_build import BRIEF, design_of, parked
from test_design_documents import LAB
from test_design_finish import Calls, own_requirements, ready, request  # noqa: F401  (autouse fixture)
from test_design_review import fake_shots  # noqa: F401  (autouse fixture)
from test_design_run import run

from mifal import design_assumptions as das
from mifal import design_build as db
from mifal import design_changes as dc
from mifal import design_review as dr
from mifal.runtime import design_state as ds
from mifal.schemas import ApplyRequest, AssumptionAnswerRequest, ScreenRequest

BRIEF_DOCS = BRIEF + "- Use the API of docs/lab.md, docs/missing.md and src/app.py.\n"


def commit(h, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = h.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    subprocess.run(["git", "add", "-A"], cwd=h.root, check=True, capture_output=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@x", "commit", "-qm", "docs"], cwd=h.root, check=True, capture_output=True)


async def built_with(tmp_path, marker: str = "", brief: str = BRIEF_DOCS):
    h, studio, n = await parked(tmp_path, brief=brief + (f"- {marker}\n" if marker else ""))
    commit(h, {"docs/lab.md": LAB, "src/app.py": "x = 1\n"})
    b = db.DesignBuilder(studio)
    b.build(n, "a")
    await db.drain()
    return h, studio, b, n


def prompt_of(h, n, kind: str, index: int = -1) -> str:
    jobs = [j for j in h.record(n).studio_jobs if j.kind == kind]
    return (design_of(h, n) / jobs[index].prompt_file).read_text()


def answer(b, n, sid: str, what: str, correction: str = ""):
    return b.answer_assumption(n, "a", sid, AssumptionAnswerRequest(answer=what, correction=correction))


# -- the documents ------------------------------------------------------------------------------------------

def test_a_build_gets_the_named_documents_in_its_folder_and_prompt_and_the_version_does_not_hold_them(tmp_path, monkeypatch):
    seen: list[tuple[str, bool]] = []
    real = ds.strip_reference_dirs

    def spy(stage):
        doc = stage / "_docs" / "docs" / "lab.md"
        seen.append((doc.read_text() if doc.is_file() else "", doc.is_file() and not doc.stat().st_mode & 0o222))
        real(stage)

    monkeypatch.setattr(ds, "strip_reference_dirs", spy)

    async def main():
        h, studio, b, n = await built_with(tmp_path)
        assert seen and seen[0] == (LAB, True)  # in the folder during the job, read only
        prompt = prompt_of(h, n, "build")
        assert "## Documents of the product" in prompt and "`_docs/docs/lab.md`" in prompt
        assert "`docs/missing.md`: not in the repo" in prompt and "`src/app.py`: not a document" in prompt
        v1 = design_of(h, n) / "options" / "a" / "v1"
        assert (v1 / "index.html").is_file() and not (v1 / "_docs").exists()
        assert not list(v1.rglob("lab.md"))
        await h.rt.stop()

    run(main())


def test_an_apply_gets_the_documents_too(tmp_path):
    async def main():
        h, studio, b, n = await built_with(tmp_path)
        b.apply(n, "a", ApplyRequest(version="v1", note="Make it calmer"))
        await db.drain()
        prompt = prompt_of(h, n, "apply")
        assert "`_docs/docs/lab.md`" in prompt and "`docs/missing.md`: not in the repo" in prompt
        assert not (design_of(h, n) / "options" / "a" / "v2" / "_docs").exists()
        await h.rt.stop()

    run(main())


def test_a_brief_that_names_no_file_says_so_and_the_limits_of_the_types_are_in_the_prompt(tmp_path):
    async def main():
        h, studio, n = await parked(tmp_path)
        (h.root / "server").mkdir()
        (h.root / "server" / "models.py").write_text(
            "from pydantic import BaseModel, Field\n\n\nclass Detail(BaseModel):\n    main: int = Field(10, ge=10, le=60)\n"
        )
        b = db.DesignBuilder(studio)
        b.build(n, "a")
        await db.drain()
        prompt = prompt_of(h, n, "build")
        assert "name no file of the repo" in prompt
        assert "### Detail" in prompt and "Limits: main 10 to 60" in prompt
        await h.rt.stop()

    run(main())


# -- the assumptions --------------------------------------------------------------------------------------------

def test_the_designers_guesses_are_listed_and_an_answer_without_any_is_still_accepted(tmp_path):
    async def main():
        h, studio, b, n = await built_with(tmp_path, "[fake:assumptions]")
        mine = b.state(n, "a").assumptions
        assert [(a.id, a.status, a.version) for a in mine] == [("s1", "open", "v1"), ("s2", "open", "v1")]
        assert mine[0].text == "An experiment takes 6 to 60 tickets." and mine[0].screen == "Main screen"
        assert mine[0].settles == "The limits in docs/lab.md" and mine[1].screen == ""
        assert "assumptions" in prompt_of(h, n, "build")  # the prompt asks for them
        await h.rt.stop()
        h, studio, b, n = await built_with(tmp_path / "plain")  # the plain fake answer has none
        assert b.state(n, "a").assumptions == [] and [v.id for v in b.state(n, "a").versions] == ["v1"]
        await h.rt.stop()
        h, studio, b, n = await built_with(tmp_path / "bad", "[fake:assumptions-bad]")  # not a list: ignored, the version stays
        assert b.state(n, "a").assumptions == [] and [v.id for v in b.state(n, "a").versions] == ["v1"]
        await h.rt.stop()

    run(main())


def test_an_assumption_is_confirmed_or_corrected_and_a_correction_is_an_approved_change_the_next_apply_sends(tmp_path):
    async def main():
        h, studio, b, n = await built_with(tmp_path, "[fake:assumptions]")
        assert answer(b, n, "s1", "right").status == "right"
        assert answer(b, n, "s1", "reopen").status == "open"
        assert answer(b, n, "s1", "right").answered_at
        with pytest.raises(db.PinClosed):
            answer(b, n, "s1", "right")  # already answered
        with pytest.raises(db.NotFound):
            answer(b, n, "s9", "right")
        with pytest.raises(db.BadPin):
            answer(b, n, "s2", "correct", "  ")
        fixed = answer(b, n, "s2", "correct", "Not now is refused: an experiment stays as it is.")
        assert fixed.status == "corrected" and fixed.pin == "p1"
        pin = dc.items(design_of(h, n), "a")[0]
        assert (pin["id"], pin["status"], pin["source"]) == ("p1", "approved", "you")
        assert "Not now puts an experiment back to draft." in pin["text"] and "stays as it is" in pin["text"]
        assert b.state(n, "a").approved == 1
        with pytest.raises(db.PinClosed):
            answer(b, n, "s2", "reopen")  # its change is on the list
        # the next Apply sends the correction and the answers; a reworded guess is not asked again
        b.apply(n, "a", ApplyRequest(version="v1", note="[fake:assumptions-reworded]"))
        await db.drain()
        prompt = prompt_of(h, n, "apply")
        assert "stays as it is" in prompt and "confirmed these" in prompt and "- An experiment takes 6 to 60 tickets." in prompt
        assert "→ right: Not now is refused" in prompt
        assert [(a.id, a.status) for a in b.state(n, "a").assumptions] == [("s1", "right"), ("s2", "corrected")]
        assert dc.items(design_of(h, n), "a")[0]["status"] == "applied"
        await h.rt.stop()

    run(main())


def test_a_correction_about_an_approved_screen_is_refused_until_the_screen_is_reopened(tmp_path):
    async def main():
        h, studio, b, n = await built_with(tmp_path, "[fake:assumptions]")
        rv = dr.DesignReview(b)
        rv.take_shots(n, "a", "v1")
        await db.drain()
        rv.approve_screen(n, "a", ScreenRequest(screen="Main screen"))
        with pytest.raises(db.ScreenFrozen):
            answer(b, n, "s1", "correct", "An experiment takes 10 to 60 tickets.")
        assert b.state(n, "a").assumptions[0].status == "open" and dc.items(design_of(h, n), "a") == []
        assert answer(b, n, "s2", "correct", "Not now is refused.").status == "corrected"  # about no screen
        await h.rt.stop()

    run(main())


def test_the_answer_route_confirms_corrects_and_refuses_over_http(tmp_path, project, web_dist):
    import asyncio

    from api_helpers import R, StubRuntime, app_client, ctx_of, step, stub_factory, write_run
    from test_design_build import _wait

    from mifal.runtime.agent_fake import FakeAgentRunner
    from mifal.runtime.paths import RuntimePaths
    from mifal.schemas import StepReview

    stub: list[StubRuntime] = []
    with app_client(project, web_dist, runtime_factory=stub_factory(stub)) as api:
        waiting = step(2, "n_studio", "Design studio", "studio", "waiting", review=StepReview(kind="studio"))
        write_run(project, ctx_of(api).engine, "5", 1, status="waiting", steps=[step(1, "n_start", "Start", "start"), waiting])
        design = RuntimePaths(project).design_dir("5", 1)
        ds.ensure_design_dirs(design)
        stub[0].ports.agents = FakeAgentRunner()
        (design / ds.BRIEF_MD).write_text(BRIEF + "- [fake:assumptions]\n", encoding="utf-8")
        (design / ds.BRIEF_META_JSON).write_text('{"approved": true, "has_ui": true}', encoding="utf-8")
        o = f"{R}/issues/5/design/options/a"
        assert api.post(f"{o}/build").status_code == 202
        state = asyncio.run(_wait(api, o))
        assert [a["id"] for a in state["assumptions"]] == ["s1", "s2"] and state["assumptions"][0]["status"] == "open"
        gate = api.get(f"{o}/finish-gate").json()
        assert [a["id"] for a in gate["open_assumptions"]] == ["s1", "s2"]

        right = api.post(f"{o}/assumptions/s1/answer", json={"answer": "right"})
        assert right.status_code == 200 and right.json()["status"] == "right" and right.json()["answered_at"]
        assert api.post(f"{o}/assumptions/s1/answer", json={"answer": "right"}).json()["reason"] == "pin_closed"
        assert api.post(f"{o}/assumptions/s9/answer", json={"answer": "right"}).json()["reason"] == "not_found"
        empty = api.post(f"{o}/assumptions/s2/answer", json={"answer": "correct"})
        assert empty.status_code == 422 and empty.json()["reason"] == "bad_pin"
        assert api.post(f"{o}/assumptions/s2/answer", json={"answer": "maybe"}).status_code == 422
        fixed = api.post(f"{o}/assumptions/s2/answer", json={"answer": "correct", "correction": "Not now is refused."})
        assert fixed.status_code == 200 and fixed.json()["status"] == "corrected" and fixed.json()["pin"] == "p1"
        assert [p["id"] for p in api.get(f"{o}/versions/v1/pins").json()] == ["p1"]
        assert api.get(f"{o}/finish-gate").json()["open_assumptions"] == []


# -- the review -------------------------------------------------------------------------------------------------

async def reviewed_with(tmp_path, marker: str = "", brief: str = BRIEF_DOCS):
    h, studio, b, n = await built_with(tmp_path, marker, brief)
    rv = dr.DesignReview(b)
    rv.start(n, "a", "v1")
    await db.drain()
    return h, rv, b, n


def test_a_contradiction_with_a_document_becomes_a_should_fix_finding_that_quotes_it(tmp_path):
    async def main():
        h, rv, b, n = await reviewed_with(tmp_path, "[fake:contradiction]")
        state = rv.review_state(n, "a", "v1")
        review = state.review
        assert review is not None and review.status == "done"
        assert (review.rules, review.documents, review.documents_unread) == ("checked", ["docs/lab.md"], [])
        assert {(x.path, x.reason) for x in review.documents_left_out} == {
            ("docs/missing.md", "not in the repo"), ("src/app.py", "not a document"),
        }
        found = [p for p in state.findings if "docs/lab.md says" in p.text]
        assert found and all(p.severity == "should_fix" and p.status == "proposed" for p in found)
        assert found[0].text == 'The demo lets an experiment take 6 to 60 tickets. docs/lab.md says: "how many tickets (10 to 60)"'
        assert found[0].fix == "Use 10 to 60"
        prompt = prompt_of(h, n, "review", 0)
        assert "## Documents of the product" in prompt and "review-docs" in prompt and "`contradictions`" in prompt
        assert not (design_of(h, n) / "review-docs" / "a-v1-r1").exists()  # the review's copy is gone
        await h.rt.stop()

    run(main())


def test_a_made_up_quote_is_dropped_with_a_warning_and_an_unknown_shot_is_kept(tmp_path):
    async def main():
        h, rv, b, n = await reviewed_with(tmp_path, "[fake:contradiction-bad-quote]")
        state = rv.review_state(n, "a", "v1")
        assert not [p for p in state.findings if "docs/lab.md says" in p.text]
        assert any("its quote is in no given document" in w for w in state.review.warnings)
        assert state.review.rules == "checked"  # a reviewer opened the document
        await h.rt.stop()
        h, rv, b, n = await reviewed_with(tmp_path / "noshot", "[fake:contradiction-noshot]")
        found = [p for p in rv.review_state(n, "a", "v1").findings if "docs/lab.md says" in p.text]
        assert found and found[0].severity == "should_fix"
        assert (found[0].screen, found[0].screen_unknown) == ("Nowhere", True)  # kept as written, shown as not on a known screen (#1412)
        await h.rt.stop()

    run(main())


def test_a_contradiction_about_an_approved_screen_written_as_a_slug_is_dropped(tmp_path):
    async def main():
        h, studio, b, n = await built_with(tmp_path, "[fake:contradiction-slug]", BRIEF_DOCS)
        rv = dr.DesignReview(b)
        rv.approve_screen(n, "a", ScreenRequest(screen="Main screen"))
        rv.start(n, "a", "v1")
        await db.drain()
        state = rv.review_state(n, "a", "v1")
        assert state.review is not None and state.review.status == "done"
        assert not [p for p in state.findings if "docs/lab.md says" in p.text]
        await h.rt.stop()

    run(main())


def test_the_review_says_when_the_rules_were_not_checked(tmp_path):
    async def main():
        h, rv, b, n = await reviewed_with(tmp_path, "[fake:unread-docs]")
        review = rv.review_state(n, "a", "v1").review
        assert (review.rules, review.documents, review.documents_unread) == ("unread", [], ["docs/lab.md"])
        await h.rt.stop()
        h, rv, b, n = await reviewed_with(tmp_path / "none", brief=BRIEF)  # the brief names no document
        review = rv.review_state(n, "a", "v1").review
        assert review.rules == "no_documents" and review.documents == []
        assert "do not judge the product's rules" in prompt_of(h, n, "review", 0)
        await h.rt.stop()

    run(main())


# -- Finish -----------------------------------------------------------------------------------------------------

def test_open_assumptions_are_listed_before_finish_and_end_up_in_the_tickets_as_not_checked(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path, brief=BRIEF + "- [fake:assumptions]\n")
        design = design_of(h, n)
        gate = rv.finish_gate(n, "a")
        assert gate.can_finish and gate.blockers == []  # never a blocker
        assert [a.id for a in gate.open_assumptions] == ["s1", "s2"]
        answer(rv.b, n, "s1", "right")
        assert [a.id for a in rv.finish_gate(n, "a").open_assumptions] == ["s2"]
        body = (await fin.propose(n)).tickets[0].body
        assert "## Not checked" in body and "- Not checked: Not now puts an experiment back to draft. To settle:" in body
        assert "6 to 60" not in body  # confirmed: not in the tickets
        assert "They are not requirements" in body
        # an answer given after the proposal counts: the saved proposal and the tickets that are made follow it
        answer(rv.b, n, "s2", "right")
        assert "## Not checked" not in fin.saved_split(n).tickets[0].body
        answer(rv.b, n, "s2", "reopen")
        calls = Calls(h.gh)
        req = request("t1")
        res = await fin.finish(n, req, create_tickets=calls, end_run=h.rt.finish_design)
        assert res.closed
        made = calls.calls[0][0][0].body
        assert made.count("## Not checked") == 1 and "- Not checked: Not now puts an experiment back to draft." in made
        assert "Not checked" in (design / "finish.json").read_text()
        # a prompt of the split job lists them as guesses, not as rules
        split = prompt_of(h, n, "split")
        assert "## Not checked: guesses of the designer that nobody confirmed" in split and "write no acceptance criterion" in split
        await h.rt.stop()

    run(main())


def test_a_criterion_that_restates_an_open_assumption_is_a_warning(tmp_path):
    from mifal import design_finish as df

    class T:
        key = "t1"
        body = "## Acceptance criteria\n\n- An experiment takes 6 to 60 tickets in the form\n- It is fast\n"

    c = df._Ctx(None, tmp_path, "", None, True, "a", None, 1)  # type: ignore[arg-type]
    c.assumptions = [{"text": "An experiment takes 6 to 60 tickets.", "status": "open"}]
    got = df.DesignFinisher._assumption_warnings(c, [T()])
    assert len(got) == 1 and "states an assumption nobody confirmed" in got[0] and "t1" in got[0]
    c.assumptions = []
    assert df.DesignFinisher._assumption_warnings(c, [T()]) == []
    assert das.NOT_CHECKED_BEGIN in das.apply_not_checked("x", [{"text": "a", "status": "open"}])


def test_a_different_guess_is_never_taken_for_a_repeat_but_a_rewording_is():
    same = das._same
    assert same("An experiment takes 6 to 60 tickets.", "An experiment takes between 6 to 60 tickets.")
    assert not same("An experiment takes 6 to 60 tickets.", "An experiment takes 10 to 60 tickets.")
    assert not same("Only the owner can pause an experiment", "Only the owner can delete an experiment")
    assert not same("A paused experiment can be resumed", "A paused experiment cannot be resumed")
    assert not same("An experiment can be stopped", "An experiment can never be stopped")


def test_a_contradiction_about_a_known_open_screen_outside_the_scope_keeps_the_briefs_name():
    shot = {"screen": "Other", "state": "", "viewport": "desktop", "theme": "light"}
    screens = {"Experiment running": ()}
    c = {"screen": "experiment-running", "state": "", "viewport": "desktop", "theme": "light"}
    got = dr.DesignReview._contradiction_shot(c, [shot], set(), screens)
    assert got is not None and got["screen"] == "Experiment running"


def test_an_assumption_written_with_a_slug_keeps_the_briefs_screen_name(tmp_path):
    from mifal.runtime.redact import Redactor

    brief = "# D\n\n## Screens\n\n- **Main screen**: x\n"
    design = tmp_path / "design"
    design.mkdir()
    n = das.add(design, "a", "v1", [{"text": "A limit of 5", "screen": "main-screen"}, {"text": "Other rule", "screen": "nope"}], brief, Redactor({}))
    assert n == 2
    got = {a["text"]: a["screen"] for a in das.items(design, "a")}
    assert got == {"A limit of 5": "Main screen", "Other rule": ""}
