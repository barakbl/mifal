"""Base health (docs/merge-stage.md, "Red main"): the checks on the head commit of the base branch.

While the latest finished result is red, the merge manager merges nothing into that base. `evaluate` reads the checks
(same "counted checks" as the stage uses for a PR head, minus the runs started by `schedule` or `workflow_dispatch`, such
as the nightly Flake hunt), saves a snapshot the board reads (so the web never calls
GitHub), reruns the failed jobs of a completed run (`base_rerun_limit` times per base commit) when `auto_ci_recovery` is on, and says whether merging is paused.
A GitHub error never pauses: a failed read must not block merging."""

from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.engine import Engine

from . import merge_manager as mm
from .runtime.ports import GhCheck, GitHub, GitHubError
from .schemas import BaseHealth, MergeRules

log = logging.getLogger("mifal.merge")

STATE_KEY = "base_health"  # {"snapshot": {...BaseHealth}, "commits": {sha: {reruns, errors, failed, last, scanned, flaked,
#                             lifted, note, override}}}
KEEP_COMMITS = 20
MAX_ERRORS = 3  # other GitHub errors on a rerun of one base commit before it gives up
_RUN_URL = re.compile(r"^(.*?/actions/runs/\d+)")
_TEST_JOB = re.compile(r"^(server \(\d+\)|test)$")  # the checks whose failures the JUnit report explains
BACKGROUND_EVENTS = frozenset({"schedule", "workflow_dispatch"})  # runs that never count for main's health
STALE_S = 180  # after an accepted rerun, a read that is still complete is taken as GitHub's stale view for this long


def _now() -> float:
    return time.time()


class NotRed(Exception):
    """`override` for a commit that is not the current red base commit."""


def _load(engine: Engine) -> dict[str, Any]:
    raw = mm.get_setting(engine, STATE_KEY, {})
    data: dict[str, Any] = dict(raw) if isinstance(raw, dict) else {}
    if not isinstance(data.get("commits"), dict):
        data["commits"] = {}
    return data


def _save(engine: Engine, data: dict[str, Any]) -> None:
    commits = data["commits"]
    while len(commits) > KEEP_COMMITS:  # insertion order: drop the oldest
        del commits[next(iter(commits))]
    mm.set_setting(engine, STATE_KEY, data)


def read(hub: GitHub, branch: str | None = None) -> BaseHealth:
    """The checks of the base branch's head (`branch`, else GitHub's default). Raises GitHubError. `paused` is not decided here."""
    return _read(hub, branch)[0]


#: run id -> event; a run's event never changes, so one GitHub call per run for the life of the process
_RUN_EVENTS: dict[int, str] = {}
_RUN_EVENTS_MAX = 512


def _run_event(hub: GitHub, run_id: int) -> str:
    """The event that started a workflow run, memoised by run id. Raises GitHubError (nothing is cached then)."""
    hit = _RUN_EVENTS.get(run_id)
    if hit is None:
        hit = hub.run_event(run_id)
        while len(_RUN_EVENTS) >= _RUN_EVENTS_MAX:  # insertion order: drop the oldest
            del _RUN_EVENTS[next(iter(_RUN_EVENTS))]
        _RUN_EVENTS[run_id] = hit
    return hit


def _base_checks(hub: GitHub, checks: list[GhCheck]) -> list[GhCheck]:
    """Drop the checks of runs started by `schedule` or `workflow_dispatch` (the nightly Flake hunt): they attach to the
    head commit but never gate it, so they must not make main red or running. Raises GitHubError."""
    from . import merge_ci

    kept = []
    for c in checks:
        run_id = merge_ci.run_id_in(c.url)
        if run_id is not None and _run_event(hub, run_id) in BACKGROUND_EVENTS:
            continue
        kept.append(c)
    return kept


def _read(hub: GitHub, branch: str | None = None) -> tuple[BaseHealth, int | None, bool, list[GhCheck], list[GhCheck]]:
    """`read`, the workflow run of the head's checks whatever their state (the test times come from it), whether a
    counted check is still pending, and the counted checks (the job times come from them), and the head's checks with the nightly runs' too (`main_failures`)."""
    from . import merge_ci

    branch = branch or hub.default_branch()
    sha = hub.get_ref_sha(branch)
    everything = hub.list_checks(sha)
    checks = _base_checks(hub, mm.counted(everything))
    failed = [c for c in checks if c.state == "failure"]
    pending = any(c.state == "pending" for c in checks)
    if failed:
        state = "red"  # red as soon as one check failed; its run may still be going (then nothing is rerun)
    elif pending:
        state = "running"
    elif checks:
        state = "green"
    else:
        state = "none"
    any_run_id, any_url = merge_ci.run_id_of(checks)
    run_id, url = (any_run_id, any_url) if state == "red" else (None, "")
    m = _RUN_URL.match(url)
    health = BaseHealth(sha=sha, short_sha=sha[:7], branch=branch, state=state, checks_failed=[c.name for c in failed],
                        run_id=run_id, run_url=m.group(1) if m else url)
    return health, any_run_id, pending, checks, everything


def _update(engine: Engine, sha: str, **fields: Any) -> dict[str, Any]:
    """Merge `fields` into the stored state of one base commit (read-modify-write under the store lock)."""
    with mm._store_lock:
        data = _load(engine)
        mine = dict(data["commits"].get(sha) or {})
        mine.update(fields)
        data["commits"].pop(sha, None)
        data["commits"][sha] = mine
        _save(engine, data)
        return mine


def _scan(hub: GitHub, run_id: int) -> list[str]:
    """The failing test ids of a completed red run: the `server-junit` report, else the failed jobs' log (as
    `merge_ci.CiRecovery.scan` does for a PR). Never raises: no ids means a check without tests, or no report."""
    from . import merge_ci
    from .runtime import junit

    try:
        report = hub.run_report(run_id, merge_ci.TEST_REPORT)
        if report is not None:
            try:
                return [r.nodeid for r in junit.parse_junit(report) if r.failed]
            except ValueError as exc:
                log.warning("merge: the JUnit report of run %s is unreadable: %s", run_id, exc)
        return junit.parse_log(hub.failed_job_log(run_id))
    except GitHubError as exc:
        log.warning("merge: could not read what failed in run %s of main: %s", run_id, exc)
        return []


def evaluate(hub: GitHub, engine: Engine, rules: MergeRules) -> BaseHealth:
    """Read the base, save the snapshot and decide `paused`. Raises GitHubError. A red head whose run has completed is
    rerun (up to `base_rerun_limit` times, only when GitHub accepted it); green after a rerun records the failing tests
    as flakes; red after the reruns stays paused unless every failing test is known flaky."""
    from . import flaky, flaky_guard, main_failures

    health, any_run_id, pending, checks, everything = _read(hub)
    sha = health.sha
    main_failures.note(hub, engine, health.branch, sha, everything)  # #1507: before a rerun erases the failure of this attempt
    mine = dict(_load(engine)["commits"].get(sha) or {})
    complete = health.state == "red" and not pending and health.run_id is not None
    if mine.get("awaiting"):
        if pending or health.state != "red":
            mine = _update(engine, sha, awaiting=False)  # the rerun started: later reads are its own
        elif _now() - float(mine.get("rerun_at") or 0) < STALE_S:
            complete = False  # right after an accepted rerun: this read may still show the old attempt
        else:
            mine = _update(engine, sha, awaiting=False)
    if complete:
        run_id = health.run_id
        assert run_id is not None
        if mine.get("scanned") != mine.get("reruns", 0):  # once per attempt: what failed, before a rerun erases it
            ids = _scan(hub, run_id)
            seen = list(dict.fromkeys([*mine.get("failed", []), *ids]))
            mine = _update(engine, sha, failed=seen, last=ids, scanned=mine.get("reruns", 0))
        if (rules.auto_ci_recovery and mine.get("reruns", 0) < rules.base_rerun_limit
                and mine.get("errors", 0) < MAX_ERRORS and not mine.get("override")):
            before = mine.get("reruns", 0)
            mine = _rerun(hub, engine, health, mine)
            complete = complete and mine.get("reruns", 0) == before  # an accepted rerun makes this read stale
    mine = _settle(engine, rules, health, mine, complete, flaky)
    if health.state == "green" and mine.get("reruns", 0) and mine.get("failed") and not mine.get("flaked"):
        for test_id in flaky_guard.admit(engine, "main", sha, [flaky.clean_id(t) for t in mine["failed"]]):
            flaky.record_flake(engine, test_id, pr=None, head=sha, run_url=mine.get("run_url", ""), source="main",
                               both_attempts_failed=True, how="rerun")
        mine = _update(engine, sha, flaked=True)
        log.info("merge: main passed at %s after a rerun; recorded %d flaky test(s)", health.short_sha, len(mine["failed"]))
    health.overridden = bool(mine.get("override"))
    health.failed_tests = list(mine.get("last") or [])
    health.note = str(mine.get("note") or "") if health.state == "red" else ""
    if health.state == "red":
        health.paused = not health.overridden
    elif health.state == "running" and mine.get("reruns"):
        health.paused = not health.overridden  # our own rerun of this commit is running: it is still red until it ends
    health.checked_at = datetime.now(timezone.utc).isoformat()
    with mm._store_lock:
        data = _load(engine)
        data["snapshot"] = health.model_dump()
        _save(engine, data)
    if health.state in ("green", "red") and any_run_id is not None:
        record_test_times(hub, engine, sha, any_run_id)
    if health.state in ("green", "red") and not pending:  # a red head with a job still running would store it unfinished
        record_check_times(engine, sha, checks)
    return health


def _rerun(hub: GitHub, engine: Engine, health: BaseHealth, mine: dict[str, Any]) -> dict[str, Any]:
    """One rerun of the failed jobs. Counted only when GitHub accepted it; "already running" is tried again next tick;
    any other error up to `MAX_ERRORS` times."""
    from . import merge_ci

    assert health.run_id is not None
    try:
        hub.rerun_failed_jobs(health.run_id)
    except GitHubError as exc:
        if merge_ci._already_running(exc):
            log.info("merge: main at %s: the run is still going; the rerun waits", health.short_sha)
            return mine
        errors = mine.get("errors", 0) + 1
        log.warning("merge: could not rerun the failed jobs of main at %s (%d of %d): %s", health.short_sha, errors,
                    MAX_ERRORS, exc)
        return _update(engine, health.sha, errors=errors)
    n = mine.get("reruns", 0) + 1
    log.info("merge: main is red at %s (%s); reran the failed jobs (%d)", health.short_sha,
             ", ".join(health.checks_failed), n)
    return _update(engine, health.sha, reruns=n, run_url=health.run_url, awaiting=True, rerun_at=_now())


def _settle(engine: Engine, rules: MergeRules, health: BaseHealth, mine: dict[str, Any], complete: bool,
            flaky: Any) -> dict[str, Any]:
    """Red, complete and no rerun coming: lift the pause when every failing test is known flaky, else a person acts."""
    if not complete:
        return mine
    waiting = (rules.auto_ci_recovery and mine.get("reruns", 0) < rules.base_rerun_limit
               and mine.get("errors", 0) < MAX_ERRORS)
    health.settled = not waiting
    if waiting or mine.get("override") or mine.get("lifted"):
        return mine
    last = list(mine.get("last") or [])
    only_tests = all(_TEST_JOB.match(c) for c in health.checks_failed)  # a red lint or web check is not a flake
    if last and only_tests and len(flaky.known_flaky(engine, last)) == len(last):
        flaky.promote_fix_tickets(engine, last)
        names = ", ".join(flaky.clean_id(t) for t in last[:5])
        note = f"Merging goes on: main is red at {health.short_sha}, but every failing test is known flaky ({names})."
        log.info("merge: %s", note)
        return _update(engine, health.sha, override=True, lifted=True, note=note)
    return mine


def rerun_now(hub: GitHub, engine: Engine) -> BaseHealth:
    """"Re-run failed jobs" by a person: one more rerun of the red head, past the limit. Raises NotRed when main is not
    red and complete, GitHubError when GitHub refuses."""
    from . import merge_ci

    health, _, pending, _, _ = _read(hub)
    if health.state != "red" or health.run_id is None:
        raise NotRed("main is not red at that commit any more.")
    if pending:
        raise NotRed("main's run is still going; it can be rerun when it ends.")
    try:
        hub.rerun_failed_jobs(health.run_id)
    except GitHubError as exc:
        if merge_ci._already_running(exc):
            raise NotRed("main's run is still going; it can be rerun when it ends.") from exc
        raise
    mine = _load(engine)["commits"].get(health.sha) or {}
    _update(engine, health.sha, reruns=mine.get("reruns", 0) + 1, run_url=health.run_url, scanned=None,
            awaiting=True, rerun_at=_now())
    return health


def record_test_times(hub: GitHub, engine: Engine, sha: str, run_id: int) -> None:
    """Store the test times of the finished CI run of the base head, once per commit (docs/ci.md, "Test time"): a commit
    whose times are stored does not read the report again.
    Never raises: a missing report, a bad one or a GitHub error is logged and merging goes on."""
    from . import merge_ci, test_time
    from .runtime import junit

    try:
        if test_time.recorded(engine, sha):
            return
        report = hub.run_report(run_id, merge_ci.TEST_REPORT)
        if report is None:
            return
        test_time.record(engine, sha, junit.parse_times(report))
    except (GitHubError, ValueError) as exc:
        log.warning("merge: could not record the test times of %s: %s", sha[:7], exc)
    except Exception:  # noqa: BLE001 - test times never pause or fail the merge manager
        log.exception("merge: could not record the test times of %s", sha[:7])


def record_check_times(engine: Engine, sha: str, checks: list[GhCheck]) -> None:
    """Store how long each job of the base head took, once per commit (`check_times`, docs/ci.md, "Check time"). The
    checks were read already: no GitHub call. Never raises: job times never pause or fail the merge manager."""
    from . import check_times

    try:
        check_times.record(engine, sha, checks)
    except Exception:  # noqa: BLE001
        log.exception("merge: could not record the check times of %s", sha[:7])


def paused(hub: GitHub, engine: Engine, rules: MergeRules) -> BaseHealth | None:
    """The base health when merging is paused, else None (also when GitHub could not be read)."""
    try:
        health = evaluate(hub, engine, rules)
    except GitHubError as exc:
        log.warning("merge: could not read the checks of the base branch: %s", exc)
        return None
    return health if health.paused else None


def snapshot(engine: Engine) -> BaseHealth | None:
    """The last evaluated base health (what the board shows)."""
    raw = _load(engine).get("snapshot")
    if not isinstance(raw, dict):
        return None
    try:
        health = BaseHealth.model_validate(raw)
    except ValueError:
        return None
    health.overridden = bool(_load(engine)["commits"].get(health.sha, {}).get("override"))
    health.paused = health.paused and not health.overridden
    return health


def override(engine: Engine, sha: str) -> None:
    """"Merge anyway": lift the pause for this base commit only. Raises NotRed when `sha` is not the red snapshot."""
    with mm._store_lock:
        data = _load(engine)
        snap = data.get("snapshot")
        if not isinstance(snap, dict) or snap.get("sha") != sha or snap.get("state") not in ("red", "running"):
            raise NotRed("main is not red at that commit any more.")
        mine = dict(data["commits"].get(sha) or {})
        mine["override"] = True
        data["commits"].pop(sha, None)
        data["commits"][sha] = mine
        _save(engine, data)
