"""The `ci` check node, "GitHub CI" (#393, docs/ci.md, docs/workflows.md).

After Run tests it pushes the branch, opens the PR as a draft when there is none, and waits for the required checks of the
pushed commit. Green is `pass`. A red run is read like the merge stage reads it (`merge_ci.read_report`): when every failing
test is known flaky, or no test failed at all (setup, timeout, runner), the failed jobs are re-run once per commit. Anything
else is `fail`, with the failing tests and their messages in the step's result, so the Coder gets them like a local Run
tests failure. The step takes no CPU slot: it only waits."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from .. import flaky
from .. import merge_ci
from .. import merge_manager as mm
from ..schemas import CheckNode, CheckRunResult, PrRef, RunRecord, StepRecord
from .deliver import DeliverEnv, RunFailure, _call, _retry, _transient, note_replaced, open_pr, push_branch
from .ports import GhCheck, GitError, GitHubError, GitHubRateLimited, is_transient
from .paths import RESULT_JSON, issue_branch
from .stack import move_onto_base, unstack_record

if TYPE_CHECKING:
    from .executor import RunExecutor

log = logging.getLogger("mifal.ci")

#: how often GitHub's answer for the PR head is read right after the push (it can lag a moment behind the push)
_SYNC_POLLS = 5
_SYNC_S = 2.0
#: after a re-run, the old (finished) state may still show for a moment: wait this long for a change before trusting it
_RERUN_SETTLE_S = 120.0
#: GitHub requests in a row that may fail (timeout, dropped connection, 5xx) before the step gives up, and the backoff cap
_GITHUB_ERRORS_MAX = 5
_BACKOFF_CAP_S = 60.0

#: the clock and the sleep of the wait, so tests run it without real waits
_clock = time.monotonic
_sleep = asyncio.sleep


def counted_checks(checks: list[GhCheck], required: list[str]) -> list[GhCheck]:
    """The checks the step waits for: the repo's required checks that exist on the commit, else all of the PR's checks
    (the quarantine job never counts)."""
    rest = mm.counted(checks)
    named = [c for c in rest if c.name in set(required)]
    return named or rest


def _snapshot(checks: list[GhCheck]) -> frozenset[tuple[str, str, str]]:
    return frozenset((c.name, c.state, c.completed_at) for c in checks)


def pr_number_of(record: RunRecord) -> int | None:
    if record.pr is not None:
        return record.pr.number
    return record.feedback.pr_number if record.feedback is not None else None


async def run(ex: "RunExecutor", step: StepRecord) -> str:
    """Push, wait and judge. Returns `pass` or `fail`; raises RunFailure when GitHub or git cannot be used at all."""
    env, r = ex.env, ex.record
    git, gh = env.ports.git, env.ports.github
    node = ex.graph.nodes[step.node_id] if ex.graph is not None else None
    if git is None or gh is None or r.issue is None or r.worktree is None or r.base_sha is None:
        raise RunFailure("github_error", "The GitHub CI step needs a git repository and a GitHub repo")
    step.check_kind = "ci"
    rerun_flaky = node.rerun_flaky if isinstance(node, CheckNode) else True
    rules = await asyncio.to_thread(mm.get_rules, env.engine, r.workflow_id or "")
    minutes = (node.wait_max_min if isinstance(node, CheckNode) else None) or rules.checks_max_wait_min
    worktree = env.project.root / r.worktree
    branch = r.branch or f"mifal/issue-{r.issue.number}"
    denv = DeliverEnv(paths=ex.paths, git=git, github=gh, emit=ex._event)

    # ---- push, and open the PR as a draft --------------------------------------------------------
    moved = False
    async with env.git_lock:
        sha = await _call(git.commit_all, worktree, f"mifal(#{r.issue.number}): final changes")
        if sha:
            ex._event("git.commit", f"Committed leftover changes {sha[:7]}", sha=sha)
        if r.stack_on is not None and r.kind in ("issue", "feedback"):
            outcome = await _move_off_merged_base(ex, step, worktree)
            if outcome == "fail":
                return "fail"
            moved = outcome == "moved"
        if not await _call(git.has_diff, worktree, r.base_sha):
            raise RunFailure("no_changes", f"The branch has no changes compared to {r.base_branch}")
        previous, local_head = await push_branch(denv, worktree, branch)
        number = pr_number_of(r)
        existing = await _retry(gh.find_pr, branch) if number is None else None
        if existing is not None and existing.state == "open":
            number = existing.number
            r.pr = PrRef(number=existing.number, url=existing.url)
        if number is None:
            if r.kind == "feedback":
                raise RunFailure("github_error", "Feedback run has no PR to wait for CI on")
            await ex._refresh_where_to_look()
            opened = await open_pr(denv, r, r.issue.title, branch, draft=True)
            r.pr = opened.pr
            number = opened.pr.number if opened.pr is not None else None
        elif previous is not None and previous != local_head and not await _call(git.is_ancestor, previous, local_head, worktree):
            note_replaced(denv, r, number, previous, local_head)
        if number is not None and r.stack_on is None and r.base_branch is not None:
            pr_now = await _call(gh.get_pr, number)  # the PR still on a merged blocker's branch (or already moved by GitHub)
            if pr_now.state == "open" and pr_now.base != r.base_branch and (moved or pr_now.base.startswith("mifal/issue-")):
                await _call(gh.update_pr_base, number, r.base_branch)
                ex._event("info", f"Retargeted PR #{number} onto {r.base_branch}", pr=number)
    if number is None:
        raise RunFailure("github_error", "The GitHub CI step has no PR to wait on")
    ex._save()

    head = await _pr_head(ex, step, number, local_head, _clock() + minutes * 60.0)
    short = head[:7]
    step.ci_heads = list(dict.fromkeys([local_head, head]))
    ex._event("info", f"Waiting for CI on {short}", step=step.id, pr=number)
    return await _wait(ex, step, number, head, local_head, minutes, rerun_flaky, rules.required_checks)


async def _move_off_merged_base(ex: "RunExecutor", step: StepRecord, worktree: Any) -> str | None:
    """A stacked run whose blocker merged (or whose branch is gone) while the run worked moves onto the repo's base
    branch before anything is pushed, as the Stacker does for an idle run (`stack.move_onto_base`): rebase, record the new
    base, clear `stack_on`, write `stack.retargeted`. Call under the git lock. Returns `moved`, None (nothing to do, or the
    blocker could not be read: go on as before) or `fail` (the rebase conflicts: the Coder resolves it)."""
    env, r = ex.env, ex.record
    git, gh = env.ports.git, env.ports.github
    assert git is not None and gh is not None and r.stack_on is not None
    try:
        merged = r.stack_pr is not None and (await _call(gh.get_pr, r.stack_pr)).state == "merged"
        if not merged and await _call(git.remote_branch_exists, issue_branch(r.stack_on)):
            return None  # the blocker is still open: the PR opens on its branch
        base = env.settings.base_branch or (await _call(gh.repo)).default_branch
        await _call(git.fetch, base)
        head = await _call(git.rev_parse, "HEAD", worktree)
        outcome, files = await move_onto_base(git, worktree, base, r.stack_base_sha, head, in_run=True)
        if outcome == "conflict":
            return _conflict_to_coder(ex, step, base, files)
        new_base_sha = await _call(git.merge_base, f"origin/{base}", "HEAD", worktree)
        new_head = await _call(git.rev_parse, "HEAD", worktree)
    except (RunFailure, GitError) as exc:
        if isinstance(exc, RunFailure) and exc.reason not in ("git_error", "github_error"):
            raise
        ex._event("warning", f"Could not check or move off base #{r.stack_on}: {exc}", step=step.id)
        return None
    was = r.stack_on
    unstack_record(r, base, new_base_sha)
    ex._diff_snap = None
    ex._event("stack.retargeted", f"Retargeted onto {base} (was stacked on #{was})", base=base, sha=new_head)
    ex._save()
    return "moved"


def _conflict_to_coder(ex: "RunExecutor", step: StepRecord, base: str, files: list[str]) -> str:
    """The rebase onto the base branch conflicts: back to the Coder on the step's `fail` edge, with the files."""
    found = ex._fail_coder(step.node_id)
    if found is None:
        raise RunFailure("git_error", f"Moving onto {base} conflicts in {', '.join(files[:10])} and no Coder follows {step.node_name}")
    coder = found[0]
    names = "\n".join(f"- `{f}`" for f in files)
    ex._conflict_files = list(files)
    ex._node_change[coder.id] = (
        f"**Move the branch onto `{base}` and resolve the conflicts.** The base PR merged while this run worked, so the "
        f"branch must leave the stacked base. mifal tried `git rebase --onto origin/{base}` and it conflicts in:\n{names}\n\n"
        f"Merge `origin/{base}` into the branch, resolve these files, and commit."
    )
    why = f"Moving onto {base} conflicts in {', '.join(files[:5])}"
    step.summary = why
    _write(ex, step, CheckRunResult(status="fail", summary=why, details={"conflicts": files}))
    ex._event("error", f"{why}: the Coder resolves it", step=step.id)
    return "fail"


@dataclass
class _Flaky:
    """GitHub requests in a row that got no answer."""

    errors_in_row: int = 0


async def _poll(ex: "RunExecutor", step: StepRecord, flaky_: _Flaky, deadline: float, fn: Any, *args: Any) -> Any:
    """`_call` for a poll: a timeout, a dropped connection or a 5xx is "no answer this poll" and is tried again with a
    backoff; after `_GITHUB_ERRORS_MAX` in a row, or past the wait deadline, the step fails. A rate limit waits for its
    reset. Any other error (401, 403, 404, 422, ...) fails at once with GitHub's text."""
    while True:
        try:
            out = await _call(fn, *args)
        except RunFailure as exc:
            cause = exc.__cause__
            if isinstance(cause, GitHubRateLimited):
                now = datetime.now(timezone.utc)
                wait = (cause.reset_at - now).total_seconds() + 5 if cause.reset_at is not None else 60.0
                wait = max(1.0, min(wait, max(deadline - _clock(), 1.0)))
                if _clock() > deadline:
                    raise RunFailure("github_error", str(exc), step.id) from cause
                step.summary = f"GitHub's rate limit is used up: waiting {int(wait)}s"
                ex._save(step)
                await _sleep(wait)
                continue
            if not _transient(exc):
                raise
            flaky_.errors_in_row += 1
            n = flaky_.errors_in_row
            if n == 1:
                ex._event("info", "GitHub did not answer: retrying", step=step.id)
            if n >= _GITHUB_ERRORS_MAX or _clock() > deadline:
                raise RunFailure("github_error", f"GitHub did not answer {n} times in a row: {exc}", step.id) from cause
            step.summary = f"GitHub did not answer ({n} of {_GITHUB_ERRORS_MAX}): retrying"
            ex._save(step)
            await _sleep(min(mm._WAIT_INTERVAL_S * 2 ** (n - 1), _BACKOFF_CAP_S))
            continue
        flaky_.errors_in_row = 0
        return out


_UNREADABLE_POLLS = 3  # polls to wait for a readable CI report before judging a red run without it


async def _pr_head(ex: "RunExecutor", step: StepRecord, number: int, local_head: str, deadline: float) -> str:
    """The commit GitHub reports for the PR once the push shows (it can lag a moment); else the pushed commit."""
    gh = ex.env.ports.github
    assert gh is not None
    sha = ""
    for i in range(_SYNC_POLLS):
        pr = await _poll(ex, step, _Flaky(), deadline, gh.get_pr, number)
        sha = pr.head_sha
        if not sha or sha == local_head:
            break
        if i < _SYNC_POLLS - 1:
            await _sleep(_SYNC_S)
    return sha or local_head


async def _wait(
    ex: "RunExecutor", step: StepRecord, number: int, head: str, local_head: str, minutes: int, rerun_flaky: bool,
    required: list[str],
) -> str:
    r, env = ex.record, ex.env
    gh = env.ports.github
    assert gh is not None
    short = head[:7]
    deadline = _clock() + minutes * 60.0
    failed_before: dict[str, int] = {}  # tests that failed before the re-run of this head
    flaky_ = _Flaky()
    unread = [0]  # polls in a row where the CI report could not be read
    settle: tuple[frozenset[tuple[str, str, str]], float] | None = None  # (state before the re-run, when it was asked)
    while True:
        checks = await _poll(ex, step, flaky_, deadline, gh.list_checks, head)
        sel = counted_checks(checks, required)
        done = sum(1 for c in sel if c.state != "pending")
        step.ci_checks = [done, len(sel)]
        waiting = f"Waiting for CI on {short}: {done} of {len(sel)} done" if sel else f"Waiting for CI to start on {short}"
        if r.ci_reruns.get(head):
            waiting += " (failed jobs re-run)"
        if step.summary != waiting:
            step.summary = waiting
            ex._save(step)
        pr = await _poll(ex, step, flaky_, deadline, gh.get_pr, number)
        if pr.head_sha and pr.head_sha != head and pr.head_sha == local_head:
            # GitHub was slow to show the pushed commit: it has caught up, so watch that one
            head, short = local_head, local_head[:7]
            step.ci_heads = list(dict.fromkeys([local_head, head]))
            settle = None
            continue
        if pr.head_sha and pr.head_sha != head:
            return _fail(ex, step, f"A new commit {pr.head_sha[:7]} arrived on the PR while CI ran on {short}", head, [], {})
        settled = sel and all(c.state != "pending" for c in sel)
        if settled and settle is not None and _snapshot(sel) == settle[0] and _clock() - settle[1] < _RERUN_SETTLE_S:
            settled = False  # the re-run has not shown up in the checks yet
        if settled:
            settle = None
            if all(c.state == "success" for c in sel):
                return await _green(ex, step, number, head, local_head, failed_before)
            outcome = await _red(ex, step, number, head, sel, rerun_flaky, failed_before, unread, flaky_, deadline)
            if outcome == "wait":
                settle = (_snapshot(sel), _clock())
            elif outcome != "again":
                return outcome
        elif _clock() > deadline:
            if not sel:
                why = f"No CI check started on {short} within {minutes} minutes"
                if not merge_ci.run_id_of(checks)[0]:
                    step.failure_category = "environment"
                    why += ": the repo has no CI that runs on pull requests"
            else:
                why = f"CI did not finish on {short} within {minutes} minutes: {done} of {len(sel)} done"
            return _fail(ex, step, why, head, [], {})
        await _sleep(mm._WAIT_INTERVAL_S)


async def _read(ex: "RunExecutor", head: str, prior: dict[str, int]) -> merge_ci.ReportRead:
    gh = ex.env.ports.github
    try:
        return await merge_ci.read_report(gh, head, prior)
    except GitHubError as exc:
        ex._event("warning", f"Could not read the CI report of {head[:7]}: {exc}")
        return merge_ci.ReportRead(merge_ci.CiScan(), unreadable=True)


async def _green(
    ex: "RunExecutor", step: StepRecord, number: int, head: str, local_head: str, failed_before: dict[str, int],
) -> str:
    """Every check passed. The tests that failed and passed (the job's own retry, or the re-run) go to the flaky registry."""
    r, env = ex.record, ex.env
    read = await _read(ex, head, failed_before)
    flakes = [f[0] for f in read.flakes]
    for test_id in flakes:
        try:
            await asyncio.to_thread(
                flaky.record_flake, env.engine, flaky.clean_id(test_id), pr=number, head=head, run_url=read.scan.run_url,
                source="pr", run=f"{r.ticket}/{r.seq}", step=step.id,
            )
        except Exception:  # noqa: BLE001 - the registry never fails a green run
            log.exception("could not record the flake %s", test_id)
    step.ci_flaky = sorted(flakes)
    step.ci_reran = bool(r.ci_reruns.get(head))
    step.summary = f"CI passed on {head[:7]}" + (" after re-running the failed jobs" if step.ci_reran else "")
    if flakes:
        step.summary += f" · {len(flakes)} flaky test{'s' if len(flakes) != 1 else ''} recorded"
    ex._event("info", step.summary, step=step.id)
    result = CheckRunResult(
        status="pass", summary=step.summary,
        details={"head": head, "run_url": read.scan.run_url, "reran": step.ci_reran, "flaky": step.ci_flaky},
    )
    _write(ex, step, result)
    return "pass"


async def _red(
    ex: "RunExecutor", step: StepRecord, number: int, head: str, sel: list[GhCheck], rerun_flaky: bool,
    failed_before: dict[str, int], unread: list[int], flaky_: _Flaky, deadline: float,
) -> str:
    """Every check ended and one failed. Returns `fail`, `wait` (the failed jobs were re-run) or `again` (look again next poll)."""
    r, env = ex.record, ex.env
    gh = env.ports.github
    assert gh is not None
    read = await _read(ex, head, failed_before)
    if read.unreadable and unread[0] < _UNREADABLE_POLLS:  # a GitHub hiccup is not a verdict: look again next poll
        unread[0] += 1
        return "again"
    unread[0] = 0
    ids = list(read.failed_now)
    known = await asyncio.to_thread(flaky.known_flaky, env.engine, ids) if ids else {}
    only_flaky = len(known) == len(ids)  # also true with no failing test: setup, timeout or runner failure
    step.ci_flaky = sorted(known)
    run_id = read.scan.run_id
    if rerun_flaky and only_flaky and run_id is not None and r.ci_reruns.get(head, 0) < merge_ci.RERUN_LIMIT:
        try:
            await asyncio.to_thread(gh.rerun_failed_jobs, run_id)
            flaky_.errors_in_row = 0
        except GitHubError as exc:
            if merge_ci._already_running(exc):  # the run has not completed yet: not a failure, and not a used re-run
                return "again"
            if is_transient(exc):  # GitHub did not answer: look again next poll (the polls count the streak)
                flaky_.errors_in_row += 1
                if flaky_.errors_in_row >= _GITHUB_ERRORS_MAX or _clock() > deadline:
                    raise RunFailure("github_error", f"GitHub did not answer {flaky_.errors_in_row} times in a row: {exc}", step.id) from exc
                ex._event("info", "GitHub did not answer: retrying", step=step.id)
                return "again"
            raise RunFailure("github_error", f"Could not re-run the failed jobs of {head[:7]}: {exc}", step.id) from exc
        r.ci_reruns[head] = r.ci_reruns.get(head, 0) + 1
        failed_before.update(read.failed_now)
        step.ci_reran = True
        why = "the known flaky tests " + ", ".join(sorted(known)) if ids else "no test failed (setup, timeout or runner)"
        ex._event("info", f"Re-running the failed jobs of {head[:7]}: {why}", step=step.id)
        ex._save(step)
        return "wait"
    return _fail(ex, step, None, head, ids, read.excerpts, read)


def _fail(
    ex: "RunExecutor", step: StepRecord, why: str | None, head: str, ids: list[str], excerpts: dict[str, str],
    read: merge_ci.ReportRead | None = None,
) -> str:
    short = head[:7]
    if why is None:  # a red run
        names = read.scan.job if read is not None else ""
        listing = ", ".join(ids) if ids else (f"failed jobs: {names}" if names else "no failing test could be read")
        why = f"CI failed on {short}: {listing}"
    step.summary = why
    details: dict[str, Any] = {
        "head": head, "reran": step.ci_reran, "known_flaky": step.ci_flaky,
        "failing": [{"test": t, "message": excerpts.get(t, "")} for t in ids],
    }
    if read is not None:
        details.update(run_url=read.scan.run_url, failed_jobs=read.scan.job, excerpt=read.scan.excerpt)
    result = CheckRunResult(status="fail", summary=why, details=details, failed_tests=ids or None)
    _write(ex, step, result)
    ex._event("error", why, step=step.id)
    return "fail"


def _write(ex: "RunExecutor", step: StepRecord, result: CheckRunResult) -> None:
    step_dir = ex.paths.step_dir(ex.record.ticket, ex.record.seq, step.id)
    ex.redactor.write_text(step_dir / RESULT_JSON, result.model_dump_json(indent=1))
    step.files.result = RESULT_JSON
