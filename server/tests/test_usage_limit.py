"""#398: the account's Claude usage limit pauses runs (waiting, reason usage_limit) and resumes them by itself."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from engine_stubs import Harness, ScriptedChecks, wait_for

from mifal.runtime import usage_limit as ul
from mifal.runtime.ports import AgentResult
from mifal.runtime.runindex import is_review_run
from mifal.runtime.usage_limit import UsageLimit

MSG = "You've hit your 5-hour limit · resets 7:20pm (Asia/Jerusalem) (HTTP 429)"
JLM = ZoneInfo("Asia/Jerusalem")


def run(coro):
    return asyncio.run(coro)


class Clock:
    def __init__(self, at: datetime) -> None:
        self.at = at

    def __call__(self) -> datetime:
        return self.at


class LimitedAgent:
    """Wraps the fake agent: the first `times` calls of `node` are refused by the usage limit.

    `together` is a meeting point for tests with several runs: a refused call waits until that many calls
    of `node` have arrived, then all are refused. So every run is at its agent before the limit begins:
    none slips through to the real agent, none is still queued when the scheduler stops starting runs.
    `times` must be at least `together`.
    """

    def __init__(
        self, inner, node: str, message: str = MSG, times: int = 1, clock: Clock | None = None, together: int = 1
    ) -> None:
        self.inner, self.node, self.message, self.left, self.clock = inner, node, message, times, clock
        self.together = together
        self.arrived = 0
        self.met = asyncio.Event()
        self.calls: list[tuple[str, str]] = []

    async def run(self, req, on_trace):
        self.calls.append((req.node_name, req.prompt))
        if req.node_name == self.node and self.left > 0:
            self.left -= 1
            self.arrived += 1
            if self.arrived >= self.together:
                self.met.set()
            await self.met.wait()
            return AgentResult(
                status="usage_limited", error=self.message, limit_until=ul.parse_reset(self.message, self.clock()),
            )
        return await self.inner.run(req, on_trace)


# ---- the pure parts ---------------------------------------------------------------------------------------


def test_parse_reset_reads_the_time_zone_and_rolls_over():
    now = datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc)  # 17:00 in Jerusalem
    at = ul.parse_reset(MSG, now)
    assert at == datetime(2026, 12, 4, 19, 20, tzinfo=JLM)
    late = datetime(2026, 12, 4, 18, 0, tzinfo=timezone.utc)  # 20:00 in Jerusalem: 19:20 is past
    assert ul.parse_reset(MSG, late) == datetime(2026, 12, 5, 19, 20, tzinfo=JLM)


def test_parse_reset_variants_and_no_time():
    now = datetime(2026, 12, 4, 0, 0, tzinfo=timezone.utc)
    assert ul.parse_reset("resets 7pm (Asia/Jerusalem)", now) == datetime(2026, 12, 4, 19, 0, tzinfo=JLM)
    assert ul.parse_reset("resets 19:20 (UTC)", now) == datetime(2026, 12, 4, 19, 20, tzinfo=timezone.utc)
    assert ul.parse_reset("You've hit your limit", now) is None
    assert ul.parse_reset(None, now) is None


def test_parse_reset_ignores_durations_and_bare_numbers():
    now = datetime(2026, 12, 4, 0, 0, tzinfo=timezone.utc)
    for text in ("resets in 5 hours", "resets 5 hours", "resets 5", "resets 5 minutes"):
        assert ul.parse_reset(text, now) is None, text
    assert ul.parse_reset("resets 7pm", now) is not None
    assert ul.parse_reset("resets 19:20 (UTC)", now) == datetime(2026, 12, 4, 19, 20, tzinfo=timezone.utc)
    assert ul.parse_reset("resets 5 (UTC)", now) == datetime(2026, 12, 4, 5, 0, tzinfo=timezone.utc)


def test_is_usage_limit_ignores_other_rate_limits():
    for text in (
        "GitHub API rate limit exceeded",
        "Error: rate limit hit on tool X",
        "usage limit of the plan config mentioned in the issue",
        "API rate limit exceeded (HTTP 500)",
    ):
        assert not ul.is_usage_limit(text), text
    for text in (
        "You've hit your limit",
        "Claude AI usage limit reached",
        "5-hour limit reached",
        "You've reached your usage limit",
    ):
        assert ul.is_usage_limit(text), text


def test_is_usage_limit():
    assert ul.is_usage_limit(MSG)
    assert ul.is_usage_limit("anything", 429)
    assert not ul.is_usage_limit("Agent failed: tests exploded")
    assert not ul.is_usage_limit("boom", 500)


def test_backoff_without_a_time_and_the_resume_gap():
    clock = Clock(datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc))
    limit = UsageLimit(clock)
    first = limit.hit(None)
    assert first == clock.at + timedelta(minutes=30)
    clock.at = first
    assert limit.end()
    second = limit.hit(None)
    assert second == clock.at + timedelta(minutes=60)
    clock.at = second
    assert limit.end()
    assert limit.hit(None) == clock.at + timedelta(hours=2)
    # a limit that hits right after a resume does not make the engine try again within 10 minutes
    clock.at += timedelta(hours=2)
    limit.end()
    again = limit.hit(clock.at - timedelta(hours=1))
    assert again >= clock.at + timedelta(minutes=10)
    limit.ok()
    assert limit._blind_hits == 0


def test_a_window_has_one_start_and_ends_once():
    clock = Clock(datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc))
    limit = UsageLimit(clock)
    limit.hit(clock.at + timedelta(minutes=5))
    since = limit.since
    limit.hit(clock.at + timedelta(minutes=5))
    assert limit.since == since  # a second hit in the same window is not a new window
    clock.at += timedelta(minutes=10)
    assert limit.end() and not limit.end()


# ---- the engine -------------------------------------------------------------------------------------------


def _harness(tmp_path, **kw) -> tuple[Harness, Clock, LimitedAgent]:
    h = Harness(tmp_path, **kw)
    clock = Clock(datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc))  # 17:00 in Jerusalem
    h.rt.usage_limit = UsageLimit(clock)
    h.rt.usage_limit_clock = clock  # type: ignore[attr-defined]
    agent = LimitedAgent(h.agents, "Coder", clock=clock)
    h.ports.agents = agent  # type: ignore[assignment]
    return h, clock, agent


async def settle(h: Harness) -> None:
    """Sync and let the scheduler work until no run task is left; a run held back by the limit stays queued."""
    await h.rt.sync_now()
    await h.rt.tick()  # one pass of the scheduler: what may start has started
    await wait_for(lambda: not h.rt._run_tasks)


def _coder_step(rec):
    return [s for s in rec.steps if s.node_name == "Coder"][-1]


def test_the_limit_mid_run_pauses_the_run_and_does_not_fail_the_step(tmp_path):
    async def main():
        h, clock, agent = _harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "waiting" and rec.wait_reason == "usage_limit" and rec.waiting_step is None
        step = _coder_step(rec)
        assert step.status != "failed"
        assert step.summary and step.summary.startswith("Paused: Claude usage limit, resumes at ")
        assert not rec.retries and not rec.repairs
        assert datetime.fromisoformat(rec.wait_until) == datetime(2026, 12, 4, 19, 21, tzinfo=JLM)
        assert any(e.get("type") == "usage_limit.paused" for e in h.events(n))
        assert h.rt.status().usage_limit_waiting == 1
        assert h.rt.status().usage_limit_until is not None
        await h.rt.stop()

    run(main())


def test_no_new_agent_work_during_the_limit_but_checks_run(tmp_path):
    async def main():
        h, clock, agent = _harness(tmp_path)
        await h.rt.start()
        a = h.issue("First")
        await h.run_to_idle()
        assert h.record(a).wait_reason == "usage_limit"
        calls = len(agent.calls)
        b = h.issue("Second")
        await settle(h)
        rec = h.record(b)
        assert rec.status == "queued" and not rec.started_at
        assert len(agent.calls) == calls  # no agent was called for the second run
        assert not h.rt.index.load(str(b), 1).steps
        await h.rt.stop()

    run(main())


def test_the_runs_resume_by_themselves_after_the_reset(tmp_path):
    async def main():
        h, clock, agent = _harness(tmp_path)
        await h.rt.start()
        a = h.issue("First")
        await h.run_to_idle()
        b = h.issue("Second")
        await settle(h)
        assert h.record(b).status == "queued"
        clock.at = datetime(2026, 12, 4, 19, 20, 30, tzinfo=JLM)  # not yet: reset + 1 minute
        await h.rt.tick()
        assert h.record(a).status == "waiting"
        clock.at = datetime(2026, 12, 4, 19, 21, 1, tzinfo=JLM)
        await h.rt.tick()
        await wait_for(lambda: h.record(a).seq == 2)
        await h.rt.run_until_idle(30)
        assert h.record(a).status != "waiting" and h.record(a).seq == 2
        assert h.record(a, 1).status == "cancelled"
        assert h.record(b).status != "queued"
        coder_prompts = [p for n, p in agent.calls if n == "Coder"]
        again = [p for p in coder_prompts if p.startswith("# Issue #1")]
        assert len(again) == 2 and len(coder_prompts) == 3  # the same step, run again, for both tickets
        assert not h.record(a).retries and not h.record(a).repairs
        await h.rt.stop()

    run(main())


def test_hit_again_on_resume_pauses_with_the_new_time(tmp_path):
    async def main():
        h, clock, agent = _harness(tmp_path)
        agent.left = 2
        await h.rt.start()
        a = h.issue()
        await h.run_to_idle()
        clock.at = datetime(2026, 12, 4, 19, 21, 1, tzinfo=JLM)
        await h.rt.tick()
        await wait_for(lambda: h.record(a).seq == 2 and h.record(a).status == "waiting")
        rec = h.record(a)
        assert rec.wait_reason == "usage_limit"
        # the message names 19:20 again: already past, so tomorrow; and never sooner than 10 minutes after the resume
        assert datetime.fromisoformat(rec.wait_until) >= clock.at + timedelta(minutes=10)
        assert h.rt.usage_limit.active()
        await h.rt.stop()

    run(main())


def test_no_time_in_the_message_waits_30_minutes_then_backs_off(tmp_path):
    async def main():
        h, clock, agent = _harness(tmp_path)
        agent.message = "You've hit your limit (HTTP 429)"
        agent.left = 2
        await h.rt.start()
        a = h.issue()
        await h.run_to_idle()
        first = datetime.fromisoformat(h.record(a).wait_until)
        assert first == clock.at + timedelta(minutes=30)
        clock.at = first + timedelta(seconds=1)
        await h.rt.tick()
        # wait for the state, not for idleness: between the tick and the second pause the record is
        # the cancelled seq 1 or a seq 2 without a wait_until yet
        await wait_for(lambda: h.record(a).seq == 2 and h.record(a).status == "waiting" and h.record(a).wait_until)
        second = datetime.fromisoformat(h.record(a).wait_until)
        assert second == clock.at + timedelta(minutes=60)
        await h.run_to_idle()
        await h.rt.stop()

    run(main())


def test_one_start_and_one_end_notification_for_many_runs(tmp_path):
    async def main():
        h, clock, agent = _harness(tmp_path, runtime_settings={"max_concurrent": 2})
        agent.left = agent.together = 2  # both runs reach the Coder before the limit begins
        await h.rt.start()
        a, b = h.issue("One"), h.issue("Two")
        await h.rt.sync_now()
        await wait_for(lambda: all(h.record(n).wait_reason == "usage_limit" for n in (a, b)))
        limit = h.rt.usage_limit
        since = limit.since
        assert since is not None and limit.active()
        clock.at = datetime(2026, 12, 4, 19, 21, 1, tzinfo=JLM)
        # the running scheduler ends the window and resumes both; a tick by hand next to it could resume a run twice
        await wait_for(lambda: all(h.record(n).seq >= 2 for n in (a, b)))
        assert not limit.end()  # the first runtime to tick already ended the window
        await h.rt.stop()

    run(main())


def test_an_ordinary_agent_error_still_fails_the_run(tmp_path):
    async def main():
        h, clock, agent = _harness(tmp_path)
        agent.message = "Agent failed: the sky fell"
        # the wrapper returns usage_limited for MSG only; an ordinary error is the fake's own scripted one
        agent.left = 0
        h.agents._rules.append({"match": {"node": "Coder"}, "error": "the sky fell"})
        await h.rt.start()
        a = h.issue()
        await h.run_to_idle()
        rec = h.record(a)
        assert rec.status == "failed" and rec.wait_reason is None
        assert not h.rt.usage_limit.active()
        await h.rt.stop()

    run(main())


def test_the_fake_agent_rule_returns_a_usage_limit(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[{"match": {"node": "Coder"}, "usage_limit": MSG}])
        await h.rt.start()
        a = h.issue()
        await h.run_to_idle()
        assert h.record(a).wait_reason == "usage_limit"
        await h.rt.stop()

    run(main())


def test_a_check_step_still_runs_during_the_limit(tmp_path):
    async def main():
        h, clock, agent = _harness(tmp_path, checks=ScriptedChecks(delay_s=1.0))
        agent.left = 0
        await h.rt.start()
        a = h.issue("First")
        await h.rt.sync_now()
        await wait_for(lambda: bool(h.checks.calls))  # the run is inside a check step
        h.rt.usage_limit.hit(clock.at + timedelta(minutes=30))
        await h.rt.run_until_idle(30)
        rec = h.record(a)
        checked = [s for s in rec.steps if s.node_name in ("Lint", "Run tests", "lint", "run-tests")]
        assert checked and all(s.status not in ("failed", "cancelled") for s in checked)
        assert rec.status == "waiting" and rec.wait_reason == "usage_limit"  # the next agent step paused it
        await h.rt.stop()

    run(main())


def test_a_paused_run_is_not_on_the_review_column_of_the_board(tmp_path):
    async def main():
        h, clock, agent = _harness(tmp_path)
        await h.rt.start()
        a = h.issue()
        await h.run_to_idle()
        assert h.record(a).wait_reason == "usage_limit"
        from mifal.board import is_review_card

        rec = h.record(a)
        assert not is_review_card(rec, rec.status)
        assert not is_review_run(rec.status, rec.started_at, rec.wait_reason)
        assert is_review_run("waiting", rec.started_at)  # an ordinary waiting run is
        await h.rt.stop()

    run(main())
