"""Issue #829: the umbrella inspector suggests pausing a sibling or sending it back for a new plan; the owner approves.
Levels, the approval rails (manager problem, attention, Undo, `manager_events`), the three states of `replan`, no repeat."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from engine_stubs import Harness, wait_for
from test_umbrella_inspector import coder_says, handoff, inspector_calls, make, notes, ready, umbrella_run, waiting_runs

from mifal import attention as attention_mod
from mifal import board as board_mod
from mifal.runtime import inspector
from mifal.runtime.manager import apply, inspector_apply, store
from mifal.schemas import AnswerReviewRequest, InspectorActionOut, InspectorEvidence, RepoSettings, ReplanOf, RunActor
from mifal.settings import load_repo_settings, save_repo_settings

SHARED = "src/shared.py"


def ctx_of(h: Harness) -> Any:
    return SimpleNamespace(id="test", engine=h.engine, project=h.project, runtime=h.rt, bus=h.bus)


def set_level(h: Harness, name: str, level: str) -> None:
    repo = load_repo_settings(h.project)
    manager = repo.manager.model_copy(update={"levels": {**repo.manager.levels, name: level}})
    save_repo_settings(h.project, RepoSettings.model_validate({**repo.model_dump(), "manager": manager.model_dump()}))


def inspector_problems(h: Harness, state: str | None = None):
    return [p for p in store.list_problems(h.engine, state) if p.kind == "inspector"]


def assert_replanned(h: Harness, sibling: int, old_seq: int, umbrella: int) -> None:
    """#1206: the stopped run ends with reason `replan` and names the inspector; the new run says which run it replaces."""
    old, new = h.record(sibling, old_seq), h.record(sibling, old_seq + 1)
    inspector_actor = RunActor(kind="inspector", actor="inspector", action="replan")
    assert old.error is not None and old.error.reason == "replan" and old.cancelled_by == inspector_actor
    assert new.replan_of == ReplanOf(ticket=str(sibling), seq=old_seq, umbrella=umbrella)
    assert new.started_by == inspector_actor


def action(kind: str, sibling: int, *, cause: str = "shared helper changed", source: int | None = 2) -> InspectorActionOut:
    return InspectorActionOut(
        kind=kind, sibling=sibling, source=source, cause=cause, reason=f"#{source} changed {SHARED}, which #{sibling} builds on",
        note="Plan again on the new helper.", evidence=InspectorEvidence(files=[SHARED]),
    )


async def umbrella_with_waiting_sibling(tmp_path, marker: str = "", *, suggests: bool = True, **kw: Any):
    """Numbers: 1 is b (asks, so its run waits with its plan), 2 is a (its Coder's handoff carries `marker`), 3 the umbrella."""
    responses = [coder_says(2, handoff(marker))] if marker else []
    h, spy = make(tmp_path, responses, autonomy=2, runtime_settings={"max_concurrent": 1}, **kw)
    b = h.issue(f"b [fake:ask] [fake:files={SHARED}]", labels=())
    a = h.issue("a [fake:files=src/a.py]", labels=())
    u = h.gh.add_issue("umbrella", body="", labels=()).number
    assert (b, a, u) == (1, 2, 3)
    h.gh.set_sub_issues(u, [b, a])
    await h.rt.start()
    await h.rt.sync_now()
    await ready(h, u)
    await wait_for(lambda: b in waiting_runs(h) and (str(b), 1) not in h.rt._run_tasks)  # noqa: SLF001 - parked, no executor
    if marker:
        done = (lambda: bool(inspector_problems(h))) if suggests else (lambda: any("does not name" in x.why for x in inspector.load_skipped(h.paths, umbrella_run(h, u))))
        await wait_for(lambda: a in waiting_runs(h) or done())
        if a in waiting_runs(h):
            await h.rt.answer_review(a, AnswerReviewRequest(answers=["ISO", "UTC"]))
        await wait_for(lambda: done() and umbrella_run(h, u).status == "waiting")
    return h, spy, b, a, u


def test_a_pause_is_suggested_listed_in_attention_and_approving_it_holds_the_sibling(tmp_path):
    async def main():
        h, _spy, b, _a, u = await umbrella_with_waiting_sibling(tmp_path, "[fake:inspector-pause=1]")
        (problem,) = inspector_problems(h)
        assert problem.state == "waiting_owner" and problem.ticket == b and problem.key.startswith(f"inspector:{u}:pause:{b}:")
        assert h.record(b).stack_hold is None  # nothing happened yet: it only suggests
        # the attention list: a manager item with the reason and the evidence, linked to the umbrella run
        items, keys = attention_mod._manager_items(ctx_of(h), "test")  # noqa: SLF001
        (item,) = items
        assert item.kind == "manager" and item.issue_number == b and problem.key in keys
        assert SHARED in item.summary and f"/runs/{u}/" in item.link
        assert [o.action for o in item.options] == ["pause_run"] and item.options[0].recommended
        # the parked umbrella run is not a question for the owner
        assert umbrella_run(h, u).status == "waiting"
        assert not [i for i in attention_mod._ticket_items(ctx_of(h), "test") if i.issue_number == u]  # noqa: SLF001
        from mifal.api.manager_routes import _suggestions  # noqa: PLC0415

        (waiting,) = _suggestions(ctx_of(h), u)
        assert waiting.state == "waiting" and waiting.sibling == b and waiting.source == 2 and waiting.reason
        # the card of the sub-ticket on the board
        board = board_mod.build_board(h.project, h.engine, h.rt, "default")
        card = next(c for c in board.cards if c.number == b)
        assert card.inspector_suggestion is not None and card.inspector_suggestion.kind == "pause"
        assert card.inspector_suggestion.umbrella == u and f"/runs/{u}/" in card.inspector_suggestion.link
        # approve: the sibling is held, logged as the owner's choice with the reason
        message = await apply.apply_option(ctx_of(h), problem.key, 0)
        assert "Paused" in message
        rec = h.record(b)
        assert rec.stack_hold is not None and rec.stack_hold.kind == "inspector" and rec.stack_hold.umbrella == u
        assert rec.stack_hold.suggestion == problem.key
        (choice,) = store.events_of(h.engine, problem_key=problem.key, kinds=["owner_choice"])
        data = store.data_of(choice)
        assert data["action"] == "pause_run" and data["kind"] == "inspector" and data["params"]["reason"]
        assert data["params"]["evidence"] == [SHARED] and data["undo"]["undoable"]
        board = board_mod.build_board(h.project, h.engine, h.rt, "default")
        card = next(c for c in board.cards if c.number == b)
        assert card.inspector_suggestion is None and card.run is not None and card.run.stack_hold is not None
        assert card.run.stack_hold.card_text().startswith("Paused by the umbrella inspector: ")
        assert attention_mod._manager_items(ctx_of(h), "test") == ([], set())  # noqa: SLF001
        # the run page lists it as approved, with the Undo event
        (view,) = _suggestions(ctx_of(h), u)
        assert view.state == "approved" and view.kind == "pause" and view.event_id == choice.id and view.evidence == [SHARED]
        # Undo lifts the pause
        await apply.undo_event(ctx_of(h), choice.id)
        assert h.record(b).stack_hold is None
        assert any(e["type"] == "run.released" for e in h.events(b))
        await h.rt.stop()

    asyncio.run(main())


def test_dismissing_a_suggestion_is_logged_and_the_same_cause_is_not_suggested_again(tmp_path):
    async def main():
        h, spy, b, a, u = await umbrella_with_waiting_sibling(tmp_path, "[fake:inspector-pause=1]")
        (problem,) = inspector_problems(h)
        apply.dismiss(ctx_of(h), problem.key)
        assert inspector_problems(h)[0].state == "ignored"
        (event,) = store.events_of(h.engine, problem_key=problem.key, kinds=["owner_choice"])
        assert store.data_of(event)["dismissed"] and store.data_of(event)["kind"] == "inspector"
        assert attention_mod._manager_items(ctx_of(h), "test") == ([], set())  # noqa: SLF001
        # the same cause comes again in a later wake-up: nothing new is suggested
        record = umbrella_run(h, u)
        events = inspector.load_events(h.paths, record)
        inspector._write(inspector.folder(h.paths, record) / "events.json", [*events, {  # noqa: SLF001
            "n": len(events) + 1, "at": "2026-01-01T00:00:00+00:00", "sub": a, "type": "handoff",
            "detail": {"text": f"[fake:inspector-pause=1] touches {SHARED}"}}])
        calls = len(inspector_calls(spy))
        await h.rt.stop()
        h.rt = h.make_runtime()
        await h.rt.start()
        await h.run_to_idle()
        assert len(inspector_calls(spy)) == calls + 1
        assert len(inspector_problems(h)) == 1 and inspector_problems(h)[0].state == "ignored"
        why = [s.why for s in inspector.load_skipped(h.paths, umbrella_run(h, u))]
        assert any("suggested already" in w for w in why)
        await h.rt.stop()

    asyncio.run(main())


def test_the_level_decides_off_drops_it_and_auto_does_it_at_once(tmp_path):
    async def main():
        h, _spy, b, _a, u = await umbrella_with_waiting_sibling(tmp_path)
        record = umbrella_run(h, u)
        set_level(h, "pause_run", "off")
        line = await inspector_apply.propose_action(h.rt, record, action("pause", b), "why")
        assert "turned off" in line and inspector_problems(h) == [] and h.record(b).stack_hold is None
        set_level(h, "pause_run", "auto")
        line = await inspector_apply.propose_action(h.rt, record, action("pause", b), "because it builds on the helper")
        assert "done" in line and h.record(b).stack_hold is not None
        (problem,) = inspector_problems(h)
        assert problem.state == "handling"
        (done,) = store.events_of(h.engine, problem_key=problem.key, kinds=["action"])
        data = store.data_of(done)
        assert data["auto"] is True and data["why"] == "because it builds on the helper" and data["evidence"] == [SHARED]
        assert data["undo"]["undoable"]
        await apply.undo_event(ctx_of(h), done.id)
        assert h.record(b).stack_hold is None
        await h.rt.stop()

    asyncio.run(main())


def test_evidence_that_names_no_sibling_file_is_dropped(tmp_path):
    async def main():
        h, spy, b, _a, u = await umbrella_with_waiting_sibling(tmp_path, "[fake:inspector-pause=1:src/unrelated.py]", suggests=False)
        assert inspector_problems(h) == []
        why = [s.why for s in inspector.load_skipped(h.paths, umbrella_run(h, u))]
        assert any("does not name a file" in w for w in why)
        await h.rt.stop()

    asyncio.run(main())


def test_replan_of_a_parked_run_ends_it_and_the_new_planner_reads_the_note(tmp_path):
    async def main():
        h, spy, b, _a, u = await umbrella_with_waiting_sibling(tmp_path)
        record = umbrella_run(h, u)
        first = h.record(b)
        assert first.status == "waiting"
        await inspector_apply.propose_action(h.rt, record, action("replan", b), "why")
        (problem,) = inspector_problems(h, "waiting_owner")
        card = next(c for c in board_mod.build_board(h.project, h.engine, h.rt, "default").cards if c.number == b)
        assert card.inspector_suggestion is not None and card.inspector_suggestion.kind == "replan"
        await apply.apply_option(ctx_of(h), problem.key, 0)
        await wait_for(lambda: h.rt.index.latest_for_issue(b).seq == first.seq + 1)
        assert h.record(b, first.seq).status == "cancelled"
        assert_replanned(h, b, first.seq, u)
        assert [n.sibling for n in notes(h, u) if n.state == "delivered"] == [b]
        await wait_for(lambda: any(r.ticket == str(b) and r.role == "planner" and "Plan again on the new helper." in r.prompt for r in spy.requests))
        await h.rt.stop()

    asyncio.run(main())


def test_replan_of_a_live_run_stops_at_the_next_step_boundary(tmp_path):
    async def main():
        h, spy = make(tmp_path, [{"match": {"role": "coder"}, "edits": [{"path": "f.txt", "content": "x\n"}], "delay_s": 3}])
        b = h.issue("b [fake:files=src/shared.py]", labels=())
        u = h.gh.add_issue("umbrella", body="", labels=()).number
        h.gh.set_sub_issues(u, [b])
        await h.rt.start()
        await h.rt.sync_now()
        await ready(h, u)
        await wait_for(lambda: h.rt.index.latest_for_issue(b) is not None and h.record(b).status == "running"
                       and any(s.role == "coder" and s.status == "running" for s in h.record(b).steps))
        first = h.record(b)
        await inspector_apply.propose_action(h.rt, umbrella_run(h, u), action("replan", b), "why")
        (problem,) = inspector_problems(h, "waiting_owner")
        await apply.apply_option(ctx_of(h), problem.key, 0)
        # the Coder step in flight finished; then the run stopped as cancelled and a new run began at the Planner
        await wait_for(lambda: h.rt.index.latest_for_issue(b).seq == first.seq + 1)
        old = h.record(b, first.seq)
        assert old.status == "cancelled" and all(s.status != "running" for s in old.steps)
        assert any(s.role == "coder" and s.status == "succeeded" for s in old.steps)
        assert_replanned(h, b, first.seq, u)
        await wait_for(lambda: any(r.ticket == str(b) and r.role == "planner" and "Plan again on the new helper." in r.prompt for r in spy.requests))
        await h.rt.stop()

    asyncio.run(main())


def test_replan_of_a_succeeded_run_with_an_open_pr_is_a_feedback_run(tmp_path):
    async def main():
        h, spy = make(tmp_path)
        b = h.issue("b [fake:files=src/shared.py]", labels=())
        u = h.gh.add_issue("umbrella", body="", labels=()).number
        h.gh.set_sub_issues(u, [b])
        await h.rt.start()
        await h.rt.sync_now()
        await ready(h, u)
        await wait_for(lambda: h.rt.index.latest_for_issue(b) is not None and h.record(b).status == "succeeded")
        assert h.record(b).pr is not None and h.record(b).pr.state != "merged"
        await inspector_apply.propose_action(h.rt, umbrella_run(h, u), action("replan", b), "why")
        (problem,) = inspector_problems(h, "waiting_owner")
        await apply.apply_option(ctx_of(h), problem.key, 0)
        new = h.rt.index.latest_for_issue(b)
        assert new.seq == 2 and new.kind == "feedback"
        await h.run_to_idle()
        assert any(r.ticket == str(b) and "Plan again on the new helper." in r.prompt for r in spy.requests)
        await h.rt.stop()

    asyncio.run(main())


def test_replan_of_a_merged_ticket_opens_a_follow_up_and_undo_closes_it(tmp_path):
    async def main():
        h, _spy = make(tmp_path)
        b = h.issue("b [fake:files=src/shared.py]", labels=())
        u = h.gh.add_issue("umbrella", body="", labels=()).number
        h.gh.set_sub_issues(u, [b])
        await h.rt.start()
        await h.rt.sync_now()
        await ready(h, u)
        await wait_for(lambda: h.rt.index.latest_for_issue(b) is not None and h.record(b).status == "succeeded")
        pr = h.record(b).pr
        h.rt.index.set_pr_state(b, pr.number, "merged", "2026-01-01T00:00:00+00:00")
        await inspector_apply.propose_action(h.rt, umbrella_run(h, u), action("replan", b, cause="helper moved"), "why")
        (problem,) = inspector_problems(h, "waiting_owner")
        await apply.apply_option(ctx_of(h), problem.key, 0)
        assert h.rt.index.latest_for_issue(b).seq == 1  # no new run: a follow-up ticket instead
        (choice,) = store.events_of(h.engine, problem_key=problem.key, kinds=["owner_choice"])
        follow = store.data_of(choice)["undo"]["ticket"]
        assert follow not in (b, u)
        issue = h.gh.get_issue(follow)
        assert issue.title.startswith(f"Follow-up to #{b}: helper moved") and "Plan again" in issue.body
        await apply.undo_event(ctx_of(h), choice.id)
        assert h.gh.get_issue(follow).state == "closed"
        await h.rt.stop()

    asyncio.run(main())


def test_the_filter_keeps_the_gentle_rules(monkeypatch):
    from mifal.runtime.states import is_active  # noqa: F401

    monkeypatch.setattr(inspector.integration, "is_autonomous", lambda engine, n: n == 99)  # umbrella 99 is autonomous

    out = lambda **kw: InspectorActionOut(**{"kind": "pause", "sibling": 2, "cause": "c", "reason": "r", "source": 1,  # noqa: E731
                                              "evidence": InspectorEvidence(files=["src/api/x.py"]), **kw})
    facts = {2: {"plan": {"files": ["src/api/"], "decisions": [], "contracts": []}}}
    live = SimpleNamespace(status="running", stack_hold=None, pr=None)
    rt = SimpleNamespace(engine=None, index=SimpleNamespace(latest_for_issue=lambda n: live if n == 2 else None))
    kept, dropped = inspector.filter_actions(
        rt, 9, [out(), out(sibling=7, cause="z"), out(source=2, cause="y"), out(cause="k"), out(evidence=InspectorEvidence(files=["x.py"]), cause="w")],
        [2], facts, {}, lambda key: key.endswith(inspector.suggestion_key(9, out(cause="k")).rsplit(":", 1)[1]))
    assert [a.cause for a in kept] == ["c"]
    assert len(dropped) == 4  # not a sub-ticket, its own change, a known cause, no evidence
    done = SimpleNamespace(status="succeeded", stack_hold=None, pr=None)
    rt.index.latest_for_issue = lambda n: done
    assert inspector.filter_actions(rt, 9, [out()], [2], facts, {}, lambda k: False)[0] == []  # nothing to pause
    assert [a.kind for a in inspector.filter_actions(rt, 9, [out(kind="replan")], [2], facts, {}, lambda k: False)[0]] == ["replan"]
    # an autonomous umbrella asks nobody (#1535): no pause, no replan; the reason shows under "Chose not to act on"
    rt.index.latest_for_issue = lambda n: live
    kept, dropped = inspector.filter_actions(rt, 99, [out(), out(kind="replan", cause="r2")], [2], facts, {}, lambda k: False)
    assert kept == [] and [why for _what, why in dropped] == ["an autonomous umbrella asks nobody"] * 2
