"""#1405: a long agent step that goes well gets more time instead of failing; after two extensions the run waits for a person.

The agent is the fake runner: a scripted tool call takes `minutes` of the step's clock (a `timing.StillClock`, which only the
watch's own polling moves) and may write a file when it ends. No sleep, no real clock."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from engine_stubs import Harness, wait_for
from timing import StillClock

from mifal.runtime import step_time as st
from mifal.runtime.engine import TimeNotAllowed
from mifal.runtime.runindex import summarize
from mifal.runtime.step_time_exec import choice_of, time_question_md
from mifal.schemas import AnswerReviewRequest, StepTime, TraceEntry


def run(coro):
    return asyncio.run(coro)


def work(n: int, minutes: int = 5, *, write: bool = True) -> list[dict[str, Any]]:
    """`n` tool calls of `minutes` each; each writes its own file when it ends."""
    return [
        {"tool": "Edit", "input": {"file_path": f"w{i}.txt"}, "output": "ok", "minutes": minutes,
         **({"write": f"w{i}.txt", "content": str(i)} if write else {})}
        for i in range(n)
    ]


def same_command(n: int, minutes: int = 6) -> list[dict[str, Any]]:
    return [
        {"tool": "Bash", "input": {"command": "pytest  -q tests/"}, "output": "1 failed", "minutes": minutes}
        for _ in range(n)
    ]


def harness(
    tmp_path, calls: list[dict[str, Any]], *, limits: dict[str, Any] | None = None, after: list | None = None,
    no_edits: bool = False, **kw,
):
    """A runtime whose Coder runs `calls`; a call that continues a session (`resumed`) runs `after` instead."""
    responses: list[dict[str, Any]] = []
    if after is not None:
        responses.append({"match": {"node": "Coder", "resumed": True}, "tool_calls": after})
    # `edits: []`: the fake's own first edit would change a file before the check and look like progress
    responses.append({"match": {"node": "Coder"}, "tool_calls": calls, **({"edits": []} if no_edits else {})})
    # `delay_s: 0`: a real pause in a step would let the watch's polls move the clock (and so every step's limit) meanwhile
    kw.setdefault("defaults", {"delay_s": 0.0})
    h = Harness(tmp_path, responses=responses, runtime_settings={"limits": {"agent_timeout_s": 1200, **(limits or {})}}, **kw)
    clock = StillClock()
    h.rt.step_clock = clock
    return h, clock


def coder_steps(rec):
    return [s for s in rec.steps if s.node_name == "Coder"]


def asking(rec):
    return [s for s in rec.steps if s.status == "waiting" and s.review is not None and s.review.kind == "more_time"]


def worktree(h, rec) -> Path:
    return h.root / rec.worktree


# ---- the pure parts -------------------------------------------------------------------------------------------------


def test_the_check_comes_an_eighth_before_the_limit_within_two_and_fifteen_minutes():
    assert st.margin_s(7200) == 900  # a 2 hour limit: 15 minutes
    assert st.margin_s(3600) == 450
    assert st.margin_s(1200) == 150
    assert st.margin_s(600) == 120  # at least 2 minutes
    assert st.margin_s(120) == 60  # but never before half of a tiny limit


def facts(**kw: Any) -> st.Facts:
    return st.Facts(**{"margin_s": 150, **kw})


def test_decide_in_its_order():
    assert st.decide(facts(files_changed_now=True)).kind == "progress"
    assert st.decide(facts(new_results=3)).kind == "progress"
    assert st.decide(facts()).kind == "unclear"
    assert st.decide(facts(idle_s=st.STUCK_MIN_S, command_running=False)).kind == "stuck"
    assert st.decide(facts(idle_s=st.STUCK_MIN_S, command_running=True)).kind == "unclear"  # a command runs: not stuck
    circles = st.decide(facts(files_changed_now=True, new_results=9, repeats=3, repeated_command="pytest -q"))
    assert circles.kind == "circles"  # repeating beats "files changed"
    assert "pytest -q" in circles.reason


def test_the_answer_of_a_review_is_read_back():
    assert choice_of(["extend:60"]) == ("extend", 60)
    assert choice_of(["stop"]) == ("stop", 0)
    assert choice_of(["extend:x"]) == ("stop", 0)
    assert choice_of([]) == ("stop", 0)


def test_the_question_shows_time_cost_files_and_the_commands():
    from mifal.schemas import StepRecord, StepTimeFacts

    step = StepRecord(id="03-coder", index=3, node_id="coder", node_type="agent", node_name="Coder", status="interrupted", started_at="")
    state = StepTime(
        base_s=7200, limit_s=7200, used_s=7200, parked="circles", extensions=0,
        facts=StepTimeFacts(worked_s=7200, cost_usd=1.5, files_changed=14, last_line="Running the suite again", commands=["pytest -q (94 min)"]),
    )
    text = time_question_md(step, state, 2)
    for want in ("2 h 0 min", "$1.50", "14", "Running the suite again", "pytest -q (94 min)", "1 more hour", "Stop here"):
        assert want in text


async def _watch_run(watch: st.TimeWatch, clock: StillClock, minutes: float) -> str | None:
    """Run a watch against a driver that never ends, for `minutes` of the clock: why it stopped, or None."""
    driver = asyncio.ensure_future(asyncio.Event().wait())
    clock.go(minutes=minutes)
    try:
        ended = await st.run_timed(driver, watch)
    finally:
        driver.cancel()
    return ended.reason


def _chatty(watch: st.TimeWatch) -> asyncio.Future[Any]:
    """An agent that never ends and gets a new tool result all the time: new results are progress."""
    async def agent() -> None:
        while True:
            await asyncio.sleep(0.002)  # flaky-ok: a turn for the watch's poll between two results; nothing waits for time
            watch.observe(TraceEntry(seq=0, ts="", kind="tool_result", tool="Read", tool_use_id=f"r{watch._results}", text="x"))

    return asyncio.ensure_future(agent())


def _watch(clock: StillClock, state: StepTime, **kw: Any) -> st.TimeWatch:
    return st.TimeWatch(
        state=state, limit_s=state.limit_s, **{"worktree": None, **kw}, clock=clock.monotonic, sleep=clock.sleep,
    )


def _command_runs(watch: st.TimeWatch, clock: StillClock, files: list[st.Snapshot], *, last_still_runs: bool) -> st.Snapshot:
    """Three 6 minute runs of one command; `files[i]` is the worktree when run i ended (or, for a run that still goes, now)."""
    current = files[0]
    watch.snapshot = lambda _w: current  # type: ignore[assignment]
    for i, snap in enumerate(files):
        watch.observe(TraceEntry(seq=i, ts="", kind="tool_use", tool="Bash", tool_use_id=f"b{i}", input={"command": "pytest -q"}))
        clock.now += 360
        current = snap
        if not (last_still_runs and i == len(files) - 1):
            watch.observe(TraceEntry(seq=i, ts="", kind="tool_result", tool="Bash", tool_use_id=f"b{i}", text="1 failed"))
    return current


def _snap(n: int) -> st.Snapshot:
    return st.Snapshot("h", frozenset({("a.py", n, 1)}))


def test_time_given_in_the_grace_time_counts_from_now():
    from mifal.schemas import StepTimeAsk

    clock = StillClock()
    state = StepTime(base_s=3600, limit_s=3600, ask=StepTimeAsk(asked_at="a", until="b"))
    watch = _watch(clock, state)
    watch.checked = True
    clock.now += 3600 + 20 * 60  # 20 minutes past the limit, in the grace time
    watch.answer("extend", 15)

    async def go() -> list[str | None]:
        out = [await watch.tick()]
        clock.now += 14 * 60
        out.append(await watch.tick())
        clock.now += 2 * 60
        out.append(await watch.tick())
        return out

    assert asyncio.run(go()) == [None, None, "limit"]
    assert state.extra_s == 15 * 60


def test_an_edit_and_retest_loop_is_not_circles_even_when_the_last_run_still_goes():
    clock = StillClock()
    watch = _watch(clock, StepTime(base_s=7200, limit_s=7200), snapshot=lambda _w: _snap(0), worktree=Path("."))
    now = _command_runs(watch, clock, [_snap(1), _snap(2), _snap(3)], last_still_runs=True)
    assert watch.repeats(clock.now, now)[0] == 1  # files changed between the runs: only the running one counts
    other = _watch(clock, StepTime(base_s=7200, limit_s=7200), snapshot=lambda _x: _snap(0), worktree=Path("."))
    _command_runs(other, clock, [_snap(1), _snap(2), _snap(3)], last_still_runs=False)
    assert other.repeats(clock.now, _snap(4))[0] == 0  # a file changed after the last run ended: the agent works on something


def test_the_same_command_with_no_file_change_is_circles_also_while_the_last_run_goes():
    clock = StillClock()
    watch = _watch(clock, StepTime(base_s=7200, limit_s=7200), snapshot=lambda _w: _snap(0), worktree=Path("."))
    now = _command_runs(watch, clock, [_snap(1), _snap(1), _snap(1)], last_still_runs=True)
    assert watch.repeats(clock.now, now)[0] == 3


def test_a_posted_time_note_is_a_mifal_comment():
    from mifal.runtime.status_comment import STEP_TIME_MARKER, is_mifal_comment

    assert is_mifal_comment(f"{STEP_TIME_MARKER}\n### Coder is close to its time limit")


def test_a_watch_that_sees_nothing_for_a_long_time_stops_the_step():
    async def main():
        clock = StillClock()
        state = StepTime(base_s=3600, limit_s=3600)
        watch = _watch(clock, state)
        # no entry at all: nothing happened for far longer than the idle limit, and no command runs
        assert await _watch_run(watch, clock, 120) == "stuck"
        assert watch.last_decision is not None and watch.last_decision.kind == "stuck"

    run(main())


def test_a_watch_extends_while_the_agent_works_and_stops_at_the_last_limit():
    async def main():
        clock = StillClock()
        state = StepTime(base_s=1200, limit_s=1200)
        gave: list[tuple[int, int]] = []
        watch = _watch(clock, state, on_extended=lambda a, n: gave.append((a, n)))

        driver = _chatty(watch)
        clock.go(minutes=400)
        try:
            ended = await st.run_timed(driver, watch)
        finally:
            driver.cancel()
        assert ended.reason == "limit"
        assert gave == [(1200, 1), (1200, 2)]  # twice, by the step's own limit
        assert watch.limit_s == 3600 and state.extensions == 2 and state.extra_s == 2400

    run(main())


def test_setting_zero_turns_the_extensions_off():
    async def main():
        clock = StillClock()
        state = StepTime(base_s=1200, limit_s=1200)
        watch = _watch(clock, state, max_extensions=0)
        driver = _chatty(watch)
        clock.go(minutes=100)
        try:
            ended = await st.run_timed(driver, watch)
        finally:
            driver.cancel()
        assert ended.reason == "limit" and state.extensions == 0

    run(main())


def test_an_extension_never_goes_past_the_cost_or_the_duration_limit():
    async def main():
        clock = StillClock()
        for kw, extra in (({"cost_ok": lambda: False}, 0), ({"run_left_s": lambda: 300.0}, 0), ({"run_left_s": lambda: 1000.0}, 940)):
            state = StepTime(base_s=1200, limit_s=1200)
            watch = _watch(clock, state, **kw)
            watch.observe(TraceEntry(seq=0, ts="", kind="tool_result", tool="Read", tool_use_id="a"))
            await watch._check(1200)
            assert state.extra_s == extra, kw  # 1000 s left, 60 s slack: 940 s; 300 s left: nothing

    run(main())


# ---- through the engine -------------------------------------------------------------------------------------------


@pytest.mark.timeout(120)
def test_a_step_that_makes_progress_is_extended_twice_and_the_run_succeeds(tmp_path):
    async def main():
        h, clock = harness(tmp_path, work(10))  # 50 minutes of work under a 20 minute limit
        await h.rt.start()
        clock.go(minutes=600)
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        coder = coder_steps(rec)[0]
        state = rec.step_time[coder.node_id]
        assert state.extensions == 2 and state.extra_s == 2400
        assert [e for e in h.events(n) if e.get("type") == "step.extended"].__len__() == 2
        assert coder.status == "succeeded"
        assert len(coder_steps(rec)) == 1
        await h.rt.stop()

    run(main())


@pytest.mark.timeout(120)
def test_after_the_second_extension_the_run_waits_and_the_work_stays(tmp_path):
    async def main():
        h, clock = harness(tmp_path, work(60))  # five hours of work
        await h.rt.start()
        clock.go(minutes=900)
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "waiting" and rec.error is None
        assert not rec.retries and not rec.repairs  # no retry and no fix round was used
        coder = coder_steps(rec)[0]
        assert coder.status == "interrupted" and coder.error is not None and coder.error.reason == "limit:agent_timeout"
        waiting = asking(rec)
        assert len(waiting) == 1 and waiting[0].review.source_step == coder.id
        assert rec.step_time[coder.node_id].extensions == 2 and rec.step_time[coder.node_id].parked == "limit"
        assert (worktree(h, rec) / "w0.txt").read_text() == "0"  # the uncommitted work is still there
        question = (h.paths.step_dir(str(n), rec.seq, waiting[0].id) / "output.md").read_text()
        assert "Cost:" in question and "Files changed:" in question and "1 more hour" in question
        running = rec.model_copy(deep=True)  # the status comment of a step that runs with extra time says so
        next(x for x in running.steps if x.id == coder.id).status = "running"
        from mifal.runtime.status_comment import render

        assert "extension 2 of 2" in render(running)
        view = summarize(rec).step_time  # the card and the run summary say it: "2 h + 1 h, extension 2 of 2"
        assert view is not None and view.waiting and view.extensions == 2 and view.max_extensions == 2 and view.extra_s == 2400
        await h.rt.stop()

    run(main())


@pytest.mark.timeout(120)
def test_one_more_hour_continues_the_same_session_and_asks_again_when_it_is_used_up(tmp_path):
    async def main():
        h, clock = harness(tmp_path, work(100))
        await h.rt.start()
        clock.go(minutes=900)
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "waiting"
        first_calls = len(h.agents.limits_seen)
        clock.go(minutes=900)
        await h.rt.extend_step(n, "extend", 60)
        await h.run_to_idle()
        rec = h.record(n)
        resumed = h.agents.limits_seen[first_calls:]
        assert resumed and resumed[0][0] == "fake-session"  # the same session
        assert resumed[0][1] is not None and 3000 <= resumed[0][1] <= 3700  # about an hour
        assert rec.status == "waiting" and len(asking(rec)) == 1  # used up: it asks again
        assert len([s for s in rec.steps if s.review is not None and s.review.kind == "more_time"]) == 2
        assert rec.step_time[coder_steps(rec)[0].node_id].extensions == 2  # an approval is not an automatic extension
        assert not rec.retries
        await h.rt.stop()

    run(main())


@pytest.mark.timeout(120)
def test_one_more_hour_lets_a_step_that_needs_it_finish(tmp_path):
    async def main():
        h, clock = harness(tmp_path, work(60), after=work(2))
        await h.rt.start()
        clock.go(minutes=900)
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "waiting"
        clock.go(minutes=900)
        await h.rt.extend_step(n, "extend", 120)
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert (worktree(h, rec) / "w0.txt").exists()
        await h.rt.stop()

    run(main())


@pytest.mark.timeout(120)
def test_stop_here_ends_the_run_as_a_timeout_does_and_keeps_the_work(tmp_path):
    async def main():
        h, clock = harness(tmp_path, work(60))
        await h.rt.start()
        clock.go(minutes=900)
        n = h.issue()
        await h.run_to_idle()
        await h.rt.extend_step(n, "stop")
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "failed" and rec.error is not None and rec.error.reason == "limit:agent_timeout"
        assert coder_steps(rec)[0].status == "failed"
        assert (worktree(h, rec) / "w0.txt").exists()
        await h.rt.stop()

    run(main())


@pytest.mark.timeout(120)
def test_a_command_repeated_without_a_file_change_is_not_extended(tmp_path):
    async def main():
        h, clock = harness(tmp_path, same_command(40))
        await h.rt.start()
        clock.go(minutes=900)
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        state = rec.step_time[coder_steps(rec)[0].node_id]
        assert rec.status == "waiting" and state.extensions == 0 and state.parked == "circles"
        assert not [e for e in h.events(n) if e.get("type") == "step.extended"]
        await h.rt.stop()

    run(main())


def one_long_command(minutes: int) -> list[dict[str, Any]]:
    return [{"tool": "Bash", "input": {"command": "make everything"}, "output": "done", "minutes": minutes, "write": "built.txt"}]


async def coder_runs(h, n) -> None:
    """Wait until the Coder step runs: the clock only moves from here on, so the planner's polls do not count."""
    await wait_for(lambda: bool(h.paths.list_seqs(str(n))) and any(s.status == "running" for s in coder_steps(h.record(n))))


def asked_state(h, n) -> StepTime | None:
    rec = h.record(n)
    state = rec.step_time.get("n_code")
    return state if state is not None and state.ask is not None else None


@pytest.mark.timeout(120)
def test_an_unclear_step_asks_keeps_working_and_pauses_after_the_grace_time(tmp_path):
    async def main():
        h, clock = harness(tmp_path, one_long_command(300), no_edits=True)  # one command that runs for hours: no file, no result
        await h.rt.start()
        n = h.issue()
        await h.rt.sync_now()
        await h.rt.tick()
        await coder_runs(h, n)
        clock.go(minutes=21)  # to the check
        await wait_for(lambda: asked_state(h, n) is not None, describe=lambda: f"{h.record(n).step_time} {clock.now}")
        # the agent keeps working: the step runs and the question is open (Attention and the run page show it)
        assert coder_steps(h.record(n))[0].status == "running" and h.record(n).status == "running"
        assert [e for e in h.events(n) if e.get("type") == "step.time_asked"]
        clock.go(minutes=60)  # past the grace time (30 minutes after the limit) with no answer
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "waiting" and rec.step_time["n_code"].parked == "unclear" and rec.step_time["n_code"].ask is None
        assert len(asking(rec)) == 1
        await h.rt.stop()

    run(main())


@pytest.mark.timeout(120)
def test_an_open_question_is_answered_while_the_step_keeps_working(tmp_path):
    async def main():
        h, clock = harness(tmp_path, one_long_command(40), no_edits=True)  # done after 40 minutes: past the limit, inside the grace time
        await h.rt.start()
        n = h.issue()
        await h.rt.sync_now()
        await h.rt.tick()
        await coder_runs(h, n)
        clock.go(minutes=21)
        await wait_for(lambda: asked_state(h, n) is not None)
        summary = await h.rt.extend_step(n, "extend", 60)  # a person answers: the same call goes on with a new limit
        assert summary.status == "running"
        clock.go(minutes=300)
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        state = rec.step_time["n_code"]
        assert state.extra_s == 3600 and state.extensions == 0 and state.ask is None
        assert len(coder_steps(rec)) == 1  # no second step: the session was never stopped
        await h.rt.stop()

    run(main())


@pytest.mark.timeout(120)
def test_the_duration_limit_of_the_run_caps_the_extension(tmp_path):
    async def main():
        h, clock = harness(tmp_path, work(60), limits={"run_max_duration_s": 1800})
        await h.rt.start()
        clock.go(minutes=900)
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        state = rec.step_time[coder_steps(rec)[0].node_id]
        assert rec.status == "waiting"
        assert 0 < state.extra_s <= 600  # 1800 s for the run, 1200 s used by the first limit: room for 540 s at most
        await h.rt.stop()

    run(main())


@pytest.mark.timeout(120)
def test_with_the_setting_at_zero_the_step_stops_at_its_limit_and_asks(tmp_path):
    async def main():
        h, clock = harness(tmp_path, work(60), limits={"agent_extensions": 0})
        await h.rt.start()
        clock.go(minutes=900)
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        state = rec.step_time[coder_steps(rec)[0].node_id]
        assert rec.status == "waiting" and state.extensions == 0 and state.extra_s == 0 and state.parked == "limit"
        assert len(asking(rec)) == 1
        await h.rt.stop()

    run(main())


@pytest.mark.timeout(120)
def test_the_count_and_the_question_survive_a_restart(tmp_path):
    async def main():
        h, clock = harness(tmp_path, work(60))
        await h.rt.start()
        clock.go(minutes=900)
        n = h.issue()
        await h.run_to_idle()
        before = h.record(n)
        await h.rt.stop()
        rt = h.make_runtime()
        rt.step_clock = clock
        await rt.start()
        rec = rt.index.load(str(n), before.seq)
        assert rec.status == "waiting" and len(asking(rec)) == 1
        assert rec.step_time == before.step_time
        clock.go(minutes=900)
        await rt.extend_step(n, "stop")
        await rt.stop()
        await h.rt.stop()

    run(main())


# ---- who may approve ------------------------------------------------------------------------------------------------


@pytest.mark.timeout(120)
def test_the_manager_and_a_github_reply_cannot_give_more_time(tmp_path):
    async def main():
        h, clock = harness(tmp_path, work(60))
        await h.rt.start()
        clock.go(minutes=900)
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "waiting"
        for source in ("manager", "github"):
            with pytest.raises(PermissionError):
                await h.rt.answer_review(n, AnswerReviewRequest(answers=["extend:60"]), source=source)
            with pytest.raises(PermissionError):
                await h.rt.extend_step(n, "extend", 60, source=source)
        with pytest.raises(ValueError):
            await h.rt.answer_review(n, AnswerReviewRequest(answers=["extend:9999"]))
        assert h.record(n).status == "waiting"  # nothing was answered
        review = asking(h.record(n))[0].review
        assert review.comment_id is None  # a reply on GitHub is not even collected
        await h.rt.extend_step(n, "stop")
        await h.rt.stop()

    run(main())


@pytest.mark.timeout(120)
def test_the_run_cost_limit_refuses_more_time(tmp_path):
    async def main():
        h, clock = harness(tmp_path, work(60))
        await h.rt.start()
        clock.go(minutes=900)
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "waiting"  # parked after two extensions, under the normal cost limit
        rec.cost_usd = rec.limits.run_max_cost_usd
        from mifal.runtime.runindex import save_record

        save_record(h.paths, rec)
        h.rt.index.upsert(rec)
        with pytest.raises(TimeNotAllowed):
            await h.rt.extend_step(n, "extend", 60)
        assert h.record(n).status == "waiting"
        await h.rt.extend_step(n, "stop")
        await h.rt.stop()

    run(main())


# ---- a mifal update ---------------------------------------------------------------------------------------------


@pytest.mark.timeout(120)
def test_a_waiting_update_pauses_the_step_at_the_check_and_it_goes_on_with_its_count(tmp_path):
    async def main():
        h, clock = harness(tmp_path, work(14), after=work(1))  # 70 minutes: two extensions, then done
        n = h.issue()
        await h.rt.start()
        await h.rt.sync_now()
        await h.rt.tick()
        await wait_for(
            lambda: any(s.status == "running" and s.node_name == "Coder" for s in h.record(n).steps) if h.paths.list_seqs(str(n)) else False,
            describe=lambda: str([(s.node_name, s.status) for s in h.record(n).steps]) if h.paths.list_seqs(str(n)) else "no run",
        )
        clock.go(minutes=25)  # past the first extension: the count is 1
        await wait_for(
            lambda: (st_ := h.record(n).step_time.get("n_code")) is not None and st_.extensions == 1,
            describe=lambda: f"{h.record(n).step_time} clock {clock.now}",
        )
        h.rt.update_waiting = True  # `SelfUpdater._pause_all`
        await h.rt.pause()
        clock.go(minutes=60)
        await wait_for(lambda: coder_steps(h.rt.index.load(str(n), 1)) and coder_steps(h.rt.index.load(str(n), 1))[0].status == "interrupted")
        mid = h.rt.index.load(str(n), 1)
        assert mid.step_time[coder_steps(mid)[0].node_id].resume == "update"
        assert mid.step_time[coder_steps(mid)[0].node_id].extensions == 1 and not asking(mid)
        h.rt.update_waiting = False  # the update is done
        clock.go(minutes=600)
        await h.rt.resume()
        await wait_for(lambda: not h.rt._run_tasks and h.rt.index.load(str(n), 1).status != "running", timeout=60)
        rec = h.rt.index.load(str(n), 1)
        assert rec.status == "succeeded", rec.error
        assert rec.step_time[coder_steps(rec)[0].node_id].extensions == 1  # unchanged: the pause was no extension
        assert any(r == "fake-session" for r, _ in h.agents.limits_seen)
        await h.rt.stop()

    run(main())


@pytest.mark.timeout(120)
def test_a_restart_during_an_extension_keeps_the_count(tmp_path):
    async def main():
        h, clock = harness(tmp_path, work(10))  # 50 minutes of work
        await h.rt.start()
        n = h.issue()
        await h.rt.sync_now()
        await h.rt.tick()
        await coder_runs(h, n)
        clock.go(minutes=22)  # the first extension
        await wait_for(lambda: (state := h.record(n).step_time.get("n_code")) is not None and state.extensions == 1)
        await h.rt.stop()  # mifal stops while the step runs
        assert h.record(n).step_time["n_code"].extensions == 1  # saved
        rt = h.make_runtime()
        rt.step_clock = clock
        await rt.start()  # recovery: the step starts again, with its extended limit
        clock.go(minutes=600)
        await wait_for(lambda: rt.index.load(str(n), 1).status in ("succeeded", "failed", "waiting"), timeout=60)
        rec = rt.index.load(str(n), 1)
        assert rec.status == "succeeded", rec.error
        # one extension before the restart and one after it: the count was not lost (a lost count would be a third)
        assert len([e for e in h.events(n) if e.get("type") == "step.extended"]) == 2
        assert rec.step_time["n_code"].extensions == 2
        await rt.stop()

    run(main())


def test_the_agent_is_told_its_new_limit_once_after_an_extension():
    from types import SimpleNamespace

    from mifal.runtime.agent_sdk import _hooks

    async def main():
        clock = StillClock()
        state = StepTime(base_s=1200, limit_s=1200)
        watch = _watch(clock, state)
        hooks = _hooks("pre", SimpleNamespace(time=watch))
        assert hooks["PreToolUse"] == ["pre"]
        tell = hooks["PostToolUse"][0].hooks[0]
        assert await tell({}, None, None) == {}  # nothing changed: nothing to say
        watch._extend(1200)
        said = await tell({}, None, None)
        assert "PostToolUse" == said["hookSpecificOutput"]["hookEventName"] and "minutes left" in said["hookSpecificOutput"]["additionalContext"]
        assert await tell({}, None, None) == {}  # once
        assert "PostToolUse" not in _hooks("pre", SimpleNamespace(time=None))

    run(main())


def test_a_json_view_of_the_state_is_stable():
    state = StepTime(base_s=7200, limit_s=10800, extensions=1, extra_s=3600)
    assert st.limit_text(state) == "2 h + 1 h"
    assert json.loads(state.model_dump_json())["extensions"] == 1


def test_reading_the_worktree_does_not_refresh_the_index(tmp_path):
    """#1468: the watch runs beside the CI step's git writes; a refresh of the index would take `index.lock` and fail them."""
    import os
    import subprocess

    def git(*args: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@e.x", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q")
    (tmp_path / "f.txt").write_text("x\n")
    git("add", "f.txt")
    git("commit", "-q", "-m", "one")
    os.utime(tmp_path / "f.txt", (1_000_000, 1_000_000))  # the index now holds stale stat data: a plain `git status` rewrites it
    before = (tmp_path / ".git" / "index").read_bytes()
    snap = st.git_snapshot(tmp_path)
    assert snap.head and snap.count == 0
    assert (tmp_path / ".git" / "index").read_bytes() == before
