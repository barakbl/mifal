"""A failure that main has too (#1507, docs/ci.md, "A failure main has too").

A red CI step compares the PR's failures with what CI said about the last commits of the base branch
(`main_failures`). A failure main has too is not this ticket's: the Coder is not sent to look for it. When main has it now,
the step waits for main (at most `WAIT_MAX_S` per run) and brings main in when it moves; when main only had it, the failed
jobs run again once. A failure named in the ticket's own text is the ticket's, as before."""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from .. import main_failures, merge_ci
from .. import merge_manager as mm
from ..schemas import StepRecord, WaitingOn
from . import ci_failures, junit
from .deliver import _call
from .ports import GhCheck

if TYPE_CHECKING:
    from .executor import RunExecutor

log = logging.getLogger("mifal.ci")

WAIT_MAX_S = 2 * 3600.0  # the wait for main, per run (all its CI steps together)
POLL_S = 60.0
BRING_IN_MAX = 3  # merges of main while waiting, per run
_LABELS_MAX = 3

_BRING_LEAD = (
    "**Merge `origin/{base}` into the branch and resolve the conflicts.** CI fails with a failure `{base}` has too, so "
    "mifal waited for `{base}` to lose it. `{base}` moved, and mifal tried to bring it in. The merge conflicts in:"
)


@dataclass
class MainView:
    """The PR's failures sorted by what main says. `own` are the ticket's (also the ones named in its text)."""

    base: str = ""
    own: list[str] = field(default_factory=list)
    now: dict[str, str] = field(default_factory=dict)  # failure -> main's commit where it fails now
    had: dict[str, str] = field(default_factory=dict)  # failure -> main's commit where it failed, not now
    unexplained: bool = False  # a failed job or check the read cannot explain: it counts as the ticket's own
    whole: bool = False  # no test is named: the whole signature was compared
    watch: list[str] = field(default_factory=list)  # what to look for in main's newest commit
    extra: list[str] = field(default_factory=list)  # whole signature: what the PR fails with that main's failure does not

    @property
    def found(self) -> bool:
        return bool(self.now or self.had)

    def still_on_main(self, rows: list[dict]) -> bool:
        """Main still has (some of) the failure. A browser finding is judged by the newest commit that ran the phone audit:
        a push to main audits no pages, so an unaudited head says nothing about it."""
        if not rows:
            return False
        if self.whole:
            return ci_failures.same_failure(rows[0]["now"], self.watch)
        return any(ci_failures.same_failure([i], (now_row(rows, i) or {}).get("now", [])) for i in self.watch)

    def shows_on(self, row: dict) -> bool:
        """This one commit shows all of the failure (an unaudited commit cannot show a browser finding)."""
        if self.whole:
            return ci_failures.same_failure(row["now"], self.watch)
        return bool(self.watch) and all(ci_failures.same_failure([i], row["now"]) for i in self.watch)

    def main_ids(self) -> set[str]:
        return set(self.now) | set(self.had)

    def sha(self) -> str:
        return next(iter([*self.now.values(), *self.had.values()]), "")


def now_row(rows: list[dict], test_id: str) -> dict | None:
    """The stored commit that says what main has now for `test_id`: the newest one, but for a browser finding the newest that
    ran the phone audit."""
    if junit.is_browser_id(test_id):
        return next((e for e in rows if e.get("audited")), None)
    return rows[0] if rows else None


def label(test_id: str) -> str:
    """`/dashboard | 768 | light | overlap` is `/dashboard, overlap`; any other id is shown as it is."""
    parts = [p.strip() for p in test_id.split(" | ")]
    if test_id.startswith("/") and len(parts) == 4:
        return f"{parts[0]}, {parts[3]}"
    return test_id if len(test_id) <= 100 else test_id[:99] + "…"


def labels(ids: list[str]) -> str:
    """At most three labels (the same page and rule at many sizes is one), then "+N more"."""
    seen = list(dict.fromkeys(label(i) for i in ids))
    text = ", ".join(seen[:_LABELS_MAX])
    return text + (f", +{len(seen) - _LABELS_MAX} more" if len(seen) > _LABELS_MAX else "")


def named_in_ticket(test_id: str, text: str) -> bool:
    """The failing test or page is named in the ticket's own text (title and body): the ticket may be the one that repairs
    main. Matches the full id, the test's file name, the test's name, or the page's route as a whole path (`/dashboard`
    does not match `/dashboard/x`; the route `/` only in backticks)."""
    if not text or not test_id:
        return False
    if test_id in text:
        return True
    if test_id.startswith("/"):
        route = test_id.split(" | ")[0].strip()
        if route == "/":
            return "`/`" in text
        return re.search(rf"(?<![\w/.\-]){re.escape(route)}(?![\w/\-])", text) is not None
    pw = re.match(r"^\[[\w-]+\] (\S+?):\d+ › (.+)$", test_id)
    if pw:
        file, name = pw.group(1), pw.group(2)
    elif "::" in test_id:
        file, name = test_id.split("::")[0], test_id.split("::")[-1].split("[")[0]
    else:
        return False
    base = file.rsplit("/", 1)[-1]
    if file in text or (base and base in text):
        return True
    return len(name) >= 4 and re.search(rf"(?<![\w]){re.escape(name)}(?![\w])", text) is not None


def _ticket_text(ex: "RunExecutor") -> str:
    issue = getattr(ex, "_issue", None)
    if issue is not None:
        return f"{issue.title}\n{issue.body or ''}"
    return ex.record.issue.title if ex.record.issue is not None else ""


async def look(ex: "RunExecutor", read: merge_ci.ReportRead, sel: list[GhCheck] | None = None) -> MainView:
    """Sort the PR's failures by main's: the ticket's own, the ones main has now, the ones main had. Never raises: an error
    is a warning and "main has none"."""
    try:
        return await _look(ex, read, sel)
    except Exception as exc:  # noqa: BLE001 - what main has is a help; its absence changes nothing
        ex._event("warning", f"Could not compare the failure with main: {exc}")
        return MainView()


async def _look(ex: "RunExecutor", read: merge_ci.ReportRead, sel: list[GhCheck] | None) -> MainView:
    env, r = ex.env, ex.record
    git, hub = getattr(env.ports, "git", None), getattr(env.ports, "github", None)
    ids = list(read.failed_now)
    sig = ci_failures.signature(read)
    if git is None or hub is None or not (ids or sig):
        return MainView()
    base = r.base_branch or env.settings.base_branch or (await _call(hub.repo)).default_branch
    async with env.git("reading main's commits"):
        await _call(git.fetch, base)
        commits = [row[0] for row in await _call(git.recent_first_parent, f"origin/{base}", main_failures.LOOK_BACK)]
    await asyncio.to_thread(main_failures.refresh, hub, env.engine, base, commits)
    rows = main_failures.entries(env.engine, base)
    view = MainView(base=base)
    if not rows:
        view.own = list(ids)
        return view
    newest = rows[0]
    if ids:
        text = _ticket_text(ex)
        for i in ids:
            hit = None if named_in_ticket(i, text) else next((e for e in rows if ci_failures.same_failure([i], e["had"])), None)
            if hit is None:
                view.own.append(i)
            elif (nrow := now_row(rows, i)) is not None and ci_failures.same_failure([i], nrow["now"]):
                view.now[i] = nrow["sha"]
            else:
                view.had[i] = hit["sha"]
        view.watch = [*view.now, *view.had]
        view.unexplained = bool(read.unreadable_jobs) or (
            sel is not None and read.scan.run_id is not None
            and any(c.state == "failure" and merge_ci.run_id_in(c.url) != read.scan.run_id for c in sel))
        return view
    view.whole, view.watch = True, sig
    if ci_failures.same_failure(newest["now"], sig):
        shared = [x for x in sig if x in newest["now"]]
        view.now[label(shared[-1])] = newest["sha"]
        view.extra = [x for x in sig if x not in newest["now"]]
    elif (hit := next((e for e in rows if ci_failures.same_failure(e["had"], sig)), None)) is not None:
        shared = [x for x in sig if x in hit["had"]]
        view.had[label(shared[-1])] = hit["sha"]
        view.extra = [x for x in sig if x not in hit["had"]]
    else:
        view.own = list(sig)
    if view.extra:
        view.unexplained = True  # the PR fails with more than main's failure: that part is the ticket's
    return view


async def without_main_now(ex: "RunExecutor", read: merge_ci.ReportRead, sel: list[GhCheck] | None = None) -> merge_ci.ReportRead:
    """`read` without the failures main has now, for a CI step that ends early (the Coder has work already): they must not
    reach it through `## CI failures`."""
    if not read.failed_now:
        return read
    view = await look(ex, read, sel)
    if view.whole or not view.now:
        return read
    left = {k: v for k, v in read.failed_now.items() if k not in view.now}
    fields = {**read.__dict__, "failed_now": left}
    if not left and not read.unreadable_jobs:  # nothing of ours: no "failed jobs" entry for the Coder either
        fields["scan"] = replace(read.scan, job="")
    return merge_ci.ReportRead(**fields)


def line_for(view: MainView, head_text: str = "") -> str:
    """The one sentence that says which failures main has too and where."""
    ids = [*view.now, *view.had]
    if not ids:
        return ""
    sha = view.sha()
    return f"main {'has' if view.now else 'had'} the same failure at {sha[:7]}: {labels(ids)}{head_text}"


async def wait_for_main(
    ex: "RunExecutor", step: StepRecord, number: int, head: str, view: MainView, sel: list[GhCheck], failed_before: dict[str, int],
) -> str:
    """The PR has only failures main has now. Wait for main to lose them, bringing main in when it moves. Returns `again`
    (the PR head changed, or main lost the failure: judge the checks again), `moved` (main was merged in and must be
    pushed), `pass` (a blocking review ended the step early), `fail` (merging main conflicts) or `limit` (the run has waited
    `WAIT_MAX_S`: go on as without this rule)."""
    from . import ci_node  # late: ci_node imports this module

    r, env = ex.record, ex.env
    gh, git = env.ports.github, env.ports.git
    assert gh is not None and git is not None
    base = view.base
    sha_now = view.sha()
    shown = f"main has the same failure at {sha_now[:7]}: {labels(list(view.now))}. Waiting for main"
    step.waiting_on = WaitingOn(kind="main", sha=sha_now[:7], since=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    try:
        while r.ci_main_wait_s < WAIT_MAX_S:
            if step.summary != shown:
                step.summary = shown
                ex._event("info", shown, step=step.id, pr=number)
            ex._save(step)
            mark = ci_node._clock()
            await ci_node._sleep(POLL_S)
            r.ci_main_wait_s += max(0.0, ci_node._clock() - mark)
            try:
                pr = await _call(gh.get_pr, number)
            except Exception as exc:  # noqa: BLE001 - a poll that gets no answer is tried again
                ex._event("warning", f"Could not read PR #{number} while waiting for main: {exc}", step=step.id)
                continue
            if pr.head_sha and pr.head_sha != head:
                return "again"
            if (early := ci_node._early_reason(ex, step)) is not None:
                return await ci_node._end_early(ex, step, head, sel, failed_before, early)
            main_head = await _main_head(ex, step, base)
            if main_head is None:
                continue
            finished = await _main_finished(ex, main_head)
            await asyncio.to_thread(main_failures.note, gh, env.engine, base, main_head)
            rows = main_failures.entries(env.engine, base)
            head_row = rows[0] if rows and rows[0]["sha"] == main_head else None
            if finished and head_row is not None and not view.shows_on(head_row):
                # main's head is done and does not show all of the failure (or cannot tell): worth bringing in
                outcome = await _bring_in(ex, step, base, main_head, final=False)
                if outcome == "busy":
                    continue  # not judged on the old merge: main is brought in when the reviewers are done
                if outcome is not None:
                    return outcome
            if head_row is not None and finished and not view.still_on_main(rows):
                if (last := await _bring_in(ex, step, base, main_head, final=True)) == "busy":
                    continue
                if last is not None:
                    return last
                ex._event("info", f"main no longer has the failure at {main_head[:7]}", step=step.id)
                return "again"
        mins = int(r.ci_main_wait_s // 60)
        main_head = await _main_head(ex, step, base)
        if main_head is not None and (last := await _bring_in(ex, step, base, main_head, final=True)) not in (None, "busy"):
            return last  # the reserved merge: the checks of the new head decide, and no wait follows (the limit is used)
        ex._event("warning", f"Waited {mins} min for main to lose the failure; going on without it", step=step.id)
        return "limit"
    finally:
        step.waiting_on = None
        ex._save(step)


async def _main_finished(ex: "RunExecutor", sha: str) -> bool:
    """Main's commit has a finished CI (a pending one may still show the failure of an earlier attempt)."""
    hub = ex.env.ports.github
    assert hub is not None
    try:
        checks = mm.counted(await _call(hub.list_checks, sha))
    except Exception:  # noqa: BLE001
        return False
    return bool(checks) and all(c.state != "pending" for c in checks)


async def _main_head(ex: "RunExecutor", step: StepRecord, base: str) -> str | None:
    git = ex.env.ports.git
    assert git is not None
    try:
        async with ex.env.git("reading the head of main"):
            await _call(git.fetch, base)
            return await _call(git.rev_parse, f"origin/{base}")
    except Exception as exc:  # noqa: BLE001 - tried again next poll
        ex._event("warning", f"Could not read {base} while waiting for main: {exc}", step=step.id)
        return None


async def _bring_in(ex: "RunExecutor", step: StepRecord, base: str, main_head: str, final: bool) -> str | None:
    """Merge main into the branch when it moved (and nothing else of the run works on the worktree). `moved`, `fail` (a
    conflict goes to the Coder; the last of the merges is kept for `final`: the end of the wait), `busy` (main moved, but another step works in the worktree) or None (nothing to do)."""
    from . import ci_node

    r, env = ex.record, ex.env
    git = env.ports.git
    assert git is not None and r.worktree is not None
    if len(r.ci_main_merges) >= (BRING_IN_MAX if final else BRING_IN_MAX - 1) or main_head in r.ci_main_merges:
        return None
    worktree = env.project.root / r.worktree
    try:
        async with env.git("bringing main in while CI waits for it"):
            if await _call(git.is_ancestor, main_head, "HEAD", worktree):
                return None
            if any(s.status == "running" and s.id != step.id for s in r.steps):
                return "busy"  # a reviewer reads the same worktree: not while it works; the wait goes on
            local = await _call(git.rev_parse, "HEAD", worktree)
            r.ci_main_merges.append(main_head)  # one try per commit of main, whatever happens next
            conflicted = await _call(git.merge_in, worktree, f"origin/{base}")
            if conflicted:
                await _call(git.merge_abort, worktree)
                return ci_node._conflict_to_coder(
                    ex, step, base, list(conflicted), local, _BRING_LEAD,
                    f"Bringing {base} in while CI waits for it conflicts in {', '.join(list(conflicted)[:5])}")
            r.base_sha = await _call(git.merge_base, f"origin/{base}", "HEAD", worktree)
    except ci_node.RunFailure as exc:
        if isinstance(exc, ci_node._ConflictLoop):
            raise
        try:
            await _call(git.merge_abort, worktree)
        except ci_node.RunFailure:
            pass
        ex._event("warning", f"Could not bring in {base} while waiting for main: {exc}", step=step.id)
        return None
    ex._diff_snap = None
    ex._event("info", f"Brought in {base} ({main_head[:7]}) while CI waits for main to lose the failure", step=step.id)
    ex._save()
    return "moved"
