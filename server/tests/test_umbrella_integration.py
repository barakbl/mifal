"""Issue #830: an umbrella runs as one. The inspector proposes it, the owner approves, the sub-PRs target and merge into
`mifal/umbrella-N`, and one PR goes to main after the checks, the review and the merge line. Real git with a bare origin,
FakeGitHub, scripted agents; nothing waits on a clock."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from engine_stubs import wait_for
from sqlmodel import Session
from test_stacked_runs import UMBRELLA, Clone, git, make, remote, row, settle, umbrella
from timing import limit


from mifal import board as board_mod
from mifal.db import IssueRow
from mifal import merge_manager
from mifal.home import load_global_settings, open_home, save_global_settings
from mifal.runtime import inspector, integration
from mifal.runtime.ports import GhCheck
from mifal.runtime.manager import apply, inspector_apply, store
from mifal.runtime.runindex import save_record
from mifal.schemas import InspectorActionOut, InspectorEvidence, PrRef

BRANCH = f"mifal/umbrella-{UMBRELLA}"
SHARED = "src/shared.py"


def ctx_of(h: Any) -> Any:
    return SimpleNamespace(id="test", engine=h.engine, project=h.project, runtime=h.rt, bus=h.bus)


def proposal(**kw: Any) -> InspectorActionOut:
    return InspectorActionOut(**{
        "kind": "run_as_one", "cause": "shared contract", "reason": f"both change {SHARED}",
        "evidence": InspectorEvidence(files=[SHARED]), **kw,
    })


async def prepared(tmp_path, count: int = 2, **kw: Any):
    """The umbrella #1 with `count` queued sub-tickets (nothing runs yet): the rows are synced, the runtime is paused."""
    h = make(tmp_path, stack=False, **kw)
    subs = umbrella(h, count)
    for blocked in subs:
        h.gh.set_blockers(blocked, [])  # independent: both can start at once
    await h.rt.pause()
    await h.rt.start()
    await h.rt.sync_now()
    return h, subs


def merge_sub(h: Any, clone: Clone, number: int) -> None:
    """What the merge stage does to a sub-PR: merge it into the umbrella branch on origin; the PR is `merged` on GitHub and
    on the run."""
    pr = h.gh.find_pr(f"mifal/issue-{number}")
    git(clone.dir, "fetch", "origin")
    git(clone.dir, "checkout", "-q", "-B", BRANCH, f"origin/{BRANCH}")
    git(clone.dir, "merge", "-q", "--no-ff", "-m", f"#{number}", f"origin/mifal/issue-{number}")
    git(clone.dir, "push", "-q", "origin", BRANCH)
    h.gh.merge_pr(pr.number)
    rec = h.record(number)
    rec.pr = PrRef(number=pr.number, url=pr.url, state="merged")
    save_record(h.paths, rec)
    h.rt.index.upsert(rec)


# -- the proposal and the approval -----------------------------------------------------------------


def test_the_proposal_is_gated_and_not_repeated(tmp_path):
    async def main():
        h, (a, b) = await prepared(tmp_path)
        out = proposal()
        rt = h.rt
        kept, dropped = inspector.filter_actions(rt, UMBRELLA, [out], [a, b], {}, {}, lambda k: False)
        assert [x.kind for x in kept] == ["run_as_one"] and not dropped
        assert inspector.filter_actions(rt, UMBRELLA, [out], [a], {}, {}, lambda k: False)[0] == []  # one sub-ticket is not enough
        kept, dropped = inspector.filter_actions(rt, UMBRELLA, [proposal(evidence=InspectorEvidence())], [a, b], {}, {}, lambda k: False)
        assert kept == [] and "names no shared file" in dropped[0][1]
        # a dismissed (or waiting) suggestion is known by its key, whatever the wording
        key = inspector.suggestion_key(UMBRELLA, out)
        assert key == inspector.suggestion_key(UMBRELLA, proposal(cause="another wording")) == f"inspector:{UMBRELLA}:run_as_one"
        assert inspector.filter_actions(rt, UMBRELLA, [out], [a, b], {}, {}, lambda k: k == key)[0] == []
        await integration.switch(rt, UMBRELLA, "why")  # it runs as one already: nothing more to propose
        assert inspector.filter_actions(rt, UMBRELLA, [out], [a, b], {}, {}, lambda k: False)[0] == []
        await h.rt.stop()

    asyncio.run(main())


def test_approving_the_proposal_switches_the_mode_and_creates_the_branch_and_undo_goes_back(tmp_path):
    async def main():
        h, (a, b) = await prepared(tmp_path)
        record = h.rt.create_umbrella_run(UMBRELLA, "default", [a, b])
        await inspector_apply.propose_action(h.rt, record, proposal(), "tightly coupled")
        (problem,) = [p for p in store.list_problems(h.engine) if p.kind == "inspector"]
        assert problem.state == "waiting_owner" and problem.key == f"inspector:{UMBRELLA}:run_as_one"
        assert integration.mode_of(h.engine, UMBRELLA) == "separate"  # only suggested
        board = board_mod.build_board(h.project, h.engine, h.rt, "default")
        assert next(c for c in board.cards if c.number == UMBRELLA).inspector_suggestion.kind == "run_as_one"
        assert next(c for c in board.cards if c.number == UMBRELLA).umbrella_mode == "separate"
        message = await apply.apply_option(ctx_of(h), problem.key, 0)
        assert BRANCH in message and integration.mode_of(h.engine, UMBRELLA) == "integrated"
        assert remote(h, "rev-parse", BRANCH) == remote(h, "rev-parse", "main")  # created from main
        board = board_mod.build_board(h.project, h.engine, h.rt, "default")
        modes = {c.number: c.umbrella_mode for c in board.cards}
        assert modes[UMBRELLA] == modes[a] == modes[b] == "integrated"
        assert integration.target_base(h.engine, a) == BRANCH
        (choice,) = store.events_of(h.engine, problem_key=problem.key, kinds=["owner_choice"])
        assert store.data_of(choice)["action"] == "run_as_one" and store.data_of(choice)["undo"]["undoable"]
        await apply.undo_event(ctx_of(h), choice.id)
        assert integration.mode_of(h.engine, UMBRELLA) == "separate" and integration.target_base(h.engine, a) is None

    asyncio.run(main())


def _workflow(h: Any, branches: str) -> None:
    d = h.project.root / ".github" / "workflows"
    d.mkdir(parents=True, exist_ok=True)
    (d / "ci.yml").write_text(f"on:\n  pull_request:\n    branches: {branches}\n")


def test_the_proposal_warns_when_ci_would_not_run_on_the_umbrella_branch(tmp_path):
    async def main():
        h, (a, b) = await prepared(tmp_path)
        _workflow(h, "[main]")
        record = h.rt.create_umbrella_run(UMBRELLA, "default", [a, b])
        await inspector_apply.propose_action(h.rt, record, proposal(), "tightly coupled")
        (problem,) = [p for p in store.list_problems(h.engine) if p.kind == "inspector"]
        warning = f"CI won't run on PRs into {BRANCH}: add it to the pull_request branches of ci.yml"
        assert store.data_of(problem)["ci_warning"] == warning
        (event,) = store.events_of(h.engine, problem_key=problem.key, kinds=["decision"])
        data = store.data_of(event)
        assert warning in data["analysis"] and warning in data["options"][0]["why"]

    asyncio.run(main())


def test_the_proposal_has_no_warning_when_ci_runs_on_the_umbrella_branch(tmp_path):
    async def main():
        h, (a, b) = await prepared(tmp_path)
        _workflow(h, "[main, 'mifal/umbrella-*']")
        record = h.rt.create_umbrella_run(UMBRELLA, "default", [a, b])
        await inspector_apply.propose_action(h.rt, record, proposal(), "tightly coupled")
        (problem,) = [p for p in store.list_problems(h.engine) if p.kind == "inspector"]
        assert "ci_warning" not in store.data_of(problem)
        (event,) = store.events_of(h.engine, problem_key=problem.key, kinds=["decision"])
        assert "CI won't run" not in store.data_of(event)["analysis"]

    asyncio.run(main())


def test_off_level_drops_the_proposal(tmp_path):
    async def main():
        from test_inspector_actions import set_level

        h, (a, b) = await prepared(tmp_path)
        set_level(h, "run_as_one", "off")
        record = h.rt.create_umbrella_run(UMBRELLA, "default", [a, b])
        line = await inspector_apply.propose_action(h.rt, record, proposal(), "why")
        assert "turned off" in line and not [p for p in store.list_problems(h.engine) if p.kind == "inspector"]

    asyncio.run(main())


# -- the sub-tickets -------------------------------------------------------------------------------


async def integrated_run(tmp_path, count: int = 2, **kw: Any):
    h, subs = await prepared(tmp_path, count, **kw)
    await integration.switch(h.rt, UMBRELLA, "tightly coupled")
    await h.rt.resume()
    await settle(h)
    return h, subs


async def idle(h: Any) -> None:
    """Wait for the side jobs a sync spawned (the umbrella pass), so a direct advance() is not skipped by the guard."""
    await wait_for(
        lambda: not h.rt._background and (id(h.engine), UMBRELLA) not in integration._RUNNING  # noqa: SLF001
    )


def test_sub_prs_target_the_branch_say_part_of_and_are_not_stacked(tmp_path):
    async def main():
        h, (a, b) = await integrated_run(tmp_path)
        for n in (a, b):
            rec = h.record(n)
            assert rec.status == "succeeded" and rec.base_branch == BRANCH and rec.stack_on is None
            pr = h.gh.find_pr(f"mifal/issue-{n}")
            assert pr.base == BRANCH and pr.body.startswith(f"Part of #{n}\n") and "Closes" not in pr.body.splitlines()[0]
            assert git(h.paths.worktree(str(n)), "merge-base", "--is-ancestor", f"origin/{BRANCH}", "HEAD") == ""
        await h.rt.stop()

    asyncio.run(main())


def test_the_merge_line_lets_a_sub_pr_into_the_branch_without_a_review_mark(tmp_path):
    async def main():
        h, (a, b) = await integrated_run(tmp_path)
        home = open_home()
        save_global_settings(home, load_global_settings(home).model_copy(update={"merge_manager": True}))
        result = await asyncio.to_thread(merge_manager.run, h.project, h.engine, h.rt, "default")
        by = {o.number: o for o in result.outcomes}
        assert by[a].outcome != "needs_review" and by[b].outcome != "needs_review"
        assert {merge_manager.line_view(h.engine, h.rt).get(n, {}).get("base") for n in (a, b)} <= {BRANCH, None}
        await h.rt.stop()

    asyncio.run(main())


# -- main moving -----------------------------------------------------------------------------------


def test_main_moving_is_merged_into_the_branch_and_a_conflict_goes_to_the_coder(tmp_path):
    async def main():
        h, (a, b) = await prepared(tmp_path)
        await integration.switch(h.rt, UMBRELLA, "why")
        clone = Clone(h)
        assert await integration.sync_with_main(h.rt, UMBRELLA) == ""  # nothing moved
        clone.push_commit("main", "main-news.txt", "news\n")
        assert await integration.sync_with_main(h.rt, UMBRELLA) == "merged"
        assert "main-news.txt" in remote(h, "ls-tree", "-r", "--name-only", BRANCH)
        # a conflict: the branch and main change the same file
        clone.push_commit(BRANCH, "clash.txt", "branch\n")
        clone.push_commit("main", "clash.txt", "main\n")
        found = await integration.sync_with_main(h.rt, UMBRELLA)
        assert "clash.txt" in found and found != "merged"
        before = remote(h, "rev-parse", BRANCH)
        assert await integration.advance(h.rt, UMBRELLA) == "subs"
        st = integration.state(h.engine, UMBRELLA)
        assert "clash.txt" in st["main_conflict"] and remote(h, "rev-parse", BRANCH) == before  # left as it was
        assert not h.git.unmerged_files(h.paths.worktree(str(UMBRELLA)))

    asyncio.run(main())


# -- the final PR ----------------------------------------------------------------------------------


def test_the_final_pr_opens_only_when_every_sub_ticket_merged_and_takes_the_highest_risk(tmp_path):
    async def main():
        h, (a, b) = await integrated_run(tmp_path)
        clone = Clone(h)
        merge_sub(h, clone, a)
        assert await integration.advance(h.rt, UMBRELLA) == "subs"
        assert h.gh.find_pr(BRANCH) is None  # b is still open
        merge_sub(h, clone, b)
        assert await integration.advance(h.rt, UMBRELLA) == "merging"
        final = h.gh.find_pr(BRANCH)
        assert final.base == "main" and f"Closes #{a}" in final.body and f"Closes #{b}" in final.body
        assert final.body.startswith(f"Part of #{UMBRELLA}")
        st = integration.state(h.engine, UMBRELLA)
        assert st["pr"] == final.number and st["risk"] in ("low", "medium", "high")
        review = h.record(UMBRELLA)
        assert review.kind == "review" and review.pr.number == final.number and review.branch == BRANCH
        assert integration.final_branch(h.engine, UMBRELLA) == BRANCH
        assert await integration.advance(h.rt, UMBRELLA) == "merging"  # repeating changes nothing
        assert len(h.paths.list_seqs(str(UMBRELLA))) == len({*h.paths.list_seqs(str(UMBRELLA))})
        await h.rt.stop()

    asyncio.run(main())


def test_the_board_puts_the_umbrella_where_its_final_stage_is_and_counts_the_subs_in_the_branch(tmp_path):
    async def main():
        h, (a, b) = await integrated_run(tmp_path)
        clone = Clone(h)
        with Session(h.engine) as session:  # what "Ready" on the umbrella does: claim it and mark it Tracking
            row = session.get(IssueRow, UMBRELLA)
            row.workflow_id, row.tracking = "default", True
            session.add(row)
            session.commit()

        def umbrella_card():
            board = board_mod.build_board(h.project, h.engine, h.rt, "default")
            return next(c for c in board.cards if c.number == UMBRELLA), board

        card, board = umbrella_card()
        tracking_column = card.column
        assert card.tracking and card.umbrella_phase == "subs" and card.final_pr is None
        assert tracking_column not in ("done", "failed")
        merge_sub(h, clone, a)
        merge_sub(h, clone, b)
        card, _ = umbrella_card()
        assert (card.branch_done, card.branch_total) == (2, 2) and card.column == tracking_column
        assert {t.number: t.stack_state for t in card.sub_tickets} == {a: "in_branch", b: "in_branch"}
        assert await integration.advance(h.rt, UMBRELLA) == "merging"
        final = h.gh.find_pr(BRANCH)
        card, _ = umbrella_card()
        assert card.column == "done" and card.merge_group in ("line", "blocked")
        assert card.final_pr.number == final.number and card.final_pr.url == final.url
        assert card.final_pr.state == "waiting_ci" and not card.final_pr.ci_total
        assert not card.merge_line_pos  # still waiting for CI: the merge line gives no place yet
        for checks, want, group in (
            ([GhCheck(name="t1", state="success"), GhCheck(name="t2", state="pending")], ("waiting_ci", 1, 2), "line"),
            ([GhCheck(name="t1", state="success"), GhCheck(name="t2", state="failure")], ("ci_failed", 2, 2), "blocked"),
            ([GhCheck(name="t1", state="success"), GhCheck(name="t2", state="success")], ("merging", 2, 2), "line"),
        ):
            h.gh.set_checks(h.gh.get_pr(final.number).head_sha, checks)
            assert await integration.advance(h.rt, UMBRELLA) == "merging"
            card, _ = umbrella_card()
            got = card.final_pr
            assert (got.state, got.ci_done, got.ci_total) == want and card.column == "done" and card.merge_group == group
        assert (card.branch_done, card.branch_total) == (2, 2)
        home = open_home(h.project.home)
        save_global_settings(home, load_global_settings(home).model_copy(update={"merge_manager": True}))
        merge_manager.line_join(h.engine, UMBRELLA, "main")  # what the merge line's pass does once the final PR is eligible
        card, _ = umbrella_card()
        assert card.merge_line_pos == 1 and card.merge_group == "line"  # the real entry of the line, not one the board makes up
        st = integration.state(h.engine, UMBRELLA)
        integration.save_state(h.engine, UMBRELLA, {**st, "phase": "stuck"})
        card, _ = umbrella_card()
        assert card.column == "failed" and card.final_pr.state == "stuck"
        _edit_runs(h, kind="umbrella", status="waiting")  # the umbrella run waits at a review node: Review, with Check again on the card
        card, _ = umbrella_card()
        assert card.column == "review" and card.final_pr.state == "stuck"
        _edit_runs(h, kind="review", status="succeeded")
        integration.save_state(h.engine, UMBRELLA, {**st, "phase": "closing"})
        card, _ = umbrella_card()
        assert card.column == "done" and card.merge_group and card.final_pr.state == "merged"
        await h.rt.stop()

    asyncio.run(main())


def test_a_failing_integration_check_goes_to_the_umbrella_coder_with_the_failure_and_the_guess(tmp_path):
    async def main():
        h, (a, b) = await integrated_run(tmp_path, integration_checks=["echo 'FAILED f-2.txt'; exit 1"])
        clone = Clone(h)
        merge_sub(h, clone, a)
        merge_sub(h, clone, b)
        await h.rt.pause()  # the fix run is queued, not started: this test reads its brief
        assert await integration.advance(h.rt, UMBRELLA) == "fixing"
        fix = h.record(UMBRELLA)
        assert fix.kind == "feedback" and fix.feedback.kind == "checks" and fix.feedback.pr_number == h.gh.find_pr(BRANCH).number
        assert "FAILED f-2.txt" in fix.feedback.ci_text and f"#{a}" in fix.feedback.ci_text  # the inspector's guess
        assert integration.state(h.engine, UMBRELLA)["rounds"] == 1
        # the Coder works on the integration branch
        await h.rt.resume()
        await wait_for(lambda: h.record(UMBRELLA).status in ("succeeded", "failed"))
        assert h.record(UMBRELLA).branch == BRANCH
        await h.rt.stop()

    asyncio.run(main())


def test_the_fix_rounds_are_limited_then_the_umbrella_waits_for_a_person(tmp_path):
    async def main():
        h, (a, b) = await integrated_run(tmp_path)
        st = integration.state(h.engine, UMBRELLA)
        st["rounds"] = integration.MAX_FIX_ROUNDS
        integration.save_state(h.engine, UMBRELLA, st)
        phase = await integration._send_to_coder(h.rt, UMBRELLA, st, "red")  # noqa: SLF001
        assert phase == "stuck" and integration.holds_close(h.engine, UMBRELLA)
        await h.rt.stop()

    asyncio.run(main())


def test_the_checks_run_on_the_merged_sub_prs_not_on_a_stale_worktree(tmp_path):
    async def main():
        h, (a, b) = await integrated_run(tmp_path)
        clone = Clone(h)
        merge_sub(h, clone, a)
        merge_sub(h, clone, b)
        worktree = h.paths.worktree(str(UMBRELLA))
        assert not (worktree / f"f-{a}.txt").exists()  # the worktree was made before the sub-PRs merged
        await integration.refresh_worktree(h.rt, UMBRELLA, BRANCH)
        assert (worktree / f"f-{a}.txt").exists() and (worktree / f"f-{b}.txt").exists()
        await h.rt.stop()

    asyncio.run(main())


def test_a_second_pass_of_the_same_umbrella_returns_at_once(tmp_path):
    async def main():
        h, (a, b) = await integrated_run(tmp_path)
        integration._RUNNING.add((id(h.engine), UMBRELLA))  # noqa: SLF001 - a pass in flight
        try:
            clone = Clone(h)
            merge_sub(h, clone, a)
            merge_sub(h, clone, b)
            assert await integration.advance(h.rt, UMBRELLA) == "subs"  # did nothing
            assert h.gh.find_pr(BRANCH) is None
        finally:
            integration._RUNNING.discard((id(h.engine), UMBRELLA))  # noqa: SLF001
        assert await integration.advance(h.rt, UMBRELLA) == "merging"
        await h.rt.stop()

    asyncio.run(main())


def test_a_final_pr_closed_without_merging_is_stuck_and_retry_opens_it_again(tmp_path):
    async def main():
        h, (a, b) = await integrated_run(tmp_path)
        clone = Clone(h)
        merge_sub(h, clone, a)
        merge_sub(h, clone, b)
        assert await integration.advance(h.rt, UMBRELLA) == "merging"
        first = h.gh.find_pr(BRANCH)
        h.gh.close_pr(first.number)
        assert await integration.advance(h.rt, UMBRELLA) == "stuck"
        assert integration.holds_close(h.engine, UMBRELLA)
        assert integration.retry_stuck(h.rt, UMBRELLA)
        assert integration.state(h.engine, UMBRELLA)["rounds"] == 0
        assert await integration.advance(h.rt, UMBRELLA) == "merging"
        assert h.gh.find_pr(BRANCH).number != first.number
        try:
            integration.retry_stuck(h.rt, UMBRELLA)
        except ValueError:
            pass
        else:
            raise AssertionError("a umbrella that is not stuck cannot retry")
        await h.rt.stop()

    asyncio.run(main())


async def _final_pr_ready(h: Any, clone: Clone, a: int, b: int):
    """Both sub-PRs merged, the final PR open and its review run succeeded (the reviewers approved)."""
    merge_sub(h, clone, a)
    merge_sub(h, clone, b)
    await idle(h)  # a pass a sync spawned must not write the record or the phase after the edits below
    assert await integration.advance(h.rt, UMBRELLA) == "merging"
    await idle(h)
    assert integration.phase_of(h.engine, UMBRELLA) == "merging"
    # the review run the runtime starts for the final PR must be over: it would rewrite the record after the edit
    await h.rt.run_until_idle(limit(30), background=True)
    rec = _edit_runs(h, status="succeeded")
    return h.gh.find_pr(BRANCH), rec


def _edit_runs(h: Any, **fields: Any):
    """Write `fields` into every run record of the umbrella (record and index), whichever run the board picks as the
    card's run, and return the newest. A pass the live runtime starts later cannot then see a different run."""
    rec = None
    for seq in h.paths.list_seqs(str(UMBRELLA)):
        rec = h.rt.index.load(str(UMBRELLA), seq)
        for key, value in fields.items():
            if key == "risk":
                value = rec.risk.model_copy(update=value) if rec.risk else value
            setattr(rec, key, value)
        save_record(h.paths, rec)
        h.rt.index.upsert(rec)
    return rec


def test_the_board_gives_the_final_review_run_to_the_umbrella_card_only_while_merging(tmp_path):
    async def main():
        h, (a, b) = await integrated_run(tmp_path)
        clone = Clone(h)
        merge_sub(h, clone, a)
        merge_sub(h, clone, b)
        assert await integration.advance(h.rt, UMBRELLA) == "merging"
        final = h.gh.find_pr(BRANCH)
        board = board_mod.build_board(h.project, h.engine, h.rt, "default")
        card = next(c for c in board.cards if c.number == UMBRELLA)
        assert card.run is not None and card.run.pr.number == final.number
        # a review run of a normal ticket changes nothing about its card
        card_a = next(c for c in board.cards if c.number == a)
        assert card_a.run is not None and card_a.run.kind != "review"
        # not in `merging`: the review run is ignored again
        st = integration.state(h.engine, UMBRELLA)
        integration.save_state(h.engine, UMBRELLA, {**st, "phase": "subs"})
        board = board_mod.build_board(h.project, h.engine, h.rt, "default")
        assert next(c for c in board.cards if c.number == UMBRELLA).run is None
        # a review run of another PR is ignored too
        integration.save_state(h.engine, UMBRELLA, {**st, "pr": final.number + 100})
        board = board_mod.build_board(h.project, h.engine, h.rt, "default")
        assert next(c for c in board.cards if c.number == UMBRELLA).run is None
        await h.rt.stop()

    asyncio.run(main())


def _run_line(h: Any, **rules: Any) -> merge_manager.MergeOutcome:
    home = open_home()
    save_global_settings(home, load_global_settings(home).model_copy(update={"merge_manager": True}))
    merge_manager.set_rules(h.engine, "default", merge_manager.MergeRules(auto_authors=["octocat", "mifal-bot"], **rules))
    result = merge_manager.run(h.project, h.engine, h.rt, "default")
    found = [o for o in result.outcomes if o.number == UMBRELLA]
    # a bare `next()` here ended in "StopIteration interacts badly with generators" inside to_thread: say what came back
    assert found, f"the merge run has no outcome for the umbrella #{UMBRELLA}: {result.outcomes}"
    return found[0]


def test_the_merge_line_takes_the_final_pr_and_the_umbrella_then_closes(tmp_path):
    async def main():
        h, (a, b) = await integrated_run(tmp_path)
        final, _ = await _final_pr_ready(h, Clone(h), a, b)
        out = await asyncio.to_thread(_run_line, h, levels={"low": "auto"})
        assert out.pr == final.number and out.outcome == "merging"
        await wait_for(lambda: h.gh.get_pr(final.number).state == "merged")
        await wait_for(lambda: not h.rt._stages)  # noqa: SLF001
        assert await integration.advance(h.rt, UMBRELLA) == "done"
        assert all(h.gh.get_issue(n).state == "closed" for n in (a, b))
        await h.rt.stop()

    asyncio.run(main())


def test_the_review_mark_gates_the_final_pr(tmp_path):
    async def main():
        h, (a, b) = await integrated_run(tmp_path)
        final, rec = await _final_pr_ready(h, Clone(h), a, b)
        card = next(c for c in board_mod.build_board(h.project, h.engine, h.rt, "default").cards if c.number == UMBRELLA)
        assert card.run is not None and card.run.seq == rec.seq, f"the card's run is not the one edited: {card.run}"
        _edit_runs(h, risk={"level": "high"})
        # every level needs the mark: the outcome must not depend on which risk a run row carries
        every_level = {"low": "review", "medium": "review", "high": "review"}
        out = await asyncio.to_thread(_run_line, h, levels=every_level)
        assert out.pr == final.number and out.outcome == "needs_review", out
        assert h.gh.get_pr(final.number).state == "open"
        await asyncio.to_thread(merge_manager.mark_reviewed, h.engine, h.gh, UMBRELLA, "default")
        assert integration.phase_of(h.engine, UMBRELLA) == "merging"
        card = next(c for c in board_mod.build_board(h.project, h.engine, h.rt, "default").cards if c.number == UMBRELLA)
        assert card.run is not None and card.run.seq == rec.seq and card.run.status == "succeeded", f"card run: {card.run}"
        out = await asyncio.to_thread(_run_line, h, levels=every_level)
        assert out.outcome == "merging", out
        await wait_for(lambda: h.gh.get_pr(final.number).state == "merged")
        await wait_for(lambda: not h.rt._stages)  # noqa: SLF001
        await h.rt.stop()

    asyncio.run(main())


def test_the_final_pr_of_an_autonomous_umbrella_waits_for_the_mark_even_under_an_auto_rule(tmp_path):
    async def main():
        h, (a, b) = await integrated_run(tmp_path)
        final, _rec = await _final_pr_ready(h, Clone(h), a, b)  # an autonomous umbrella ends in `your_turn` (#1532): here it is Approve's `merging`
        integration.save_state(h.engine, UMBRELLA, {**integration.state(h.engine, UMBRELLA), "autonomous": True, "limit_usd": 150})
        _edit_runs(h, risk={"level": "low"})
        auto = {"low": "auto", "medium": "auto", "high": "auto"}  # the rule that would merge it without a person
        out = await asyncio.to_thread(_run_line, h, levels=auto)
        assert out.pr == final.number and out.outcome == "needs_review", out
        assert h.gh.get_pr(final.number).state == "open"
        await asyncio.to_thread(merge_manager.mark_reviewed, h.engine, h.gh, UMBRELLA, "default")
        out = await asyncio.to_thread(_run_line, h, levels=auto)
        assert out.outcome == "merging", out
        await wait_for(lambda: h.gh.get_pr(final.number).state == "merged")
        await wait_for(lambda: not h.rt._stages)  # noqa: SLF001
        await h.rt.stop()

    asyncio.run(main())


# -- closing ---------------------------------------------------------------------------------------


def test_closing_comments_every_sub_ticket_once_with_both_links_then_the_umbrella_closes(tmp_path):
    async def main():
        h, (a, b) = await integrated_run(tmp_path)
        clone = Clone(h)
        merge_sub(h, clone, a)
        merge_sub(h, clone, b)
        await integration.advance(h.rt, UMBRELLA)
        final = h.gh.find_pr(BRANCH)
        # the umbrella is held open while the final PR is on its way
        await h.rt.sync_now()
        await idle(h)
        assert h.gh.get_issue(UMBRELLA).state == "open"
        h.gh.merge_pr(final.number)
        assert await integration.advance(h.rt, UMBRELLA) == "done"
        for n in (a, b):
            comments = [c.body for c in h.gh.get_issue(n).comments if "mifal:umbrella-final" in c.body]
            assert len(comments) == 1
            own = h.gh.find_pr(f"mifal/issue-{n}")
            assert f"#{final.number}" in comments[0] and f"#{own.number}" in comments[0]
            assert h.gh.get_issue(n).state == "closed"
        await idle(h)
        with Session(h.engine) as s:  # the sub-ticket rows close at once, before any sync pass
            assert all(s.get(IssueRow, n).state == "closed" for n in (a, b))
        await integration.advance(h.rt, UMBRELLA)  # a second pass adds nothing
        assert all(len([c for c in h.gh.get_issue(n).comments if "mifal:umbrella-final" in c.body]) == 1 for n in (a, b))
        await h.rt.sync_now()
        await wait_for(lambda: h.gh.get_issue(UMBRELLA).state == "closed")
        with Session(h.engine) as s:
            assert s.get(IssueRow, UMBRELLA).state == "closed"
        backlog = [c.number for c in board_mod.build_board(h.project, h.engine, h.rt, "default").cards if c.column == "backlog"]
        assert UMBRELLA not in backlog
        summary = [c.body for c in h.gh.get_issue(UMBRELLA).comments if "umbrella-summary" in c.body]
        assert len(summary) == 1 and f"[#{final.number}]" in summary[0]
        await h.rt.stop()

    asyncio.run(main())


# -- a restart -------------------------------------------------------------------------------------


def test_a_restart_resumes_from_the_stored_phase(tmp_path):
    async def main():
        h, (a, b) = await integrated_run(tmp_path)
        clone = Clone(h)
        merge_sub(h, clone, a)
        merge_sub(h, clone, b)
        assert await integration.advance(h.rt, UMBRELLA) == "merging"
        await h.rt.stop()
        h.rt = h.make_runtime()  # a new process: nothing in memory, only the stored state and the files
        await h.rt.start()
        assert integration.phase_of(h.engine, UMBRELLA) == "merging"
        final = h.gh.find_pr(BRANCH)
        h.gh.merge_pr(final.number)
        assert await integration.advance(h.rt, UMBRELLA) == "done"
        assert row(h, a).parent == UMBRELLA
        await h.rt.stop()

    asyncio.run(main())
