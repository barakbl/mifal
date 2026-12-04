"""CI recovery in the merge stage (docs/merge-stage.md, docs/flaky-tests.md).

`merge_stage.MergeStage` calls `CiRecovery` when the required GitHub checks end:

- `scan`: read the JUnit report of the run (the log of the failed jobs when there is none), record every flake in the
  registry (`flaky.py`) and act on it: a fix ticket after two flakes, a quarantine after two failures of both attempts.
  It runs on green runs too, because a retry that passed is still a flake.
- `on_failed`: the checks failed. No test failed: rerun the failed jobs once per head. A test failed even after its in-job
  retry: the Coder fixes it when the PR touches it (one feedback run per head), otherwise a person decides.

Per PR head there is one whole-job rerun and one feedback run (`merge_ci_recovery` table), and the board's
`auto_ci_recovery` rule turns both off."""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from . import flaky, merge_store, quarantine_edit, stability, test_time
from . import merge_manager as mm
from .runtime import junit, targeted_tests
from .runtime.ports import GhCheck, GhPr, GitError, GitHubError
from .schemas import MoveIssueRequest

if TYPE_CHECKING:
    from .merge_stage import MergeStage

log = logging.getLogger("mifal.merge")

TEST_REPORT = "server-junit"  # the CI artifacts (.github/workflows/ci.yml)
QUARANTINE_REPORT = "quarantine-junit"
STABILITY_REPORT = "stability-report"  # the stability job of a pull request (scripts/stability.py)
RERUN_TEXT = "server-rerun-text"  # the failure text of the retried attempts (tests/conftest.py)
RERUN_LIMIT = 1  # per PR head
FEEDBACK_LIMIT = 1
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
    fp = junit.file_of(test_id)
    return any(s == fp or s.endswith("/" + fp) or fp.endswith("/" + s) for s in selected)


class CiRecovery:
    def __init__(self, stage: "MergeStage") -> None:
        self.s = stage
        self.engine = stage.engine
        self.hub = stage.hub
        self.number = stage.req.number

    # ---- reading the report ---------------------------------------------------------------

    async def scan(self, head: str) -> CiScan:
        """Read the run of `head`, record its flakes (and quarantine results). Never raises: a missing report is `none`."""
        scan = CiScan()
        try:
            checks = mm.counted(await asyncio.to_thread(self.hub.list_checks, head))
            scan.run_id, scan.run_url = run_id_of(checks)
            scan.job = ", ".join(c.name for c in checks if c.state == "failure")
            if scan.run_id is None:
                return scan
            report = await asyncio.to_thread(self.hub.run_report, scan.run_id, TEST_REPORT)
            st = _state(self.engine, self.number, head)
            failed_now: dict[str, int] = {}
            flakes: list[tuple[str, str, bool]] = []  # (test id, source, both attempts failed)
            text = ""
            results = None
            if report is not None:
                try:
                    results = junit.parse_junit(report)
                except ValueError as exc:
                    log.warning("merge: the JUnit report of run %s is unreadable: %s", scan.run_id, exc)
            retried: dict[str, str] = {}
            if results is not None and any(r.flaky for r in results):
                try:
                    retried = junit.parse_rerun_text(await asyncio.to_thread(self.hub.run_report, scan.run_id, RERUN_TEXT))
                except Exception:  # noqa: BLE001 - the text is a bonus: a flake is recorded without it
                    log.exception("merge: could not read the retried-attempt text of run %s", scan.run_id)
            if results is not None:
                scan.source = "junit"
                for r in results:
                    if r.failed:
                        failed_now[r.nodeid] = r.attempts
                    elif r.nodeid in st["failed"]:  # failed on this commit before, passes now: a rerun of the same head
                        flakes.append((r.nodeid, "rerun", int(st["failed"][r.nodeid]) >= 2))
                    elif r.flaky:
                        flakes.append((r.nodeid, "retry", False))
                if failed_now:
                    text = junit.failure_text(report or "", list(failed_now))
                    st["excerpts"] = {t: junit.excerpt(junit.failure_text(report or "", [t]), 600) for t in failed_now}
            elif scan.job:  # no usable report: the failed jobs' log says which tests failed
                log_text = await asyncio.to_thread(self.hub.failed_job_log, scan.run_id)
                ids = junit.parse_log(log_text)
                if ids:
                    scan.source, text = "log", log_text
                    failed_now = {i: 2 if "::" in i else 1 for i in ids}  # a pytest `FAILED` line is after the retry
            scan.failed = list(failed_now)
            scan.flaked = [f[0] for f in flakes]
            scan.excerpt = junit.excerpt(text) if text else ""
            if scan.source != "none":  # a missing report must not erase what failed on this head before
                st["failed"] = failed_now
            _save_state(self.engine, self.number, st)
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
        """The stability job's report: a changed test that failed in any of its repeated runs. One comment per head and
        `stage.stability` for the run page. A warning only; never raises."""
        try:
            raw = await asyncio.to_thread(self.hub.run_report, run_id, STABILITY_REPORT)
            report = stability.parse(raw)
            if report is None or not report.unstable:
                return
            self.s.stability = stability.summary(report)
            st = _state(self.engine, self.number, head)
            if st.get("warned_stability"):
                return
            st["warned_stability"] = True
            _save_state(self.engine, self.number, st)  # before the comment: a failed post is not retried into a duplicate
            await self._comment(self.s.req.pr, stability.comment_body(report, head))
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

    async def _flake(self, test_id: str, head: str, run_url: str, source: str, both: bool, excerpt: str = "") -> None:
        test_id = flaky.clean_id(test_id)
        rec = await asyncio.to_thread(
            flaky.record_flake, self.engine, test_id, pr=self.s.req.pr, head=head, run_url=run_url, source=source,
            both_attempts_failed=both, excerpt=excerpt)
        if not rec.added:
            return
        if rec.new:
            await asyncio.to_thread(self._brain_note, rec.row)
        if await asyncio.to_thread(flaky.claim_fix_ticket, self.engine, test_id):
            await self._open_fix_ticket(test_id, excerpt)
        elif rec.row.fix_ticket and not rec.new:
            where = f"on PR #{self.s.req.pr}, " if self.s.req.pr else "on main, "
            await self._comment(rec.row.fix_ticket, f"`{test_id}` flaked again ({source}) {where}"
                                                    f"`{head[:7]}`" + (f": {run_url}" if run_url else "") + ".")
        fresh = await asyncio.to_thread(flaky.get, self.engine, test_id)
        if fresh is not None and flaky.quarantine_due(fresh):
            await self._quarantine(test_id, fresh.fix_ticket or None)

    def _brain_note(self, row: Any) -> None:
        """A raw note for the librarian: agents learn that this test is flaky. Never raises."""
        try:
            from .runtime import librarian

            env = self.s.rt._exec_env()
            title, body = flaky.brain_note(row)
            repo = librarian.repo_name(env)
            librarian.vault_of(env).write_raw("memory", title, body, repo=repo)
            env.bus.brain()
            librarian.schedule(env, repo)
        except Exception:  # noqa: BLE001 - the brain never fails the stage
            log.exception("merge: could not write the brain note of %s", row.test_id)

    async def _open_fix_ticket(self, test_id: str, excerpt: str = "") -> bool:
        """"Fix flaky test <id>" in Ready with low priority. A failure releases the claim so the next flake tries again."""
        row = await asyncio.to_thread(flaky.get, self.engine, test_id)
        rt = self.s.rt
        try:
            if row is None:
                return False
            title = flaky.FIX_TITLE.format(test_id)
            body = flaky.fix_ticket_body(row, {test_id: excerpt} if excerpt else None)
            issue = await asyncio.to_thread(self.hub.create_issue, title, body, [])
            await asyncio.to_thread(flaky.set_fix_ticket, self.engine, test_id, issue.number)
            await asyncio.to_thread(self._mark_low_priority, issue.number)
            active = rt.active_workflows()
            if active:
                await rt.move_issue(issue.number, MoveIssueRequest(to="ready", workflow=active[0].id))
            return True
        except Exception as exc:  # noqa: BLE001 - recording the flake must not fail the stage
            log.warning("merge: could not open the fix ticket of %s: %s", test_id, exc)
            await asyncio.to_thread(flaky.release_fix_ticket, self.engine, test_id)
            return False

    def _mark_low_priority(self, number: int) -> None:
        from sqlmodel import Session

        from .db import IssueRow

        with Session(self.engine) as s:
            row = s.get(IssueRow, number) or IssueRow(number=number)
            row.low_priority = True
            s.add(row)
            s.commit()

    async def _comment(self, number: int, body: str) -> None:
        try:
            await asyncio.to_thread(self.hub.create_comment, number, body)
        except GitHubError as exc:
            log.warning("merge: comment on #%s failed: %s", number, exc)

    # ---- quarantine -----------------------------------------------------------------------

    async def _quarantine(self, test_id: str, ticket: int | None) -> None:
        """The marker goes to the repo in a small mifal PR of its own, which the person merges. The registry flips to
        `quarantined` (the targeted tests then skip the test) only once that PR exists; without one it stays `active`
        and the next flake tries again."""
        pr = await self._quarantine_pr(test_id)
        if pr is None:
            if ticket:
                await self._comment(ticket, f"`{test_id}` should be quarantined, but mifal could not open the PR that "
                                            "adds the marker. Add `@pytest.mark.quarantine` by hand; mifal tries again "
                                            "at the next flake.")
            return
        if not await asyncio.to_thread(flaky.quarantine, self.engine, test_id):
            return
        if ticket:
            await self._comment(
                ticket, f"`{test_id}` failed both attempts of the CI job twice in a week and passed on a rerun of the "
                        f"same commit, so it is quarantined: the marker is in PR #{pr}. Once it merges the test no "
                        "longer blocks merges and runs in the non-blocking quarantine step of CI. "
                        f"It stays quarantined for at most {flaky.DEADLINE.days} days; this ticket's PR removes the marker.")

    async def _quarantine_pr(self, test_id: str) -> int | None:
        git, hub, rt = self.s.git, self.hub, self.s.rt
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

    # ---- the failed checks ----------------------------------------------------------------

    async def on_failed(self, pr: GhPr, head: str, detail: str, auto: bool) -> str:
        """The required checks failed on `head`. "rerun": failed jobs were rerun, keep waiting. "wait": other jobs of the
        run still run (or GitHub says the run is already running), nothing is rerun yet. Raises `CiFailure`."""
        scan = await self.scan(head)
        st = _state(self.engine, self.number, head)
        self.s.ci = {"test_ids": scan.failed, "job": scan.job, "run_url": scan.run_url, "excerpt": scan.excerpt,
                     "triage": ""}
        if not scan.failed:
            if not auto or scan.run_id is None or st["rerun"] >= RERUN_LIMIT:
                self.s.ci["triage"] = "failed, no test failures" + ("" if auto else " (automatic reruns are off)")
                raise CiFailure("checks", detail)
            others = mm.counted(await asyncio.to_thread(self.hub.list_checks, head))
            if any(c.state == "pending" for c in others):  # GitHub refuses a rerun while the run still runs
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
            self.s.ci["triage"] = f"reran the failed jobs ({st['rerun']} of {RERUN_LIMIT})"
            self.s._step(f"Rerunning failed jobs ({st['rerun']} of {RERUN_LIMIT})", "running",
                         f"No test failed ({scan.job or 'a required check'}); the failed jobs run again.")
            return "rerun"
        ids = ", ".join(scan.failed[:10])
        rebased = self.s.rebase_context  # `merge_tests: ci`: the tests only ran in GitHub, so every failure is sent back
        if rebased is not None:
            mapped = list(scan.failed)
        else:
            selected = await self._selected(pr)
            mapped = [t for t in scan.failed if is_mapped(t, selected)]
        if mapped and auto and st["feedback"] < FEEDBACK_LIMIT:
            text = (f"Failing tests (they failed again after the job's retry; CI run: {scan.run_url or 'unknown'}):\n"
                    + "\n".join(f"- `{flaky.clean_id(t)}`" for t in scan.failed[:30]) + f"\n\n```\n{scan.excerpt}\n```")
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
        if mapped:
            self.s.ci["triage"] = "failed again after the Coder's attempt" if auto else "automatic feedback runs are off"
            raise CiFailure("checks", f"CI failed on tests this PR touches: {ids}.")
        self.s.ci["triage"] = "failed on tests this PR does not touch"
        raise CiFailure("checks_unmapped", f"CI failed on tests this PR does not touch: {ids}")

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
