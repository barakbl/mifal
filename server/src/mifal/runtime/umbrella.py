"""Umbrellas (docs/workflows.md, "Umbrellas"): an issue with sub-issues, or a mifal checklist umbrella.

An umbrella runs no workflow. "Ready" on it queues its open sub-tickets, shows it as Tracking and starts its inspector run
(`umbrella_run.py`, #828); sub-ticket closes tick its checklist; once every sub-ticket is closed it closes with a summary
comment, which also ends the inspector run. Behind the toggle `mifal-167-umbrellas`
(`RuntimeSettings.umbrellas`). The Syncer calls `sync_pass`; the engine calls `start` for an umbrella moved to Ready.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import TYPE_CHECKING, Callable

from sqlmodel import Session, col, select

from .. import design_acceptance
from ..db import FollowUp, IssueRow, RunRow, SettingRow
from ..schemas import MoveIssueRequest
from ..workflows import claim_label
from .labels import NO_STACK
from .ports import GhSubIssue, GitHub
from . import inspector, integration, lane_units
from . import stubs as stubs_mod
from .status_comment import UMBRELLA_MARKER, UMBRELLA_SUMMARY_MARKER

if TYPE_CHECKING:
    from .engine import Runtime

log = logging.getLogger("mifal.runtime")

#: a checklist line of an umbrella body: `- [ ] #12 title` / `- [x] #12`
_CHECK_RE = re.compile(r"^(?P<lead>[ \t]*[-*][ \t]+\[)(?P<box>[ xX])(?P<tail>\][ \t]*#(?P<n>\d+)\b)", re.M)
#: ticking retries this many times with a short pause (concurrent edits of the body race)
TICK_ATTEMPTS = 3
TICK_PAUSE_S = 0.5
MAX_SUMMARY_FOLLOW_UPS = 10


def is_checklist_umbrella(body: str) -> bool:
    return UMBRELLA_MARKER in (body or "")


def checklist_numbers(body: str) -> list[int]:
    """The issue numbers of the body's checklist lines, in order."""
    return [int(m.group("n")) for m in _CHECK_RE.finditer(body or "")]


def tick_body(body: str, done: set[int]) -> str:
    """The body with the boxes of the issues in `done` ticked (`- [x] #n`); other lines are untouched."""

    def repl(m: re.Match[str]) -> str:
        if int(m.group("n")) in done and m.group("box") == " ":
            return f"{m.group('lead')}x{m.group('tail')}"
        return m.group(0)

    return _CHECK_RE.sub(repl, body or "")


def is_umbrella_issue(rt: Runtime, number: int) -> bool:
    """The cached row is an umbrella and the toggle is on."""
    from ..settings import load_settings

    if not load_settings(rt.project).umbrellas:
        return False
    with Session(rt.engine) as s:
        row = s.get(IssueRow, number)
        return bool(row and row.umbrella)


# ------------------------------------------------------------------ Ready on an umbrella


class Started(list):
    """The queued sub-ticket numbers, with what the owner needs to read back: how many sub-tickets are open, and the
    ones that could not be queued."""

    open_total: int = 0
    failed: list[int]
    waiting: list[int]

    def __init__(self, queued: list[int] = (), open_total: int = 0, failed: list[int] = (), waiting: list[int] = ()) -> None:  # type: ignore[assignment]
        super().__init__(queued)
        self.open_total, self.failed, self.waiting = open_total, list(failed), list(waiting)

    def notice(self) -> str:
        """One line for the person who pressed Ready: "Queued 3 of 5 sub-tickets", and why the rest are not."""
        total, queued = self.open_total, len(self)
        if total == 0:
            return "Tracking: this umbrella has no open sub-tickets to queue"
        text = f"Queued {queued} of {total} sub-ticket{'s' if total != 1 else ''}"
        if queued == 0 and not self.failed and not self.waiting:
            text += " (the rest are running, done or claimed by another workflow)"
        if self.failed:
            text += f". Could not queue {', '.join(f'#{n}' for n in self.failed)}"
        if self.waiting:
            text += f". Waiting for your OK: {', '.join(f'#{n}' for n in self.waiting)}"
        return text


async def start(rt: Runtime, gh: GitHub, number: int, workflow_id: str, trigger: str, *, automatic: bool = False) -> Started:
    """"Ready" on an umbrella: claim it, drop the trigger label, mark it Tracking, and queue its open sub-tickets in
    sub-issue order (skipping the running, done and other workflows' ones). Returns the queued numbers. The umbrella
    itself gets only the inspector run (`umbrella_run.py`)."""
    await asyncio.to_thread(gh.add_labels, number, [claim_label(workflow_id)])
    await asyncio.to_thread(gh.remove_labels, number, [trigger])
    with Session(rt.engine) as s:
        row = s.get(IssueRow, number) or IssueRow(number=number)
        row.workflow_id = workflow_id
        row.needs_workflow = False
        row.tracking = True
        row.ready_since = None
        row.queue_pos = None
        labels = [x for x in json.loads(row.labels_json) if x != trigger]
        if claim_label(workflow_id) not in labels:
            labels.append(claim_label(workflow_id))
        row.labels_json = json.dumps(labels)
        s.add(row)
        s.commit()
    subs = await asyncio.to_thread(gh.list_sub_issues, number)
    queued: list[int] = []
    failed: list[int] = []
    waiting: list[int] = []
    open_total = sum(1 for sub in subs if sub.state == "open")
    for sub in subs:
        if sub.state != "open" or not _queueable(rt, sub.number, workflow_id):
            continue
        try:
            if automatic and not await rt.auto_author_ok(await asyncio.to_thread(gh.get_issue, sub.number)):
                waiting.append(sub.number)  # another author's text: it waits for the owner's OK, the others go on
                continue
            await rt.move_issue(sub.number, MoveIssueRequest(to="ready", workflow=workflow_id), automatic=automatic)
            queued.append(sub.number)
        except Exception as exc:  # noqa: BLE001 - one sub-ticket must not stop the others
            failed.append(sub.number)
            log.warning("could not queue #%s of umbrella #%s: %s", sub.number, number, exc)
    await _start_inspector(rt, number, workflow_id, [sub.number for sub in subs])
    return Started(queued, open_total, failed, waiting)


async def _start_inspector(rt: Runtime, number: int, workflow_id: str, subs: list[int]) -> None:
    """The umbrella's own run, the flight inspector (#828). Not for the safety net (it has its own parked run); a
    failure here never stops the sub-tickets."""
    from . import net_intake

    try:
        meta, _ = rt.load_active(workflow_id)
        if meta.type == net_intake.NET_WORKFLOW_TYPE:
            return
        rt.create_umbrella_run(number, workflow_id, subs)
    except Exception:  # noqa: BLE001 - the inspector is on top of Ready
        log.warning("could not start the inspector run of umbrella #%s", number, exc_info=True)


def _queueable(rt: Runtime, number: int, workflow_id: str) -> bool:
    from .states import is_active

    with Session(rt.engine) as s:
        row = s.get(IssueRow, number)
    if row is not None and row.workflow_id not in (None, workflow_id):
        return False  # claimed by another workflow
    try:
        latest = rt.index.latest_for_issue(number)
    except IndexError:
        latest = None
    if latest is not None and (is_active(latest.status) or latest.status == "succeeded"):
        return False
    return lane_units.step_in(rt.engine, number) is None  # #1582: a step of a lane is built by the lane's ticket


# ------------------------------------------------------------------ sync pass


async def sync_pass(rt: Runtime, gh: GitHub, issues: list, may_touch: Callable[[int], bool]) -> None:
    """Detect umbrellas and parents, tick checklists, close finished umbrellas. Never fails the sync."""
    from ..settings import load_settings

    if not load_settings(rt.project).umbrellas:
        return
    try:
        children = await _detect(rt, gh, issues, may_touch)
        inspector.watch(rt)
        if integration.integrated_umbrellas(rt.engine):  # run as one: the branch, the final PR, the closing (own task)
            rt._spawn_side_job(integration.advance_all(rt))  # noqa: SLF001
        for issue in issues:
            if issue.number in children and may_touch(issue.number):
                subs = children[issue.number]
                await _tick(gh, issue, subs)
                await _stubs_block(rt, gh, issue, subs)
                await _maybe_close(rt, gh, issue, subs)
    except Exception:  # noqa: BLE001 - umbrellas are bookkeeping on top of the sync
        log.warning("umbrella pass failed", exc_info=True)


async def _detect(rt: Runtime, gh: GitHub, issues: list, may_touch: Callable[[int], bool]) -> dict[int, list[GhSubIssue]]:
    """Store `umbrella`, `parent`, `no_stack` and the sub-ticket counts per open issue; returns each umbrella's
    sub-issues. A checklist umbrella without sub-issue links gets them once (best effort, retried next pass)."""
    children: dict[int, list[GhSubIssue]] = {}
    for issue in issues:
        if not may_touch(issue.number):
            continue
        marked = is_checklist_umbrella(issue.body)
        if issue.sub_issues_total <= 0 and not marked:
            continue
        try:
            subs = await asyncio.to_thread(gh.list_sub_issues, issue.number) if issue.sub_issues_total > 0 else []
            if not subs and issue.sub_issues_total <= 0 and marked:
                linked = False
                for n in dict.fromkeys(checklist_numbers(issue.body)):
                    try:
                        await asyncio.to_thread(gh.add_sub_issue, issue.number, n)
                        linked = True
                    except Exception as exc:  # noqa: BLE001 - retried on the next pass
                        log.warning("could not link #%s under umbrella #%s: %s", n, issue.number, exc)
                if linked:
                    subs = await asyncio.to_thread(gh.list_sub_issues, issue.number)
        except Exception as exc:  # noqa: BLE001 - keep the last known state
            log.warning("could not read the sub-issues of #%s: %s", issue.number, exc)
            continue
        children[issue.number] = subs
    parent_of = {sub.number: u for u, subs in children.items() for sub in subs}
    # an umbrella whose sub-issues were not read in this pass (a failed read, or one that is not ours to touch) says nothing about
    # its tickets: they keep their parent (#1563); a good read without the ticket still clears it
    unread = {i.number for i in issues if i.number not in children and (i.sub_issues_total > 0 or is_checklist_umbrella(i.body))}
    with Session(rt.engine) as s:
        for issue in issues:
            row = s.get(IssueRow, issue.number)
            if row is None or not may_touch(issue.number):
                continue
            row.umbrella = issue.sub_issues_total > 0 or is_checklist_umbrella(issue.body)
            found = parent_of.get(issue.number)
            row.parent = found if found is not None or row.parent not in unread else row.parent
            row.no_stack = NO_STACK in issue.labels
            subs = children.get(issue.number)
            if subs is not None:
                row.sub_total = len(subs)
                row.sub_done = sum(1 for x in subs if x.state == "closed")
            s.add(row)
        s.commit()
    return children


async def _tick(gh: GitHub, umbrella, subs: list[GhSubIssue]) -> None:
    done = {s.number for s in subs if s.state == "closed" and s.state_reason != "not_planned"}
    if not done or tick_body(umbrella.body, done) == umbrella.body:
        return
    title, body = umbrella.title, umbrella.body
    for attempt in range(TICK_ATTEMPTS):
        try:
            if attempt:  # a concurrent edit may have changed the body: tick the fresh one
                await asyncio.sleep(TICK_PAUSE_S * attempt)
                fresh = await asyncio.to_thread(gh.get_issue, umbrella.number)
                title, body = fresh.title, fresh.body
            new = tick_body(body, done)
            if new == body:
                return
            await asyncio.to_thread(gh.update_issue, umbrella.number, title, new)
            return
        except Exception as exc:  # noqa: BLE001 - retried, then left for the next pass
            log.info("could not tick the checklist of #%s (attempt %d): %s", umbrella.number, attempt + 1, exc)


def _signature(subs: list[GhSubIssue]) -> str:
    return json.dumps(sorted((s.number, s.state_reason or "completed") for s in subs))


def _closed_key(number: int) -> str:
    return f"umbrella_closed:{number}"


async def _stubs_block(rt: Runtime, gh: GitHub, umbrella, subs: list[GhSubIssue]) -> None:
    """Keep the `## Open stubs` block of the umbrella body equal to the open stubs of its sub-tickets (issue #532)."""
    block = stubs_mod.render_block(stubs_mod.open_for_tickets(rt.engine, {str(s.number) for s in subs}))
    title, body = umbrella.title, umbrella.body
    for attempt in range(TICK_ATTEMPTS):
        try:
            if attempt:  # a concurrent edit may have changed the body: edit the fresh one
                await asyncio.sleep(TICK_PAUSE_S * attempt)
                fresh = await asyncio.to_thread(gh.get_issue, umbrella.number)
                title, body = fresh.title, fresh.body
            new = stubs_mod.replace_block(body, block)
            if new == body:
                return
            await asyncio.to_thread(gh.update_issue, umbrella.number, title, new)
            umbrella.body = new
            return
        except Exception as exc:  # noqa: BLE001 - retried, then left for the next pass
            log.info("could not update the open stubs of #%s (attempt %d): %s", umbrella.number, attempt + 1, exc)


async def _maybe_close(rt: Runtime, gh: GitHub, umbrella, subs: list[GhSubIssue]) -> None:
    if not subs or any(s.state != "closed" for s in subs):
        return
    if integration.holds_close(rt.engine, umbrella.number):
        return  # run as one: the umbrella closes after its final PR merged and the sub-tickets closed
    if stubs_mod.open_for_tickets(rt.engine, {str(s.number) for s in subs}):
        return  # a stand-in still waits on another ticket: the umbrella stays open (issue #532)
    sig = _signature(subs)
    with Session(rt.engine) as s:
        stored = s.get(SettingRow, _closed_key(umbrella.number))
        if stored is not None and json.loads(stored.value_json) == sig:
            return  # closed by mifal once and reopened: it stays open until a sub-ticket changes
    if not await design_acceptance.decide(rt, gh, umbrella, subs):
        return  # a design umbrella: its result is checked against the design first (issue #533)
    detail = await asyncio.to_thread(gh.get_issue, umbrella.number)
    if not any(UMBRELLA_SUMMARY_MARKER in c.body for c in detail.comments):
        body = build_summary(rt, gh, umbrella.number, subs)
        await asyncio.to_thread(gh.create_comment, umbrella.number, body)
    await asyncio.to_thread(gh.close_issue, umbrella.number, None, "completed")
    with Session(rt.engine) as s:
        s.merge(SettingRow(key=_closed_key(umbrella.number), value_json=json.dumps(sig)))
        row = s.get(IssueRow, umbrella.number)
        if row is not None:
            row.tracking = False
            row.state = "closed"  # now, not at the next sync: the card must not fall back to Backlog
            s.add(row)
        s.commit()
    rt.bus.board()
    await rt.finish_umbrella_run(umbrella.number)


def build_summary(rt: Runtime, gh: GitHub, number: int, subs: list[GhSubIssue]) -> str:
    """The closing comment: each sub-ticket with its PR and state, the cost and tokens of their runs, the open
    follow-ups and a link to the Follow-ups page."""
    tickets = {str(s.number) for s in subs}
    with Session(rt.engine) as s:
        runs = list(s.exec(select(RunRow).where(col(RunRow.ticket).in_(tickets))).all())
        follow_ups = list(
            s.exec(select(FollowUp).where(col(FollowUp.run_ticket).in_(tickets), FollowUp.status == "pending")).all()
        )
    lines = [UMBRELLA_SUMMARY_MARKER, f"### Umbrella #{number} is done", "", "| Sub-ticket | Pull request | State |", "|---|---|---|"]
    for sub in subs:
        mine = sorted((r for r in runs if r.ticket == str(sub.number) and r.pr_url), key=lambda r: r.seq)
        pr = mine[-1] if mine else None
        title = (sub.title or "").replace("|", "\\|")
        link = f"[#{pr.pr_number}]({pr.pr_url})" if pr is not None and pr.pr_number else (pr.pr_url if pr else "none")
        if sub.state_reason == "not_planned":
            state = "closed, not planned"
        elif pr is not None and pr.pr_state == "merged":
            state = "merged"
        else:
            state = "closed"
        lines.append(f"| #{sub.number} {title} | {link} | {state} |")
    cost = sum(r.cost_usd for r in runs)
    t_in = sum(r.tokens_input for r in runs)
    t_out = sum(r.tokens_output for r in runs)
    t_cache = sum(r.tokens_cache_read + r.tokens_cache_write for r in runs)
    accepted = design_acceptance.state(rt, number) or {}
    if accepted.get("status") == design_acceptance.ACCEPTED:
        lines += ["", f"**Design acceptance:** accepted as it is. Reason: {accepted.get('reason', '')}"]
    elif accepted.get("status") == design_acceptance.PASSED:
        lines += ["", f"**Design acceptance:** passed (screenshots: `{accepted.get('screenshots', '')}`)."]
    final = integration.state(rt.engine, number)
    if final.get("final_pr"):
        lines += ["", f"**Run as one:** the sub-tickets merged into `{final.get('branch')}`, then one PR to the base branch: "
                      f"[#{final['final_pr']}]({final.get('final_url', '')})."]
    lines += [
        "",
        f"**Cost:** ${cost:.2f} across {len(runs)} run(s). **Tokens:** {t_in:,} in, {t_out:,} out, {t_cache:,} cache.",
        "",
    ]
    if follow_ups:
        lines.append(f"**Open follow-ups ({len(follow_ups)}):**")
        lines += [f"- #{f.run_ticket}: {f.summary}" for f in follow_ups[:MAX_SUMMARY_FOLLOW_UPS]]
        if len(follow_ups) > MAX_SUMMARY_FOLLOW_UPS:
            lines.append(f"- … and {len(follow_ups) - MAX_SUMMARY_FOLLOW_UPS} more")
        lines.append("\nOpen Follow-ups in mifal to see them.")
    else:
        lines.append("No open follow-ups (see Follow-ups in mifal).")
    return "\n".join(lines) + "\n"
