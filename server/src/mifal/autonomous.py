"""The autonomous umbrella (docs/autonomous-umbrella.md): "Run as one" with a flag.

The flag (`autonomous`, `limit_usd`, `contract_ticket`) lives in the stored state of the umbrella (`umbrella_mode:<n>`,
`runtime/integration.py`); the mode stays `integrated`. This module holds the three checks before a start, the start
itself, and the log of the automatic decisions (events of the umbrella's own run, type `umbrella.log`).

The start is a list of steps that each look at what exists first (a settings row `autonomous_start:<key>`, and a hidden
marker in the issues it creates), so repeating it after a crash goes on where it stopped and creates nothing twice."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from dataclasses import dataclass, field
from typing import Any

from fastapi import HTTPException
from sqlmodel import Session

from . import base_health, premortem, ticket_ok
from .db import IssueRow, SettingRow
from .profile import load_profile
from .runtime import ci_triggers, inspector, integration, origin
from .runtime.ports import GitError, GitHubError
from .runtime.runindex import append_event
from .runtime.states import is_active
from .runtime.status_comment import UMBRELLA_MARKER
from .runtime.sync import pick_default_workflow, seed_issue
from .settings import load_settings
from .schemas import (
    MAX_NEW_ISSUE_TITLE, AutonomousStart, AutonomousStartRequest, MoveIssueRequest, StartCheck, StartChecks, TicketText, UmbrellaEstimate,
    UmbrellaLog, UmbrellaLogEntry,
)

log = logging.getLogger("mifal.runtime")

TOGGLE = "mifal-1522-autonomous-umbrella"
KEY_PREFIX = "autonomous_start:"
KINDS = ("start", "decided", "set_aside", "contract", "estimate", "gate", "limit", "lane")


class StartError(Exception):
    """A start that is refused or unfinished: the HTTP status, the `error: ... next: ...` text, a reason and more fields."""

    def __init__(self, status: int, detail: str, reason: str, **extra: Any) -> None:
        super().__init__(detail)
        self.status, self.detail, self.reason, self.extra = status, detail, reason, extra


def unfinished(why: str) -> StartError:
    return StartError(502, f"error: {why}. next: start again with the same goal and tickets", "start_unfinished")


# ------------------------------------------------------------------ the log


def log_event(rt: Any, umbrella: int, kind: str, text: str, *, ticket: int | None = None, usd: float | None = None) -> str:
    """The one writer of the umbrella's log: an `umbrella.log` event in the umbrella's inspector run. Raises `LookupError`
    when the umbrella has no such run yet."""
    if kind not in KINDS:
        raise ValueError(f"unknown log kind {kind!r}")
    run = inspector.run_of(rt, umbrella)
    if run is None:
        raise LookupError(f"umbrella #{umbrella} has no run to log to")
    return append_event(rt.paths, run.ticket, run.seq, "umbrella.log", text, kind=kind, for_ticket=ticket, usd=usd)


def read_log(rt: Any, umbrella: int) -> list[UmbrellaLogEntry]:
    """The log of an umbrella, oldest first (all its inspector runs)."""
    entries: list[UmbrellaLogEntry] = []
    for summary in sorted((s for s in rt.index.list(ticket=str(umbrella), limit=200) if s.kind == "umbrella"), key=lambda s: s.seq):
        try:
            lines = rt.paths.events(summary.ticket, summary.seq).read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if not isinstance(ev, dict) or ev.get("type") != "umbrella.log":
                continue
            data = ev.get("data") if isinstance(ev.get("data"), dict) else {}
            if data.get("kind") not in KINDS:
                continue
            entries.append(UmbrellaLogEntry(
                id=ev.get("id"), at=str(ev.get("ts") or ""), kind=data["kind"], text=str(ev.get("message") or ""),
                ticket=data.get("for_ticket"), usd=data.get("usd"),
            ))
    return entries


def log_view(rt: Any, umbrella: int) -> UmbrellaLog:
    """What `GET /umbrella/<n>/log` answers: an umbrella that is not autonomous has no flag and no entries."""
    st = integration.state(rt.engine, umbrella)
    if st.get("mode") != integration.INTEGRATED or st.get("autonomous") is not True:
        return UmbrellaLog(autonomous=False)
    from .runtime import umbrella_money  # late: it imports the runtime

    lvl = umbrella_money.level(rt.engine, umbrella)
    estimates = [
        UmbrellaEstimate(ticket=t, usd=umbrella_money.estimate_total(rows), spent_usd=lvl.costs.get(t, 0.0))
        for t, rows in sorted(umbrella_money.estimates_of(rt.engine, umbrella).items())
    ]
    return UmbrellaLog(
        autonomous=True, limit_usd=lvl.limit, spent_usd=lvl.spent, estimates=estimates, entries=read_log(rt, umbrella),
    )


# ------------------------------------------------------------------ the checks


def _cannot_join(rt: Any, gh: Any, number: int, workflow: str) -> str | None:
    """Why `number` can't be a ticket of a new autonomous umbrella, or None."""
    try:
        issue = gh.get_issue(number)
    except GitHubError as exc:
        return f"#{number} could not be read ({str(exc)[:120]})"
    if issue.state != "open":
        return f"#{number} is closed"
    with Session(rt.engine) as s:
        row = s.get(IssueRow, number)
    if issue.sub_issues_total > 0 or (row is not None and row.umbrella):
        return f"#{number} is an umbrella"
    if row is not None and row.parent is not None:
        return f"#{number} belongs to umbrella #{row.parent}"
    if row is not None and row.workflow_id not in (None, workflow):
        return f"#{number} belongs to the board {row.workflow_id}"
    latest = rt.index.latest_for_issue(number)
    if latest is not None and is_active(latest.status):
        return f"#{number} is running"
    if latest is not None and latest.status == "succeeded":
        return f"#{number} is done"
    try:
        pr = gh.find_pr(f"mifal/issue-{number}")
    except GitHubError as exc:
        return f"#{number} could not be checked for a pull request ({str(exc)[:120]})"
    if pr is not None and pr.state == "open":
        return f"#{number} has an open PR: merge or close it first"
    return None


def run_checks(rt: Any, project: Any, tickets: list[int], ok_texts: dict[str, str]) -> list[StartCheck]:
    """The three checks, all of them every time. A check that can't read its facts is not ok, with the error as its reason."""
    gh = rt.ports.github
    return [_check_test_command(project), _check_base(gh, load_settings(project).base_branch or None), _check_authors(rt, gh, tickets, ok_texts)]


def _check_test_command(project: Any) -> StartCheck:
    profile = load_profile(project)
    cmd = profile.commands.get("test") if profile is not None else None
    if cmd is None or not cmd.command.strip():
        return StartCheck(
            id="test_command", ok=False, reason="The repo has no test command in its profile",
            next="open the repo's Profile page and verify the test command, then start again",
        )
    if cmd.status in ("fail", "error"):
        return StartCheck(
            id="test_command", ok=False, reason=f"The test command `{cmd.command}` did not pass when it was verified",
            next="fix the test command or the tests, verify the profile again, then start again",
        )
    return StartCheck(id="test_command", ok=True, reason=f"The test command is known: `{cmd.command}`")


def _check_base(gh: Any, branch: str | None = None) -> StartCheck:
    try:
        health = base_health.read(gh, branch)
    except GitHubError as exc:
        return StartCheck(id="base_green", ok=False, reason=f"The base branch could not be read: {str(exc)[:160]}", next="start again in a minute")
    if health.state == "green":
        return StartCheck(id="base_green", ok=True, reason=f"{health.branch} is green at {health.short_sha}")
    if health.state == "none":
        return StartCheck(id="base_green", ok=True, reason=f"No CI checks on {health.branch}: it counts as green")
    if health.state == "running":
        return StartCheck(
            id="base_green", ok=False, reason=f"The checks of {health.branch} at {health.short_sha} are still running",
            next="start again when they end",
        )
    failed = ", ".join(health.checks_failed[:5]) or "a check"
    return StartCheck(
        id="base_green", ok=False, reason=f"{health.branch} is red at {health.short_sha}: {failed}",
        next=f"fix {health.branch}, then start again",
    )


def _check_authors(rt: Any, gh: Any, tickets: list[int], ok_texts: dict[str, str]) -> StartCheck:
    try:
        viewer = ticket_ok.cached_viewer(rt)
        ask: list[TicketText] = []
        for n in tickets:
            issue = gh.get_issue(n)
            if not ticket_ok.needs_ok(rt.engine, issue, viewer):
                continue
            if ok_texts.get(str(n)) == ticket_ok.text_sha(issue.title, issue.body):
                continue
            ask.append(TicketText(**ticket_ok.facts(issue, viewer)))
    except GitHubError as exc:
        return StartCheck(id="author_ok", ok=False, reason=f"A ticket could not be read: {str(exc)[:160]}", next="start again in a minute")
    if ask:
        who = ", ".join(f"#{t.number} by @{t.author}" for t in ask)
        return StartCheck(
            id="author_ok", ok=False, reason=f"Written by other people, with no OK from you yet: {who}",
            next="read their text, then start again with it confirmed", tickets=ask,
        )
    return StartCheck(id="author_ok", ok=True, reason="Every ticket has your OK")


# ------------------------------------------------------------------ the start


def start_key(goal: str, tickets: list[int], drafts: list[Any] | None = None) -> str:
    """The same goal, tickets and drafts give the same key. Drafts add to it only when there are some (old keys stay the same);
    the client's own `key` of a draft is random, so its position stands for it."""
    flat = " ".join(goal.split()) + "|" + ",".join(str(n) for n in sorted(tickets))
    if drafts:
        pos = {d.key: i for i, d in enumerate(drafts)}
        flat += "|" + json.dumps(
            [[" ".join(d.title.split()), d.body.strip(), [pos[k] for k in d.blocked_by if k in pos], sorted(d.blocked_by_issues)]
             for d in drafts])
    return hashlib.sha256(flat.encode()).hexdigest()[:16]


def _row(engine: Any, key: str) -> dict[str, Any] | None:
    with Session(engine) as s:
        row = s.get(SettingRow, KEY_PREFIX + key)
    if row is None:
        return None
    try:
        data = json.loads(row.value_json)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _save_row(engine: Any, key: str, data: dict[str, Any]) -> None:
    with Session(engine) as s:
        s.merge(SettingRow(key=KEY_PREFIX + key, value_json=json.dumps(data)))
        s.commit()


def umbrella_marker(key: str) -> str:
    return f"<!-- mifal:autonomous umbrella {key} -->"


def contract_marker(umbrella: int) -> str:
    return f"<!-- mifal:autonomous contract {umbrella} -->"


@dataclass
class _Start:
    ctx: Any
    req: AutonomousStartRequest
    key: str
    workflow: str
    row: dict[str, Any]
    created: bool = True
    warning: str | None = None
    viewer: str | None = field(default=None)

    @property
    def rt(self) -> Any:
        return self.ctx.runtime

    @property
    def gh(self) -> Any:
        return self.rt.ports.github

    def save(self) -> None:
        _save_row(self.rt.engine, self.key, self.row)


def given_marker(key: str, i: int) -> str:
    return f"<!-- mifal:autonomous given {key} {i} -->"


def all_tickets(st: _Start) -> list[int]:
    """The tickets that wait for the contract ticket: the given ones, then the ones made from the drafts."""
    return [*st.req.tickets, *[int(n) for n in st.row.get("created", []) if n]]


def _contract_body(goal: str, tickets: list[int], umbrella: int) -> str:
    listed = "\n".join(f"- #{n}" for n in tickets) or "- (none yet: list what is needed in `new_tickets`)"
    return (
        f"{contract_marker(umbrella)}\n"
        f"The contract ticket of the autonomous umbrella #{umbrella}. It runs first.\n\n## Goal\n\n{goal}\n\n"
        f"## Tickets that wait for this one\n\n{listed}\n\n## What to do\n\n"
        "1. Read the goal, the tickets above and a design if one is linked in the goal.\n"
        f"2. Write the contract as `docs/contract/{umbrella}/contract.yaml` in the shared branch, and the tests its promises "
        "point to (see docs/autonomous-umbrella.md). A `new` promise's test must fail today; a `stays` promise's must pass. "
        "Import the code under test inside the test function, not at the top of the file.\n"
        "3. List the tickets that are missing in the same file, under `new_tickets:` (at most 20). Every promise needs a ticket "
        "in `tickets:` or in the `promises:` of a row of `new_tickets:`. A row has `key`, `title`, `text`, and optionally "
        "`blocked_by` (keys or issue numbers), `promises` and `estimate_usd` with `why`. mifal opens them when this ticket is "
        "in the shared branch; the tickets above are never changed.\n"
        "4. Estimates: give `estimate_usd` and `why` only when you expect a ticket to cost clearly more or less than the typical "
        "cost of a ticket in this repo (for a given ticket, an `estimates:` row with `ticket`, `usd`, `why`).\n"
        "5. Every `check:` needs a command that can run it. mifal runs pytest, vitest, jest, `go test` and Playwright; a row of "
        "`tests:` says how (for Go: `- {paths: [\"go/**\"], run: \"cd go && go test ./...\"}`). A check with no command is an "
        "error in this ticket. A Go test must compile today (a test of code that does not exist yet fails to build the whole "
        "package), and its name must be unique in the repo.\n"
        "6. No two promises share a check: when two promises use the same test file, write `file::test name` for each (a Go or "
        "Playwright check with a name runs only that test). Two promises with the same check are an error in this ticket.\n"
        "7. **Lanes.** Tickets that change the same files go into one lane (`lanes:`: `key`, `title`, `owns`, `steps`): they are built "
        "one after the other in one ticket, one run and one review. List in `owns` the files the lane changes, and keep a lane under "
        "about 1,000 changed lines. A ticket that shares no files with another stays a normal ticket, in no lane.\n"
        "8. **Shared helpers come first.** When two or more lanes need the same helper (dates, pictures, an API client), put it in "
        "one small ticket in no lane, and make those lanes `blocked_by` it. Name the helper in each lane's `helpers:` list, so the "
        "lane uses it and does not write its own.\n"
        "9. **Built files.** List in `built:` the files a build makes (`web/dist/**`). A dependency lockfile never goes in `built`: a lane that adds a dependency must commit it. No lane and no "
        "work ticket commits them: mifal builds once on the shared branch at the final check. Never list source files.\n\n"
        "```yaml\nnew_tickets:\n  - key: T1\n    title: Move a note to another folder\n    text: What it must do, in a few lines\n"
        "    blocked_by: []\n    promises: [C1]\n    estimate_usd: 8\n    why: touches the store and the UI\n"
        "  - key: H1\n    title: Date helper\n    text: One function that formats a date, used by both lanes\n"
        "  - key: P1\n    title: Posts list\n    text: The list of posts\n    blocked_by: [H1]\n"
        "  - key: P2\n    title: Post page\n    text: The page of one post\n"
        "lanes:\n  - key: posts\n    title: Posts\n    owns: [\"web/src/posts/**\"]\n    steps: [P1, P2]\n"
        "    blocked_by: [H1]\n    helpers: [\"web/src/lib/date.ts (ticket H1)\"]\n"
        "built: [\"web/dist/**\"]\n```\n"
    )


def _find_marker(gh: Any, marker: str, viewer: str | None) -> int | None:
    """An open issue that mifal's own account wrote and that holds `marker`. A marker in another author's issue is ignored."""
    for issue in gh.list_open_issues(limit=200):
        if marker in (issue.body or "") and not ticket_ok.is_other_author(issue.author, viewer):
            return int(issue.number)
    return None


async def _issue(st: _Start, title: str, body: str, marker: str) -> int:
    """The issue with `marker`: the one found, else a new one on the board's Backlog."""
    from .api.workflow_routes import _open_issue

    found = await asyncio.to_thread(_find_marker, st.gh, marker, st.viewer)
    if found is not None:
        return found
    try:
        issue, _wf = await _open_issue(st.ctx, title, body, st.workflow, False, "auto")
    except HTTPException as exc:
        if exc.status_code == 502:  # a repeat finds the issue by its marker
            raise unfinished(str(exc.detail)[:200]) from exc
        raise
    return int(issue.number)


async def _step_umbrella(st: _Start) -> int:
    if st.row.get("umbrella"):
        return int(st.row["umbrella"])
    req = st.req
    body = (
        f"{UMBRELLA_MARKER}\n{umbrella_marker(st.key)}\n\nAutonomous umbrella: runs as one on a shared branch and asks "
        f"nothing until the end.\n\n## Goal\n\n{req.goal}\n\nLimit: ${req.limit_usd:g} (changed only in mifal).\n"
    )
    title = "Autonomous: " + " ".join(req.goal.split())[:80]
    number = await _issue(st, title, body, umbrella_marker(st.key))
    st.row["umbrella"] = number
    st.save()
    return number


async def _step_tickets(st: _Start, umbrella: int) -> None:
    """The drafts of the "Create task" tabs become tickets (each found again by its marker, its number saved at once)."""
    drafts = st.req.new_tickets
    if not drafts:
        return
    made: list[int | None] = list(st.row.get("created") or [])
    made += [None] * (len(drafts) - len(made))
    for i, d in enumerate(drafts):
        if made[i]:
            continue
        marker = given_marker(st.key, i)
        number = await _issue(st, " ".join(d.title.split())[:MAX_NEW_ISSUE_TITLE], f"{marker}\n\n{d.body.strip()}\n", marker)
        made[i] = number
        st.row["created"] = made
        st.save()
        await asyncio.to_thread(premortem.save_risks, st.rt.engine, number, d.premortem)
    st.row["created"] = made


async def _step_contract(st: _Start, umbrella: int) -> int:
    if not st.row.get("contract"):
        first = (st.req.goal.strip().splitlines() or [""])[0]
        title = f"Contract: {' '.join(first.split())}"[:MAX_NEW_ISSUE_TITLE]
        number = await _issue(st, title, _contract_body(st.req.goal, all_tickets(st), umbrella), contract_marker(umbrella))
        st.row["contract"] = number
        st.save()
    contract = int(st.row["contract"])
    state = integration.state(st.rt.engine, umbrella)
    if state.get("contract_ticket") != contract:
        integration.save_state(st.rt.engine, umbrella, {**state, "contract_ticket": contract})
    return contract


def _write_cache(rt: Any, gh: Any, number: int, *, parent: int | None = None, umbrella: bool = False, blockers: bool = False) -> None:
    """The cached rows, as a sync pass would write them, so that Ready sees the links at once."""
    with Session(rt.engine) as s:
        have = s.get(IssueRow, number) is not None
    if not have:
        seed_issue(rt.engine, gh.get_issue(number))
    found = gh.list_blocked_by(number) if blockers else None
    with Session(rt.engine) as s:
        row = s.get(IssueRow, number)
        assert row is not None
        if parent is not None:
            row.parent = parent
        if umbrella:
            row.umbrella = True
        if found is not None:
            row.blocked_by_json = json.dumps([b.model_dump() for b in found])
            row.blocked_open = sum(1 for b in found if b.state == "open")
        s.add(row)
        s.commit()


async def _step_links(st: _Start, umbrella: int, contract: int) -> None:
    rt, gh = st.rt, st.gh
    have = {s.number for s in await asyncio.to_thread(gh.list_sub_issues, umbrella)}
    async with rt.issue_guard(umbrella):
        for n in [contract, *all_tickets(st)]:
            if n not in have:
                await asyncio.to_thread(gh.add_sub_issue, umbrella, n)
        await asyncio.to_thread(_write_cache, rt, gh, umbrella, umbrella=True)
    drafts = st.req.new_tickets
    made = [int(n) for n in st.row.get("created", [])]
    by_key = {x.key: m for x, m in zip(drafts, made)}
    wanted: dict[int, list[int]] = {  # draft number -> what must finish before it, besides the contract ticket
        n: [by_key[k] for k in d.blocked_by if k in by_key] + list(d.blocked_by_issues) for d, n in zip(drafts, made)
    }
    for n in [contract, *all_tickets(st)]:
        async with rt.issue_guard(n):
            if n != contract:
                blocked = {b.number for b in await asyncio.to_thread(gh.list_blocked_by, n)}
                for b in [contract, *wanted.get(n, [])]:
                    if b not in blocked:
                        await asyncio.to_thread(gh.add_blocked_by, n, b)
            await asyncio.to_thread(integration.add_tickets, rt.engine, umbrella, [n])  # #1563: before Ready sees it
            await asyncio.to_thread(_write_cache, rt, gh, n, parent=umbrella, blockers=n != contract)


async def _step_ready(st: _Start, umbrella: int, contract: int) -> None:
    rt = st.rt
    if inspector.run_of(rt, umbrella) is None or rt.index.latest_for_issue(contract) is None:
        with origin.acting("owner", "owner"):
            await rt.move_issue(umbrella, MoveIssueRequest(to="ready", workflow=st.workflow, ok_texts=st.req.ok_texts))
    if rt.index.latest_for_issue(contract) is None or inspector.run_of(rt, umbrella) is None:
        raise unfinished(f"the contract ticket #{contract} has no run yet")


def _step_log(st: _Start, umbrella: int, warning: str | None) -> None:
    if any(e.kind == "start" for e in read_log(st.rt, umbrella)):
        return
    text = f"Started: {' '.join(st.req.goal.split())[:200]}. Limit ${st.req.limit_usd:g}."
    log_event(st.rt, umbrella, "start", text + (f" {warning}" if warning else ""), usd=st.req.limit_usd)


def _workflow(ctx: Any, req: AutonomousStartRequest) -> str:
    rt = ctx.runtime
    active = rt.active_workflows()
    wanted = req.workflow or pick_default_workflow(ctx.project, active)
    if wanted is None:
        raise StartError(409, "error: no workflow is active. next: activate a workflow, then start again", "workflow_inactive")
    if not ctx.workflows.exists(wanted):
        raise StartError(404, f"error: workflow {wanted!r} not found. next: choose another board", "workflow_not_found")
    if wanted not in {m.id for m in active}:
        raise StartError(409, f"error: workflow {wanted!r} is not active. next: activate it, then start again", "workflow_inactive")
    if next(m for m in active if m.id == wanted).type != "dev":
        raise StartError(
            409, f"error: workflow {wanted!r} is not a dev board. next: choose a dev board, then start again", "workflow_not_dev",
        )
    return wanted


async def start(ctx: Any, req: AutonomousStartRequest) -> AutonomousStart:
    """Create the umbrella and its contract ticket, put them on one shared branch and move the umbrella to Ready. Safe to
    repeat: the same goal and tickets go on where an earlier try stopped, or answer with what it made."""
    rt = ctx.runtime
    if rt.ports.github is None:
        raise StartError(409, "error: GitHub is not configured for this repo. next: connect the repo to GitHub", "no_github")
    async with rt._autonomous_lock:  # noqa: SLF001
        try:
            return await _start_locked(ctx, req)
        except (GitHubError, GitError) as exc:
            raise unfinished(str(exc)[:200]) from exc


async def _start_locked(ctx: Any, req: AutonomousStartRequest) -> AutonomousStart:
    rt = ctx.runtime
    gh = rt.ports.github
    key = start_key(req.goal, req.tickets, req.new_tickets)
    row = _row(rt.engine, key)
    if row is not None and row.get("limit_usd") != req.limit_usd:
        raise StartError(
            409, "error: this goal and these tickets were started with another limit. next: keep that limit; only the owner "
                 "changes it in mifal", "start_differs",
        )
    workflow = _workflow(ctx, req)
    if row is not None and row.get("umbrella"):
        prior = await asyncio.to_thread(gh.get_issue, int(row["umbrella"]))
        if prior.state != "open":
            row = None  # the umbrella is closed: this is a new start (a contract ticket of the dropped try stays on the board)
        elif row.get("done"):
            st = _Start(ctx, req, key, workflow, row, created=False)
            return _answer(st, int(row["umbrella"]), int(row["contract"]))
    st = _Start(ctx, req, key, workflow, row or {}, viewer=await asyncio.to_thread(ticket_ok.cached_viewer, rt))
    if row is None:
        await _before(st)
        st.row = {"limit_usd": req.limit_usd, "workflow": workflow, "umbrella": None, "contract": None, "done": False}
        st.save()
    umbrella = await _step_umbrella(st)
    if integration.mode_of(rt.engine, umbrella) != integration.INTEGRATED or integration.state(rt.engine, umbrella).get("autonomous") is not True:
        await integration.switch(
            rt, umbrella, "autonomous umbrella", extra={"autonomous": True, "limit_usd": req.limit_usd, "contract_ticket": None},
        )
    await _step_tickets(st, umbrella)
    contract = await _step_contract(st, umbrella)
    await _step_links(st, umbrella, contract)
    await _step_ready(st, umbrella, contract)
    warning = ci_triggers.run_as_one_warning(rt.project.root / ".github" / "workflows", umbrella)
    _step_log(st, umbrella, warning)
    st.row["done"] = True
    st.save()
    st.warning = warning
    return _answer(st, umbrella, contract)


async def _before(st: _Start) -> None:
    """What must hold before anything is created: the tickets can join, the three checks pass, the owner's OK is stored."""
    rt, gh, req = st.rt, st.gh, st.req
    refused = []
    for n in req.tickets:
        why = await asyncio.to_thread(_cannot_join, rt, gh, n, st.workflow)
        if why:
            refused.append({"number": n, "reason": why})
    if refused:
        raise StartError(
            409, f"error: {len(refused)} ticket{'s' if len(refused) != 1 else ''} cannot join. next: leave "
                 f"{'them' if len(refused) != 1 else 'it'} out, or stop {'their' if len(refused) != 1 else 'its'} run first",
            "tickets_cannot_join", tickets=refused,
        )
    checks = await asyncio.to_thread(run_checks, rt, st.ctx.project, req.tickets, req.ok_texts)
    failed = [c for c in checks if not c.ok]
    if failed:
        raise StartError(
            409, f"error: {len(failed)} of {len(checks)} checks failed. next: fix it and start again", "checks_failed",
            checks=[c.model_dump(mode="json") for c in checks],
        )
    await rt.author_gate(req.tickets, req.ok_texts)  # stores the owner's OK of the texts (the checks only read)


def _answer(st: _Start, umbrella: int, contract: int) -> AutonomousStart:
    branch = integration.state(st.rt.engine, umbrella).get("branch") or integration.branch_name(umbrella)
    warning = st.warning
    run = inspector.run_of(st.rt, umbrella)
    if warning is None and not st.created:
        warning = ci_triggers.run_as_one_warning(st.rt.project.root / ".github" / "workflows", umbrella)
    return AutonomousStart(
        umbrella=umbrella, contract_ticket=contract, tickets=all_tickets(st), branch=str(branch),
        limit_usd=st.req.limit_usd, created=st.created, warning=warning, run_seq=run.seq if run is not None else None,
    )


def checks_view(ctx: Any) -> StartChecks:
    """The checks a start would run now and the board it would run on. It creates nothing."""
    rt = ctx.runtime
    if rt.ports.github is None:
        raise StartError(409, "error: GitHub is not configured for this repo. next: connect the repo to GitHub", "no_github")
    workflow = _workflow(ctx, AutonomousStartRequest(goal="x"))
    name = next((m.name for m in rt.active_workflows() if m.id == workflow), workflow)
    try:
        checks = run_checks(rt, ctx.project, [], {})
    except GitHubError as exc:
        raise StartError(502, f"error: GitHub could not be read ({str(exc)[:120]}). next: try again in a minute", "github_unreachable") from exc
    return StartChecks(checks=checks, workflow=workflow, workflow_name=name)


def toggle_on(ctx: Any) -> bool:
    from . import features

    return features.is_on(TOGGLE, ctx.project.home)


__all__ = ["StartError", "log_event", "log_view", "read_log", "checks_view", "run_checks", "start", "start_key", "toggle_on"]
