"""#1501: "Skip questions" saves `Designer decides`; a build or an Apply answers each one (what the demo does), mifal writes
the answers into the brief as the designer's, the owner can correct them, and Finish has no dead end. The agents are fakes."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_design_finish import Calls, ready  # noqa: F401  (autouse fixture)
from test_design_review import fake_shots  # noqa: F401  (autouse fixture)
from test_design_run import run

from mifal import design_answers as dans
from mifal import design_brief as brief_md
from mifal import design_finish as df
from mifal.runtime import design_state as ds
from mifal.schemas import AnswerItem, FinishRequest, FinishTicket
from test_design_build import BRIEF

Q = "Delete: undo or a confirm dialog, and for which kinds of item?"
OTHER = "Which colour is the badge?"


def skipped(marker: str = "[fake:answers]", extra: str = "") -> str:
    """A brief started with "Skip questions": every open question is `Designer decides`."""
    head = BRIEF + f"- {marker}\n" if marker else BRIEF
    return head + f"\n## Open questions\n- {Q}\n- {OTHER}\n{extra}\n## Answers\n- {Q} → Designer decides\n- {OTHER} → Designer decides\n"


def text_of(h, studio, n) -> str:
    rec = h.record(n)
    return (studio.paths.design_dir(rec.ticket, rec.seq) / "brief.md").read_text()


async def req(fin, n) -> FinishRequest:
    prop = await fin.propose(n)
    return FinishRequest(tickets=[FinishTicket(
        key="t1", title="Ticket", body="## Goal\n\nx\n\n## Screens and states\n\n- Other: state\n", requirements=[r.id for r in prop.requirements],
    )])


# -- the brief format ----------------------------------------------------------------------------------------------

def test_designer_decides_waits_and_designer_decided_counts_as_an_answer():
    md = skipped()
    assert brief_md.unanswered(md) == [Q, OTHER]
    md = brief_md.set_answer(md, Q, brief_md.designer_decided_text("Undo for a card, a dialog for a whole list."), raw=True)
    assert brief_md.unanswered(md) == [OTHER]
    assert brief_md.is_designer_decided(brief_md.answers(md)[Q])
    assert brief_md.decided_body(brief_md.answers(md)[Q]) == "Undo for a card, a dialog for a whole list."


def test_an_arrow_inside_an_answer_round_trips():
    md = brief_md.set_answer(skipped(), Q, "Undo → toast; list → dialog")
    assert brief_md.answers(md)[Q] == "Undo -> toast; list -> dialog"
    assert brief_md.set_answer(md, OTHER, "", constraint="a → b", designer_decides=True).count(OTHER + " →") == 1


def test_merge_never_touches_an_owner_answer_a_correction_or_coder_decides():
    md = skipped()
    md = brief_md.set_answer(md, Q, brief_md.OWNER_CORRECTED + "A dialog always.", raw=True)
    md = brief_md.set_answer(md, OTHER, "", coder_decides=True)
    assert dans.merge(md, {Q: "x", OTHER: "y"}) == md


def test_a_stored_answer_is_taken_back_when_the_option_has_none():
    md = dans.merge(skipped(), {Q: "Undo."})
    assert brief_md.is_designer_decided(brief_md.answers(md)[Q])
    back = dans.merge(md, {}, {Q: "keep it short"})
    assert brief_md.answers(back)[Q] == "Designer decides: keep it short"


# -- a build answers them ------------------------------------------------------------------------------------------

def test_a_skipped_dialog_question_gets_through_finish_with_the_designers_answer(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path, brief=skipped())
        prompt_files = [j for j in h.record(n).studio_jobs if j.kind == "build"]
        prompt = (studio.paths.design_dir(*(str(h.record(n).ticket), 1)) / prompt_files[0].prompt_file).read_text()
        assert "## Questions the designer decides" in prompt and f"`q1`: {Q}" in prompt and "`answers`" in prompt
        text = text_of(h, studio, n)
        assert f"- {Q} → Designer decided: The demo decides q1" in text and f"- {OTHER} → Designer decided: The demo decides q2" in text
        assert "Coder decides" not in text
        gate = rv.finish_gate(n, "a")
        assert gate.can_finish and gate.open_questions == 0 and gate.blockers == []
        assert rv.b.state(n, "a").brief_changed is False
        calls = Calls(h.gh)
        res = await fin.finish(n, await req(fin, n), create_tickets=calls, end_run=h.rt.finish_design)
        assert res.closed
        body = calls.calls[0][0][0].body
        assert f"{Q} → Designer decided: The demo decides q1" in body
        await h.rt.stop()

    run(main())


def test_the_owner_can_correct_the_designers_answer_and_the_ticket_says_it_overrides_the_demo(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path, brief=skipped())
        studio.save_answers(n, [AnswerItem(question=Q, answer="A dialog for every delete.")])
        text = text_of(h, studio, n)
        assert f"- {Q} → Owner corrected: A dialog for every delete." in text
        assert rv.finish_gate(n, "a").can_finish and rv.b.state(n, "a").brief_changed is False
        calls = Calls(h.gh)
        await fin.finish(n, await req(fin, n), create_tickets=calls, end_run=h.rt.finish_design)
        body = calls.calls[0][0][0].body
        assert "A dialog for every delete. (the owner's correction: it overrides what the demo and its screenshots show)" in body
        await h.rt.stop()

    run(main())


def test_an_answer_the_designer_left_out_stays_open_and_blocks_finish_as_questions(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path, brief=skipped("[fake:answers-partial]"))
        text = text_of(h, studio, n)
        assert f"- {Q} → Designer decided:" in text and f"- {OTHER} → Designer decides" in text and "decided: " not in text.split(OTHER)[-1]
        gate = rv.finish_gate(n, "a")
        assert not gate.can_finish and gate.open_questions == 1
        assert [i.kind for i in gate.items] == ["questions"]
        studio.save_answers(n, [AnswerItem(question=OTHER, answer="Green")])
        assert rv.finish_gate(n, "a").can_finish
        await h.rt.stop()

    run(main())


def test_the_owner_answer_wins_over_a_later_designer_answer_and_no_job_writes_over_it(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path, brief=skipped())
        studio.save_answers(n, [AnswerItem(question=OTHER, answer="Green")])
        studio.sync_answers(n, "a")
        assert f"- {OTHER} → Owner corrected: Green" in text_of(h, studio, n)
        await h.rt.stop()
        h, studio, rv, fin, n = await ready(tmp_path / "plain", brief=skipped(""))  # waiting, no designer answer: a plain answer
        studio.save_answers(n, [AnswerItem(question=OTHER, answer="Green")])
        assert f"- {OTHER} → Green" in text_of(h, studio, n)
        await h.rt.stop()

    run(main())


# -- the gate and the old text -------------------------------------------------------------------------------------

def test_designer_decides_and_coder_decides_are_exclusive_and_coder_decides_stays_refused_for_a_dialog(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path, brief=skipped(""))
        with pytest.raises(Exception, match="choose one") as err:
            studio.save_answers(n, [AnswerItem(question=Q, coder_decides=True, designer_decides=True)])
        assert err.value.status == 422
        with pytest.raises(Exception, match="design decision"):
            studio.save_answers(n, [AnswerItem(question=Q, coder_decides=True)])
        studio.save_answers(n, [AnswerItem(question=OTHER, coder_decides=True, constraint="stay on the palette")])
        assert f"- {OTHER} → Coder decides: stay on the palette" in text_of(h, studio, n)
        assert studio.get_brief(n).surface_questions == [Q]
        await h.rt.stop()

    run(main())


def test_an_old_coder_decides_on_a_dialog_question_blocks_with_kind_surface_and_a_field_answer_clears_it(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path, brief=skipped("").replace("Q → Designer decides", ""))
        rec = h.record(n)
        file = studio.paths.design_dir(rec.ticket, rec.seq) / "brief.md"
        file.write_text(file.read_text().replace(f"{Q} → Designer decides", f"{Q} → Coder decides"))
        gate = rv.finish_gate(n, "a")
        assert "surface" in [i.kind for i in gate.items]
        studio.save_answers(n, [AnswerItem(question=Q, answer="Undo for a card, a dialog for a list.")])
        assert "surface" not in [i.kind for i in rv.finish_gate(n, "a").items]
        await h.rt.stop()

    run(main())


def test_every_blocker_of_the_gate_comes_with_a_kind_and_the_list_is_complete():
    import inspect
    import re
    from typing import get_args

    from mifal import design_review as dr
    from mifal.schemas import GateBlockerKind

    src = inspect.getsource(dr.DesignReview._gate)
    assert "blockers.append(" not in src.replace("            blockers.append(message)", "")  # every blocker goes through add()
    used = set(re.findall(r'\badd\("([a-z_]+)"', src)) | set(re.findall(r'kind="([a-z_]+)"', src))
    assert used == set(get_args(GateBlockerKind))
    ts = (Path(__file__).resolve().parents[2] / "web/src/lib/api/types/design.ts").read_text()
    union = re.search(r"export type GateBlockerKind =((?:\n?[^\n]*'[a-z_]+'[^\n]*)+)", ts)
    assert union and set(re.findall(r"'([a-z_]+)'", union.group(1))) == set(get_args(GateBlockerKind))  # the web type is the server's list


def test_a_coder_decides_dialog_question_is_asked_of_the_designer_but_the_brief_keeps_it():
    text = skipped("").replace(f"{Q} → Designer decides", f"{Q} → Coder decides")
    assert [q for _, q in dans.to_ask(text)] == [Q, OTHER]
    assert "`q1`" in "\n".join(dans.prompt_lines(text))
    merged = dans.merge(text, {Q: "A dialog for a list."}, {})
    assert f"- {Q} → Coder decides" in merged  # the owner confirms it in the field; the answer is only offered


def test_the_brief_follows_the_picked_option_and_a_lone_built_option_counts_as_picked(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path, brief=skipped())
        rec = h.record(n)
        design = studio.paths.design_dir(rec.ticket, rec.seq)
        assert studio.picked_option(design) == "a"
        dans.store(design, "b", {Q: "Option b uses undo.", OTHER: "Blue"}, replace=True)
        studio.sync_answers(n, "b")
        assert f"- {Q} → Designer decided: Option b uses undo." in text_of(h, studio, n)
        studio.sync_answers(n, "")  # no option stands: the answers go back to waiting
        assert f"- {Q} → Designer decides" in text_of(h, studio, n)
        studio.sync_answers(n, "a")
        assert f"- {Q} → Designer decided: The demo decides q1" in text_of(h, studio, n)
        await h.rt.stop()

    run(main())


def test_a_design_with_no_screens_refuses_an_old_coder_decides_dialog_question_until_the_owner_answers(tmp_path):
    from test_design_finish import NO_UI, no_ui, request  # noqa: PLC0415

    async def main():
        h, fin, n = await no_ui(tmp_path)
        rec = h.record(n)
        file = fin.b.studio.paths.design_dir(rec.ticket, rec.seq) / "brief.md"
        file.write_text(NO_UI + f"\n## Open questions\n- {Q}\n\n## Answers\n- {Q} → Coder decides\n")
        with pytest.raises(df.GateBlocked, match="design decision"):
            await fin.finish(n, request("a", docs_pr=False), create_tickets=Calls(h.gh), end_run=h.rt.finish_design)
        fin.b.studio.save_answers(n, [AnswerItem(question=Q, answer="Undo for a card, a dialog for a list.")])
        res = await fin.finish(n, request("a", docs_pr=False), create_tickets=Calls(h.gh), end_run=h.rt.finish_design)
        assert res.closed
        await h.rt.stop()

    run(main())


# -- #1573: restoring a version brings back the designer's answers of that version ----------------------------------

def test_restoring_an_old_version_brings_back_its_designer_answers(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path, brief=skipped())
        rec = h.record(n)
        design = studio.paths.design_dir(rec.ticket, rec.seq)
        assert f"- {Q} → Designer decided: The demo decides q1" in text_of(h, studio, n)
        dans.store(design, "a", {Q: "What a newer version did.", OTHER: "Green"}, replace=True)  # a newer version's answers
        studio.sync_answers(n, "a")
        assert "What a newer version did." in text_of(h, studio, n)
        new = rv.b.restore(n, "a", "v1")
        text = text_of(h, studio, n)
        assert f"- {Q} → Designer decided: The demo decides q1" in text and "What a newer version did." not in text
        assert new.summary == "Restored from v1"
        assert dans.read(design)["versions"][f"a/{new.id}"] == dans.for_option(design, "a")
        await h.rt.stop()

    run(main())


def test_restoring_a_version_without_stored_answers_keeps_the_current_ones_and_says_so(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path, brief=skipped())
        rec = h.record(n)
        design = studio.paths.design_dir(rec.ticket, rec.seq)
        data = dans.read(design)
        data["versions"] = {}  # a version made before the copies existed
        ds.write_json(design / ds.DESIGNER_ANSWERS_JSON, data)
        before = text_of(h, studio, n)
        new = rv.b.restore(n, "a", "v1")
        assert text_of(h, studio, n) == before
        assert "No designer answers were stored for v1" in new.summary
        await h.rt.stop()

    run(main())
