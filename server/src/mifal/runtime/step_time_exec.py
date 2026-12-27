"""The executor's side of a long agent step (#1405; the check itself is `step_time.py`).

`RunExecutor` inherits this. It builds the `TimeWatch` of a call, keeps the node's `StepTime` in the run record (so the count
and the question survive a restart), parks the run at a "More time" review when the step is stopped, and continues the step
after the answer. Attributes it reads come from `RunExecutor` (`record`, `env`, `paths`, `worktree`, `_event`, `_save`)."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from ..schemas import Activation, StepRecord, StepReview, StepTime, StepTimeAsk, StepTimeFacts
from . import step_time, stopped_step
from .deliver import RunFailure
from .ports import AgentResult, GitHubError
from .status_comment import STEP_TIME_MARKER
from .step_time import TimeWatch

log = logging.getLogger(__name__)

#: the answers of a "More time" review, as stored in `review.answers`
STOP = "stop"
EXTEND_PREFIX = "extend:"
PARK_TEXT = {
    "circles": "it ran the same long command again and again without changing a file",
    "stuck": "nothing happened for a long time",
    "unclear": "mifal could not tell whether it makes progress and nobody answered in time",
    "limit": "it reached its time limit",
}


class _RealClock:
    """The clock of a step's time (`ExecEnv.step_clock` replaces it in a test)."""

    @staticmethod
    def monotonic() -> float:
        return time.monotonic()

    @staticmethod
    async def sleep(seconds: float) -> None:
        await asyncio.sleep(seconds)


@dataclass
class TimedCall:
    """What `_time_begin` decided for one call of a step."""

    state: StepTime
    limit_s: int
    #: the session to continue (after an approval or an update), None for a fresh start
    resume_id: str | None
    auto: bool


def choice_of(answers: list[str]) -> tuple[str, int]:
    """("extend", minutes) or ("stop", 0) from the stored answer."""
    first = (answers[0] if answers else "").strip().lower()
    if first.startswith(EXTEND_PREFIX):
        try:
            return "extend", max(int(first[len(EXTEND_PREFIX):]), 1)
        except ValueError:
            return "stop", 0
    return "stop", 0


def encode_choice(choice: str, minutes: int | None) -> str:
    return STOP if choice == "stop" else f"{EXTEND_PREFIX}{minutes}"


class StepTimeMixin:
    record: Any
    env: Any
    paths: Any
    worktree: Any
    redactor: Any

    def _time_setup(self) -> None:
        self._time_watches: dict[str, TimeWatch] = {}
        #: seconds a person gave since this executor started: the run's duration watchdog allows them on top of its limit
        self._granted_s = 0
        self._run_t0 = time.monotonic()

    # ---- before a call ------------------------------------------------------------------------

    def _time_begin(self, step: StepRecord, limit_s: int) -> TimedCall:
        """The state and the limit of the call of `step`. A node's call after an approval or an update continues its
        session and keeps its count; one after a restart keeps the count and starts fresh; any other call starts over."""
        r = self.record
        st = r.step_time.get(step.node_id)
        prev = next((s for s in r.steps if st is not None and s.id == st.step_id), None)
        continuing = st is not None and (st.resume is not None or (prev is not None and prev.status == "interrupted"))
        if st is None or not continuing:
            st = StepTime(base_s=limit_s, limit_s=limit_s)
            r.step_time[step.node_id] = st
            call = TimedCall(st, limit_s, None, True)
            st.step_id = step.id
            return call
        resume = st.resume
        st.step_id = step.id
        st.resume, st.parked, st.facts = None, None, None
        st.ask = None  # a question open at a restart is asked again by the next check
        if resume == "approved":
            # the person gave this many minutes: they start now, whatever the step used (grace time, unused margin)
            st.limit_s = st.used_s + st.approved_s
            self._granted_s += st.approved_s
            st.approved_s = 0
        left = st.limit_s - st.used_s
        floor = 2 * step_time.MARGIN_MIN_S if resume else 0
        call_limit = max(left, floor, 1)
        resume_id = st.session_id if resume else None
        return TimedCall(st, call_limit, resume_id, auto=resume != "approved")

    def _time_later_call(self, call: TimedCall) -> TimedCall:
        """A second call of the same step (a fresh session after an approval, a retry): it gets what is left of the limit."""
        st = call.state
        left = max(st.limit_s - st.used_s, 2 * step_time.MARGIN_MIN_S)
        return TimedCall(st, left, call.resume_id, call.auto)

    def _time_watch(self, step: StepRecord, call: TimedCall) -> TimeWatch:
        r, env = self.record, self.env
        clock = env.step_clock or _RealClock()
        real0, clock0 = time.monotonic(), clock.monotonic()

        def run_left() -> float:
            skew = (clock.monotonic() - clock0) - (time.monotonic() - real0)  # 0 with the real clock
            return r.limits.run_max_duration_s + self._granted_s - (time.monotonic() - self._run_t0) - skew

        watch = TimeWatch(
            state=call.state, limit_s=call.limit_s, worktree=self.worktree, clock=clock.monotonic, sleep=clock.sleep,
            run_left_s=run_left, cost_ok=lambda: r.cost_usd < r.limits.run_max_cost_usd,
            update_waiting=env.update_waiting or (lambda: False), max_extensions=r.limits.agent_extensions,
            auto=call.auto,
        )
        watch.on_extended = lambda add, n: self._time_extended(step, watch, add, n)
        watch.on_ask = lambda ask: self._time_asked(step, watch, ask)
        watch.on_answered = lambda seconds: self._time_given(step, watch, seconds)
        self._time_watches[step.id] = watch
        return watch

    def _time_resume_prompt(self, call: TimedCall) -> str:
        minutes = max(call.limit_s // 60, 1)
        return (
            f"Your time limit changed: this step has about {minutes} minutes now. Commands you had running were "
            "stopped; start them again only if you still need them. Carry on from where you stopped; do not start over."
        )

    # ---- while a call runs --------------------------------------------------------------------

    def _time_extended(self, step: StepRecord, watch: TimeWatch, add: int, n: int) -> None:
        st, mx = watch.state, watch.max_extensions
        self._event(
            "step.extended", f"{step.node_name} makes progress: extended by {add // 60} minutes (extension {n} of {mx})",
            step=step.id, minutes=add // 60, extension=n, of=mx, why=watch.last_decision.reason if watch.last_decision else "",
        )
        step.summary = f"Extended: {step_time.limit_text(st)}, extension {n} of {mx}"
        self._save(step)

    def _time_asked(self, step: StepRecord, watch: TimeWatch, ask: StepTimeAsk) -> None:
        now = datetime.now(timezone.utc)
        left = max(watch.limit_s - watch.elapsed(), 0) + step_time.ASK_GRACE_S
        ask.asked_at = now.isoformat()
        ask.until = (now + timedelta(seconds=left)).isoformat()
        self._event("step.time_asked", f"{step.node_name}: more time? {ask.reason}", step=step.id, until=ask.until)
        self._save(step)
        gh, r = self.env.ports.github, self.record
        if gh is not None and r.issue is not None and not self._autonomous:  # type: ignore[attr-defined]  # nobody is asked in an autonomous umbrella
            body = (
                f"{STEP_TIME_MARKER}\n### {step.node_name} is close to its time limit\n\n{ask.reason}.\n\nIt keeps working until "
                f"{stopped_step.duration_text(left)} from now. Give it more time in mifal, or run "
                f"`mifal issue extend {r.issue.number} --minutes 60`. With no answer the run waits."
            )
            self._spawn_bg(self._time_comment(gh, r.issue.number, body, step))  # type: ignore[attr-defined]

    async def _time_comment(self, gh: Any, number: int, body: str, step: StepRecord) -> None:
        try:
            await asyncio.to_thread(gh.create_comment, number, body)
        except GitHubError as exc:
            self._event("warning", f"Could not post the time note on #{number}: {exc}", step=step.id)

    def _time_given(self, step: StepRecord, watch: TimeWatch, seconds: int) -> None:
        self._granted_s += seconds  # the run's duration limit follows what a person gave
        self._event(
            "step.extended", f"{step.node_name} was given more time: {step_time.limit_text(watch.state)}", step=step.id,
            by="person",
        )
        self._save(step)

    def answer_time(self, choice: str, minutes: int, step_id: str | None = None) -> bool:
        """A person answers a question that is open while the step runs. False when none is open."""
        for sid, watch in self._time_watches.items():
            if step_id in (None, sid) and watch.state.ask is not None:
                watch.answer("stop" if choice == "stop" else "extend", minutes)
                return True
        return False

    def time_question_open(self) -> bool:
        return any(w.state.ask is not None for w in self._time_watches.values())

    # ---- after a call -------------------------------------------------------------------------

    def _time_after(self, step: StepRecord, watch: TimeWatch | None, result: AgentResult) -> AgentResult:
        if watch is None:
            return result
        st = watch.state
        st.used_s += int(watch.elapsed())
        st.cost_usd += result.cost_usd
        st.session_id = result.session_id or st.session_id or watch.session_id
        if watch.stopped is None:
            st.ask = None  # the step ended by itself: the question is moot
        self._time_watches.pop(step.id, None)
        return result

    def _time_failure(self, step: StepRecord, watch: TimeWatch | None) -> RunFailure | None:
        """The pause that follows a stopped call (None: the call ended by itself, or a person said "Stop here")."""
        reason = watch.stopped if watch is not None else None
        if watch is None or reason is None or reason == "stop":
            return None
        st = watch.state
        st.ask = None
        if reason == "update":
            st.resume = "update"
            step.summary = "Paused for a mifal update; it continues after the restart"
            self._event("info", f"{step.node_name} {step.summary}", step=step.id)
            return RunFailure("time_update", step.summary, step.id)
        st.parked, st.resume = reason, None
        step.summary = f"Paused: {PARK_TEXT[reason]}"
        return RunFailure("time_parked", step.summary, step.id)

    async def _time_park(self, step: StepRecord) -> None:
        """The run waits for a person: a "More time" review step in the same run, the work stays in the worktree."""
        r = self.record
        st = r.step_time[step.node_id]
        st.facts = await self._time_facts(step, st)
        ws = self._new_step(Activation(node_id=step.node_id, parents=[step.id]), ("review", "More time", None, None))
        review = StepReview(kind="more_time", source_step=step.id, target=step.node_id)
        self._event(
            "step.time_paused", f"{step.node_name} stopped: {PARK_TEXT.get(st.parked or 'limit')}", step=step.id,
            why=st.parked,
        )
        await self._wait_for_answer(ws, review, time_question_md(step, st, self.record.limits.agent_extensions))  # type: ignore[attr-defined]

    async def _time_facts(self, step: StepRecord, st: StepTime) -> StepTimeFacts:
        trace = self.paths.step_dir(self.record.ticket, self.record.seq, step.id) / "trace.jsonl"

        def work() -> StepTimeFacts:
            last, commands = stopped_step.activity(trace, self.redactor.text)
            files = step_time.git_snapshot(self.worktree).count if self.worktree.exists() else 0
            return StepTimeFacts(
                worked_s=st.used_s, cost_usd=st.cost_usd, files_changed=files, last_line=last, commands=list(commands),
            )

        try:
            return await asyncio.to_thread(work)
        except Exception as exc:  # noqa: BLE001 - the question is shown with less rather than not at all
            log.warning("could not read the facts of the stopped step %s: %s", step.id, exc)
            return StepTimeFacts(worked_s=st.used_s, cost_usd=st.cost_usd)

    # ---- the answer ---------------------------------------------------------------------------

    def _answer_more_time(self, review: StepReview) -> None:
        """A person answered the "More time" review: continue the step with the new limit, or end the run as a timeout does."""
        r = self.record
        orig = next((s for s in r.steps if s.id == review.source_step), None)
        st = r.step_time.get(review.target or "")
        choice, minutes = choice_of(review.answers)
        if orig is None or st is None:
            raise RunFailure("step_error", "The step that waits for more time is gone", review.source_step)
        if choice == "stop":
            orig.status = "failed"
            self._save(orig)
            self._event("limit.hit", f"{orig.node_name}: stopped by a person at its time limit", limit="agent_timeout")
            raise RunFailure("limit:agent_timeout", f"{orig.node_name} was stopped at its time limit", orig.id)
        st.approved_s, st.resume = minutes * 60, "approved"
        st.extra_s += st.approved_s
        self._event(
            "step.extended", f"{orig.node_name} was given {minutes} more minutes by a person", step=orig.id, by="person",
            minutes=minutes,
        )
        r.frontier.append(Activation(node_id=orig.node_id, via_edge=orig.via_edge, parents=list(orig.parents), group=orig.group))
        self._save()

    def _time_update_pause(self, step: StepRecord) -> None:
        """The step stopped for a mifal update: it goes back on the frontier and continues after the restart."""
        self.record.frontier.append(
            Activation(node_id=step.node_id, via_edge=step.via_edge, parents=list(step.parents), group=step.group)
        )
        self._save()


def _hours(seconds: float) -> str:
    return stopped_step.duration_text(seconds)


def time_question_md(step: StepRecord, st: StepTime, max_ext: int) -> str:
    """The question: how long the step worked, what it cost, how many files it changed, what it did last."""
    facts = st.facts or StepTimeFacts(worked_s=st.used_s, cost_usd=st.cost_usd)
    lines = [
        f"## {step.node_name} needs more time",
        "",
        f"It stopped: {PARK_TEXT.get(st.parked or 'limit')}.",
        "",
        f"- Worked: {_hours(facts.worked_s)} (limit {step_time.limit_text(st)}, "
        f"extension {st.extensions} of {max_ext})",
        f"- Cost: ${facts.cost_usd:.2f}",
        f"- Files changed: {facts.files_changed}",
    ]
    if facts.last_line:
        lines.append(f"- Last thing it said: {facts.last_line}")
    if facts.commands:
        lines += ["", "Its longest commands:", *[f"- {c}" for c in facts.commands]]
    lines += [
        "", "Its work is kept in the worktree. Choose: **1 more hour**, **2 more hours** or **Stop here**.",
        "Only a person can give more time.",
    ]
    return "\n".join(lines) + "\n"
