"""Issue #1567: the open remarks of an autonomous umbrella's result, and no box on a decision that is not the owner's
(docs/autonomous-umbrella.md, "The gate and the result"). The review run is a stand-in with real verdict.json files; the fix route
runs on the real gate of `test_umbrella_gate`."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any

import pytest
from test_umbrella_gate import end_of, fix_issues, gate_ready, your_turn
from test_umbrella_tickets import GREEN

from mifal import autonomous
from mifal.runtime import integration, umbrella_gate as gate, umbrella_remarks as remarks, umbrella_result as result

CODE, UI, SPEC = "Code review", "UI review", "Spec review"


def fake_rt(tmp_path, reviews: dict[str, list[dict[str, Any]]], *, status: str = "succeeded", cost: float = 3.02, pr: int = 7) -> Any:
    """A runtime with one finished review run (#5) whose steps wrote `reviews` (node name -> findings)."""
    steps = []
    for i, (name, findings) in enumerate(reviews.items()):
        step = SimpleNamespace(id=f"0{i}-{name}", node_name=name)
        d = tmp_path / "steps" / step.id
        d.mkdir(parents=True)
        (d / "verdict.json").write_text(json.dumps({"findings": findings}), encoding="utf-8")
        steps.append(step)
    run = SimpleNamespace(seq=5, kind="review", status=status, pr=SimpleNamespace(number=pr), cost_usd=cost, steps=steps)
    index = SimpleNamespace(list=lambda **_k: [run], load=lambda _t, _s: run)
    paths = SimpleNamespace(step_dir=lambda _t, _s, sid: tmp_path / "steps" / sid)
    return SimpleNamespace(index=index, paths=paths)


def f(summary: str, severity: str = "should_fix", file: str | None = "web/a.tsx", line: int | None = 10, fix: str | None = None) -> dict[str, Any]:
    return {"severity": severity, "summary": summary, "file": file, "line": line, "fix": fix}


def test_the_same_remark_from_three_reviewers_is_one_row_with_three_names(tmp_path):
    same = "A picture without a file shows as broken."
    rt = fake_rt(tmp_path, {CODE: [f(same, fix="Leave it out.")], UI: [f(same, line=11)], SPEC: [f(same.upper(), line=None, file="other.py")]})
    rows, nice, seq = remarks.read(rt, 1, 7)
    assert (len(rows), nice, seq) == (1, 0, 5)
    assert rows[0]["reviewers"] == [CODE, UI, SPEC] and rows[0]["fix"] == "Leave it out."
    assert rows[0]["places"] == ["web/a.tsx:10", "web/a.tsx:11", "other.py"] and rows[0]["id"].startswith("remark:")


def test_two_texts_on_one_line_are_one_row_that_keeps_both_words(tmp_path):
    rt = fake_rt(tmp_path, {CODE: [f("The date is wrong in Hebrew.")], UI: [f("The button hides behind the bar on a phone.")]})
    [row], _, _ = remarks.read(rt, 1, 7)
    assert "button hides behind the bar" in row["detail"] and UI in row["detail"]


def test_problems_far_apart_in_one_file_stay_two_rows(tmp_path):
    rt = fake_rt(tmp_path, {CODE: [f("The date is wrong in Hebrew.", line=10), f("The button hides behind the bar.", line=200)]})
    assert len(remarks.read(rt, 1, 7)[0]) == 2


def test_blocking_ones_and_nice_to_have_are_not_rows_and_the_nice_ones_are_counted(tmp_path):
    rt = fake_rt(tmp_path, {CODE: [f("It crashes on start.", "blocking", line=1), f("A nicer name would help.", "nice_to_have", line=50)],
                            UI: [f("It crashes on start.", "should_fix", line=1), f("Make the logo bigger.", "nice_to_have", file="x.css", line=2)]})
    assert remarks.read(rt, 1, 7) == ([], 2, 5)


def test_no_remarks_without_a_finished_review_run_and_a_failed_one_does_not_count(tmp_path):
    rt = fake_rt(tmp_path, {CODE: [f("Something small.")]}, status="failed")
    assert remarks.read(rt, 1, 7) == ([], 0, None)
    assert remarks.read(fake_rt(tmp_path / "b", {CODE: [f("Something small.")]}), 1, 99) == ([], 0, None)
    assert remarks.read(fake_rt(tmp_path / "c", {CODE: []}), 1, 7) == ([], 0, 5)


def test_a_broken_finding_is_skipped(tmp_path):
    rt = fake_rt(tmp_path, {CODE: [{"severity": "huge", "summary": "x"}, f("A real one.")]})
    assert [r["text"] for r in remarks.read(rt, 1, 7)[0]] == ["A real one."]


def test_the_ticket_text_holds_every_file_and_stays_under_the_limit(tmp_path):
    long = "A long remark about something that goes wrong in a surprising way. " * 40
    rt = fake_rt(tmp_path, {CODE: [f(f"Case {i}: " + long, file=f"web/file{i}.tsx", line=1, fix="Do it this way. " * 60) for i in range(30)]})
    rows, _, _ = remarks.read(rt, 1, 7)
    g = remarks.group_of(rows, 0)
    assert len(rows) == 30 and len(g["body"]) <= remarks.BODY_MAX and len(g["title"]) <= remarks.TITLE_MAX
    assert all(f"web/file{i}.tsx" in g["body"] for i in range(30))


def test_a_different_should_fix_on_the_line_of_a_blocking_finding_stays_a_remark(tmp_path):
    rt = fake_rt(tmp_path, {CODE: [f("It crashes on start.", "blocking", line=1)], UI: [f("The button hides behind the bar.", line=1)]})
    assert [r["text"] for r in remarks.read(rt, 1, 7)[0]] == ["The button hides behind the bar."]


def test_a_should_fix_leads_a_row_that_a_nice_to_have_came_first_in(tmp_path):
    rt = fake_rt(tmp_path, {CODE: [f("A nicer name would help.", "nice_to_have", fix="Rename it.")], UI: [f("The button hides behind the bar.", fix="Move it.")]})
    [row], nice, _ = remarks.read(rt, 1, 7)
    assert row["text"] == "The button hides behind the bar." and row["reviewers"][0] == UI and row["fix"].startswith("Move it.") and nice == 0


def test_long_texts_on_long_paths_keep_every_file_in_the_ticket():
    rows = [{"id": f"remark:{i}", "text": f"Case {i}: " + "word " * 44, "places": ["web/src/" + "dir/" * 22 + f"file{i}.tsx:1"],
             "reviewers": [CODE, UI], "detail": "", "fix": "Do it. " * 80} for i in range(30)]
    g = remarks.group_of(rows, 0)
    assert len(g["body"]) <= remarks.BODY_MAX
    assert all(f"file{i}.tsx:1" in g["body"] for i in range(30))


def test_last_check_uses_the_round_stamps_and_falls_back_for_an_old_row(tmp_path):
    rt = fake_rt(tmp_path, {CODE: [f("x.")]})
    stamps = {"last_check": {"began": "2026-12-29T10:00:00+00:00", "at": "2026-12-29T10:06:10+00:00", "review_seq": 5}}
    assert remarks.last_check(rt, 1, stamps, 7) == {"usd": 3.02, "minutes": 6}
    assert remarks.last_check(rt, 1, {}, 7) == {"usd": 3.02, "minutes": None}
    assert remarks.last_check(fake_rt(tmp_path / "z", {CODE: []}, cost=0.0), 1, {}, 7) is None


def with_remarks(monkeypatch, rows: list[dict[str, Any]]) -> None:
    monkeypatch.setattr(remarks, "read", lambda _rt, _n, _pr: (rows, 3, 5))


def remark(i: int) -> dict[str, Any]:
    return {"id": f"remark:{i:08x}", "text": f"Problem number {i}.", "places": [f"web/f{i}.tsx:{i}"], "reviewers": [CODE], "detail": "", "fix": f"Fix number {i}."}


def test_the_result_lists_the_remarks_and_they_never_block_approve(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        from mifal.home import load_global_settings, save_global_settings

        settings = load_global_settings(h.project.home)
        settings.merge_manager = True
        save_global_settings(h.project.home, settings)
        await your_turn(h, out, merged)
        h.gh.set_head_sha(h.gh.find_pr(out.branch).number, end_of(h, out.umbrella)["commit"])
        with_remarks(monkeypatch, [remark(1), remark(2)])
        r = result.result(h.rt, out.umbrella)
        assert [x["id"] for x in r["remarks"]] == ["remark:00000001", "remark:00000002"] and (r["remarks_nice"], r["review_seq"]) == (3, 5)
        assert r["reason"] == "green" and r["can_approve"] is True
        await h.rt.stop()

    asyncio.run(main())


def test_two_chosen_remarks_open_one_ticket_that_holds_both_and_the_gate_goes_on(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        await your_turn(h, out, merged)
        with_remarks(monkeypatch, [remark(1), remark(2), remark(3)])
        n = len(fix_issues(h, out.umbrella))
        with pytest.raises(result.GateError) as exc:
            await result.fix(h.rt, out.umbrella, ["remark:nope"], "")
        assert exc.value.reason == "unknown_row" and integration.phase_of(h.engine, out.umbrella) == "your_turn"
        await result.fix(h.rt, out.umbrella, ["remark:00000001", "remark:00000003"], "")
        assert integration.phase_of(h.engine, out.umbrella) == "fixing"
        assert await integration.advance(h.rt, out.umbrella) == "fixing"
        opened = {int(x) for x in gate.read(h.engine, out.umbrella)["plan"]["opened"].values()}
        new = [i for i in fix_issues(h, out.umbrella) if i.number in opened]
        assert len(fix_issues(h, out.umbrella)) == n + 1 and len(new) == 1
        body = new[0].body
        for i in (1, 3):
            assert f"Problem number {i}." in body and f"web/f{i}.tsx:{i}" in body and f"Fix number {i}." in body
        assert "Problem number 2." not in body
        merged.update(i.number for i in new)
        assert await integration.advance(h.rt, out.umbrella) == "checks"
        assert await integration.advance(h.rt, out.umbrella) == "your_turn" and end_of(h, out.umbrella)["reason"] == "green"
        await h.rt.stop()

    asyncio.run(main())


def test_remarks_and_words_and_causes_make_at_most_five_tickets(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        await your_turn(h, out, merged)
        with_remarks(monkeypatch, [remark(1)])
        await result.fix(h.rt, out.umbrella, ["remark:00000001"], "also this")
        groups = gate.read(h.engine, out.umbrella)["plan"]["groups"]
        assert len(groups) == 2 and len({g["i"] for g in groups}) == 2
        await h.rt.stop()

    asyncio.run(main())


def test_a_decision_that_is_not_the_owners_is_refused_and_nothing_changes_but_a_yours_one_works(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        autonomous.log_event(h.rt, out.umbrella, "decided", "#3: asked which transport; the pick is SSE", ticket=3)
        autonomous.log_event(h.rt, out.umbrella, "decided", "#4: asked about the name. Yours to decide: the name", ticket=4)
        await your_turn(h, out, merged)
        decided = {d["yours"]: d["id"] for d in result.result(h.rt, out.umbrella)["decided"]}
        own, yours = decided[False], decided[True]
        before = gate.read(h.engine, out.umbrella)
        with pytest.raises(result.GateError) as exc:
            await result.fix(h.rt, out.umbrella, [yours, own], "")
        assert (exc.value.status, exc.value.reason) == (409, "nothing_to_decide") and "nothing to decide" in exc.value.detail
        assert integration.phase_of(h.engine, out.umbrella) == "your_turn" and gate.read(h.engine, out.umbrella) == before
        await result.fix(h.rt, out.umbrella, [yours], "")
        assert integration.phase_of(h.engine, out.umbrella) == "fixing"
        assert "name" in gate.read(h.engine, out.umbrella)["plan"]["groups"][0]["body"]
        await h.rt.stop()

    asyncio.run(main())


def test_the_gate_stores_when_the_last_round_began_and_ended(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        await your_turn(h, out, merged)
        last = gate.read(h.engine, out.umbrella)["last_check"]
        assert last["began"] and last["at"] and last["began"] <= last["at"]
        await h.rt.stop()

    asyncio.run(main())
