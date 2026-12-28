"""CI recovery in the merge stage (docs/merge-stage.md, docs/flaky-tests.md).

`merge_stage.MergeStage` calls `CiRecovery` when the required GitHub checks end:

- `scan`: read the JUnit report of the run (the log of the failed jobs when there is none), record every flake in the
  registry (`flaky.py`) and act on it: a fix ticket after flakes in two runs in a week, a quarantine after two failures of both attempts.
  It runs on green runs too, because a retry that passed is still a flake.
- `on_failed`: the checks failed. No test failed, or every failing test is known flaky or outside the PR: rerun the failed
  jobs once per head. A test failed even after its in-job retry and is not known flaky: the Coder fixes it when the PR
  touches it (one feedback run per head), otherwise a person decides.

Per PR head there is one whole-job rerun and one feedback run (`merge_ci_recovery` table), and the board's
`auto_ci_recovery` rule turns both off."""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from . import flaky, flaky_guard, flaky_tickets, merge_store, quarantine_edit, stability, test_time
from . import merge_manager as mm
from .runtime import junit, targeted_tests
from .settings import load_settings
from .runtime.ports import GhCheck, GhPr, GitError, GitHubError

if TYPE_CHECKING:
    from .merge_stage import MergeStage

log = logging.getLogger("mifal.merge")

TEST_REPORT = "server-junit"  # the CI artifacts (.github/workflows/ci.yml)
QUARANTINE_REPORT = "quarantine-junit"
STABILITY_REPORT = "stability-report"  # the stability job of a pull request (scripts/stability.py)
RERUN_TEXT = "server-rerun-text"  # the failure text of the retried attempts (tests/conftest.py)
RERUN_LIMIT = 1  # per PR head
FEEDBACK_LIMIT = 1
FEEDBACK_TASK_LIMIT = 2  # automatic feedback runs per task, over all its heads: each Coder commit is a new head
_RUN_ID = re.compile(r"/actions/runs/(\d+)")


class CiFailure(Exception):
    """Raised by `on_failed` to end the stage; `merge_stage` turns it into a `StageFailed`."""

    def __init__(self, category: str, message: str) -> None:
        super().__init__(message)
        self.category = category
        self.message = message


@dataclass
class CiScan:
    run_id: int | None = None
    run_url: str = ""
    job: str = ""  # the failed check(s)
    failed: list[str] = field(default_factory=list)  # tests that failed even after the retry
    flaked: list[str] = field(default_factory=list)  # tests that failed and then passed
    excerpt: str = ""
    source: str = "none"  # junit | log | none
    unreadable: bool = False  # a failed job named no test, or GitHub could not be read: some failure is unexplained


def run_id_in(url: str) -> int | None:
    """The workflow run id in a check's URL, None for a commit status or any other link."""
    m = _RUN_ID.search(url or "")
    return int(m.group(1)) if m else None


def run_id_of(checks: list[GhCheck]) -> tuple[int | None, str]:
    """The workflow run of the checks, from the check's URL (`…/actions/runs/<id>/job/<job>`), failing checks first."""
    for c in sorted(checks, key=lambda c: c.state != "failure"):
        if (m := _RUN_ID.search(c.url or "")) is not None:
            return int(m.group(1)), c.url
    return None, ""


def _state(engine: Any, number: int, head: str) -> dict[str, Any]:
    return merge_store.ci_state(engine, number, head)


def rerun_available(engine: Any, number: int, head: str) -> bool:
    """The failed jobs of `head` were not rerun yet (a rerun is left)."""
    return _state(engine, number, head)["rerun"] < RERUN_LIMIT


def _already_running(exc: GitHubError) -> bool:
    """GitHub's 403 "This workflow is already running" on a rerun: the run has not completed yet."""
    text = str(exc).lower()
    return "403" in text and "already running" in text


def _save_state(engine: Any, number: int, st: dict[str, Any]) -> None:
    merge_store.save_ci_state(engine, number, st)


def is_mapped(test_id: str, selected: list[str]) -> bool:
    """The test's file is one of the tests the PR's changed files map to (`targeted_tests.select_tests`)."""
    if junit.is_browser_id(test_id):
        return True  # a browser failure is the PR's own: the merge stage never calls it "outside this PR"
    fp = junit.file_of(test_id)
    return any(s == fp or s.endswith("/" + fp) or fp.endswith("/" + s) for s in selected)


ERROR_TAIL = 4000  # chars of the failed log the flaky guard reads: a long log would match "timeout" by chance


@dataclass
class ReportRead:
    scan: CiScan
    failed_now: dict[str, int] = field(default_factory=dict)  # test id -> attempts, the ones that failed even after the retry
    flakes: list[tuple[str, str, bool]] = field(default_factory=list)  # (test id, source, both attempts failed)
    excerpts: dict[str, str] = field(default_factory=dict)
    report: str | None = None
    retried: dict[str, str] = field(default_factory=dict)  # test id -> failure text of its retried attempt
    unreadable: bool = False  # GitHub could not be read (set by callers that catch the error)
    error: str = ""  # the tail of the failed jobs' log: the guard looks for a full disk or a timeout in it (#880)
    step_tail: str = ""  # the failed steps' log (cut per job at its failed step), last ERROR_TAIL chars: tells two failures apart (#1481)
    unreadable_jobs: dict[str, str] = field(default_factory=dict)  # failed job -> last log lines, when no test can be read from it (#1481)


def _left_out_promises(engine: Any, number: int, worktree: Any = None) -> list[Any]:
    """The contract promises left out of this ticket's merge line. The contract ticket has no lock yet: its contract is read
    from `worktree`, the checkout of its PR head."""
    from .runtime import umbrella_contract as uc

    try:
        return uc.left_out_of(engine, number, worktree)
    except Exception:  # noqa: BLE001 - never fails the merge line
        return []


async def read_report(hub: Any, head: str, prior_failed: dict[str, Any] | None = None) -> ReportRead:
    """`read_report_sync` on a worker thread."""
    return await asyncio.to_thread(read_report_sync, hub, head, prior_failed)


def read_report_sync(
    hub: Any, head: str, prior_failed: dict[str, Any] | None = None, checks: list[GhCheck] | None = None,
) -> ReportRead:
    """Read the CI run of `head`: the failing tests (the JUnit report; the failed jobs' log when there is none), the tests
    that failed and then passed, and an excerpt. Shared by the merge stage's `CiRecovery.scan` and the `ci` step of a run
    (#393). `prior_failed`: the tests that failed on this head before (one that passes now is a rerun's flake).
    `checks`: read only these checks of the commit (#1507: one run of main), not all of its counted checks.
    Raises `GitHubError` when GitHub cannot be read."""
    prior = prior_failed or {}
    scan = CiScan()
    checks = mm.counted(hub.list_checks(head)) if checks is None else checks
    scan.run_id, scan.run_url = run_id_of(checks)
    scan.job = ", ".join(c.name for c in checks if c.state == "failure")
    out = ReportRead(scan)
    if scan.run_id is None:
        return out
    report = hub.run_report(scan.run_id, TEST_REPORT)
    out.report = report
    text = ""
    results = None
    if report is not None:
        try:
            results = junit.parse_junit(report)
        except ValueError as exc:
            log.warning("merge: the JUnit report of run %s is unreadable: %s", scan.run_id, exc)
    if results is not None and any(r.flaky for r in results):
        try:
            out.retried = junit.parse_rerun_text(hub.run_report(scan.run_id, RERUN_TEXT))
        except Exception:  # noqa: BLE001 - the text is a bonus: a flake is recorded without it
            log.exception("merge: could not read the retried-attempt text of run %s", scan.run_id)
    if results is not None:
        scan.source = "junit"
        for r in results:
            if r.failed:
                out.failed_now[r.nodeid] = r.attempts
            elif r.nodeid in prior:  # failed on this commit before, passes now: a rerun of the same head
                out.flakes.append((r.nodeid, "rerun", int(prior[r.nodeid]) >= 2))
            elif r.flaky:
                out.flakes.append((r.nodeid, "retry", False))
        if out.failed_now:
            text = junit.failure_text(report or "", list(out.failed_now))
            out.excerpts = {t: junit.excerpt(junit.failure_text(report or "", [t]), 600) for t in out.failed_now}
    if scan.job:
        # no usable report: the failed jobs' log says which tests failed. With a report (it holds the server shards
        # only), the log adds the tests of jobs it does not cover: a failing vitest job has no JUnit (#849)
        log_text = hub.failed_job_log(scan.run_id)
        out.error = (log_text or "")[-ERROR_TAIL:]
        out.unreadable_jobs = junit.unreadable_jobs(log_text or "")
        out.step_tail = junit.failed_step_text(log_text or "")[-ERROR_TAIL:]
        ids = junit.parse_log(log_text)
        browser = junit.parse_browser(log_text)  # phone audit and Playwright failures: failed tests too, never "no test failed"
        ids += [i for i in browser if i not in ids]
        if results is None:
            if log_text.strip():
                scan.source = "log"
                # the log names no test: the excerpt is still its error lines and failure block, never empty
                scan.excerpt = junit.log_tail(log_text)
            if ids:
                out.failed_now = {i: 2 if "::" in i else 1 for i in ids}  # a pytest `FAILED` line is after the retry
                out.excerpts = {i: ctx for i in ids if (ctx := junit.log_context(log_text, i))}
                out.excerpts.update({i: m for i, m in browser.items() if m})
        else:
            extra = [i for i in ids if "::" not in i and i not in out.failed_now]
            for i in extra:
                out.failed_now[i] = 1
                if ctx := junit.log_context(log_text, i):
                    out.excerpts[i] = ctx
            out.excerpts.update({i: m for i, m in browser.items() if m and i in extra})
            if extra and not text:
                scan.excerpt = junit.log_tail(log_text)
    scan.failed = list(out.failed_now)
    scan.flaked = [f[0] for f in out.flakes]
    if not scan.excerpt:
        scan.excerpt = junit.excerpt(text) if text else ""
    return out


async def open_quarantine_pr(rt: Any, git: Any, hub: Any, test_id: str) -> int | None:
    """Open the small mifal PR that adds the quarantine marker of `test_id`; its number, or None (nothing was opened).
    Also the board manager's `quarantine_test` action."""
    if git is None:
        return None
    try:
        file_part, _, _ = quarantine_edit.split_id(test_id)
    except ValueError:
        return None  # a vitest test: web tests are not quarantined
    if not file_part.endswith(".py") or PurePosixPath(file_part).is_absolute() or ".." in PurePosixPath(file_part).parts:
        return None  # the id comes from a CI report: only a relative test file inside the repo
    slug = re.sub(r"[^a-z0-9]+", "-", test_id.lower()).strip("-")[:60]
    branch = f"mifal/quarantine-{slug}"
    wt = rt.paths.worktree(f"quarantine-{slug}")
    try:
        base = await asyncio.to_thread(hub.default_branch)
        async with rt.git("quarantine of a flaky test"):
            await asyncio.to_thread(git.fetch, base)
            await asyncio.to_thread(git.create_branch_worktree, wt, branch, f"origin/{base}")
            try:
                target = next((c for c in (wt / "server" / file_part, wt / file_part, wt / "server" / "tests" / file_part)
                               if c.is_file() and c.resolve().is_relative_to(wt.resolve())), None)
                edited = quarantine_edit.add_marker(target.read_text(encoding="utf-8"), test_id) if target else None
                if target is None or edited is None:
                    return None
                target.write_text(edited, encoding="utf-8")
                await asyncio.to_thread(git.commit_all, wt, f"Quarantine flaky test {test_id}")
                await asyncio.to_thread(git.push, wt, branch, False)
            finally:
                await asyncio.to_thread(git.remove_worktree, wt, branch)
        pr = await asyncio.to_thread(
            hub.create_pr, branch, base, f"Quarantine flaky test {test_id}",
            f"mifal quarantines `{test_id}`: it failed both attempts of the CI job twice in a week and passed on a "
            "rerun of the same commit. The required `test` job skips tests marked `quarantine`; the non-blocking "
            "quarantine step of the `server (1)` CI job runs them. See `docs/flaky-tests.md`.")
        return pr.number
    except (GitError, GitHubError, OSError, ValueError) as exc:
        log.warning("merge: could not open the quarantine PR of %s: %s", test_id, exc)
        return None


async def _comment(hub: Any, number: int, body: str) -> None:
    try:
        await asyncio.to_thread(hub.create_comment, number, body)
    except GitHubError as exc:
        log.warning("merge: comment on #%s failed: %s", number, exc)


def _brain_note(env: Any, row: Any) -> None:
    """A raw note for the librarian: agents learn that this test is flaky. Never raises."""
    try:
        from .runtime import librarian

        title, body = flaky.brain_note(row)
        repo = librarian.repo_name(env)
        librarian.vault_of(env).write_raw("memory", title, body, repo=repo)
        env.bus.brain()
        librarian.schedule(env, repo)
    except Exception:  # noqa: BLE001 - the brain never fails the stage
        log.exception("merge: could not write the brain note of %s", row.test_id)


async def _quarantine(engine: Any, hub: Any, rt: Any, pr_git: Any, test_id: str, ticket: int | None) -> None:
    """The marker goes to the repo in a small mifal PR of its own, which the person merges. The registry flips to
    `quarantined` (the targeted tests then skip the test) only once that PR exists; without one it stays `active`
    and the next flake tries again."""
    pr = await open_quarantine_pr(rt, pr_git, hub, test_id)
    if pr is None:
        if ticket:
            await _comment(hub, ticket, f"`{test_id}` should be quarantined, but mifal could not open the PR that "
                                        "adds the marker. Add `@pytest.mark.quarantine` by hand; mifal tries again "
                                        "at the next flake.")
        return
    if not await asyncio.to_thread(flaky.quarantine, engine, test_id):
        return
    if ticket:
        await _comment(
            hub, ticket, f"`{test_id}` failed both attempts of the CI job twice in a week and passed on a rerun of the "
                         f"same commit, so it is quarantined: the marker is in PR #{pr}. Once it merges the test no "
                         "longer blocks merges and runs in the non-blocking quarantine step of CI. "
                         f"It stays quarantined for at most {flaky.DEADLINE.days} days; this ticket's PR removes the marker.")


async def record_ci_flake(
    engine: Any, hub: Any, rt: Any, git: Any, test_id: str, *, pr: int | None, head: str, run_url: str, source: str,
    both: bool, excerpt: str = "", run: str = "", step: str = "", label: str | None = None,
    attention: Any = None, brain_env: Any = None, git_for_pr: Any = None, tickets: Any = None, seed: int | None = None,
) -> None:
    """One flake seen in CI: record it, then the brain note, the fix ticket when due, a comment on an open one, and the
    quarantine when due. Shared by the merge stage and the run's CI step (#1006) so the two cannot drift apart.
    `rt` opens the tickets and the quarantine PR (`rt.paths`, `rt.git`); `git_for_pr` gives the git the PR is made with.
    `tickets(ids)` (the run's `env.flake_tickets`) opens the due ticket where `rt` cannot move issues."""
    test_id = flaky.clean_id(test_id)
    rec = await asyncio.to_thread(
        flaky.record_flake, engine, test_id, pr=pr, head=head, run_url=run_url, source=source,
        both_attempts_failed=both, excerpt=excerpt, run=run, step=step, seed=seed)
    if not rec.added:
        return
    if rec.new and brain_env is not None:
        await asyncio.to_thread(_brain_note, brain_env(), rec.row)
    if tickets is not None:
        await tickets([test_id])
    elif await asyncio.to_thread(flaky_tickets.claim_due, engine, git, test_id, None, attention):
        await flaky_tickets.open_fix_ticket(engine, hub, rt, test_id, excerpt)
    if rec.row.fix_ticket and not rec.new:
        where = f"on PR #{pr}, " if pr else "on main, "
        await _comment(hub, rec.row.fix_ticket, f"`{test_id}` flaked again ({label or source}) {where}"
                                                f"`{head[:7]}`" + (f": {run_url}" if run_url else "") + ".")
    fresh = await asyncio.to_thread(flaky.get, engine, test_id)
    if fresh is not None and flaky.quarantine_due(fresh):
        await _quarantine(engine, hub, rt, git_for_pr() if git_for_pr else git, test_id, fresh.fix_ticket or None)


class CiRecovery:
    def __init__(self, stage: "MergeStage") -> None:
        self.s = stage
        self.engine = stage.engine
        self.hub = stage.hub
        self.number = stage.req.number
        #: names of the pending checks `_rerun_jobs` just listed when it said "wait" (the stage reuses them)
        self.pending_names: list[str] | None = None

    # ---- reading the report ---------------------------------------------------------------

    async def scan(self, head: str) -> CiScan:
        """Read the run of `head`, record its flakes (and quarantine results). Never raises: a missing report is `none`."""
        scan = CiScan()
        try:
            st = _state(self.engine, self.number, head)
            read = await read_report(self.hub, head, st["failed"])
            scan, failed_now, flakes, report, retried = read.scan, read.failed_now, read.flakes, read.report, read.retried
            scan.unreadable = read.unreadable or bool(read.unreadable_jobs)
            if read.excerpts:
                st["excerpts"] = read.excerpts
            if scan.run_id is None:
                return scan
            if scan.source != "none":  # a missing report must not erase what failed on this head before
                st["failed"] = failed_now
            _save_state(self.engine, self.number, st)
            allowed = set(flaky_guard.admit(
                self.engine, "retry", head, [flaky.clean_id(f[0]) for f in flakes], retried=len(flakes),
                error=read.error or None,
                on_change=self._attention, event=lambda kind, msg: log.warning("merge: %s", msg)))
            flakes = [f for f in flakes if flaky.clean_id(f[0]) in allowed]
            scan.flaked = [f[0] for f in flakes]
            for test_id, source, both in flakes:
                text_of = str((st.get("excerpts") or {}).get(test_id, "")) or retried.get(test_id, "")
                await self._flake(test_id, head, scan.run_url, source, both, text_of)
            await self._quarantine_results(scan.run_id, head)
            await self._test_time(head, report)
            await self._stability(scan.run_id, head)
        except GitHubError as exc:
            log.warning("merge: could not read the CI report of %s: %s", head[:7], exc)
        except Exception:  # noqa: BLE001 - the registry must never turn a red or green run into a crashed stage
            log.exception("merge: could not process the CI report of %s", head[:7])
        return scan

    async def _test_time(self, head: str, report: str | None) -> None:
        """Compare the PR's test times with the base's. Over the budget, or a new test over 5 s: one comment per head and
        `stage.test_time` for the run page and the card. A warning only; never raises."""
        if report is None:
            return
        try:
            results = junit.parse_times(report)
            ref = await asyncio.to_thread(test_time.base, self.engine)
            if not results or ref is None:
                return
            rules = await self.s._rules()
            cmp = test_time.compare(results, ref, rules.test_time_budget_s)
            if not cmp.warn:
                return
            self.s.test_time = {"added_s": cmp.added_s, "budget_s": cmp.budget_s,
                                "slow": [flaky.clean_id(t) for t, _ in cmp.slow[:10]]}
            st = _state(self.engine, self.number, head)
            if st.get("warned_time"):
                return
            st["warned_time"] = True
            _save_state(self.engine, self.number, st)  # before the comment: a failed post is not retried into a duplicate
            await self._comment(self.s.req.pr, test_time.comment_body(cmp, head))
        except Exception:  # noqa: BLE001 - the test-time warning never fails or blocks the stage
            log.exception("merge: could not compare the test times of %s", head[:7])

    async def _stability(self, run_id: int, head: str) -> None:
        """The stability job's report: a changed test that failed in any of its repeated runs, as `stage.stability` for the
        run page. The PR comment is posted by the job itself (ci.yml), because the job can outlive the required checks and
        this scan runs once, when they conclude. A warning only; never raises."""
        try:
            raw = await asyncio.to_thread(self.hub.run_report, run_id, STABILITY_REPORT)
            report = stability.parse(raw)
            if report is None or not report.unstable:
                return
            self.s.stability = stability.summary(report)
        except Exception:  # noqa: BLE001 - the stability warning never fails or blocks the stage
            log.exception("merge: could not read the stability report of %s", head[:7])

    async def _quarantine_results(self, run_id: int, head: str) -> None:
        """The quarantine step's report (shard 1 of the `server` job) feeds the streak of each quarantined test (20 passes: ready to leave)."""
        if not await asyncio.to_thread(flaky.quarantined_ids, self.engine):
            return
        report = await asyncio.to_thread(self.hub.run_report, run_id, QUARANTINE_REPORT)
        if report is None:
            return
        try:
            results = junit.parse_junit(report)
        except ValueError:
            return
        ready = flaky.record_quarantine_run(self.engine, head, {r.nodeid: not r.failed for r in results})
        for row in ready:
            if row.fix_ticket:
                await self._comment(row.fix_ticket, f"`{row.test_id}` passed {flaky.RELEASE_PASSES} quarantine runs in a "
                                                    "row: it is ready to leave quarantine. Remove its "
                                                    "`@pytest.mark.quarantine` marker in this ticket's PR.")

    # ---- the registry ---------------------------------------------------------------------

    def _attention(self) -> None:
        bus = getattr(getattr(self.s, "rt", None), "bus", None)
        if bus is not None:
            bus.attention()

    async def _flake(self, test_id: str, head: str, run_url: str, source: str, both: bool, excerpt: str = "",
                     seed: int | None = None) -> None:
        await record_ci_flake(
            self.engine, self.hub, self.s.rt, getattr(getattr(self.s.rt, "ports", None), "git", None), test_id,
            pr=self.s.req.pr, head=head, run_url=run_url, source=source, both=both, excerpt=excerpt,
            seed=seed, attention=self._attention, brain_env=self.s.rt._exec_env, git_for_pr=lambda: self.s.git)

    async def _comment(self, number: int, body: str) -> None:
        await _comment(self.hub, number, body)

    async def _quarantine_pr(self, test_id: str) -> int | None:
        return await open_quarantine_pr(self.s.rt, self.s.git, self.hub, test_id)

    # ---- the failed checks ----------------------------------------------------------------

    async def _excusable(self, head: str, scan: CiScan) -> frozenset[str] | None:
        """#1527: a sub-PR into an umbrella branch (never the final PR) may merge when CI is red only on the contract tests of
        other tickets. The names of the failed checks that are excused, or None. Needs: the tests came from a JUnit report,
        no failed job is unexplained, and every failed check is a test job (or the aggregate `test` job) of that one run.
        Checks still running or required and not started are not looked at here: the merge gate waits for them."""
        from .runtime import integration  # late: it imports this package

        if not integration.is_branch(getattr(self.s.req, "base", None)) or scan.source != "junit" or scan.run_id is None \
                or scan.unreadable:
            return None
        try:
            checks = await asyncio.to_thread(self.hub.list_checks, head)
        except GitHubError:
            return None
        ok = {c.name for c in mm.test_jobs(checks)} | {"test"}
        failed = [c for c in mm.counted(checks) if c.state == "failure"]
        if not failed or any(c.name not in ok or run_id_in(c.url) != scan.run_id for c in failed):
            return None
        return frozenset(c.name for c in failed)

    async def _report_pending(self, head: str) -> bool:
        """#1527: in a sub-PR into an umbrella branch, a counted check still runs: the JUnit report is uploaded by the last job,
        so a failed shard cannot be judged yet (sets `pending_names`). Never for the final PR."""
        from .runtime import integration  # late: it imports this package

        if not integration.is_branch(getattr(self.s.req, "base", None)):
            return False
        try:
            checks = await asyncio.to_thread(self.hub.list_checks, head)
        except GitHubError:
            return False
        pending = [c.name for c in mm.counted(checks) if c.state == "pending"]
        if pending:
            self.pending_names = pending
        return bool(pending)

    async def on_failed(self, pr: GhPr, head: str, detail: str, auto: bool) -> str:
        """The required checks failed on `head`. "excused" (#1527): only other tickets' contract tests failed in a sub-PR of an umbrella, which may merge. "rerun": failed jobs were rerun, keep waiting. "wait": other jobs of the
        run still run (or GitHub says the run is already running), nothing is rerun yet. Raises `CiFailure`."""
        scan = await self.scan(head)
        st = _state(self.engine, self.number, head)
        left = await asyncio.to_thread(_left_out_promises, self.engine, self.number, getattr(self.s, "worktree", None)) if scan.failed else []
        if left:  # #1527: the contract tests of other tickets are red until those tickets are done: never a Coder's task
            from .runtime import umbrella_contract  # late: it imports the integration module

            kept = umbrella_contract.drop_left_out(scan.failed, left)
            if not kept:
                self.s.ci = {"test_ids": scan.failed, "job": scan.job, "run_url": scan.run_url, "excerpt": scan.excerpt,
                             "triage": "only the contract tests of other tickets failed"}
                if any(umbrella_contract.collection_error_of(f, left) for f in scan.failed):
                    # pytest stops at a collection error: no other test ran, so nothing here says the PR's own tests pass
                    mm.CONTRACT_EXCUSED.pop((self.number, head), None)
                    raise CiFailure("checks_unmapped", "CI could not collect a contract test of another ticket (it fails at "
                                    "import, and pytest then runs no test at all): " + ", ".join(scan.failed[:10]))
                names = await self._excusable(head, scan)
                if names:
                    mm.CONTRACT_EXCUSED[(self.number, head)] = names  # the next look at the PR lets these checks through the CI gate
                    return "excused"
                mm.CONTRACT_EXCUSED.pop((self.number, head), None)
                if await self._report_pending(head):  # the JUnit report comes from the aggregate job, after the shards end
                    self.s.ci["triage"] = "Waiting for the other CI jobs: the test report that tells whose tests failed comes last"
                    return "wait"
                raise CiFailure("checks_unmapped", "CI failed only on contract tests of other tickets, which are red until those "
                                f"tickets are done: {', '.join(scan.failed[:10])}")
            scan.failed = kept
        self.s.ci = {"test_ids": scan.failed, "job": scan.job, "run_url": scan.run_url, "excerpt": scan.excerpt,
                     "triage": ""}
        if not scan.failed:
            if not auto or scan.run_id is None or st["rerun"] >= RERUN_LIMIT:
                self.s.ci["triage"] = "failed, no test failures" + ("" if auto else " (automatic reruns are off)")
                raise CiFailure("checks", detail)
            return await self._rerun_jobs(head, scan, st, detail, "No test failed")
        ids = ", ".join(scan.failed[:10])
        rebased = self.s.rebase_context  # `merge_tests: ci`: the tests only ran in GitHub, so every failure is sent back
        tests_in_ci = load_settings(self.s.project).tests_in == "ci"  # #838: CI is the only place the tests ran
        ci_only = rebased is not None or tests_in_ci
        if ci_only:
            mapped = list(scan.failed)
        else:
            selected = await self._selected(pr)
            mapped = [t for t in scan.failed if is_mapped(t, selected)]
        known = await asyncio.to_thread(flaky.known_flaky, self.engine, scan.failed)
        real = [t for t in mapped if t not in known]
        if not real and auto and scan.run_id is not None and st["rerun"] < RERUN_LIMIT and (not ci_only or mapped):
            # every failing test is known flaky (or, outside `tests_in: ci`, outside the PR): the Coder cannot fix it, a rerun may pass
            why = "Every failing test is known flaky or outside this PR"
            return await self._rerun_jobs(head, scan, st, detail, why, triage="known flaky or outside the PR: ")
        if real and auto and st["feedback"] < FEEDBACK_LIMIT \
                and merge_store.ci_feedback_total(self.engine, self.number) < FEEDBACK_TASK_LIMIT:
            # #849: the other test jobs of the run still run: wait, so one Coder round gets every failing test
            checks = await asyncio.to_thread(self.hub.list_checks, head)
            waiting = [c.name for c in mm.test_jobs(checks) if c.state == "pending"]
            self.pending_names = None
            if waiting:
                self.pending_names = waiting  # the stage need not list them again
                self.s.ci["triage"] = (f"CI failed in {scan.job or 'a job'}; waiting for {mm.collapse_names(waiting)} "
                                       "before sending to the Coder")
                return "wait"
            text = (f"Failing tests (they failed again after the job's retry; CI run: {scan.run_url or 'unknown'}):\n"
                    + "\n".join(f"- `{flaky.clean_id(t)}`" for t in real[:30]) + f"\n\n```\n{scan.excerpt}\n```")
            if rebased is not None:
                context = await self.s._merged_context(rebased["merged"], rebased["old_base"], rebased["new_base"],
                                                       rebased["base"])
                text += ("\n\nThe merge stage rebased this branch onto the base and did not run the tests here; they ran "
                         "only in GitHub, so these failures may come from commits that merged meanwhile.\n\n" + context
                         + "\nThe merged code wins where both sides did the same thing: adapt this branch to it, and never "
                           "weaken or delete the merged tests.")
            st["feedback"] += 1
            _save_state(self.engine, self.number, st)
            if await self.s.rt.start_checks_feedback_run(self.number, self.s.req.pr, text):
                if rebased is not None:
                    self.s.ci["triage"] = "sent back to the Coder (after the rebase)"
                    raise CiFailure("checks_feedback",
                                    f"CI failed after the rebase: sent back to the Coder. Failing tests: {ids}")
                self.s.ci["triage"] = "sent back to the Coder"
                raise CiFailure("checks_feedback", f"CI failed: sent back to the Coder. Failing tests: {ids}")
            self.s.ci["triage"] = "could not start a Coder run"
            raise CiFailure("checks", f"CI failed on tests this PR touches: {ids}. No Coder run could start.")
        if real:
            self.s.ci["triage"] = "failed again after the Coder's attempt" if auto else "automatic feedback runs are off"
            raise CiFailure("checks", f"CI failed on tests this PR touches: {ids}.")
        if mapped:
            self.s.ci["triage"] = "failed on known flaky tests, again after the rerun"
            raise CiFailure("checks_unmapped", f"CI failed on known flaky tests: {ids}")
        self.s.ci["triage"] = "failed on tests this PR does not touch"
        raise CiFailure("checks_unmapped", f"CI failed on tests this PR does not touch: {ids}")

    async def _rerun_jobs(self, head: str, scan: CiScan, st: dict[str, Any], detail: str, why: str, triage: str = "") -> str:
        """Rerun the failed jobs of the run once per head. "wait" while other jobs still run (GitHub refuses a rerun)."""
        assert scan.run_id is not None
        others = mm.counted(await asyncio.to_thread(self.hub.list_checks, head))
        self.pending_names = None
        if any(c.state == "pending" for c in others):
            self.pending_names = [c.name for c in others if c.state == "pending"]  # the stage need not list them again
            self.s.ci["triage"] = "waiting for the other CI jobs before a rerun"
            return "wait"
        st["rerun"] += 1
        _save_state(self.engine, self.number, st)
        try:
            await asyncio.to_thread(self.hub.rerun_failed_jobs, scan.run_id)
        except GitHubError as exc:
            if _already_running(exc):  # not a failure, and not a used rerun
                st["rerun"] -= 1
                _save_state(self.engine, self.number, st)
                self.s.ci["triage"] = "waiting for the other CI jobs before a rerun"
                return "wait"
            raise CiFailure("checks", f"{detail} (rerunning the failed jobs failed: {exc})") from exc
        self.s.ci["triage"] = f"{triage}reran the failed jobs ({st['rerun']} of {RERUN_LIMIT})"
        self.s._step(f"Rerunning failed jobs ({st['rerun']} of {RERUN_LIMIT})", "running",
                     f"{why} ({scan.job or 'a required check'}); the failed jobs run again.")
        return "rerun"

    async def _selected(self, pr: GhPr) -> list[str]:
        """The test files the PR's changed files map to, read in the task's worktree (set up like the rebase does)."""
        git, s = self.s.git, self.s
        if git is None:
            return []
        wt, base, branch = s.worktree, pr.base, pr.head
        try:
            async with s.rt.git("CI triage"):
                await asyncio.to_thread(git.fetch, base)
                await asyncio.to_thread(git.fetch, branch)
                await asyncio.to_thread(git.ensure_worktree, wt, branch, f"origin/{base}", False)
                await asyncio.to_thread(git.discard_changes, wt)
                try:
                    await asyncio.to_thread(git.fast_forward, wt, branch)
                except GitError:
                    log.info("merge: could not fast-forward %s for the triage", branch)
                changed = await asyncio.to_thread(git.changed_files, wt, f"origin/{base}")
            return await asyncio.to_thread(targeted_tests.select_tests, wt, changed)
        except GitError as exc:
            log.warning("merge: could not map the failing tests to the PR's files: %s", exc)
            return []

    def commented(self, head: str) -> bool:
        """True once per head: the single comment about tests the PR does not touch (a retry must not add another)."""
        st = _state(self.engine, self.number, head)
        if st["commented"]:
            return True
        st["commented"] = True
        _save_state(self.engine, self.number, st)
        return False
