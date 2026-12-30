"""The `ci` check node, "GitHub CI" (#393, docs/ci.md, docs/workflows.md).

After Run tests it pushes the branch, opens the PR as a draft when there is none, and waits for the required checks of the
pushed commit. Green is `pass`. A red run is read like the merge stage reads it (`merge_ci.read_report`): when every failing
test is known flaky, or no test failed at all (setup, timeout, runner), the failed jobs are re-run once per commit. Anything
else is `fail`, with the failing tests and their messages in the step's result, so the Coder gets them like a local Run
tests failure. The step takes no CPU slot: it only waits. A run still stacked on an open blocker pushes and passes without
waiting: its PR targets the blocker's branch, where no workflow runs (#922)."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from .. import flaky, flaky_guard, stability
from .. import merge_ci
from .. import merge_manager as mm
from ..schemas import CheckNode, CheckRunResult, CiOpenFailure, CiRerunNote, JoinNode, PrRef, RunRecord, StepRecord
from . import ci_failures, ci_main, ci_triggers, finding_merge, flaky_section, junit
from .deliver import DeliverEnv, RunFailure, _call, _retry, _transient, note_replaced, open_pr, push_branch
from .ports import GhCheck, GitError, GitHubError, GitHubRateLimited, is_transient
from .commit_msg import FINAL_DETAIL, branch_commit_message
from .paths import RESULT_JSON, issue_branch
from .stack import carried_anywhere, carried_upstream, move_onto_base, unstack_record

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

#: #1373: how long a green step waits for the `stability` job of the repo, and how many Coder rounds an unstable changed test gets
_STABILITY_WAIT_S = 300.0
_STABILITY_ROUNDS_MAX = 2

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
    """Push, wait and judge. Returns `pass` or `fail`; raises RunFailure when GitHub or git cannot be used at all. Main was
    brought in while the step waited for it to lose a failure it has too (#1507): the new head is pushed and waited for."""
    while True:
        outcome = await _push_and_wait(ex, step)
        if outcome != "moved":
            return outcome


async def _push_and_wait(ex: "RunExecutor", step: StepRecord) -> str:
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
    denv = DeliverEnv(paths=ex.paths, git=git, github=gh, emit=ex._event, before_commit=ex.contract_before_commit)

    # ---- push, and open the PR as a draft --------------------------------------------------------
    moved = False
    await ci_failures.refresh(ex, final=True)  # #1481: failures of an early-ended CI step that came in while the Coder worked
    async with env.git("pushing a run"):
        await ex.contract_before_commit()  # #1527
        sha = await _call(git.commit_all, worktree, branch_commit_message(r.issue.number, r.issue.title, FINAL_DETAIL))
        if sha:
            ex._event("git.commit", f"Committed leftover changes {sha[:7]}", sha=sha)
        was_stacked = r.stack_on is not None
        outcome, _changed = await move_before_push(ex, step, worktree)
        if outcome == "fail":
            return "fail"
        moved = was_stacked and outcome == "moved"
        if r.kind in ("issue", "feedback") and await _stray_to_coder(ex, step, worktree):
            return "fail"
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
    if r.stack_on is not None and r.kind in ("issue", "feedback"):
        # The PR targets the blocker's branch: the repo's workflows run for PRs to the base branch, so no check would
        # ever start. CI runs in the merge turn, once the PR is on the base branch (#922).
        step.summary = f"Stacked on #{r.stack_on}: CI is not run while stacked; it runs after the PR moves onto the base branch"
        step.ci_heads = [local_head]
        ex._event("info", step.summary, step=step.id, pr=number)
        ex._save()
        return "pass"
    ex._save()

    head = await _pr_head(ex, step, number, local_head, _clock() + minutes * 60.0)
    short = head[:7]
    step.ci_heads = list(dict.fromkeys([local_head, head]))
    ex._event("info", f"Waiting for CI on {short}", step=step.id, pr=number)
    return await _wait(ex, step, number, head, local_head, minutes, rerun_flaky, rules.required_checks, rules.ci_no_checks_min)


async def move_before_push(ex: "RunExecutor", step: StepRecord, worktree: Any) -> tuple[str | None, bool]:
    """The move onto the repo's base branch that must happen before a run's branch is pushed or its PR opens (#466, #1489):
    a stacked run whose blocker merged leaves the stacked base, a run that went on with the base branch drops the commits
    of a merged blocker. One function for the `ci` step and for the End step of a workflow without one. Call under the git
    lock. Returns the outcome (`moved`, `fail`: a conflict the Coder resolves, or None: nothing to do) and whether HEAD
    changed."""
    r, git = ex.record, ex.env.ports.git
    if git is None or r.kind not in ("issue", "feedback"):
        return None, False
    try:
        before = await _call(git.rev_parse, "HEAD", worktree)
    except RunFailure:
        before = None
    if r.stack_on is not None:
        outcome = await _move_off_merged_base(ex, step, worktree)
    else:
        outcome = await _drop_carried_commits(ex, step, worktree)
    if outcome != "moved":
        return outcome, False
    return outcome, before is None or before != await _call(git.rev_parse, "HEAD", worktree)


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
            return _conflict_to_coder(ex, step, base, files, head, _MOVE_LEAD, f"Moving onto {base} conflicts in {', '.join(files[:5])}")
        new_base_sha = await _call(git.merge_base, f"origin/{base}", "HEAD", worktree)
        new_head = await _call(git.rev_parse, "HEAD", worktree)
    except (RunFailure, GitError) as exc:
        if isinstance(exc, _ConflictLoop) or (isinstance(exc, RunFailure) and exc.reason not in ("git_error", "github_error")):
            raise
        ex._event("warning", f"Could not check or move off base #{r.stack_on}: {exc}", step=step.id)
        return None
    was = r.stack_on
    unstack_record(r, base, new_base_sha)
    ex._diff_snap = None
    ex._event("stack.retargeted", f"Retargeted onto {base} (was stacked on #{was})", base=base, sha=new_head)
    ex._save()
    return "moved"


_MOVE_LEAD = (
    "**Move the branch onto `{base}` and resolve the conflicts.** The base PR merged while this run worked, so the "
    "branch must leave the stacked base. mifal tried `git rebase --onto origin/{base}` and it conflicts in:"
)


async def _drop_carried_commits(ex: "RunExecutor", step: StepRecord, worktree: Any) -> str | None:
    """A run that was stacked and went on with the base branch (the stack was dropped, #471, see #466) can still carry
    the commits of its blocker. When that blocker has merged (its branch is gone, or its PR merged), they are dropped.
    Carried commits are found wherever they sit in the branch (a subject naming another ticket, or a change already on the
    base, #929). When they are the leading commits and the branch has no merge commit they go the way the Stacker's
    bottom-up move drops them: `git rebase --onto origin/<base> <last carried commit>`. Otherwise the branch is rebuilt:
    `origin/<base>` is merged in (the Coder's earlier resolutions stay) and the tree becomes one commit on the base, as the
    merge stage does (docs/merge-stage.md); a conflict there goes to the Coder, the carried commits are never left in. The
    old head is kept at `refs/mifal/replaced/<ticket>-<sha>`. Call under the git lock. Returns `moved`, None (nothing to
    drop, or it could not be read: go on) or `fail` (the conflict goes to the Coder)."""
    env, r = ex.env, ex.record
    git, hub = env.ports.git, env.ports.github
    assert git is not None and hub is not None
    try:
        base = r.base_branch or env.settings.base_branch or (await _call(hub.repo)).default_branch
        await _call(git.fetch, base)
        ahead = await _call(git.commits_ahead, f"origin/{base}", "HEAD", worktree)
        carried, other = await asyncio.to_thread(carried_anywhere, git, worktree, base, r, ahead)
        if not carried:
            return None
        if other is not None and await _call(git.remote_branch_exists, issue_branch(other)):
            blocker = await _call(hub.find_pr, issue_branch(other))
            if blocker is None or blocker.state != "merged":
                return None  # the blocker is still open: its commits belong here
        old = await _call(git.rev_parse, "HEAD", worktree)
        upstream, leading, _ = await asyncio.to_thread(carried_upstream, git, worktree, base, r, ahead)
        merges = await _call(git.merge_commits, worktree, f"origin/{base}")
        if not merges and leading and set(leading) == set(carried):
            conflicted = await _call(git.rebase_onto, worktree, f"origin/{base}", upstream)
            if conflicted:
                await _call(git.rebase_abort, worktree)
                await _call(git.reset_hard, worktree, old)
                return _conflict_to_coder(
                    ex, step, base, list(conflicted), old, _MOVE_LEAD,
                    f"Dropping #{other}'s commits conflicts in {', '.join(conflicted[:5])}",
                )
        else:
            if not await _call(git.is_ancestor, f"origin/{base}", "HEAD", worktree):
                conflicted = await _call(git.merge_in, worktree, f"origin/{base}")
                if conflicted:
                    await _call(git.merge_abort, worktree)
                    await _call(git.reset_hard, worktree, old)
                    return _conflict_to_coder(
                        ex, step, base, list(conflicted), old, _REBUILD_LEAD,
                        f"Merging {base} into the branch to drop the carried commits conflicts in {', '.join(conflicted[:5])}",
                    )
            from .manager.facts import carried_subjects  # local: the manager imports the runtime

            own = next((subject for sha, subject, o in carried_subjects(ahead, r.ticket)
                        if o is None and sha not in carried and not subject.startswith("Merge ")), None)
            message = (f"{own or f'mifal(#{r.ticket})'}\n\nOne commit on {base}: the carried commits ({len(carried)}) and "
                       f"merge commits were dropped. The old head {old[:7]} is kept.")
            try:
                squashed = await _call(git.squash_onto, worktree, f"origin/{base}", message)
            except RunFailure as exc:
                await _put_back(git, worktree, old, exc)  # #1570: never leave the branch on the base with the work only staged
                raise
            if squashed is None:
                await _call(git.reset_hard, worktree, old)
                ex._event("warning", f"Nothing of the branch is left once the commits already on {base} are dropped", step=step.id)
                return None
        new_head = await _call(git.rev_parse, "HEAD", worktree)
        await _call(git.keep_ref, f"refs/mifal/replaced/{r.ticket}-{old[:7]}", old)
        r.base_sha = await _call(git.merge_base, f"origin/{base}", "HEAD", worktree)
    except (RunFailure, GitError) as exc:
        if isinstance(exc, (_ConflictLoop, _BranchNotRestored)) or (isinstance(exc, RunFailure) and exc.reason not in ("git_error", "github_error")):
            raise
        ex._event("warning", f"Could not check the branch for commits carried from another ticket: {exc}", step=step.id)
        return None
    ex._diff_snap = None
    from_ = f" from merged #{other}" if other is not None else " (their change is already on the base)"
    ex._event(
        "stack.retargeted", f"Dropped {len(carried)} commit(s) carried{from_}; the old head {old[:7]} is kept",
        base=base, sha=new_head,
    )
    ex._save()
    return "moved"


class _BranchNotRestored(RunFailure):
    """A squash failed and the branch could not be put back on its old head. The callers' "could not check: go on"
    handlers re-raise it: the step fails with the old commit in the text (#1570)."""


async def _put_back(git: Any, worktree: Any, old: str, cause: RunFailure) -> None:
    """After a failed squash, the branch is on its old head again: `squash_onto` puts back its own reset, and a merge of
    the base made before it is undone here. When that fails too, raise `_BranchNotRestored` with the full old sha."""
    try:
        if await _call(git.rev_parse, "HEAD", worktree) != old:
            await _call(git.reset_hard, worktree, old)
    except RunFailure as back:
        raise _BranchNotRestored(
            "git_error", f"{cause.message}; putting the branch back on its old head {old} failed too: {back.message}",
        ) from back


_REBUILD_LEAD = (
    "**Merge `origin/{base}` into the branch and resolve the conflicts.** The branch holds commits of another ticket "
    "(or merge commits) whose change is already on `{base}`; mifal drops them by merging `{base}` in and keeping one "
    "commit. The merge conflicts in:"
)


_STRAY_SUFFIXES = ("-e", ".orig", ".rej")


def stray_backup_files(names: list[str], exists: Any) -> list[str]:
    """The changed paths that are a backup file left by a tool (`sed -i -e` on macOS leaves `x.ts-e`, patch leaves `.orig`
    and `.rej`): the name ends in `-e`, `.orig` or `.rej` and the file without that suffix exists beside it. `exists` tells
    whether a path is there."""
    out = []
    for n in names:
        for suffix in _STRAY_SUFFIXES:
            if n.endswith(suffix) and len(n) > len(suffix) and exists(n) and exists(n[: -len(suffix)]):
                out.append(n)
                break
    return out


async def _stray_to_coder(ex: "RunExecutor", step: StepRecord, worktree: Any) -> bool:
    """New backup files in the branch go back to the Coder on the step's `fail` edge (the same way as a conflict, no CI
    retry used). Returns True when the step fails. Capped like conflicts: the same files twice fail the run."""
    git, r = ex.env.ports.git, ex.record
    assert git is not None and r.base_sha is not None
    try:
        # only files the branch adds: a backup-style file already in the repo is not ours to remove
        changed = [p for code, p, _old in await _call(git.changed_name_status, worktree, r.base_sha) if code == "A"]
    except (RunFailure, GitError) as exc:
        ex._event("warning", f"Could not check the branch for stray backup files: {exc}", step=step.id)
        return False
    stray = stray_backup_files(changed, lambda n: (worktree / n).exists())
    if not stray:
        return False
    why = f"The branch adds backup files: {', '.join(stray[:5])}"
    found = ex._fail_coder(step.node_id)
    if found is None:
        raise RunFailure("git_error", f"{why} and no Coder follows {step.node_name}")
    sig = f"stray:{','.join(sorted(stray))}"
    rounds = r.conflict_rounds.get(sig, 0) + 1
    r.conflict_rounds[sig] = rounds
    if rounds >= 2:
        msg = f"{why} again after the Coder's round: remove them by hand, then resume"
        step.summary = msg
        _write(ex, step, CheckRunResult(status="fail", summary=msg, details={"stray_files": stray}))
        ex._save()
        raise _ConflictLoop("git_error", msg, step.id)
    names = "\n".join(f"- `{f}`" for f in stray)
    ex._uncounted_fail = step.id
    ex._node_change[found[0].id] = (
        f"**Delete these backup files; they are not part of the change.** A tool left them beside the real file:\n{names}\n\n"
        "On macOS use `sed -i '' -e ...` (BSD sed takes the backup suffix as a separate argument; `sed -i -e` makes "
        "`file-e`), or `sed -i.bak` and remove the `.bak` file. Remove them and commit."
    )
    step.summary = why
    _write(ex, step, CheckRunResult(status="fail", summary=why, details={"stray_files": stray}))
    ex._event("error", f"{why}: the Coder removes them", step=step.id)
    return True


_CONFLICT_ROUNDS_MAX = 3  # conflicts sent to the Coder in one run, over all heads and file sets


class _ConflictLoop(RunFailure):
    """The same files conflict again after the Coder's round. The callers' "could not check: go on" handlers re-raise it."""


def _conflict_to_coder(ex: "RunExecutor", step: StepRecord, base: str, files: list[str], head: str, lead: str, why: str) -> str:
    """The branch conflicts with the base: back to the Coder on the step's `fail` edge, with the files. `lead` is the
    task's first paragraph (`{base}` is filled in), `why` the step's summary. No Coder after the step: the run fails."""
    found = ex._fail_coder(step.node_id)
    coder = found[0] if found is not None else ex._coder_before_end(step) if getattr(step, "node_type", None) == "end" else None  # the End step has no fail edge
    if coder is None:
        raise RunFailure("git_error", f"{why} and no Coder follows {step.node_name}")
    names = "\n".join(f"- `{f}`" for f in files)
    sig = f"{head}:{','.join(sorted(files))}"  # a Coder round that committed changes the head: only an unchanged one is a loop
    rounds = ex.record.conflict_rounds.get(sig, 0) + 1
    ex.record.conflict_rounds[sig] = rounds
    total = sum(v for k, v in ex.record.conflict_rounds.items() if not k.startswith("stray:"))  # stray rounds have their own
    # #579: the Coder's round did not clear it (same head, same files), or conflicts keep coming (a hard cap across all
    # heads, as conflicts use no retry): stop rather than loop
    if rounds >= 2 or total >= _CONFLICT_ROUNDS_MAX:
        msg = f"{why} again after the Coder's round in {', '.join(sorted(files))}: resolve it by hand, then resume"
        step.summary = msg
        _write(ex, step, CheckRunResult(status="fail", summary=msg, details={"conflicts": files}))
        ex._save()
        raise _ConflictLoop("git_error", msg, step.id)
    ex._uncounted_fail = step.id  # #579: a conflict is not a CI failure: no retry is used
    ex._conflict_files = list(files)
    ex._node_change[coder.id] = (
        f"{lead.format(base=base)}\n{names}\n\n"
        f"Merge `origin/{base}` into the branch (a merge is enough, a rebase is not required), resolve these files, and commit."
    )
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
    required: list[str], no_checks_min: int = 10,
) -> str:
    r, env = ex.record, ex.env
    gh = env.ports.github
    assert gh is not None
    short = head[:7]
    started = _clock()
    deadline = started + minutes * 60.0
    silent = False  # said that no CI started on this head
    conflict_checked = False  # git found no conflict although GitHub reports one (stale): not asked again for this head
    failed_before: dict[str, int] = {}  # tests that failed before the re-run of this head
    flaky_ = _Flaky()
    uncovered: str | None = None  # no pull_request workflow runs for the PR's base (#954); read once the PR is known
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
        pr = await _poll(ex, step, flaky_, deadline, gh.get_pr, number)
        if silent and not sel:
            waiting = step.summary or waiting  # keep the "No CI started" text while still empty
        elif silent:
            silent = False
        if step.summary != waiting:
            step.summary = waiting
            ex._save(step)
        if pr.head_sha and pr.head_sha != head and pr.head_sha == local_head:
            # GitHub was slow to show the pushed commit: it has caught up, so watch that one
            head, short = local_head, local_head[:7]
            step.ci_heads = list(dict.fromkeys([local_head, head]))
            settle = None
            continue
        if pr.head_sha and pr.head_sha != head:
            return _fail(ex, step, f"A new commit {pr.head_sha[:7]} arrived on the PR while CI ran on {short}", head, [], {})
        if (pr.mergeable is False or pr.mergeable_state == "dirty") and not checks and not conflict_checked:
            # GitHub runs no pull_request workflow for a PR it cannot merge: waiting would never end well (#471)
            files = await _pr_conflicts(ex, pr.base or r.base_branch or "main")
            if files:
                return _conflict_to_coder(
                    ex, step, pr.base or r.base_branch or "main", files, local_head, _PR_LEAD.format(number=number, base="{base}"),
                    f"PR #{number} conflicts with {pr.base or r.base_branch or 'main'} in: {', '.join(files[:10])}",
                )
            conflict_checked = True
        if not sel and not silent and _clock() - started >= no_checks_min * 60.0:
            silent = True
            if r.worktree is not None:
                uncovered = ci_triggers.uncovered_note(
                    ci_triggers.pr_workflows(env.project.root / r.worktree / ".github" / "workflows"), pr.base or r.base_branch or "main",
                )
            why = f"No CI started on {short} after {no_checks_min} min" + _no_ci_reasons(pr, checks, r.base_branch, uncovered)
            step.summary = why
            ex._event("warning", why, step=step.id, pr=number)
            ex._save(step)
            if uncovered and not merge_ci.run_id_of(checks)[0]:
                step.failure_category = "environment"  # waiting longer cannot help: the workflows do not run for this base
                return _fail(ex, step, why, head, [], {})
        settled = sel and all(c.state != "pending" for c in sel)
        if settled and settle is not None and _snapshot(sel) == settle[0] and _clock() - settle[1] < _RERUN_SETTLE_S:
            settled = False  # the re-run has not shown up in the checks yet
        if not settled and sel and (early := _early_reason(ex, step)) is not None:
            return await _end_early(ex, step, head, sel, failed_before, early)
        if settled:
            settle = None
            if all(c.state == "success" for c in sel):
                return await _green(ex, step, number, head, local_head, failed_before, checks)
            if await _only_other_contract_tests(ex, step, number, head, failed_before, sel):
                return await _green(ex, step, number, head, local_head, failed_before, checks)
            waited_before = r.ci_main_wait_s
            outcome = await _red(ex, step, number, head, sel, rerun_flaky, failed_before, unread, flaky_, deadline)
            deadline += r.ci_main_wait_s - waited_before  # #1507: the time spent waiting for main is not CI's
            if outcome == "wait":
                settle = (_snapshot(sel), _clock())
            elif outcome != "again":
                return outcome
        elif _clock() > deadline:
            if not sel:
                why = f"No CI check started on {short} within {minutes} minutes"
                if not merge_ci.run_id_of(checks)[0]:
                    step.failure_category = "environment"
                    why += _no_ci_reasons(pr, checks, r.base_branch, uncovered) or ": the repo has no CI that runs on pull requests"
            else:
                why, ids, excerpts = await _timeout_text(ex, step, head, sel, done, minutes, failed_before)
                return _fail(ex, step, why, head, ids, excerpts)
            return _fail(ex, step, why, head, [], {})
        await _sleep(mm._WAIT_INTERVAL_S)


_PR_LEAD = (
    "**PR #{number} conflicts with `{{base}}` and GitHub starts no CI for it.** Resolve the conflicts so the PR can be "
    "merged. mifal checked a merge of `origin/{{base}}` with the branch and found conflicts in:"
)


async def _pr_conflicts(ex: "RunExecutor", base: str) -> list[str]:
    """The files the PR branch conflicts with `origin/<base>` in (`git merge-tree`); [] when git finds none."""
    env, r = ex.env, ex.record
    git = env.ports.git
    assert git is not None and r.worktree is not None
    branch = r.branch or f"mifal/issue-{r.issue.number if r.issue else r.ticket}"
    async with env.git("checking a PR for conflicts"):
        await _call(git.fetch, base)
        return list(await _call(git.merge_conflicts, f"origin/{base}", f"origin/{branch}", env.project.root / r.worktree))


def _no_ci_reasons(pr: Any, checks: list[GhCheck], base: str | None = None, uncovered: str | None = None) -> str:
    """The usual reasons that no check starts, as a suffix for the "no CI" messages. `uncovered`: no pull_request
    workflow runs for the PR's base (`ci_triggers.uncovered_note`): that is the reason, the guesses are dropped."""
    if uncovered:
        return ": " + uncovered
    reasons = []
    if base and getattr(pr, "base", None) and pr.base != base:
        reasons.append(f"the PR targets `{pr.base}`, not `{base}`; the workflows may only run for PRs to `{base}`")
    if pr.mergeable is False or pr.mergeable_state == "dirty":
        reasons.append("the PR conflicts with its base")
    if pr.draft:
        reasons.append("the PR is a draft and the workflows may skip drafts")
    if not merge_ci.run_id_of(checks)[0]:
        reasons.append("the repo may have no workflow for pull requests, or its workflows filter these paths")
    return ": " + "; ".join(reasons) if reasons else ""


async def _read(ex: "RunExecutor", head: str, prior: dict[str, int]) -> merge_ci.ReportRead:
    gh = ex.env.ports.github
    try:
        return await merge_ci.read_report(gh, head, prior)
    except GitHubError as exc:
        ex._event("warning", f"Could not read the CI report of {head[:7]}: {exc}")
        return merge_ci.ReportRead(merge_ci.CiScan(), unreadable=True)


async def _green(
    ex: "RunExecutor", step: StepRecord, number: int, head: str, local_head: str, failed_before: dict[str, int],
    checks: list[GhCheck] | None = None,
) -> str:
    """Every check passed. The tests that failed and passed (the job's own retry, or the re-run) go to the flaky registry.
    A repo with a `stability` job then waits a little for it (#1373): a changed test it found not stable goes to the Coder."""
    r, env = ex.record, ex.env
    read = await _read(ex, head, failed_before)
    flakes = [f[0] for f in read.flakes]
    try:
        # #1006: like the merge stage: the mass-flake guard, the failure text, the fix ticket, the comment, the quarantine
        allowed = set(await asyncio.to_thread(
            flaky_guard.admit, env.engine, "pr", head, [flaky.clean_id(f) for f in flakes], retried=len(flakes),
            error=read.error or None, on_change=env.bus.attention, run=f"{r.ticket}/{r.seq}",
            event=lambda kind, msg: ex._event(kind, msg, step=step.id)))
        flakes = [f for f in flakes if flaky.clean_id(f) in allowed]
    except Exception:  # noqa: BLE001 - the registry never fails a green run
        log.exception("could not check the flaky tests of %s", head[:7])
        flakes = []
    for test_id, _source, both in read.flakes:
        if test_id not in flakes:
            continue
        text = str(read.excerpts.get(test_id, "")) or read.retried.get(test_id, "")
        await _record_flake(ex, step, number, head, read.scan.run_url, test_id, "pr", both, text)
    unstable_left = 0
    if checks is not None:
        outcome, recorded, unstable_left = await _stability_gate(ex, step, number, head, local_head, checks, read.scan.run_url)
        if outcome is not None:
            return outcome
        flakes += recorded
    ci_failures.clear(r)  # #1481: green on the newest version: nothing stays open, and this head's failure is not a "same failure" any more
    r.ci_signatures.clear()  # a green run in between: an older red version is no proof that this failure persists
    step.ci_flaky = sorted(flakes)
    step.ci_reran = bool(r.ci_reruns.get(head))
    step.summary = f"CI passed on {head[:7]}" + (" after re-running the failed jobs" if step.ci_reran else "")
    if flakes:
        step.summary += f" · {len(flakes)} flaky test{'s' if len(flakes) != 1 else ''} recorded"
    if unstable_left:
        step.summary += f" · {unstable_left} changed test{'s' if unstable_left != 1 else ''} still not stable"
    ex._event("info", step.summary, step=step.id)
    result = CheckRunResult(
        status="pass", summary=step.summary,
        details={"head": head, "run_url": read.scan.run_url, "reran": step.ci_reran, "flaky": step.ci_flaky},
    )
    _write(ex, step, result)
    return "pass"


async def _record_flake(
    ex: "RunExecutor", step: StepRecord, number: int, head: str, run_url: str, test_id: str, source: str, both: bool, text: str,
) -> None:
    """One flake of the run's CI step into the flaky machinery (the registry, the note, the fix ticket, the comment)."""
    r, env = ex.record, ex.env
    try:
        await merge_ci.record_ci_flake(
            env.engine, env.ports.github, env, env.ports.git, test_id, pr=number, head=head,
            run_url=run_url, source=source, both=both, excerpt=text, run=f"{r.ticket}/{r.seq}", step=step.id,
            label=flaky_guard.SOURCE_WORD[source], attention=env.bus.attention, brain_env=lambda: env,
            tickets=env.flake_tickets)
    except Exception:  # noqa: BLE001 - the registry never fails a green run
        log.exception("could not record the flake %s", test_id)


async def _stability_gate(
    ex: "RunExecutor", step: StepRecord, number: int, head: str, local_head: str, checks: list[GhCheck], run_url: str,
) -> tuple[str | None, list[str], int]:
    """#1373: the required checks are green and the repo has a `stability` job. Wait for it (at most `_STABILITY_WAIT_S`),
    read its report and judge the tests it found not stable. Returns `(outcome, recorded, left)`: `fail` when a test this PR
    added or changed goes back to the Coder; else None, the tests recorded as flaky and how many changed ones are left over
    the round cap. A job that is late, has no report, an unreadable one or one cut short changes nothing; so does any error."""
    if not any(c.name == mm.STABILITY_CHECK for c in checks):
        return None, [], 0
    try:
        return await _judge_stability(ex, step, number, head, local_head, checks, run_url)
    except Exception:  # noqa: BLE001 - the stability job only warns: nothing it does fails a green run
        log.exception("could not judge the stability report of %s", head[:7])
        return None, [], 0


async def _judge_stability(
    ex: "RunExecutor", step: StepRecord, number: int, head: str, local_head: str, checks: list[GhCheck], run_url: str,
) -> tuple[str | None, list[str], int]:
    r, env = ex.record, ex.env
    gh, git = env.ports.github, env.ports.git
    assert gh is not None and git is not None and r.worktree is not None
    job = next(c for c in checks if c.name == mm.STABILITY_CHECK)
    deadline = _clock() + _STABILITY_WAIT_S
    while job.state == "pending":
        if _clock() >= deadline:
            ex._event("info", f"The stability job of {head[:7]} is still running: not waiting longer", step=step.id)
            return None, [], 0
        step.summary = "Waiting for the stability job"
        ex._save(step)
        await _sleep(mm._WAIT_INTERVAL_S)
        job = next((c for c in await _call(gh.list_checks, head) if c.name == mm.STABILITY_CHECK), job)
    run_id, _url = merge_ci.run_id_of([job])
    if run_id is None:
        return None, [], 0
    report = stability.parse(await asyncio.to_thread(gh.run_report, run_id, merge_ci.STABILITY_REPORT))
    if report is None or not report.complete or not report.unstable:
        return None, [], 0
    worktree = env.project.root / r.worktree
    base = r.base_branch or env.settings.base_branch or "main"
    async with env.git("reading the tests the stability job found"):
        try:
            await _call(git.fetch, base)
            base_ref = await _call(git.merge_base, f"origin/{base}", local_head, worktree)
        except (RunFailure, GitError):
            base_ref = r.base_sha or ""
        changed: list[str] = []
        older: list[str] = []
        for tid in report.failures:
            kind = await _changed_or_older(ex, worktree, local_head, base_ref, tid)
            if kind == "changed":
                changed.append(tid)
            elif kind == "older":
                older.append(tid)
    coder = ex._fail_coder(step.node_id)
    capped = bool(changed) and (r.stability_rounds >= _STABILITY_ROUNDS_MAX or coder is None)
    # one batch through the mass-flake guard: the older tests, and the changed ones when no Coder round is left
    recorded = await _record_unstable(ex, step, number, head, run_url, older + (changed if capped else []), report)
    if not changed:
        return None, recorded, 0
    if capped:
        why = f"{len(changed)} changed test{'s' if len(changed) != 1 else ''} still not stable: {', '.join(changed[:5])}"
        ex._event("warning", why + (" after the Coder's rounds" if coder is not None else ""), step=step.id, pr=number)
        return None, recorded, len(changed)
    r.stability_rounds += 1
    ex._uncounted_fail = step.id  # not a CI failure: no retry of the fail edge is used
    lines = []
    failing = []
    for tid in changed:
        where = ", ".join(report.failures[tid][:4])
        text = report.text.get(tid, "").strip()
        lines.append(f"- `{tid}` failed in: {where}\n```\n{text[-1200:]}\n```")
        failing.append({"test": tid, "message": f"failed in: {where}\n{text}"})
    replay = ("\n\nPlain run N draws its random numbers with `MIFAL_TEST_SEED=N`: replay a failed run with that variable set "
              "to its number (`MIFAL_TEST_SEED=3 uv run pytest <test>`).")
    if report.seed is not None and report.chaos_delay:
        replay += (f"\n\nThe round with delays used seed {report.seed}. Replay it from `server/`: "
                  f"`PYTHONPATH=\"tests${{PYTHONPATH:+:$PYTHONPATH}}\" uv run pytest -p chaos --chaos-delay {report.chaos_delay:g} "
                  f"--chaos-seed {report.seed} {' '.join(changed[:3])}`.")
    rules = await asyncio.to_thread(flaky_section.for_repo, env.project, env.engine)  # #1518; "" without a test command
    ex._node_change[coder[0].id] = (
        "**A test this PR added or changed is not stable.** The stability job ran the changed test files "
        f"{report.runs} times without a retry and once with random delays, and these tests failed:\n\n" + "\n".join(lines) + replay
        + "\n\nFind the cause and fix it (docs/flaky-tests.md, \"What made the tests flaky\"): wait for the event, not for a "
        "while; use `timing.StillClock`; check the field that matters, not a whole dump. Do not skip, retry or loosen the test."
        + (f"\n\n{rules}" if rules else ""))
    step.summary = f"{len(changed)} changed test{'s' if len(changed) != 1 else ''} not stable: {', '.join(changed[:5])}"
    _write(ex, step, CheckRunResult(
        status="fail", summary=step.summary, failed_tests=changed,
        details={"head": head, "seed": report.seed, "failing": failing, "older_recorded": recorded, "run_url": run_url}))
    ex._event("error", step.summary + ": the Coder fixes them", step=step.id, pr=number)
    return "fail", recorded, 0


async def _record_unstable(
    ex: "RunExecutor", step: StepRecord, number: int, head: str, run_url: str, tids: list[str], report: stability.Report,
) -> list[str]:
    """Tests the stability job found not stable go to the flaky registry through the guard, as one batch (so that a broken
    round with many failures trips the mass-flake guard); the ids recorded."""
    r, env = ex.record, ex.env
    if not tids:
        return []
    ids = [flaky.clean_id(t) for t in tids]
    try:
        allowed = set(await asyncio.to_thread(
            flaky_guard.admit, env.engine, "stability", head, ids, retried=len(ids),
            excerpts={t: report.text.get(o, "") for t, o in zip(ids, tids)}, on_change=env.bus.attention,
            run=f"{r.ticket}/{r.seq}", event=lambda kind, msg: ex._event(kind, msg, step=step.id)))
    except Exception:  # noqa: BLE001 - the registry never fails a green run
        log.exception("could not check the unstable tests of %s", head[:7])
        return []
    done: list[str] = []
    for tid, cid in zip(tids, ids):
        if cid in allowed:
            await _record_flake(ex, step, number, head, run_url, tid, "stability", False, report.text.get(tid, ""))
            done.append(cid)
    return done


async def _changed_or_older(ex: "RunExecutor", worktree: Any, head_ref: str, base_ref: str, tid: str) -> str | None:
    """`changed` when the test is new or its own code differs from the base, `older` when it is the same, None when the file
    is not in the branch (the id is not read from a path we know)."""
    git = ex.env.ports.git
    assert git is not None
    file = tid.split("::")[0]
    for path in (f"server/{file}", file):
        now = await _call(git.show_file, head_ref, path, worktree)
        if now is None:
            continue
        code = stability.test_code(now, tid)
        if code is None:
            return "older"  # not parsable or not found by name: not proven to be ours
        before = await _call(git.show_file, base_ref, path, worktree) if base_ref else None
        return "changed" if before is None or stability.test_code(before, tid) != code else "older"
    return None


async def _only_other_contract_tests(
    ex: "RunExecutor", step: StepRecord, number: int, head: str, failed_before: dict[str, int], sel: list[GhCheck],
) -> bool:
    """#1527: CI is red only because of the contract tests of other tickets of an autonomous umbrella (red until those tickets
    are done). True only when every failing test is one of them and no failed job is left unexplained (a lint job, a build)."""
    from . import umbrella_contract

    left = await asyncio.to_thread(umbrella_contract.left_out_of, ex.env.engine, number, ex.worktree)
    if not left:
        return False
    read = await _read(ex, head, failed_before)
    ids = list(read.failed_now)
    if read.unreadable or read.unreadable_jobs or not ids or umbrella_contract.drop_left_out(ids, left):
        return False
    if any(umbrella_contract.collection_error_of(i, left) for i in ids):
        # pytest stopped at the import error, so no other test ran and green cannot be said. It is not the Coder's to fix:
        # stop without a Coder round until that ticket lands.
        why = ("CI cannot run: a contract test of another ticket fails at collection (" + ", ".join(sorted(ids)[:5])
               + "). It stops pytest, so nothing else was tested. Re-run CI after that ticket is in the branch.")
        step.summary = why
        ex._event("error", why, step=step.id)
        ex._save(step)
        raise RunFailure("step_error", why, step.id)
    run_id = read.scan.run_id  # only the one Actions run was read: a failing check of another run or a status is unexplained
    if run_id is None or any(merge_ci.run_id_in(c.url) != run_id for c in sel if c.state == "failure"):
        return False
    ex._event("info", "CI is red only on the contract tests of other tickets: " + ", ".join(sorted(ids)[:10]), step=step.id)
    return True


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
    sig = ci_failures.signature(read)
    # #1481: the same failure on two versions of the PR is a real failure, never flaky and never a runner problem
    repeated_on = next((h for h, old in r.ci_signatures.items() if h != head and ci_failures.same_failure(old, sig)), None)
    if sig:
        r.ci_signatures[head] = sig  # a full read replaces what an early end or a timeout kept of this head
        ex._save(step)
    only_flaky = len(known) == len(ids) and repeated_on is None  # also true with no failing test: setup, timeout or runner failure
    step.ci_flaky = sorted(known)
    run_id = read.scan.run_id
    already_red = head in r.ci_red_heads  # #520: judged red before and the Coder left the head as it was
    used = r.ci_reruns.get(head, 0)
    # #1507: a failure main has too is not the ticket's: wait for main, or re-run once; the Coder gets only the own ones
    main = ci_main.MainView()
    main_why = ""
    if not already_red and (ids or sig) and not (ids and len(known) == len(ids)):
        main = await ci_main.look(ex, read, sel)
    own = [i for i in main.own if i not in known]
    ours = bool(own) or main.unexplained
    split = main if main.found and ours else None  # the Coder gets the own failures; main's are listed apart
    if main.found and not ours:
        if main.now and r.ci_main_wait_s < ci_main.WAIT_MAX_S:
            out = await ci_main.wait_for_main(ex, step, number, head, main, sel, failed_before)
            if out != "limit":
                return out
        elif main.had and not main.now and rerun_flaky and (repeated_on is None or repeated_on not in r.ci_red_heads):
            main_why = f"main had the same failure at {main.sha()[:7]}: {ci_main.labels(list(main.had))}"
    rerun_main = bool(main_why)
    if already_red and run_id is not None and used >= merge_ci.RERUN_LIMIT:
        why = f"CI failed on {head[:7]} and the Coder found nothing to change twice: re-run CI or look at it"
        step.summary = why
        ex._event("error", why, step=step.id)
        ex._save(step)
        raise RunFailure("step_error", why, step.id)
    if ((rerun_flaky and only_flaky) or already_red or rerun_main) and run_id is not None and used < merge_ci.RERUN_LIMIT:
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
        jobs = ci_failures.failed_jobs(read)
        if already_red:
            why = "the Coder changed nothing since the last failure"
        elif rerun_main:
            why = main_why
        elif ids:
            why = "the known flaky tests " + ", ".join(sorted(known))
        else:
            why = f"no failing test could be read from {', '.join(jobs) or 'the failed jobs'}"
        r.ci_rerun_notes[head] = CiRerunNote(why=why, checks=jobs, tests=ids)
        tail = ci_failures.log_tail(read) or read.scan.excerpt if not ids and not already_red else ""
        ex._event("info", f"Re-running the failed jobs of {head[:7]}: {why}" + (f". Last lines of the log:\n{tail}" if tail else ""), step=step.id)
        ex._save(step)
        return "wait"
    return _fail(ex, step, None, head, ids, read.excerpts, read, repeated_on, main if main.found else None, split is not None)


def _fail(
    ex: "RunExecutor", step: StepRecord, why: str | None, head: str, ids: list[str], excerpts: dict[str, str],
    read: merge_ci.ReportRead | None = None, repeated_on: str | None = None, main: ci_main.MainView | None = None,
    split: bool = False,
) -> str:
    short = head[:7]
    r = ex.record
    tail = ""
    main_line = ""
    main_has: list[dict[str, Any]] = []
    if why is None and main is not None and main.found:  # #1507: what main has too
        main_has = [{"test": t, "sha": sha, "now": True} for t, sha in main.now.items()] \
            + [{"test": t, "sha": sha, "now": False} for t, sha in main.had.items()]
        if split and not main.whole:  # the Coder gets only the failures main did not have
            theirs = main.main_ids()
            main_line = f"Main has these too, not from this ticket: {ci_main.labels(sorted(theirs))} (at {main.sha()[:7]})"
            ids = [t for t in ids if t not in theirs]
            if read is not None:
                read = replace(read, failed_now={t: n for t, n in read.failed_now.items() if t not in theirs})
        else:
            waited = f"; CI waited {int(r.ci_main_wait_s // 60)} min for it to go" if main.now and r.ci_main_wait_s >= ci_main.WAIT_MAX_S else ""
            main_line = f"Main {'has' if main.now else 'had'} it too at {main.sha()[:7]}: {ci_main.labels(sorted(main.main_ids()))}" + waited
            if split and main.whole and main.extra:  # main's failure is only part of what the PR fails with
                own_jobs = [x[5:] for x in main.extra if x.startswith("job: ")] or main.extra[:2]
                main_line += f". Not main's, from this ticket: {', '.join(own_jobs)}"
    if why is None:  # a red run
        if head not in r.ci_red_heads:
            r.ci_red_heads.append(head)
        names = read.scan.job if read is not None else ""
        # a browser failure names its page, size and theme in the id; its message says what went wrong (#1481)
        shown = [f"{t}: {excerpts[t]}" if junit.is_browser_id(t) and excerpts.get(t) else t for t in ids]
        listing = ", ".join(shown) if ids else (f"failed jobs: {names}" if names else "no failing test could be read")
        why = f"CI failed on {short}: {listing}"
        if repeated_on is not None:
            why += f". The same failure as on {repeated_on[:7]}: it is not flaky and not a runner problem, so CI was not re-run"
        if main_line:
            why += ". " + main_line
        if read is not None and read.unreadable_jobs:  # a failed job that names no test, next to jobs that do (#1481)
            why += ". " + ci_failures.unreadable_text(read)
        elif not ids and read is not None:
            tail = ci_failures.log_tail(read) or read.scan.excerpt
            why += f". No failing test could be read from the log of {names or 'the failed jobs'}" + (f". Last lines:\n{tail}" if tail else ": the log is empty")
        if read is not None:  # #1481: kept on the run until a later version is seen passing; the Coder's brief lists them
            ci_failures.record(r, ci_failures.entries(head, read, {t: "known flaky test" for t in step.ci_flaky}), replace=True)
    step.summary = why
    details: dict[str, Any] = {
        "head": head, "reran": step.ci_reran, "known_flaky": step.ci_flaky,
        "failing": [{"test": t, "message": excerpts.get(t, ""), "command": ci_failures.command_for(t)} for t in ids],
    }
    if main_has:
        details["main_has"] = main_has
    if read is not None:
        details.update(run_url=read.scan.run_url, failed_jobs=read.scan.job, excerpt=read.scan.excerpt or tail)
        if repeated_on is not None:
            details["same_failure_as"] = repeated_on
    result = CheckRunResult(status="fail", summary=why, details=details, failed_tests=ids or None)
    _write(ex, step, result)
    ex._event("error", why, step=step.id)
    return "fail"


async def _timeout_text(
    ex: "RunExecutor", step: StepRecord, head: str, sel: list[GhCheck], done: int, minutes: int, failed_before: dict[str, int],
) -> tuple[str, list[str], dict[str, str]]:
    """#1481: the wait ran out. Say which checks failed before (now or before a re-run), which are still running and why a
    re-run was started; keep the failures on the run so the Coder is told. Returns (summary, failing test ids, their text)."""
    r = ex.record
    short = head[:7]
    note = r.ci_rerun_notes.get(head)
    red = [c.name for c in sel if c.state == "failure"]
    running = [c.name for c in sel if c.state == "pending"]
    ids = list(dict.fromkeys([*(note.tests if note else []), *failed_before]))
    excerpts: dict[str, str] = {}
    if red or note is not None:
        read = await _read(ex, head, failed_before)  # a failed read is a warning only: the wait has run out anyway
        for t in read.failed_now:
            if t not in ids:
                ids.append(t)
        excerpts = dict(read.excerpts)
        found = ci_failures.entries(head, read)
        have = {f.test for f in found}
        found += [CiOpenFailure(head=head, test=t, command=ci_failures.command_for(t), checks=list(note.checks) if note else [])
                  for t in ids if t not in have]
        ci_failures.record(r, found, replace=False)
        if sig := ci_failures.signature(read):
            r.ci_signatures.setdefault(head, sig)
    before = list(dict.fromkeys([*(note.checks if note else []), *red]))
    why = f"CI did not finish on {short} within {minutes} minutes: {done} of {len(sel)} done"
    if before:
        why += f". Failed before: {', '.join(before)}"
    if running:
        why += f". Still running: {', '.join(running)}"
    if note is not None:
        why += f". The failed jobs were re-run once ({note.why})"
    if ids:
        why += f". Failing tests: {', '.join(ids)}"
    return why, ids, excerpts


def _early_reason(ex: "RunExecutor", step: StepRecord) -> str | None:
    """#1481: why this step need not wait for CI: every reviewer of the round is done and one finding blocks, so the Coder
    has work already. None when it must wait (nothing blocks, a reviewer is still working, or the join already ran)."""
    r, g = ex.record, ex.graph
    if g is None or r.kind == "review":
        return None
    by_id = {s.id: s for s in r.steps}
    if any(by_id[p].node_type == "join" for p in step.parents if p in by_id):
        return None  # queued by the join after an early end: this time CI is waited for
    joins = [e.target for e in g.out.get(step.node_id, []) if e.outcome == "pass" and isinstance(g.nodes.get(e.target), JoinNode)]
    if not joins:
        return None
    join_id = joins[0]
    state = r.joins.get(join_id)
    arrived = set(state.arrived) if state is not None else set()
    sources = {e.source for e in g.into.get(join_id, [])} - {step.node_id}
    if not sources:
        return None
    last_coder = max((s.index for s in r.steps if s.role == "coder"), default=0)
    blocking = 0
    ran = 0
    for src in sources:
        latest = max((s for s in r.steps if s.node_id == src), key=lambda s: s.index, default=None)
        if latest is None or latest.role != "reviewer" or latest.status not in ("succeeded", "skipped") \
                or latest.index <= last_coder or latest.id not in arrived:
            return None
        if latest.status == "skipped":
            continue  # not needed, no changes under its paths, or an approval kept from an earlier round: no verdict
        ran += 1
        verdict = ex._load_verdict(latest)
        if verdict is None:
            return None
        blocking += sum(
            1 for f in verdict.findings
            if f.severity == "blocking" and not any(finding_merge.same_accepted(f, a) for a in r.accepted_findings)
        )
    if blocking == 0:
        return None
    return f"{blocking} blocking finding{'s' if blocking != 1 else ''} from {ran} reviewer{'s' if ran != 1 else ''}"


async def _end_early(
    ex: "RunExecutor", step: StepRecord, head: str, sel: list[GhCheck], failed_before: dict[str, int], reason: str,
) -> str:
    """#1481: end the step as skipped, with a pass for the join, so the Coder starts now. A check that is already red goes
    to the run's open failures (the Coder's brief); no re-run, nothing is cancelled."""
    r = ex.record
    if any(c.state == "failure" for c in sel):
        read = await _read(ex, head, failed_before)
        sig = ci_failures.signature(read)
        read = await ci_main.without_main_now(ex, read, sel)  # #1507: main's own failures do not reach the Coder
        flaky_now = await asyncio.to_thread(flaky.known_flaky, ex.env.engine, list(read.failed_now)) if read.failed_now else {}
        ci_failures.record(r, ci_failures.entries(head, read, {t: "known flaky test" for t in flaky_now}), replace=False)
        if sig:
            r.ci_signatures.setdefault(head, sig)  # so the next version with this failure is "the same failure"
    done, total = step.ci_checks[:2] if len(step.ci_checks) >= 2 else (0, len(sel))
    step.ci_early = True
    step.ci_heads = list(dict.fromkeys(step.ci_heads or [head]))
    step.summary = f"Not waited for: the reviews already ask for changes ({reason}). CI on {head[:7]} had {done} of {total} checks done"
    ex._event("info", step.summary, step=step.id)
    ex._skipped.add(step.id)
    ex._save(step)
    _write(ex, step, CheckRunResult(status="pass", summary=step.summary, details={"head": head, "early": True}))
    return "pass"


def _write(ex: "RunExecutor", step: StepRecord, result: CheckRunResult) -> None:
    step_dir = ex.paths.step_dir(ex.record.ticket, ex.record.seq, step.id)
    ex.redactor.write_text(step_dir / RESULT_JSON, result.model_dump_json(indent=1))
    step.files.result = RESULT_JSON
