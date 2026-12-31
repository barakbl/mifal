"""The Coder of a lane's ticket builds its steps one by one (#1583, docs/autonomous-umbrella.md).

A lane's ticket has several steps (`lane_units.part_mark`). One long Coder session for all of them would fill its context, so
each step gets a fresh session and one commit, in the same worktree, branch and Coder step of the graph. `RunRecord.lane_steps`
holds what is done (saved before and after every session and commit), `lane/<n>.md` in the run folder the handover text of each.
A session gets its own step's text, the list of all steps, the files the lane owns, the handover of each earlier step and the
lane's `git log`; it never gets the transcript of an earlier session. The reviewers look once, at the whole diff.

This module is the loop and the texts; `RunExecutor._run_agent_body` calls it and `_call_agent` / `_commit_step` do the work."""

from __future__ import annotations

import asyncio
import logging
import re
import shutil
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Awaitable, Callable

from ..schemas.lane_steps import LaneStep
from ..schemas.stubs import Handoff
from ..util import atomic_write, utc_now_iso
from . import integration, lane_waits, never_ask
from .deliver import RunFailure
from .lane_units import LANE_MARK
from .ports import AgentResult
from .where_to_look import _BLOCK_RE, parse_handoff

if TYPE_CHECKING:  # pragma: no cover
    from .brief import BriefContext
    from .executor import RunExecutor
    from ..schemas.runs import StepRecord

log = logging.getLogger(__name__)

LANE_DIR = "lane"
#: the failure reason of a run that pauses for another lane (`executor.HOLD_REASONS["lane"]`)
LANE_WAIT = "lane_wait"
HANDOVER_TOTAL = 16 * 1024  # the handovers in one brief share this
HANDOVER_EACH = 4 * 1024
HANDOVER_FLOOR = 600
LOG_MAX = 30  # the lane's own commits shown to a session
_PART = re.compile(r"^<!--\s*mifal:lane-part\s+(\d+)\s*-->[ \t]*$", re.M)
_HEADING = re.compile(r"^## Step (\d+) of \d+:[ \t]*(.*)$", re.M)
_OWNS = re.compile(r"^## Files this lane owns[ \t]*$", re.M)
Call = Callable[["BriefContext", int], Awaitable[tuple[Any, Any]]]


@dataclass
class Part:
    n: int
    title: str
    text: str  # the step's text, without its heading


def is_lane_body(body: str) -> bool:
    return LANE_MARK in (body or "")


def parse(body: str) -> tuple[list[Part], str]:
    """The steps of a lane's ticket (read by the hidden marks, in order, from 1) and the part of the ticket that names the
    files the lane owns (the text after the last `## Files this lane owns`, empty when there is none). No steps: ([], "")."""
    body = body or ""
    marks = list(_PART.finditer(body))
    owns_at = list(_OWNS.finditer(body))
    owns = body[owns_at[-1].end():].strip() if owns_at else ""
    parts: list[Part] = []
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else (owns_at[-1].start() if owns_at else len(body))
        block = body[m.end():max(end, m.end())].strip("\n")
        head = _HEADING.match(block.lstrip())
        if head is None or int(head.group(1)) != int(m.group(1)) or int(m.group(1)) != len(parts) + 1:
            return [], ""  # not what mifal writes: the ticket runs as one session
        parts.append(Part(len(parts) + 1, head.group(2).strip(), block.lstrip()[head.end():].strip()))
    return parts, owns


def step_body(part: Part, count: int, owns: str) -> str:
    """The ticket of one session: the lane mark (the prompt limit knows it), the step, and the files the lane owns."""
    text = f"{LANE_MARK}\n## Step {part.n} of {count}: {part.title}\n\n{part.text}"
    return text + (f"\n\n## Files this lane owns\n\n{owns}" if owns else "")


# ------------------------------------------------------------------ the saved state


@dataclass
class Lane:
    parts: list[Part]
    owns: str
    steps: list[LaneStep]
    applies: bool  # some step is not done and this is a run that builds them


def handover_path(run_dir: Path, n: int) -> Path:
    return run_dir / LANE_DIR / f"{n}.md"


def read_handover(run_dir: Path, n: int) -> str:
    try:
        return handover_path(run_dir, n).read_text(encoding="utf-8")
    except OSError:
        return ""


def _fresh(ls: LaneStep) -> LaneStep:
    return LaneStep(n=ls.n, title=ls.title)


async def load(ex: "RunExecutor", role: str) -> Lane | None:
    """The lane this run's ticket is, else None (a normal ticket: nothing changes). Merges the steps of the ticket with the saved
    ones: a saved step stays when its number and title match; a done step whose commit is not on the branch any more is
    pending again, and so is every step after it. A lane ticket without readable steps runs as one session, with a warning."""
    r, issue = ex.record, ex._issue  # noqa: SLF001
    body = issue.body if issue is not None else ""
    if not is_lane_body(body) and not r.lane_steps:
        return None
    parts, owns = parse(body)
    if role != "coder":  # the Planner and the reviewers only read the steps
        return Lane(parts, owns, list(r.lane_steps), False) if parts else None
    if not parts:
        if is_lane_body(body) and not r.lane_steps and role == "coder":
            ex._event("warning", "This ticket is a lane, but its steps cannot be read; the Coder builds it in one session")  # noqa: SLF001
        return None
    saved = {s.n: s for s in r.lane_steps}
    steps = [saved[p.n] if p.n in saved and saved[p.n].title == p.title else LaneStep(n=p.n, title=p.title) for p in parts]
    git = ex.env.ports.git
    if role == "coder" and git is not None:
        head = await ex._head_before("coder")  # noqa: SLF001
        broken = False
        ahead: list[tuple[str, str]] = []
        if head is not None and r.base_sha and hasattr(git, "commits_ahead"):
            ahead = await ex._git(git.commits_ahead, r.base_sha, head, ex.worktree)  # noqa: SLF001
        number = r.issue.number if r.issue is not None else 0
        prev_commit: str | None = None
        for ls in steps:
            if broken and ls.status != "pending":
                steps[ls.n - 1] = _fresh(ls)
            elif ls.status == "succeeded" and ls.commit and head is not None:
                if not await ex._git(git.is_ancestor, ls.commit, head, ex.worktree):  # noqa: SLF001
                    # a rebase gives the commit a new SHA but keeps its subject: that is not lost work
                    prefix = f"mifal(#{number}): Step {ls.n} of {len(parts)}:"
                    found = next((sha for sha, subject in ahead if subject.startswith(prefix)), None)
                    if found is None:
                        steps[ls.n - 1], broken = _fresh(ls), True
                    else:
                        ls.commit = found
                        if ls.before is not None and not await ex._git(git.is_ancestor, ls.before, head, ex.worktree):  # noqa: SLF001
                            ls.before = prev_commit or r.base_sha
                if not broken:
                    prev_commit = ls.commit
            elif ls.status != "succeeded" and ls.before and head is not None:
                if not await ex._git(git.is_ancestor, ls.before, head, ex.worktree):  # noqa: SLF001
                    ls.before = None  # a session that started on history that is gone
        for ls in steps:
            if ls.status == "running":
                ls.status = "interrupted"
    waiting = False
    if role == "coder":
        r.lane_steps = steps
        if r.issue is not None and lane_waits.pending(ex.env.engine, r.issue.number) is not None:
            if any(s.status == "succeeded" for s in steps):
                waiting = True  # #1584: paused for another lane: the shared branch is taken in first
            else:
                lane_waits.clear(ex.env.engine, r.issue.number)  # the branch was reset: nothing is left to wait for
    applies = (
        role == "coder" and r.kind == "issue" and r.feedback is None and (waiting or any(s.status != "succeeded" for s in steps))
    )
    return Lane(parts, owns, steps, applies)


def carry(paths: Any, old: Any, new: Any, *, clear_step: bool) -> None:
    """A new run goes on with the lane's steps of an earlier one: the saved state and the handovers. `clear_step` (a run made
    after the Coder step that built them is gone) forgets which Coder step it was."""
    if not old.lane_steps:
        return
    kept = {x.id for x in new.steps}  # a Coder step copied into the new run keeps its lane steps
    new.lane_steps = [
        s.model_copy(deep=True, update={"step": None} if clear_step and s.step not in kept else {}) for s in old.lane_steps
    ]
    src, dst = paths.run_dir(old.ticket, old.seq) / LANE_DIR, paths.run_dir(new.ticket, new.seq) / LANE_DIR
    if src.is_dir():
        shutil.copytree(src, dst, dirs_exist_ok=True)


# ------------------------------------------------------------------ the texts


def short(sha: str | None) -> str:
    return (sha or "")[:7]


def handover_text(run_dir: Path, ls: LaneStep) -> str:
    """The handover of a done step: the Coder's closing words, then its deviations and doubts."""
    text = read_handover(run_dir, ls.n).strip() or ls.summary
    h = ls.handoff
    if h is not None:
        if h.deviations:
            text += "\n\nDeviations:\n" + "\n".join(f"- {d}" for d in h.deviations)
        if h.unsure:
            text += "\n\nNot sure about:\n" + "\n".join(f"- {u}" for u in h.unsure)
    return text.strip()


def budget(texts: list[str]) -> list[str]:
    """The handovers share `HANDOVER_TOTAL`: each at most `HANDOVER_EACH`, at least `HANDOVER_FLOOR`; a cut one says so."""
    if not texts:
        return []
    each = max(HANDOVER_FLOOR, min(HANDOVER_EACH, HANDOVER_TOTAL // len(texts)))
    out = []
    for t in texts:
        raw = t.encode("utf-8")
        out.append(t if len(raw) <= each else raw[:each].decode("utf-8", "ignore").rstrip() + "\n[cut: the rest of this handover is left out]")
    return out


_MARK = {"succeeded": "done", "running": "now", "interrupted": "now", "failed": "failed", "pending": "to do"}


def _state_line(ls: LaneStep, total: int, current: int | None) -> str:
    state = "this session" if ls.n == current else _MARK.get(ls.status, ls.status)
    return f"{ls.n}. [{state}] {ls.title}" + (f" (commit {short(ls.commit)})" if ls.commit else "")


def _handovers(run_dir: Path, steps: list[LaneStep]) -> str:
    done = [s for s in steps if s.status == "succeeded"]
    texts = budget([handover_text(run_dir, s) for s in done])
    return "\n\n".join(f"### Handover of step {s.n}: {s.title}\n\n{t or '(no handover)'}" for s, t in zip(done, texts))


def section(
    steps: list[LaneStep], run_dir: Path, role: str, *, current: int | None = None, owns: str = "",
    commits: list[tuple[str, str]] | None = None,
) -> str:
    """The brief's section `## The steps of this lane`. A Coder session (`current`): all steps with their state, which one is
    its own, the files the lane owns, the handover of each earlier step and the lane's own commits. A fix round: all steps with
    commit and handover. A reviewer: each step with its commit and handover (its text is in the ticket). The Planner: one sentence."""
    if not steps:
        return ""
    total = len(steps)
    head = "## The steps of this lane\n\n"
    if role == "planner":
        return head + (
            f"This ticket is a lane of {total} steps. The Coder builds them in separate sessions, one after the other, "
            "so give the plan one part for each step, in order."
        )
    lines = "\n".join(_state_line(s, total, current) for s in steps)
    if role == "reviewer":
        return head + (
            f"The Coder built this lane in {total} steps, each in a session of its own and with its own commit. Review the whole diff. "
            "The text of each step is under `## Step n of N` in the ticket above.\n\n" + lines + "\n\n" + _handovers(run_dir, steps)
        ).rstrip()
    if current is None:
        return head + (
            f"The lane's {total} steps are built. The ticket above stays whole. This round fixes what the reviewers or the checks found.\n\n"
            + lines + "\n\n" + _handovers(run_dir, steps)
        ).rstrip()
    out = (
        f"This ticket is a lane: its {total} steps are built one after the other, each in a session of its own. You are in step "
        f"{current} of {total}. Build only this step. mifal makes the commit, so do not commit yourself. The ticket above has only "
        "your step; the others are listed here.\n\n" + lines
    )
    if owns:
        out += "\n\n### Files this lane owns\n\n" + owns
    done = _handovers(run_dir, [s for s in steps if s.n < current])
    if done:
        out += "\n\n" + done
    if commits:
        out += "\n\n### The lane so far (`git log`)\n\n" + "\n".join(f"- {short(sha)} {subject}" for sha, subject in commits[:LOG_MAX])
    return out


def merge_handoffs(steps: list[LaneStep]) -> Handoff | None:
    """One handover of the whole round: each deviation and doubt starts with `Step n: `; `deviation_affects` follows the text."""
    dev: list[str] = []
    unsure: list[str] = []
    affects: dict[str, str] = {}
    stubs: list[Any] = []
    changes: list[Any] = []
    asks: list[Any] = []
    for s in steps:
        h = s.handoff
        if h is None:
            continue
        for d in h.deviations:
            text = f"Step {s.n}: {d}"
            dev.append(text)
            if d in h.deviation_affects:
                affects[text] = h.deviation_affects[d]
        unsure += [f"Step {s.n}: {u}" for u in h.unsure]
        stubs += h.stubs
        changes += h.decision_changes
        asks += h.contract_changes
    if not (dev or unsure or stubs or changes or asks):
        return None
    return Handoff(deviations=dev, unsure=unsure, deviation_affects=affects, stubs=stubs, decision_changes=changes, contract_changes=asks)


# ------------------------------------------------------------------ the loop


def _drop_block(text: str) -> str:
    return _BLOCK_RE.sub("", text or "").strip()


async def run_steps(ex: "RunExecutor", step: "StepRecord", lane: Lane, ctx: "BriefContext", call: Call) -> "AgentResult":
    """Build every step that is not done: a fresh session and one commit each. `call(ctx, k)` runs the session (k = how many
    sessions this Coder step has run already). A failure ends the run as a Coder step does; the finished commits stay."""
    r, git = ex.record, ex.env.ports.git
    run_dir = ex.run_dir
    number = r.issue.number if r.issue is not None else 0
    sessions = 0
    last: Any = None
    unfinished = ctx.unfinished_tests
    took_in = False
    if number and lane_waits.pending(ex.env.engine, number) is not None:  # #1584: paused for another lane
        hold = lane_waits.hold_for(ex.env.engine, ex.env.index, number)
        if hold is not None:  # a crash between saving the pause and parking: pause again
            await _park(ex, step, hold)
        sessions, last, took_in = await take_in(ex, step, lane, ctx, call)
        unfinished = bool(last.unfinished_tests) if last is not None else unfinished
    for ls in r.lane_steps:
        if ls.status == "succeeded":
            continue
        if ls.session_done:
            ls.step = step.id  # only the commit is left, but this Coder step is the one that shows it
        if ex.env.update_waiting is not None and ex.env.update_waiting():
            raise RunFailure("time_update", "Paused for a mifal update; it continues after the restart", step.id)
        part = lane.parts[ls.n - 1]
        cost0 = step.cost_usd
        began = utc_now_iso()
        try:
            if not ls.session_done:
                head = await ex._head_before("coder")  # noqa: SLF001
                fresh = ls.started_at is None
                if ls.before is None:
                    ls.before = head
                if fresh:
                    ls.started_at = began
                ls.status, ls.step, ls.finished_at, ls.duration_ms = "running", step.id, None, None
                step.summary = f"Step {ls.n} of {len(r.lane_steps)}: {ls.title}"
                ex._save(step)  # noqa: SLF001
                commits: list[tuple[str, str]] = []
                if git is not None and r.base_sha and hasattr(git, "commits_ahead"):
                    commits = await ex._git(git.commits_ahead, r.base_sha, "HEAD", ex.worktree)  # noqa: SLF001
                c = replace(
                    ctx, issue=ctx.issue.model_copy(update={"body": step_body(part, len(r.lane_steps), lane.owns)}) if ctx.issue is not None else None,
                    lane_section=section(r.lane_steps, run_dir, "coder", current=ls.n, owns=lane.owns, commits=list(reversed(commits))),
                    unfinished_tests=unfinished,
                )
                if sessions:  # a later session of this Coder step: what only the first one was told is not repeated
                    c = replace(c, issue_change="", stopped=None)
                    ex._stopped_before.pop(step.id, None)  # noqa: SLF001
                    c = replace(c, worktree_state=await ex._worktree_state(), branch_stat=await ex._diff_stat())  # noqa: SLF001
                elif fresh and ls.n > 1:
                    c = replace(c, stopped=None)  # what stopped an earlier step is not about this one
                    ex._stopped_before.pop(step.id, None)  # noqa: SLF001
                result, _ = await call(c, sessions)
                sessions += 1
                last = result
                unfinished = bool(result.unfinished_tests)
                text = _drop_block(result.text)
                atomic_write(handover_path(run_dir, ls.n), ex.redactor.text(text))
                ls.handoff = parse_handoff(result.text)
                ls.summary = text.strip().splitlines()[0][:140] if text.strip() else ""
                ls.session_done = True
                ex._save(step)  # noqa: SLF001  - before the commit: a crash repeats only the commit
            if git is not None:
                await ex._require_conflicts_resolved(step)  # noqa: SLF001
            step.handoff = ls.handoff
            first = r.lane_steps[0].before
            await ex._commit_step(  # noqa: SLF001
                step, ex.paths.step_dir(r.ticket, r.seq, step.id), ls.before,
                lane_step=(len(r.lane_steps), ls.n, ls.title), diff_from=r.base_sha or first,
            )
            if ls.before is not None and git is not None:
                head = await ex._head_before("coder")  # noqa: SLF001
                if head is not None and head != ls.before:
                    ls.commit = head
                    if not await ex._git(git.is_ancestor, ls.before, head, ex.worktree):  # noqa: SLF001
                        raise RunFailure("step_error", f"Step {ls.n} moved HEAD to a commit that does not build on it", step.id)
            ls.status = "succeeded"
            ls.finished_at = utc_now_iso()
        except BaseException as exc:
            ls.status = "interrupted" if _pause(exc) else "failed"
            ls.finished_at = utc_now_iso()
            raise
        finally:
            ls.cost_usd += max(step.cost_usd - cost0, 0.0)
            ls.duration_ms = (ls.duration_ms or 0) + _ms(began, utc_now_iso())
            ex._save(step)  # noqa: SLF001
        await ex._reap(step)  # noqa: SLF001
        ex._killed_once.discard((step.id, None))  # noqa: SLF001
        if any(s.status != "succeeded" for s in r.lane_steps):
            r.step_time.pop(step.node_id, None)  # the next session has the Coder's full time limit again
        if ls.commit and ls.before and git is not None and number and lane_waits.applies(ex.env.engine, number):
            changed = await ex._git(git.changed_between, ex.worktree, ls.before, ls.commit)  # noqa: SLF001
            verdict = lane_waits.after_step(ex.env.engine, ex.env.index, number, changed)
            for line in verdict.lines:
                never_ask.log_row(ex.env, number, "lane", line)
            if verdict.hold is not None:
                await _park(ex, step, verdict.hold)
    committed = [s for s in r.lane_steps if s.commit]
    if committed:
        step.commit = committed[-1].commit
    if took_in and git is not None:
        step.commit = await ex._head_before("coder") or step.commit  # noqa: SLF001  - the merge is the newest commit
    step.handoff = merge_handoffs(r.lane_steps)
    parts = [f"## Step {s.n}: {s.title}\n\n{read_handover(run_dir, s.n).strip()}" for s in r.lane_steps]
    text = "\n\n".join(parts)
    return replace(last, text=text) if last is not None else AgentResult(status="ok", text=text)  # None: only commits were left


async def _park(ex: "RunExecutor", step: "StepRecord", hold: Any) -> None:
    """Stop this run for `hold` (#1584): it ends `waiting` with the hold, as a run of a stack does, and `stack.py` resumes it when
    the lane it waits for has merged. The abort cancels this task at its next await; the raise is for a cancel that did not come."""
    ex.pause_with_hold(hold)
    await asyncio.sleep(0)
    raise RunFailure(LANE_WAIT, hold.reason, step.id)


def _taking_in_body(base: str) -> str:
    return (
        f"{LANE_MARK}\n## Taking in the shared branch\n\nAnother lane merged into `{base}`, the shared branch. Merging it into this "
        "lane conflicts. Resolve the conflicts as the task says and build nothing new in this session."
    )


async def take_in(ex: "RunExecutor", step: "StepRecord", lane: Lane, ctx: "BriefContext", call: Call) -> tuple[int, Any, bool]:
    """The lane waited for another lane and it has merged (#1584): merge the shared branch into the worktree, keep the lines both
    sides added, and let one extra Coder session resolve what is left. Returns (sessions run, the last result, took in). A merge
    that a restart found half done is finished, not started again."""
    r, git = ex.record, ex.env.ports.git
    number = r.issue.number if r.issue is not None else 0
    if git is None:
        lane_waits.clear(ex.env.engine, number)
        return 0, None, False
    base = integration.target_base(ex.env.engine, number) or r.base_branch or ""
    partners = (lane_waits.pending(ex.env.engine, number) or {}).get("on", [])
    kept: list[str] = []
    async with ex.env.git("taking in the shared branch"):
        await ex._git(git.fetch, base)  # noqa: SLF001
        main_sha = await ex._git(git.rev_parse, f"origin/{base}", ex.worktree)  # noqa: SLF001
        if await ex._git(git.merging, ex.worktree):  # noqa: SLF001
            conflicted = await ex._git(git.unmerged_files, ex.worktree)  # noqa: SLF001
        else:
            conflicted, kept = await ex._merge_main(git, base)  # noqa: SLF001
        behind = await ex._git(git.behind_commits, f"origin/{base}", "HEAD", ex.worktree) if conflicted else []  # noqa: SLF001
    sessions, last = 0, None
    if conflicted:
        ex._event("info", f"Merging {base} into the lane conflicts in {len(conflicted)} file(s): the Coder resolves them", step=step.id)  # noqa: SLF001
        task = ex._merge_main_task(base, behind, conflicted, [], kept)  # noqa: SLF001
        steps = "\n".join(_state_line(ls, len(r.lane_steps), None) for ls in r.lane_steps)
        c = replace(
            ctx, issue=ctx.issue.model_copy(update={"body": _taking_in_body(base)}) if ctx.issue is not None else None,
            lane_section="## The steps of this lane\n\nThis session only resolves the merge; the steps that are to do follow in sessions of their own.\n\n"
            + steps + (f"\n\n### Files this lane owns\n\n{lane.owns}" if lane.owns else ""),
            issue_change=task, stopped=None,
        )
        last, _ = await call(c, 0)
        sessions = 1
        await ex._require_conflicts_resolved(step)  # noqa: SLF001
        await ex.contract_before_commit()  # #1527: the session that resolves the merge cannot change the contract files either
        await ex._git(git.commit_all, ex.worktree, f"mifal(#{number}): Merge {base} into the lane")  # noqa: SLF001
    r.base_sha = main_sha  # the diff of the run starts at the new base: the other lane's change is not this lane's
    ex._diff_snap = None  # noqa: SLF001
    problem = await ex._ensure_setup()  # noqa: SLF001
    if problem is not None:
        ex._event("warning", f"The worktree setup after taking in {base} failed: {problem[0]}", step=step.id)  # noqa: SLF001
    lane_waits.clear(ex.env.engine, number)
    names = ", ".join(f"#{p}" for p in partners)
    never_ask.log_row(ex.env, number, "lane", f"#{number}: lane {names} is merged; #{number} takes in the shared branch and goes on")
    ex._event("info", f"Took in {base} ({main_sha[:7]}): lane {names} is merged", step=step.id)  # noqa: SLF001
    ex._save(step)  # noqa: SLF001
    return sessions, last, True


def _pause(exc: BaseException) -> bool:
    return isinstance(exc, asyncio.CancelledError) or (
        isinstance(exc, RunFailure) and exc.reason in ("usage_limit", "web_parked", "time_parked", "time_update")
    )


def _ms(a: str | None, b: str) -> int:
    try:
        return max(int((datetime.fromisoformat(b) - datetime.fromisoformat(a or b)).total_seconds() * 1000), 0)
    except ValueError:
        return 0
