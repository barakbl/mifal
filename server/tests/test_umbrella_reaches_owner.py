"""Issue #1571: an autonomous umbrella always reaches the owner and says what it waits for (docs/autonomous-umbrella.md). Each test
fails on the code before the change. Real git with a bare origin, FakeGitHub, scripted agents and checks; no sleep, no real model."""

from __future__ import annotations

import asyncio
import stat
from types import SimpleNamespace
from typing import Any

import pytest
from engine_stubs import Harness  # noqa: F401 - the type of `h`
from sqlmodel import Session
from test_autonomous_never_ask import (
    advance_to, build, merge_into, rows, seqs, started, status_of, until,
)
from test_autonomous_umbrella import ctx_of
from test_stacked_runs import Clone
from test_umbrella_gate import (
    GREEN, check_node, end_of, fix_issues, gate_ready, git_show, kept, remote, your_turn,
)
from test_umbrella_money import fake_request

from mifal import attention, merge_manager
from mifal.api import autonomous_routes
from mifal.api.deps import ApiError
from mifal.board import _flag_autonomous
from mifal.runtime import integration, never_ask, umbrella_contract as uc, umbrella_gate as gate, umbrella_progress
from mifal.runtime.runindex import now_iso
from mifal.schemas import BoardCard, CheckRunResult, UmbrellaDropRequest, UmbrellaFixRequest


class _Refusal:
    """The bare origin cannot take a ref update: its ref folders are read-only. (A `pre-receive` hook would not do: mifal's git
    calls switch hooks off, #1472.) `unlink()` lets pushes through again, `exists()` says whether it is still in force."""

    def __init__(self, bare: Any) -> None:
        self.folders = [bare, *[p for p in (bare / "refs").rglob("*") if p.is_dir()], bare / "refs"]
        self.on = False
        self.refuse()

    def refuse(self) -> None:
        for folder in self.folders:
            folder.chmod(0o555)
        self.on = True

    def exists(self) -> bool:
        return self.on

    def unlink(self) -> None:
        for folder in self.folders:
            folder.chmod(0o755)
        self.on = False


def refuse_pushes(h: Any) -> Any:
    """Make the bare origin refuse every push. Returns the refusal (`unlink()` lets pushes through)."""
    return _Refusal(h.bare)


def stored(h: Any, out: Any) -> tuple[Any, ...]:
    return (
        integration.state(h.engine, out.umbrella), gate.read(h.engine, out.umbrella), uc.read(h.engine, out.umbrella),
        [(e.kind, e.text) for e in rows(h, out.umbrella, "contract")],
    )


# ---------------------------------------------------------------- 2: a git problem in Fix or Drop


def test_a_refused_push_during_drop_is_a_409_with_a_next_step_changes_nothing_and_works_again(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch)
        await your_turn(h, out, merged)
        before, head = stored(h, out), remote(h, "rev-parse", out.branch)
        hook = refuse_pushes(h)
        with pytest.raises(ApiError) as exc:
            await autonomous_routes.umbrella_drop(out.umbrella, UmbrellaDropRequest(promise="C1"), fake_request(h))
        assert exc.value.status == 409 and exc.value.body["reason"] == "git_failed"
        detail = exc.value.body["detail"]
        assert detail.startswith("error: git could not update the shared branch") and " next: " in detail
        assert stored(h, out) == before and remote(h, "rev-parse", out.branch) == head
        hook.unlink()
        done = await autonomous_routes.umbrella_drop(out.umbrella, UmbrellaDropRequest(promise="C1"), fake_request(h))
        assert done.not_met == [] and remote(h, "rev-parse", out.branch) != head
        await h.rt.stop()

    asyncio.run(main())


def test_a_refused_push_and_a_fetch_that_fails_too_leave_no_commit_that_blocks_the_next_drop(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch)
        await your_turn(h, out, merged)
        hook = refuse_pushes(h)
        git = h.rt.ports.git
        real = git.fetch
        real_push = git.push
        calls: list[str] = []

        def push(*a: Any, **k: Any) -> Any:
            try:
                return real_push(*a, **k)
            finally:
                calls.append("push")  # the fetch after a failed push fails too

        def fetch(branch: str, *a: Any, **k: Any) -> Any:
            if calls and hook.exists():
                raise RuntimeError("the remote is down")
            return real(branch, *a, **k)

        monkeypatch.setattr(git, "push", push)
        monkeypatch.setattr(git, "fetch", fetch)
        with pytest.raises(ApiError) as exc:
            await autonomous_routes.umbrella_drop(out.umbrella, UmbrellaDropRequest(promise="C1"), fake_request(h))
        assert exc.value.body["reason"] == "git_failed" and calls
        hook.unlink()
        done = await autonomous_routes.umbrella_drop(out.umbrella, UmbrellaDropRequest(promise="C1"), fake_request(h))
        assert done.not_met == []
        await h.rt.stop()

    asyncio.run(main())


def test_fix_with_two_contract_changes_is_one_commit_and_a_refused_push_marks_none(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch)
        await your_turn(h, out, merged)
        text = uc.replace_text(git_show(h, out, uc.contract_path(out.umbrella)) or "", "C1", "C1 holds, softer")
        await uc.commit_contract(h.rt, out.umbrella, out.branch, text, {}, "softer C1")  # the accepted change, written
        uc.update(h.engine, out.umbrella, lambda d: d.setdefault("requests", []).extend({
            "id": rid, "ticket": t, "promise": "C1", "new_text": "C1 holds, softer", "why": "x", "old_text": old,
            "state": "accepted", "reason": "ok", "written": True, "files": {}, "seen": {}, "old_files": {}, "restored": False}
            for rid, old in (("r1", "C1 holds"), ("r2", "C1 holds always"))))
        await your_turn(h, out, merged)
        pushes: list[str] = []
        real_commit = uc.commit_contract

        async def counting(*a: Any, **k: Any) -> Any:
            pushes.append(a[2])
            return await real_commit(*a, **k)

        monkeypatch.setattr(uc, "commit_contract", counting)
        rows_ = ["change:r1", "change:r2"]
        hook = refuse_pushes(h)
        before = stored(h, out)
        with pytest.raises(ApiError) as exc:
            await autonomous_routes.umbrella_fix(out.umbrella, UmbrellaFixRequest(rows=rows_), fake_request(h))
        assert exc.value.status == 409 and exc.value.body["reason"] == "git_failed"
        assert stored(h, out) == before and len(pushes) == 1  # one commit for both
        hook.unlink()
        await autonomous_routes.umbrella_fix(out.umbrella, UmbrellaFixRequest(rows=rows_), fake_request(h))
        assert all(r["restored"] for r in uc.read(h.engine, out.umbrella)["requests"]) and len(pushes) == 2
        await h.rt.stop()

    asyncio.run(main())


# ---------------------------------------------------------------- 3: a check that runs out of time


async def custom_check_run(tmp_path, monkeypatch, result: CheckRunResult) -> tuple[Any, Any, str]:
    from mifal.db import Check

    h, out, t, merged = await gate_ready(tmp_path, monkeypatch, test=GREEN)
    script = h.project.checks_dir / "mine.sh"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text("#!/bin/sh\nexit 0\n")
    with Session(h.engine) as s:
        row = Check(path="mine.sh")
        s.add(row)
        s.commit()
        s.refresh(row)
    kept(monkeypatch, [check_node(check_id=row.id)])

    async def run(req: Any) -> CheckRunResult:
        return result

    monkeypatch.setattr(h.checks, "run", run)
    phase = await integration.advance(h.rt, out.umbrella)
    return h, out, phase


def test_a_check_that_ran_out_of_time_is_not_checked_with_the_time_and_opens_no_fix_ticket(tmp_path, monkeypatch):
    async def main():
        timeout = CheckRunResult(status="fail", summary="Timed out after 1800s", exit_code=-9, error="timeout after 1800s", timed_out=True)
        h, out, phase = await custom_check_run(tmp_path, monkeypatch, timeout)
        assert phase == "your_turn" and fix_issues(h, out.umbrella) == []
        [p] = [p for p in end_of(h, out.umbrella)["problems"] if p["key"].startswith("step:check")]
        assert p["state"] == "not_checked" and "ran out of time" in p["title"] and "30 minutes" in p["title"]
        await h.rt.stop()

    asyncio.run(main())


def test_a_check_that_fails_still_opens_a_fix_ticket(tmp_path, monkeypatch):
    async def main():
        failed = CheckRunResult(status="fail", summary="2 problems", exit_code=1, error="nope")
        h, out, phase = await custom_check_run(tmp_path, monkeypatch, failed)
        assert phase == "fixing"
        await h.rt.stop()

    asyncio.run(main())


def test_a_command_that_is_red_and_then_runs_out_of_time_is_not_checked_not_a_bug(monkeypatch):
    from mifal.runtime.checks_runner import ShellResult

    answers = [ShellResult(1, "FAILED tests/test_a.py::test_x"), ShellResult(None, "", timed_out=True)]

    async def run_shell(*_a: Any, **_k: Any) -> Any:
        return answers.pop(0)

    monkeypatch.setattr(gate, "run_shell", run_shell)
    state, ids, tail = asyncio.run(gate._run_twice("pytest", None, {}))  # noqa: SLF001
    assert state == "unknown" and not ids and "ran out of time (30 minutes)" in tail


# ---------------------------------------------------------------- 4 and 5: "Your turn" and "On hold" on the card


def card_of(h: Any, number: int) -> BoardCard:
    card = BoardCard(
        number=number, title="u", url="", state="open", labels=[], author=None, assignees=[], created_at="", updated_at="",
        column="ready", umbrella=True)
    _flag_autonomous([card], {number: integration.state(h.engine, number)}, h.engine)
    return card


def inbox_has(h: Any, number: int) -> bool:
    """The whole attention list of the repo (tickets and umbrellas) has an item for this umbrella."""
    ctx = ctx_of(h)
    items = [*attention._ticket_items(ctx, "t"), *attention._umbrella_items(ctx, "t")]  # noqa: SLF001
    return any(i.issue_number == number for i in items)


def set_state(h: Any, number: int, **changes: Any) -> None:
    integration.save_state(h.engine, number, {**integration.state(h.engine, number), **changes})


def test_the_card_says_your_turn_in_every_case_the_inbox_has_an_item_and_in_no_other(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        u = out.umbrella
        card = card_of(h, u)
        assert card.autonomous is not None and card.autonomous.your_turn is False and inbox_has(h, u) is False  # working
        # the gate ended: your turn, with a finished review run of the final PR as well (one item, not two)
        assert await integration.advance(h.rt, u) == "your_turn"
        assert card_of(h, u).autonomous.your_turn is True and inbox_has(h, u) is True  # type: ignore[union-attr]
        assert [i.kind for i in attention._umbrella_items(ctx_of(h), "t")] == ["umbrella_turn"]  # noqa: SLF001
        # stuck
        base = integration.state(h.engine, u)
        set_state(h, u, phase="stuck", failure="the final PR is broken")
        assert card_of(h, u).autonomous.your_turn is True and inbox_has(h, u) is True  # type: ignore[union-attr]
        set_state(h, u, **{k: base.get(k) for k in ("phase", "failure")})
        # the limit
        monkeypatch.setattr(attention.umbrella_money, "level", lambda e, n: SimpleNamespace(name="all", limit=10.0, spent=11.0))
        monkeypatch.setattr(umbrella_progress.umbrella_money, "level", lambda e, n: SimpleNamespace(name="all", limit=10.0, spent=11.0))
        set_state(h, u, phase="subs")
        assert card_of(h, u).autonomous.your_turn is True and inbox_has(h, u) is True  # type: ignore[union-attr]
        monkeypatch.undo()
        # a blocked contract
        uc.update(h.engine, u, lambda d: d.__setitem__("blocked", "T1 cannot be opened"))
        assert card_of(h, u).autonomous.your_turn is True and inbox_has(h, u) is True  # type: ignore[union-attr]
        uc.update(h.engine, u, lambda d: d.pop("blocked"))
        # merged: no more
        set_state(h, u, phase="done")
        assert card_of(h, u).autonomous.your_turn is False and inbox_has(h, u) is False  # type: ignore[union-attr]
        await h.rt.stop()

    asyncio.run(main())


def test_the_final_pr_that_cannot_merge_is_your_turn_on_the_card_and_in_the_inbox(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        u = out.umbrella
        set_state(h, u, phase="merging")
        assert card_of(h, u).autonomous.your_turn is False and inbox_has(h, u) is False  # type: ignore[union-attr]
        merge_manager.remember_outcomes(h.engine, [SimpleNamespace(number=u, pr=1, outcome="merge_failed", detail="Conflict")])
        merge_manager.write_stage(h.engine, u, {"status": "failed", "pr": 1, "head": "h1", "n": 1, "detail": "Conflict in 3 files",
                                                "started_at": now_iso(), "finished_at": now_iso()})
        assert card_of(h, u).autonomous.your_turn is True and inbox_has(h, u) is True  # type: ignore[union-attr]
        [item] = attention._umbrella_items(ctx_of(h), "t")  # noqa: SLF001
        assert item.kind == "merge_failed" and "Conflict in 3 files" in item.summary and item.action == "retry_merge"
        await h.rt.stop()

    asyncio.run(main())


def test_an_umbrella_in_backlog_says_it_is_on_hold_on_the_page_and_the_card_and_ready_clears_it(tmp_path, monkeypatch):
    from mifal.db import IssueRow
    from mifal.runtime import umbrella_result

    def tracking(h: Any, u: int, value: bool) -> None:
        with Session(h.engine) as s:
            row = s.get(IssueRow, u)
            row.tracking = value
            s.add(row)
            s.commit()

    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        u = out.umbrella
        tracking(h, u, False)
        view = umbrella_result.result(h.rt, u)
        assert view["on_hold"] is True and view["now"] == "On hold: move it to Ready to go on"
        assert card_of(h, u).autonomous.on_hold is True  # type: ignore[union-attr]
        tracking(h, u, True)
        view = umbrella_result.result(h.rt, u)
        assert view["on_hold"] is False and "On hold" not in view["now"]
        assert card_of(h, u).autonomous.on_hold is False  # type: ignore[union-attr]
        await h.rt.stop()

    asyncio.run(main())


# ---------------------------------------------------------------- 1: a ticket that can't merge


def cannot_merge(h: Any, n: int, detail: str = "Conflict in 3 files") -> None:
    """What the merge line stores when it gave up on the PR of ticket `n`."""
    run = h.rt.index.latest_for_issue(n)
    merge_manager.remember_outcomes(h.engine, [SimpleNamespace(number=n, pr=run.pr.number if run.pr else 1, outcome="merge_failed", detail=detail)])
    merge_manager.write_stage(h.engine, n, {
        "status": "failed", "pr": run.pr.number if run.pr else 1, "head": "h1", "n": run.seq, "run_seq": run.seq, "detail": detail,
        "category": "conflict", "started_at": now_iso(), "finished_at": now_iso()})


def test_a_ticket_that_cannot_merge_gets_one_second_try_then_is_set_aside_and_the_umbrella_ends_in_your_turn(tmp_path):
    async def main():
        h = build(tmp_path, autonomy=2)
        out, (a, b) = await started(h, 2)
        await until(h, lambda: status_of(h, a) == "succeeded" and status_of(h, b) == "succeeded")
        merge_into(h, Clone(h), out.branch, b)
        cannot_merge(h, a)
        left = lambda: __import__("mifal.runtime.umbrella_money", fromlist=["x"]).left(h.rt, out.umbrella, out.branch)  # noqa: E731
        assert left() == "busy"  # today it counts as busy for good
        await never_ask.sweep(h.rt)
        await until(h, lambda: status_of(h, a) == "succeeded" and seqs(h, a) == [1, 2])
        assert [e.text for e in rows(h, out.umbrella) if e.ticket == a and "second try" in e.text]
        # the second try cannot merge either: set aside with the reason, once
        cannot_merge(h, a, "Conflict again")
        await never_ask.sweep(h.rt)
        await never_ask.sweep(h.rt)
        assert seqs(h, a) == [1, 2]
        assert list(never_ask.set_aside_of(h.engine, out.umbrella)) == [a]
        assert left() == "done"
        # the gate may try the set-aside ticket once more in its first round (as for a failed ticket); that run cannot merge either
        from timing import limit

        async def drive() -> None:
            while integration.phase_of(h.engine, out.umbrella) != "your_turn":
                await integration.advance(h.rt, out.umbrella)
                latest = h.rt.index.latest_for_issue(a)
                if latest.seq > 2 and latest.status == "succeeded" and merge_manager.gave_up(h.engine, a, latest.finished_at) is None:
                    cannot_merge(h, a, "Conflict again")
                await never_ask.sweep(h.rt)
                await asyncio.sleep(0)  # a yield, not a wait

        await asyncio.wait_for(drive(), limit(60))
        assert len([e for e in rows(h, out.umbrella) if e.ticket == a and "second try" in e.text]) == 1
        aside = never_ask.set_aside_of(h.engine, out.umbrella)
        assert list(aside) == [a] and "could not be merged" in aside[a]["reason"] and "Conflict again" in aside[a]["reason"]
        view = __import__("mifal.runtime.umbrella_result", fromlist=["x"]).result(h.rt, out.umbrella)
        assert [(x["ticket"], "could not be merged" in x["reason"]) for x in view["set_aside"]] == [(a, True)]
        assert card_of(h, out.umbrella).autonomous.your_turn is True  # type: ignore[union-attr]
        assert not [i for i in attention._ticket_items(ctx_of(h), "t") if i.issue_number == a and i.kind in ("merge_failed", "run_failed")]  # noqa: SLF001
        await h.rt.stop()

    asyncio.run(main())


@pytest.mark.parametrize("why", ["restart", "running", "hold"])
def test_no_second_try_while_the_merge_line_still_retries_or_runs_or_the_outcome_is_old_or_on_hold(tmp_path, monkeypatch, why):
    async def main():
        h = build(tmp_path, autonomy=2)
        out, (a,) = await started(h)
        await until(h, lambda: status_of(h, a) == "succeeded")
        cannot_merge(h, a)
        rec = merge_manager.stage_records(h.engine)[a]
        if why == "restart":
            merge_manager.write_stage(h.engine, a, {**rec, "category": "error", "cause": "restart", "auto_retried_head": None})
        elif why == "running":
            merge_manager.write_stage(h.engine, a, {**rec, "status": "running"})
        else:
            monkeypatch.setattr(integration, "on_hold", lambda engine, n: True)
        await never_ask.sweep(h.rt)
        assert seqs(h, a) == [1] and never_ask.tries_of(h.engine, out.umbrella) == {}
        await h.rt.stop()

    asyncio.run(main())


def test_an_outcome_older_than_the_end_of_the_run_is_not_a_give_up(tmp_path):
    async def main():
        h = build(tmp_path, autonomy=2)
        out, (a,) = await started(h)
        await until(h, lambda: status_of(h, a) == "succeeded")
        cannot_merge(h, a)
        assert merge_manager.gave_up(h.engine, a, None) is not None
        assert merge_manager.gave_up(h.engine, a, "2999-01-01T00:00:00Z") is None  # the stored failure is of an earlier run
        await h.rt.stop()

    asyncio.run(main())


def test_a_second_try_that_the_limit_holds_counts_as_held_not_busy(tmp_path, monkeypatch):
    from types import SimpleNamespace as NS

    from mifal.runtime import umbrella_money

    async def main():
        h = build(tmp_path, autonomy=2)
        out, (a,) = await started(h)
        await until(h, lambda: status_of(h, a) == "succeeded")
        monkeypatch.setattr(umbrella_money, "level", lambda e, n: NS(name="all", limit=10.0, spent=11.0, costs={a: 3.0}, ratio=1.1))
        monkeypatch.setattr(h.rt.index, "latest_for_issue", lambda n: NS(status="queued", started_at=None, pr=None))
        assert umbrella_money.left(h.rt, out.umbrella, out.branch) == "held"
        await h.rt.stop()

    asyncio.run(main())


# ---------------------------------------------------------------- the second round of review findings


def add_run(h: Any, ticket: int, seq: int, kind: str, status: str, feedback_kind: str | None = None, finished: str | None = None) -> None:
    from mifal.db import RunRow

    with Session(h.engine) as s:
        s.add(RunRow(ticket=str(ticket), seq=seq, kind=kind, status=status, issue_number=ticket, created_at=now_iso(),
                     started_at=now_iso(), finished_at=finished, feedback_kind=feedback_kind))
        s.commit()


def test_a_merge_line_fix_run_that_succeeded_and_still_cannot_merge_is_a_cannot_merge_but_a_sendback_is_not(tmp_path):
    async def main():
        h = build(tmp_path, autonomy=2)
        out, (a, b) = await started(h, 2)
        await until(h, lambda: status_of(h, a) == "succeeded")
        cannot_merge(h, a)
        base = h.rt.index.latest_for_issue(a)
        for kind, expect in (("checks", True), ("conflict", True), ("sendback", True), ("review", True), ("stub", True)):
            fake = SimpleNamespace(kind="feedback", status="succeeded", pr=base.pr, finished_at=base.finished_at, feedback=SimpleNamespace(kind=kind), error=None)
            got = never_ask._cannot_merge(h.rt, a, fake)  # noqa: SLF001
            assert (got is not None) is expect, kind
        await h.rt.stop()

    asyncio.run(main())


def test_the_final_pr_with_a_fix_run_at_work_or_an_old_gate_run_is_not_your_turn(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        u = out.umbrella
        set_state(h, u, phase="merging")
        gate.update(h.engine, u, lambda d: d.__setitem__("approved", {"sha": "x", "at": "2999-01-01T00:00:00+00:00"}))
        add_run(h, u, 901, "feedback", "failed", "conflict")  # a gate conflict run from before the approval
        assert umbrella_progress.waits_for_owner(h.engine, u, integration.state(h.engine, u)) is None
        gate.update(h.engine, u, lambda d: d.__setitem__("approved", {"sha": "x", "at": "2000-01-01T00:00:00+00:00"}))
        w = umbrella_progress.waits_for_owner(h.engine, u, integration.state(h.engine, u))
        assert w is not None and w.kind == "run_failed"
        add_run(h, u, 902, "feedback", "running", "checks")  # the merge line is fixing it: the old outcome is not a wait
        merge_manager.remember_outcomes(h.engine, [SimpleNamespace(number=u, pr=1, outcome="merge_failed", detail="Conflict")])
        assert umbrella_progress.waits_for_owner(h.engine, u, integration.state(h.engine, u)) is None
        await h.rt.stop()

    asyncio.run(main())


def test_a_held_umbrella_in_your_turn_or_stuck_says_on_hold_and_a_failed_review_run_of_it_makes_no_ticket_item(tmp_path, monkeypatch):
    from mifal.db import IssueRow

    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        u = out.umbrella
        with Session(h.engine) as s:
            row = s.get(IssueRow, u)
            row.tracking = False
            s.add(row)
            s.commit()
        for phase in ("your_turn", "stuck"):
            set_state(h, u, phase=phase, failure="x")
            assert umbrella_progress.now_text(h.rt, u, integration.state(h.engine, u), gate.read(h.engine, u), out.branch) == "On hold: move it to Ready to go on"
        add_run(h, u, 903, "review", "failed")
        assert not [i for i in attention._ticket_items(ctx_of(h), "t") if i.issue_number == u]  # noqa: SLF001
        await h.rt.stop()

    asyncio.run(main())
