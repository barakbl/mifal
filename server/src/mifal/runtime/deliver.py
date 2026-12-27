"""The End step: commit leftovers, push, open the PR (or reply on it for feedback runs). docs/phase2.md §5.5."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TypeVar

from .states import is_succeeded_or_failed
from ..part_checks import says_not_checked
from ..risk_diff import facts_from_git, risk_section, score
from ..schemas import PlannerOutput, RiskRules, PrRef, ReplacedPr, RunRecord, StepRecord, VerdictOutput, pr_url_from_issue
from . import finding_merge, integration
from .commit_msg import FINAL_DETAIL, branch_commit_message
from .paths import OUTPUT_MD, VERDICT_JSON, RuntimePaths, issue_branch
from ..github.undraft import undraft
from .ports import Git, GitError, GitHub, GitHubError, is_transient
from .roles import PLAN_MIN, is_stub
from .status_comment import fmt_duration
from .where_to_look import render_markdown, replace_block

T = TypeVar("T")

PLAN_LIMIT = 6000
_HEADING_RE = re.compile(r"^#{1,6}\s")


class RunFailure(Exception):
    """A run-level failure. `reason` is an `ERROR_REASONS` value."""

    def __init__(self, reason: str, message: str, step: str | None = None) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message
        self.step = step


@dataclass
class DeliverEnv:
    paths: RuntimePaths
    git: Git | None
    github: GitHub | None
    emit: Callable[..., None]  # (type, message, **data)
    risk_rules: RiskRules | None = None  # the repo's rules for the risk from the diff; None or mode off: not scored
    before_commit: Callable[[], Awaitable[None]] | None = None  # #1527: the contract files go back before a leftover commit
    autonomy: int = 3  # issue #622: at 3 the PR lists the high-risk decisions as "needs your approval before merge"


@dataclass
class Delivered:
    pr: PrRef | None
    summary: str
    sha: str | None = None  # the commit the run delivered: HEAD of the worktree after the final commit and push


async def _call(fn: Callable[..., T], *args: Any) -> T:
    try:
        return await asyncio.to_thread(fn, *args)
    except GitError as exc:
        raise RunFailure("git_error", str(exc)) from exc
    except GitHubError as exc:
        raise RunFailure("github_error", str(exc)) from exc


#: tries for a GitHub call that must work to go on (the PR lookup and creation), and the wait between them
_TRIES = 3
_RETRY_S = 5.0
_sleep = asyncio.sleep  # a module attribute so tests run without real waits


def _transient(exc: RunFailure) -> bool:
    return exc.reason == "github_error" and exc.__cause__ is not None and is_transient(exc.__cause__)


_NETWORK_PUSH_RE = re.compile(
    r"timed out|could not resolve host|connection (reset|refused|timed)|unable to access|"
    r"the remote end hung up|early eof|HTTP (code )?5\d\d|returned error: 5\d\d", re.IGNORECASE)
_REJECTED_PUSH_RE = re.compile(r"rejected|non-fast-forward|stale info|denied|authentication", re.IGNORECASE)


def _network_push_error(exc: RunFailure) -> bool:
    """A push that failed on the network, not one GitHub rejected (non-fast-forward, stale lease, hooks)."""
    text = str(exc)
    return exc.reason == "git_error" and not _REJECTED_PUSH_RE.search(text) and bool(_NETWORK_PUSH_RE.search(text))


async def _retry(fn: Callable[..., T], *args: Any) -> T:
    """`_call`, tried again after a timeout, a dropped connection or a 5xx from GitHub. Anything else fails at once."""
    for attempt in range(1, _TRIES + 1):
        try:
            return await _call(fn, *args)
        except RunFailure as exc:
            if attempt == _TRIES or not _transient(exc):
                raise
            await _sleep(_RETRY_S * attempt)
    raise AssertionError("unreachable")


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _latest_per_node(record: RunRecord) -> list[StepRecord]:
    latest: dict[str, StepRecord] = {}
    for s in sorted(record.steps, key=lambda s: s.index):
        if s.node_type in ("agent", "check") and (
            is_succeeded_or_failed(s.status)
            or (s.status == "skipped" and (s.node_type == "agent" or says_not_checked(s.summary)))  # #1488: code no check looked at
        ):
            latest[s.node_id] = s
    return sorted(latest.values(), key=lambda s: s.index)


def _check_result(s: StepRecord) -> str:
    return "skipped" if s.status == "skipped" else s.outcome or s.status


def _review_row(env: DeliverEnv, record: RunRecord, s: StepRecord) -> str:
    if s.status == "skipped":
        if s.approved_round is not None:
            return f"| {_cell(s.node_name)} | Approved in round {s.approved_round} (not re-run) | - | - |"
        return f"| {_cell(s.node_name)} | skipped · {_cell(s.summary)} | - | - |"
    verdict = f"{s.verdict} · shallow review" if s.shallow else s.verdict
    blocking, should_fix = _counts(env, record, s)
    return f"| {_cell(s.node_name)} | {verdict} | {blocking} | {should_fix} |"


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def no_plan_text(step: StepRecord) -> str:
    return f"No plan: the planner's output was invalid (step {step.index:02d})."


def _step_summary(s: StepRecord) -> str:
    if s.role == "planner" and s.status == "succeeded" and is_stub(s.summary, 1):
        return no_plan_text(s)
    return s.summary or s.status


def _plan(env: DeliverEnv, record: RunRecord) -> str:
    planners = [s for s in record.steps if s.role == "planner" and s.status == "succeeded"]
    if not planners:
        failed = [s for s in record.steps if s.role == "planner" and s.status == "failed"]
        return no_plan_text(failed[-1]) if failed else ""
    text = _read(env.paths.step_dir(record.ticket, record.seq, planners[-1].id) / OUTPUT_MD).strip()
    if is_stub(text, PLAN_MIN):
        return no_plan_text(planners[-1])
    if len(text) > PLAN_LIMIT:
        text = text[:PLAN_LIMIT].rstrip() + "\n\n…(truncated)"
    return _demote_headings(text)


_ROLLBACK_RE = re.compile(r"^(#{1,6})\s*rollback plan\b.*$", re.IGNORECASE)
ROLLBACK_LIMIT = 6000


def _rollback_plan(env: DeliverEnv, record: RunRecord) -> str:
    """The `Rollback plan` section of the latest succeeded Coder summary ("" = none): its heading line is dropped
    and its body runs up to the next heading of the same or a higher level (outside code fences)."""
    coders = [s for s in record.steps if s.role == "coder" and s.status == "succeeded"]
    for step in sorted(coders, key=lambda s: s.index, reverse=True):
        lines = _read(env.paths.step_dir(record.ticket, record.seq, step.id) / OUTPUT_MD).splitlines()
        body: list[str] = []
        level, fence = 0, False
        for line in lines:
            if line.lstrip().startswith(("```", "~~~")):
                fence = not fence
            if level == 0:
                m = None if fence else _ROLLBACK_RE.match(line)
                if m:
                    level = len(m.group(1))
                    body = []
                continue
            h = None if fence else _HEADING_RE.match(line)
            if h and len(line) - len(line.lstrip("#")) <= level:
                break
            body.append(line)
        text = "\n".join(body).strip()
        if text:
            return _demote_headings(text[:ROLLBACK_LIMIT])
    return ""


def _rollback_section(env: DeliverEnv, record: RunRecord) -> list[str]:
    """`## Rollback plan` of the PR: the Coder's section, or a visible gap when the plan flagged a migration."""
    text = _rollback_plan(env, record)
    if not text:
        planners = [s for s in record.steps if s.role == "planner" and s.status == "succeeded"]
        plan = _planner_json(env, record, planners[-1]) if planners else None
        if plan is None or not plan.migration:
            return []
        text = "_Missing: the Coder did not write one._"
    return ["## Rollback plan", "", text, ""]


def _net_changes_section(env: DeliverEnv, record: RunRecord, checks: list[StepRecord]) -> list[str]:
    """`## Net changes` of the PR (issue #693): what the Safety net check ran and every scenario the Coder changed on purpose,
    with its reason. Only when the step ran (a skipped one has no result)."""
    step = next((s for s in checks if s.check_kind == "net" and s.status == "succeeded" and s.files.result), None)
    if step is None:
        return []
    try:
        details = json.loads((env.paths.step_dir(record.ticket, record.seq, step.id) / step.files.result).read_text(encoding="utf-8"))["details"]
        affected, changes = list(details.get("affected", [])), list(details.get("behavior_changes", []))
    except (OSError, ValueError, KeyError, AttributeError):
        return []
    if not affected and not changes:
        return []
    out = ["## Net changes", "", f"{step.node_name}: {_cell(step.summary)}", ""]
    if affected:
        out += ["Scenarios run:", ""] + [f"- `{a}`" for a in affected[:_BASE_IDS_CAP]]
        out += [f"- +{len(affected) - _BASE_IDS_CAP} more"] if len(affected) > _BASE_IDS_CAP else []
        out.append("")
    if changes:
        out += ["Behavior changes (a scenario changed on purpose):", ""]
        out += [f"- `{c.get('scenario', '')}`: {_cell(str(c.get('reason', '')))}" for c in changes]
        out.append("")
    return out


_RISK_ORDER = {"high": 0, "medium": 1, "low": 2}


def _decisions_section(env: DeliverEnv, record: RunRecord) -> list[str]:
    """`## Decisions` of the PR (issue #621): one line per decision, high risk first; a Coder departure is marked."""
    planners = [s for s in record.steps if s.role == "planner" and s.status == "succeeded"]
    plan = _planner_json(env, record, planners[-1]) if planners else None
    if plan is None or not plan.decisions:
        return []
    changes = {}
    for s in sorted(record.steps, key=lambda s: s.index):
        if s.role == "coder" and s.handoff is not None:
            changes = {c.id: c for c in s.handoff.decision_changes}  # the latest Coder handoff wins
    out = ["## Decisions", ""]
    for d in sorted(plan.decisions, key=lambda d: _RISK_ORDER.get(d.risk, 3)):  # stable: plan order within a level
        line = f"- **{_cell(d.title)}** — {_cell(d.choice)} ({d.risk} risk, {'reversible' if d.reversible else 'irreversible'})"
        if d.id in changes:
            line += f"; changed by the Coder: {_cell(changes[d.id].new_choice)}"
        if d.risk == "high" and env.autonomy == 3:
            line += "; **needs your approval before merge**"
        out.append(line)
    return [*out, ""]


def _planner_json(env: DeliverEnv, record: RunRecord, step: StepRecord) -> PlannerOutput | None:
    if not step.files.planner:
        return None
    try:
        raw = _read(env.paths.step_dir(record.ticket, record.seq, step.id) / step.files.planner)
        return PlannerOutput.model_validate_json(raw)
    except ValueError:
        return None


def _demote_headings(md: str) -> str:
    """Nest the plan's own headings under the PR's "## Plan" (outside code fences)."""
    out, fence = [], False
    for line in md.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fence = not fence
        elif not fence and _HEADING_RE.match(line):
            hashes = len(line) - len(line.lstrip("#"))
            line = "#" * min(6, max(hashes + 1, 3)) + line[hashes:]
        out.append(line)
    return "\n".join(out)


def _elapsed_ms(record: RunRecord) -> int | None:
    if record.duration_ms is not None:
        return record.duration_ms
    try:
        started = datetime.fromisoformat(record.started_at or "")
    except ValueError:
        return None
    return int((datetime.now(timezone.utc) - started).total_seconds() * 1000)


def _verdict_of(env: DeliverEnv, record: RunRecord, step: StepRecord) -> VerdictOutput | None:
    raw = _read(env.paths.step_dir(record.ticket, record.seq, step.id) / VERDICT_JSON)
    try:
        return VerdictOutput.model_validate(json.loads(raw))
    except ValueError:
        return None


def _counts(env: DeliverEnv, record: RunRecord, step: StepRecord) -> tuple[int, int]:
    """(blocking, should_fix) findings of a reviewer step."""
    verdict = _verdict_of(env, record, step)
    if verdict is None:
        return 0, 0
    return (
        sum(1 for f in verdict.findings if f.severity == "blocking"),
        sum(1 for f in verdict.findings if f.severity == "should_fix"),
    )


def _finding_bullets(reviewer: str, findings: list[Any]) -> list[str]:
    out = []
    for f in findings:
        where = f" `{f.file}{f':{f.line}' if f.line else ''}`" if f.file else ""
        out.append(f"- ({_cell(reviewer)}){where}: {_cell(f.summary)}")
        if f.fix:
            out.append(f"  - Fix: {_cell(f.fix)}")
    return out


OPEN_ITEMS_LIMIT = 15


def _open_items(env: DeliverEnv, record: RunRecord) -> list[tuple[str, Any]]:
    """(reviewer, finding) should-fix items still open when the last review join failed and the run delivered."""
    joins = [s for s in sorted(record.steps, key=lambda s: s.index) if s.node_type == "join"]
    if not joins or joins[-1].outcome != "fail":
        return []
    items: list[tuple[str, Any]] = []
    for s in _reviewer_steps(record):
        v = _verdict_of(env, record, s)
        items += [(s.node_name, f) for f in (v.findings if v else []) if f.severity == "should_fix"]
    return items


def open_items_count(env: DeliverEnv, record: RunRecord) -> int:
    return len(_open_items(env, record))


def _open_findings(env: DeliverEnv, record: RunRecord) -> list[str]:
    """Should-fix items still open when the run delivered after its review loop ended."""
    items = _open_items(env, record)
    if not items:
        return []
    why = (
        "The single fix round left these should-fix items open:" if record.soft_fix
        else "The review retries ran out with these should-fix items still open:"
    )
    out = ["## Open review findings", "", why, ""]
    for name, f in items[:OPEN_ITEMS_LIMIT]:
        out += _finding_bullets(name, [f])
    if len(items) > OPEN_ITEMS_LIMIT:
        out.append(f"- …and {len(items) - OPEN_ITEMS_LIMIT} more")
    return out + [""]


def _accepted_section(record: RunRecord) -> list[str]:
    """#1351: the points a person accepted in a "Nothing changed?" review, with who and why: nothing is hidden."""
    if not record.accepted_findings:
        return []
    return [
        "## Accepted by the owner", "",
        "These points were left as they are on purpose; a person accepted them:", "",
        finding_merge.accepted_lines(record.accepted_findings), "",
    ]


def _nice_to_have(env: DeliverEnv, record: RunRecord, steps: list[StepRecord]) -> list[str]:
    out: list[str] = []
    for s in steps:
        if s.status == "skipped" and s.approved_round is not None:  # a kept approval: its round's findings stand
            src = [p for p in record.steps if p.node_id == s.node_id and p.index < s.index and p.status == "succeeded"]
            s = max(src, key=lambda p: p.index) if src else s
        v = _verdict_of(env, record, s) if s.status != "skipped" else None
        out += _finding_bullets(s.node_name, [f for f in (v.findings if v else []) if f.severity == "nice_to_have"])
    return ["### Nice to have", "", *out, ""] if out else []


def _overlaps_section(record: RunRecord, plan: str) -> list[str]:
    """`## Overlaps` (issue #206): "May conflict with #N in `file`" for each touches_same_code overlap the plan does not
    already state."""
    lines = []
    for o in record.overlaps:
        if o.kind != "touches_same_code" or f"May conflict with #{o.ticket}" in plan:
            continue
        files = ", ".join(f"`{f}`" for f in o.files[:5])
        lines.append(f"- May conflict with #{o.ticket}" + (f" in {files}" if files else "") + (f": {o.note.strip()}" if o.note.strip() else ""))
    return ["## Overlaps", "", *lines, ""] if lines else []


_BASE_IDS_CAP = 30


def _base_failures_section(record: RunRecord, checks: list[StepRecord]) -> list[str]:
    """`## Already failing on the base`: the tests that fail on the base commit too (not caused by this change)."""
    out: list[str] = []
    for s in checks:
        if not s.base_failed_tests or s.baseline is None:
            continue
        where = record.base_branch or "the base branch"
        if not out:
            out += ["## Already failing on the base", ""]
        out += [f"{_cell(s.node_name)}: `{where}` (`{s.baseline.base_sha[:7]}`) fails these tests too:", ""]
        out += [f"- `{t}`" for t in s.base_failed_tests[:_BASE_IDS_CAP]]
        if len(s.base_failed_tests) > _BASE_IDS_CAP:
            out.append(f"- +{len(s.base_failed_tests) - _BASE_IDS_CAP} more")
        out.append("")
    return out


def fix_proof_section(record: RunRecord) -> list[str]:
    """A flaky-test fix says whether its fix was proven (#1519): "Fix proven" or "Fix not proven" with what was tried."""
    p = record.fix_proof
    if p is None:
        return []
    if p.state == "proven":
        how = {"seed": f"seed {p.seed}", "chaos": f"chaos seed {p.seed}"}.get(p.how or "", "a changed test")
        return ["## Fix proven", "", f"`{p.proof_test}` fails on the merge base and passes on this branch ({how}).", ""]
    out = ["## Fix not proven", "",
           "mifal could not show that this fix works, so the test is not called fixed: it stays \"unproven\" until it was "
           "quiet for 14 days, and a new failure opens a new ticket with this one linked."]
    out += [f"- {_cell(p.reason)}"] if p.reason else [f"- {_cell(t)}" for t in p.tried]
    return [*out, ""]


def pr_body(env: DeliverEnv, record: RunRecord, stacked_on_pr: int | None = None) -> str:
    n = record.issue.number if record.issue else record.ticket
    if integration.is_branch(record.base_branch):  # a sub-ticket of an umbrella run as one: the final PR closes it
        out = [f"Part of #{n}", ""]
    else:
        out = [f"{'Refs' if record.not_done == 'hold' else 'Closes'} #{n}", ""]  # #710: a parked run closes nothing
    if stacked_on_pr is not None:
        out += [f"Stacked on #{stacked_on_pr}", ""]
    out += fix_proof_section(record)
    if record.where_to_look is not None:
        out.append(render_markdown(record.where_to_look))
    out += _open_findings(env, record)
    out += _accepted_section(record)
    out += risk_section(record.risk_diff, record.risk)
    plan = _plan(env, record)
    if plan:
        out += ["## Plan", "", plan, ""]
    out += _decisions_section(env, record)
    out += _overlaps_section(record, plan)
    out += _rollback_section(env, record)
    latest = _latest_per_node(record)
    checks = [s for s in latest if s.node_type == "check"]
    if checks:
        out += ["## Checks", "", "| Check | Result | Summary |", "|---|---|---|"]
        out += [f"| {_cell(s.node_name)} | {_check_result(s)} | {_cell(s.summary)} |" for s in checks]
        out.append("")
    out += _base_failures_section(record, checks)
    out += _net_changes_section(env, record, checks)
    reviews = [s for s in latest if s.verdict is not None or (s.status == "skipped" and s.node_type == "agent")]
    if reviews:
        out += ["## Reviews", "", "| Reviewer | Verdict | Blocking | Should fix |", "|---|---|---|---|"]
        out += [_review_row(env, record, s) for s in reviews]
        out.append("")
        out += _nice_to_have(env, record, reviews)
    out += ["## Steps", "", "| # | Step | Duration | Result |", "|---|---|---|---|"]
    for s in sorted(record.steps, key=lambda s: s.index):
        if s.node_type in ("start", "end"):
            continue
        out.append(f"| {s.index:02d} | {_cell(s.node_name)} | {fmt_duration(s.duration_ms)} | {_cell(_step_summary(s))} |")
    out += ["", f"Total: {fmt_duration(_elapsed_ms(record))} · ${record.cost_usd:.2f}", "", "_Generated by mifal_"]
    return "\n".join(out) + "\n"


def feedback_comment(env: DeliverEnv, record: RunRecord) -> str:
    fb = record.feedback
    if fb is not None and fb.kind == "conflict":
        base = record.base_branch or "the base branch"
        out = [f"🏭 mifal resolved the merge conflicts with `{base}` and re-ran the checks (run {record.seq}).", ""]
        who = ""
    elif fb is not None and fb.kind == "checks":
        out = [f"🏭 mifal fixed the failing CI tests and re-ran the checks (run {record.seq}).", ""]
        who = ""
    elif fb is not None and fb.kind == "sendback":
        out = [f"🏭 mifal addressed the note you sent back (run {record.seq}).", ""]
    elif fb is not None and fb.kind == "stub":
        out = [f"🏭 mifal replaced a stand-in: {fb.note} (run {record.seq}).", ""]
    else:
        who = f" from @{fb.reviewer}" if fb else ""
        out = [f"🏭 mifal addressed the review{who} (run {record.seq}).", ""]
    commits = [s for s in sorted(record.steps, key=lambda s: s.index) if s.commit]
    if commits:
        out.append("**Changes**")
        out += [f"- {s.node_name} (`{s.commit[:7] if s.commit else ''}`): {s.summary}" for s in commits]
        out.append("")
    if record.fix_proof is not None:
        out += [f"**{'Fix proven' if record.fix_proof.state == 'proven' else 'Fix not proven'}**", ""]
    checks = [s for s in _latest_per_node(record) if s.node_type == "check"]
    if checks:
        out.append("**Checks**")
        out += [f"- {s.node_name}: {_check_result(s)} · {s.summary}" for s in checks]
        out.append("")
    out.append("_Generated by mifal_")
    return "\n".join(out) + "\n"


async def _score_diff(env: DeliverEnv, record: RunRecord, worktree: Path, head: str) -> None:
    """Risk from the diff of what the run delivers, kept on the record (never fails the run)."""
    rules = env.risk_rules
    if rules is None or rules.mode == "off" or record.base_sha is None:
        return
    try:
        files = await asyncio.to_thread(facts_from_git, env.git, worktree, record.base_sha, "HEAD")
    except GitError as exc:
        env.emit("warning", f"Could not score the diff risk: {exc}")
        return
    if files is None:
        return
    record.risk_diff = score(files, rules, record.migration, head)
    env.emit("info", f"Diff risk {record.risk_diff.level} ({rules.mode})", level=record.risk_diff.level)


def note_replaced(env: DeliverEnv, record: RunRecord, number: int, previous: str, head: str) -> None:
    """The push replaced the PR's head with a commit that does not build on it: never merged on risk alone."""
    kept = record.replaced.ref if record.replaced is not None and record.replaced.old_head == previous else None
    record.replaced = ReplacedPr(pr=number, old_head=previous, new_head=head, ref=kept)
    env.emit(
        "warning", f"PR #{number} was replaced by run {record.seq}: its head {previous[:7]} is not in "
        f"the new head {head[:7]}", pr=number,
    )


async def push_branch(env: DeliverEnv, worktree: Path, branch: str) -> tuple[str | None, str]:
    """Push the worktree's branch (force with lease). Returns (the remote head it may replace, the pushed commit).
    Shared by Done and the `ci` step. Raises RunFailure."""
    assert env.git is not None
    git = env.git
    previous: str | None = None  # None: the branch is new
    try:
        await _call(git.fetch, branch)
        previous = await _call(git.rev_parse, f"origin/{branch}")
    except RunFailure:
        previous = None
    for attempt in range(1, _TRIES + 1):
        try:
            await _call(git.push, worktree, branch, True)
            break
        except RunFailure as exc:
            if attempt == _TRIES or not _network_push_error(exc):
                raise
            env.emit("info", f"The push did not reach GitHub: retrying ({exc})")
            await _sleep(_RETRY_S * attempt)
    env.emit("git.push", f"Pushed {branch}", branch=branch)
    head = await _call(git.rev_parse, "HEAD", worktree)
    env.emit("info", f"Verified commit {head[:7]}", sha=head)
    return previous, head


async def open_pr(env: DeliverEnv, record: RunRecord, issue_title: str, branch: str, draft: bool = False) -> Delivered:
    """Open the run's PR (the title and body are the same for a draft and for Done). Raises RunFailure."""
    assert env.github is not None and record.issue is not None and record.base_branch is not None
    n = record.issue.number
    if record.stack_on is not None and record.stack_pr is not None:
        try:
            blocker = await asyncio.to_thread(env.github.get_pr, record.stack_pr)
        except GitHubError as exc:
            env.emit("info", f"Could not read the base PR #{record.stack_pr} before opening the PR: {exc}")
        else:
            if blocker.state == "merged":  # GitHub would answer 422 (base invalid): the run moves off it first (`ci_node`)
                raise RunFailure("github_error", f"Base #{record.stack_on} already merged: the run must move onto "
                                                 f"the repository's base branch before its PR opens on {record.base_branch}")
    # stacked umbrellas: `base_branch` is the blocker's branch, so the PR opens on top of the blocker's PR
    body = pr_body(env, record, record.stack_pr if record.stack_on is not None else None)
    args: tuple[Any, ...] = (branch, record.base_branch, f"{issue_title} (#{n})", body)
    if draft:
        args += (True,)
    created = None
    for attempt in range(1, _TRIES + 1):
        try:
            created = await _call(env.github.create_pr, *args)
            break
        except RunFailure as exc:
            if attempt == _TRIES or not _transient(exc):
                raise
            env.emit("info", f"GitHub did not answer while opening the PR: retrying ({exc})")
            await _sleep(_RETRY_S * attempt)
            # the request may have worked even though its answer never came: look before opening a second PR
            found = await _retry(env.github.find_pr, branch)
            if found is not None and found.state == "open":
                created = found
                break
    assert created is not None
    env.emit("pr.opened", f"Opened {'draft ' if draft else ''}PR #{created.number}", pr=created.number, url=created.url)
    return Delivered(PrRef(number=created.number, url=created.url), f"opened PR #{created.number}", "")


async def deliver(env: DeliverEnv, record: RunRecord, issue_title: str, pushed_head: str | None = None) -> Delivered:
    """Raises RunFailure (`no_changes`, `git_error`, `github_error`). `pushed_head`: the commit a passed `ci` step already
    pushed; when HEAD is still that commit nothing is pushed and the draft PR is marked ready."""
    if env.git is None or env.github is None:
        raise RunFailure("git_error" if env.git is None else "github_error", "Cannot deliver without a git repository and a GitHub repo")
    git, gh = env.git, env.github
    if record.issue is None or record.base_sha is None or record.base_branch is None or record.worktree is None:
        raise RunFailure("git_error", "Run has no worktree or base commit to deliver")
    n = record.issue.number
    worktree = env.paths.project.root / record.worktree
    branch = record.branch or issue_branch(n)

    if env.before_commit is not None:
        await env.before_commit()
    sha = await _call(git.commit_all, worktree, branch_commit_message(n, issue_title, FINAL_DETAIL))
    if sha:
        env.emit("git.commit", f"Committed leftover changes {sha[:7]}", sha=sha)
    if not await _call(git.has_diff, worktree, record.base_sha):
        raise RunFailure("no_changes", f"The branch has no changes compared to {record.base_branch}")
    head_now = await _call(git.rev_parse, "HEAD", worktree)
    previous: str | None = None  # the remote head this push may replace (None: the branch is new)
    if pushed_head is not None and pushed_head == head_now and record.kind != "feedback":
        head = head_now  # the `ci` step pushed this very commit (#393): nothing to push again
        env.emit("info", f"Commit {head[:7]} is already pushed and checked by CI")
    else:
        previous, head = await push_branch(env, worktree, branch)

    if record.kind == "feedback" and not (record.feedback is not None and record.feedback.kind == "verify"):
        # (a Prod verify fix run is not a reply: the PR it fixes is merged, so it opens a new one)
        if record.feedback is None:
            raise RunFailure("github_error", "Feedback run has no PR to reply on")
        pr_number = record.feedback.pr_number
        if record.stack_on is None and record.base_branch is not None:
            pr_now = await _call(gh.get_pr, pr_number)  # #1489: the run moved off a merged blocker: its PR follows
            if pr_now.state == "open" and pr_now.base != record.base_branch and pr_now.base.startswith("mifal/issue-"):
                await _call(gh.update_pr_base, pr_number, record.base_branch)
                env.emit("info", f"Retargeted PR #{pr_number} onto {record.base_branch}", pr=pr_number)
        await _call(gh.create_comment, pr_number, feedback_comment(env, record))
        env.emit("pr.replied", f"Replied on PR #{pr_number}", pr=pr_number)
        pr = record.pr or PrRef(number=pr_number, url=pr_url_from_issue(record.issue.url, pr_number))
        return Delivered(pr=pr, summary=f"pushed · replied on PR #{pr_number}", sha=head)

    await _score_diff(env, record, worktree, head)
    existing = await _call(gh.find_pr, branch)
    if existing is not None and existing.state == "open":
        env.emit("info", f"Reusing open PR #{existing.number}")
        if record.stack_on is None and existing.base != record.base_branch and (
                existing.base.startswith("mifal/issue-") or integration.is_branch(record.base_branch)):
            # still on a merged blocker's branch: the run moved onto the base branch (GitHub may not have retargeted it)
            await _call(gh.update_pr_base, existing.number, record.base_branch)
            env.emit("info", f"Retargeted PR #{existing.number} onto {record.base_branch}", pr=existing.number)
        if existing.draft:  # opened by the `ci` step: ready for review now, with the body of the finished run
            try:
                await _call(undraft, gh, existing.number)
                env.emit("info", f"Marked PR #{existing.number} ready for review", pr=existing.number)
            except RunFailure as exc:  # CI passed: the PR stays a draft for a person to mark ready
                env.emit("warning", f"Could not mark PR #{existing.number} ready for review (it stays a draft): {exc}")
            fresh = pr_body(env, record, record.stack_pr if record.stack_on is not None else None)
            try:
                await _call(gh.update_pr_body, existing.number, fresh)
                existing = existing.model_copy(update={"body": fresh})
            except RunFailure as exc:
                env.emit("warning", f"Could not update the body of PR #{existing.number}: {exc}")
        if record.where_to_look is not None:
            # a later round may change the lists: only the marked block is replaced, the person's edits stay
            body = replace_block(existing.body, render_markdown(record.where_to_look))
            if body != existing.body:
                try:
                    await _call(gh.update_pr_body, existing.number, body)
                except RunFailure as exc:
                    env.emit("warning", f"Could not refresh the Where to look block of PR #{existing.number}: {exc}")
        if previous is not None and previous != head and not await _call(git.is_ancestor, previous, head, worktree):
            note_replaced(env, record, existing.number, previous, head)
        return Delivered(PrRef(number=existing.number, url=existing.url), f"updated PR #{existing.number}", head)
    created = await open_pr(env, record, issue_title, branch)
    return Delivered(created.pr, created.summary, head)


COMMENT_LIMIT = 60_000


def _reviewer_steps(record: RunRecord) -> list[StepRecord]:
    """The latest finished step of every reviewer node in the run (one per node), in step order."""
    latest: dict[str, StepRecord] = {}
    for s in sorted(record.steps, key=lambda s: s.index):
        if s.node_type == "agent" and s.role == "reviewer" and is_succeeded_or_failed(s.status):
            latest[s.node_id] = s
    return sorted(latest.values(), key=lambda s: s.index)


def rerun_comment(env: DeliverEnv, record: RunRecord) -> str:
    """The "Reviews (rerun)" PR comment: a table per reviewer, then every finding, blocking first."""
    steps = _reviewer_steps(record)
    out = ["## Reviews (rerun)", "", f"mifal ran the reviews again (run {record.seq}).", ""]
    out += ["| Reviewer | Verdict | Blocking | Should fix |", "|---|---|---|---|"]
    findings: list[tuple[int, str, Any]] = []
    order = {"blocking": 0, "should_fix": 1, "nice_to_have": 2}
    for s in steps:
        blocking, should_fix = _counts(env, record, s)
        out.append(f"| {_cell(s.node_name)} | {s.verdict or s.status} | {blocking} | {should_fix} |")
        raw = _read(env.paths.step_dir(record.ticket, record.seq, s.id) / VERDICT_JSON)
        try:
            verdict = VerdictOutput.model_validate(json.loads(raw))
        except ValueError:
            continue
        findings += [(order[f.severity], s.node_name, f) for f in verdict.findings]
    findings.sort(key=lambda x: x[0])  # stable: reviewer order is kept inside a severity
    if findings:
        out += ["", "### Findings", ""]
        for _, name, f in findings:
            where = f" `{f.file}{f':{f.line}' if f.line else ''}`" if f.file else ""
            out.append(f"- **{f.severity.replace('_', ' ')}** ({_cell(name)}){where}: {_cell(f.summary)}")
            if f.fix:
                out.append(f"  - Fix: {_cell(f.fix)}")
    out += ["", f"Total: {fmt_duration(_elapsed_ms(record))} · ${record.cost_usd:.2f}", "", "_Generated by mifal_"]
    text = "\n".join(out) + "\n"
    if len(text) > COMMENT_LIMIT:
        tail = "\n…(truncated)\n\n_Generated by mifal_\n"
        text = text[: COMMENT_LIMIT - len(tail)].rstrip() + tail
    return text


async def post_rerun_comment(env: DeliverEnv, record: RunRecord) -> None:
    """Post the rerun's one comment on the PR. Never pushes and never edits the PR body. Raises RunFailure."""
    if env.github is None:
        raise RunFailure("github_error", "Cannot comment without a GitHub repo")
    if record.pr is None:
        raise RunFailure("github_error", "The run has no PR to comment on")
    await _call(env.github.create_comment, record.pr.number, rerun_comment(env, record))
    env.emit("pr.replied", f"Posted the rerun reviews on PR #{record.pr.number}", pr=record.pr.number)
