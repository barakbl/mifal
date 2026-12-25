"""The live status comment on the issue (docs/phase2.md §4): rendering and debounced updates."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable

from ..schemas import RunRecord, StepRecord
from .coder_tip import coder_tip_line, planner_boost_line
from .ports import GitHub
from .run_story import build_story, story_markdown

log = logging.getLogger("mifal.runtime")

EventSink = Callable[..., None]  # (type, message, **data)


def marker(ticket: str, seq: int) -> str:
    return f"<!-- mifal:run {ticket}/{seq} -->"


def fmt_duration(ms: int | None) -> str:
    if ms is None:
        return "–"
    s = max(0, round(ms / 1000))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    if h:
        return f"{h}h{m:02d}m"
    if m:
        return f"{m}m{sec:02d}s"
    return f"{sec}s"


_BASE_IDS_SHOWN = 5


def _base_note(step: StepRecord, base_branch: str | None) -> str:
    """` · N already failing on main (abc1234): a, b, +M more` for a check that has tests the base already fails."""
    ids = step.base_failed_tests
    if step.node_type != "check" or not ids or step.baseline is None:
        return ""
    shown = ", ".join(f"`{t}`" for t in ids[:_BASE_IDS_SHOWN])
    more = f", +{len(ids) - _BASE_IDS_SHOWN} more" if len(ids) > _BASE_IDS_SHOWN else ""
    return f" · {len(ids)} already failing on {base_branch or 'the base'} (`{step.baseline.base_sha[:7]}`): {shown}{more}"


def _time_note(record: RunRecord, step: StepRecord) -> str:
    """` · 2 h + 1 h, extension 1 of 2` for a running step that got more time (#1405): the note to the owner."""
    from .step_time import limit_text

    st = next((t for t in record.step_time.values() if t.step_id == step.id), None)
    if st is None or not st.extra_s or step.status != "running":
        return ""
    return f" · {limit_text(st)}, extension {st.extensions} of {record.limits.agent_extensions}"


def _step_line(step: StepRecord, base_branch: str | None = None, time_note: str = "") -> str:
    name = step.node_name + (f" (try {step.attempt})" if step.attempt > 1 else "")
    dur = fmt_duration(step.duration_ms)
    swarm = f" ({len(step.agents)} agents)" if step.node_type == "research" and step.agents else ""
    if step.status == "waiting":
        return f"- [ ] ⏸ **{name}** · Waiting for your answer"
    if step.status == "running":
        return f"- [ ] **{name}**{swarm} · running…{time_note}"
    if step.status == "succeeded":
        return (f"- [x] {name}{swarm} · {dur}" + (f" · {step.summary}" if step.summary and step.node_type == "check" else "")
                + _base_note(step, base_branch))
    if step.status == "failed":
        why = step.error.message if step.error else step.summary
        return f"- [ ] ✕ {name} · {dur}" + (f" · {why}" if why else "") + _base_note(step, base_branch)
    if step.status == "skipped" and step.approved_round is not None:
        return f"- [x] {name} · Approved in round {step.approved_round} (not re-run)"
    if step.status == "skipped":
        return f"- [x] {name} · skipped" + (f" · {step.summary}" if step.summary else "")
    return f"- [ ] {name} · {step.status}"


def render(record: RunRecord) -> str:
    lines = [marker(record.ticket, record.seq), f"### 🏭 mifal run {record.seq} · {record.status}", ""]
    story = story_markdown(build_story(record))  # the same story as the run page, from the record alone
    if story:
        lines += [story, ""]
    for warning in record.warnings:
        lines += [f"> ⚠️ {warning}", ""]
    lines += [_step_line(s, record.base_branch, _time_note(record, s)) for s in sorted(record.steps, key=lambda s: s.index) if s.node_type != "start"]
    if record.risk:
        note = f": {record.risk.note.strip()}" if record.risk.note.strip() else ""
        lines += ["", f"**Risk:** {record.risk.level.capitalize()}{note}"]
    boost = planner_boost_line(record)
    if boost:
        lines += ["", f"**Planner:** {boost}"]
    tip = coder_tip_line(record)
    if tip:
        lines += ["", f"**Coder tip:** {tip}"]
    totals = [f"${record.cost_usd:.2f}"]
    if record.duration_ms is not None:
        totals.insert(0, fmt_duration(record.duration_ms))
    lines += ["", "**Total:** " + " · ".join(totals)]
    if record.pr:
        lines.append(f"**Pull request:** {record.pr.url or '#' + str(record.pr.number)}")
    if record.error:
        lines.append(f"**Error:** `{record.error.reason}` — {record.error.message}")
    return "\n".join(lines) + "\n"


class StatusComment:
    """Creates the comment once and edits it at most every `debounce_s`; `flush` always writes immediately.

    GitHub failures never propagate: they are reported through `on_event` as `error` events.
    """

    def __init__(
        self, github: GitHub, number: int, record_ref: Callable[[], RunRecord], on_event: EventSink,
        debounce_s: float = 5.0, comment_id: int | None = None,
    ) -> None:
        self._gh = github
        self._number = number
        self._record = record_ref
        self._emit = on_event
        self._debounce_s = debounce_s
        self.comment_id = comment_id
        self._last = 0.0
        self._timer: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()

    async def create(self) -> int | None:
        record = self._record()
        try:
            self.comment_id = await asyncio.to_thread(self._gh.create_comment, self._number, render(record))
        except Exception as exc:
            log.warning("status comment create failed: %s", exc)
            self._emit("error", f"Could not create the status comment: {exc}")
            return None
        self._last = time.monotonic()
        self._emit("comment.created", f"Created status comment on #{self._number}", comment_id=self.comment_id)
        return self.comment_id

    async def update(self) -> None:
        """Debounced update; call after every transition."""
        if self.comment_id is None:
            return
        wait = self._debounce_s - (time.monotonic() - self._last)
        if wait <= 0:
            await self.flush()
        elif self._timer is None or self._timer.done():
            self._timer = asyncio.create_task(self._later(wait))

    async def _later(self, delay: float) -> None:
        await asyncio.sleep(delay)
        await self.flush()

    async def flush(self) -> None:
        if self.comment_id is None:
            return
        current = asyncio.current_task()
        if self._timer is not None and self._timer is not current:
            self._timer.cancel()
        async with self._lock:
            body = render(self._record())
            try:
                await asyncio.to_thread(self._gh.update_comment, self.comment_id, body)
            except Exception as exc:
                log.warning("status comment update failed: %s", exc)
                self._emit("error", f"Could not update the status comment: {exc}")
            else:
                self._last = time.monotonic()
                self._emit("comment.updated", "Updated status comment")

    def close(self) -> None:
        if self._timer is not None:
            self._timer.cancel()


# ---- phase 5 (docs/research-review.md §5) ------------------------------------


def review_marker(ticket: str, seq: int, step_id: str) -> str:
    return f"<!-- mifal:review {ticket}/{seq}/{step_id} -->"


def review_comment_url(issue_url: str | None, comment_id: int | None) -> str | None:
    """The GitHub link of a review comment (`<issue url>#issuecomment-<id>`), None when either is unknown."""
    if not issue_url or comment_id is None:
        return None
    return f"{issue_url}#issuecomment-{comment_id}"


#: first line of an umbrella issue's body written by mifal (the checklist of its tasks)
UMBRELLA_MARKER = "<!-- mifal:umbrella -->"
INSPECTOR_MARKER = "<!-- mifal:inspector -->"  # a note from the umbrella inspector on a sub-ticket (#828)
#: the comment mifal posts when it closes an umbrella whose sub-tickets are all closed
UMBRELLA_SUMMARY_MARKER = "<!-- mifal:umbrella-summary -->"
UMBRELLA_FINAL_MARKER = "<!-- mifal:umbrella-final -->"
STEP_TIME_MARKER = "<!-- mifal:step-time -->"  # the note about a step near its time limit (#1405)


def is_mifal_comment(body: str) -> bool:
    """True for comments mifal wrote (status comments, review questions, PR replies): never an answer."""
    return "<!-- mifal:" in body


_REVIEW_HEADINGS = {
    "questions": "mifal needs your input",
    "verify": "mifal could not find anything to change — please verify the task",
    "approval": "mifal is waiting for your review",
    "environment": "mifal hit an environment problem and needs your help",
    "ticket_changed": "the ticket changed while it ran",
    "text_changed": "the text of the ticket changed after the owner's OK",
    "overlap": "another ticket already does part of this one",
    "not_done": "it looks like nothing was fixed",
    "screenshots": "the design screenshots could not be taken",
    "no_change": "the Coder changed nothing for the review findings",
    "studio": "mifal is designing this feature in the studio",
    "net": "mifal is building the safety net",
    "web_access": "an agent asks to read a web host",
    "more_time": "a step used its time and needs a decision",
}


#: #1405: a reply on GitHub never gives a step more time; only a person in mifal does
_REVIEW_FOOTERS = {
    "more_time": "Give it more time in mifal, or run `mifal issue extend <number> --minutes 60`. "
                 "A reply on GitHub does not give it time.",
    "text_changed": "Only the owner decides this, in mifal. A reply on GitHub does not count.",
}


def render_review_comment(record: RunRecord, step: StepRecord, content_md: str) -> str:
    """The issue comment that asks: marker, questions (numbered) or the report (`content_md`), and how to answer."""
    kind = step.review.kind if step.review else "approval"
    heading = _REVIEW_HEADINGS[kind]
    if kind == "not_done" and step.review is not None and not step.review.nothing_fixed:
        heading = "some of the ask may be missing"  # #740: only signals 3-4 say nothing was fixed
    return "\n".join([
        review_marker(record.ticket, record.seq, step.id),
        f"### {heading}",
        "",
        content_md.strip(),
        "",
        _REVIEW_FOOTERS.get(kind, "Reply to this comment on GitHub, or answer in mifal. Replying continues the run."),
    ]) + "\n"
