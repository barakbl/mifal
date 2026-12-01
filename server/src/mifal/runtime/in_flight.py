"""The tickets in flight next to this one (issue #206): the repo's open mifal PRs and its active runs.

The planner brief lists them (number, title, files, two lines of plan) so the planner can report overlaps. Every
GitHub or git call is guarded: a failure gives a shorter list, never a failed run.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from ..schemas import RunRecord
from .paths import OUTPUT_MD, issue_branch

log = logging.getLogger(__name__)

IN_FLIGHT_CAP = 10
FILES_CAP = 30  # files listed per ticket in the brief
_SUMMARY_LINES = 2
_SUMMARY_CHARS = 240
_BRANCH_RE = re.compile(r"^mifal/issue-(\d+)$")
_HEADING_RE = re.compile(r"^#{1,6}\s")


@dataclass
class InFlight:
    ticket: int
    title: str
    kind: Literal["pr", "run"]
    files: list[str] = field(default_factory=list)
    summary: list[str] = field(default_factory=list)  # at most two lines of the ticket's plan


def summary_lines(text: str) -> list[str]:
    """The first two non-empty, non-heading lines of a plan (each capped)."""
    out: list[str] = []
    for line in text.splitlines():
        stripped = line.strip().lstrip("-*> ").strip()
        if not stripped or _HEADING_RE.match(line.strip()) or stripped.startswith("```"):
            continue
        out.append(stripped[:_SUMMARY_CHARS])
        if len(out) == _SUMMARY_LINES:
            break
    return out


def _pr_plan(body: str) -> str:
    """The text under the PR body's `## Plan` heading, up to the next `## ` heading."""
    lines: list[str] = []
    inside = False
    for line in body.splitlines():
        if re.match(r"^##\s+plan\b", line, re.IGNORECASE):
            inside = True
        elif inside and re.match(r"^##\s", line):
            break
        elif inside:
            lines.append(line)
    return "\n".join(lines)


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


async def collect(env: Any, record: RunRecord, cap: int = IN_FLIGHT_CAP) -> list[InFlight]:
    """Open mifal PRs and active runs of this repo, other than this run's ticket: newest first, at most `cap`."""
    own = record.issue.number if record.issue is not None else None
    found: dict[int, InFlight] = {}
    hub = env.ports.github
    if hub is not None:
        try:
            prs = await asyncio.to_thread(hub.list_prs, "mifal/issue-", "open", 100)
        except Exception as exc:  # noqa: BLE001 - the brief goes without the PR list rather than failing the run
            log.warning("could not list the open PRs for the in-flight section: %s", exc)
            prs = []
        wanted = []
        for pr in prs:
            m = _BRANCH_RE.match(pr.head)
            if m is None or int(m.group(1)) == own:
                continue
            wanted.append((int(m.group(1)), pr))
        wanted.sort(key=lambda t: t[0], reverse=True)
        for n, pr in wanted[:cap]:
            try:
                files = await asyncio.to_thread(hub.list_pr_files, pr.number)
            except Exception as exc:  # noqa: BLE001
                log.warning("could not list the files of PR #%s: %s", pr.number, exc)
                files = []
            title = re.sub(r"^mifal\(#\d+\):\s*", "", pr.title)
            found[n] = InFlight(n, title, "pr", list(files), summary_lines(_pr_plan(pr.body)))
    try:
        runs = [*env.index.active(), *env.index.waiting()]
    except Exception as exc:  # noqa: BLE001
        log.warning("could not list the active runs for the in-flight section: %s", exc)
        runs = []
    for run in sorted(runs, key=lambda r: r.created_at):
        if run.kind not in ("issue", "feedback") or run.issue is None or run.issue.number == own:
            continue
        n = run.issue.number
        item = found.get(n) or InFlight(n, run.issue.title, "run")
        item.files = await _run_files(env, run) or item.files
        item.summary = _run_summary(env, run) or item.summary
        found[n] = item
    ordered = sorted(found.values(), key=lambda i: i.ticket, reverse=True)
    return ordered[:cap]


async def _run_files(env: Any, run: RunRecord) -> list[str]:
    """The files a run changes so far: the diff of its worktree against its base."""
    git = env.ports.git
    worktree = env.paths.worktree(run.ticket)
    if git is None or not run.base_sha or not worktree.is_dir():
        return []
    try:
        stat = await asyncio.to_thread(git.diff_stat, worktree, run.base_sha)
    except Exception as exc:  # noqa: BLE001
        log.warning("could not read the diff of run %s/%s: %s", run.ticket, run.seq, exc)
        return []
    return [name for name, _, _ in stat]


def _run_summary(env: Any, run: RunRecord) -> list[str]:
    planners = [s for s in run.steps if s.role == "planner" and s.status == "succeeded"]
    if not planners:
        return []
    step = max(planners, key=lambda s: s.index)
    return summary_lines(_read(env.paths.step_dir(run.ticket, run.seq, step.id) / OUTPUT_MD))


def render(items: list[InFlight]) -> str:
    """The brief's `## In flight` section ("" = nothing in flight)."""
    if not items:
        return ""
    out = [
        "## In flight",
        "",
        "Other mifal tickets open right now (open PRs and runs in progress), newest first. Report any that overlap "
        "this ticket in `overlaps` (see your step).",
    ]
    for it in items:
        out += ["", f"### #{it.ticket} {it.title} ({'PR' if it.kind == 'pr' else 'run in progress'})"]
        if it.files:
            shown = ", ".join(f"`{f}`" for f in it.files[:FILES_CAP])
            more = f" …and {len(it.files) - FILES_CAP} more" if len(it.files) > FILES_CAP else ""
            out.append(f"Files: {shown}{more}")
        else:
            out.append("Files: none known yet")
        out += [f"> {line}" for line in it.summary]
    return "\n".join(out)
