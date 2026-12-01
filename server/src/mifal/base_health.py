"""Base health (docs/merge-stage.md, "Red main"): the checks on the head commit of the base branch.

While the latest finished result is red, the merge manager merges nothing into that base. `evaluate` reads the checks
(same "counted checks" as the stage uses for a PR head), saves a snapshot the board reads (so the web never calls
GitHub), reruns the failed jobs once per base commit when `auto_ci_recovery` is on, and says whether merging is paused.
A GitHub error never pauses: a failed read must not block merging."""

from __future__ import annotations

import logging
import re
from typing import Any

from sqlalchemy.engine import Engine

from . import merge_manager as mm
from .runtime.ports import GitHub, GitHubError
from .schemas import BaseHealth, MergeRules

log = logging.getLogger("mifal.merge")

STATE_KEY = "base_health"  # {"snapshot": {...BaseHealth}, "commits": {sha: {"rerun": bool, "override": bool}}}
KEEP_COMMITS = 20
_RUN_URL = re.compile(r"^(.*?/actions/runs/\d+)")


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


def read(hub: GitHub) -> BaseHealth:
    """The checks of the base branch's head. Raises GitHubError. `paused` is not decided here."""
    return _read(hub)[0]


def _read(hub: GitHub) -> tuple[BaseHealth, int | None]:
    """`read`, and the workflow run of the head's checks whatever their state (the test times come from it)."""
    from . import merge_ci

    branch = hub.default_branch()
    sha = hub.get_ref_sha(branch)
    checks = mm.counted(hub.list_checks(sha))
    failed = [c for c in checks if c.state == "failure"]
    if failed:
        state = "red"
    elif any(c.state == "pending" for c in checks):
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
    return health, any_run_id


def evaluate(hub: GitHub, engine: Engine, rules: MergeRules) -> BaseHealth:
    """Read the base, save the snapshot, rerun once, and decide `paused`. Raises GitHubError."""
    health, any_run_id = _read(hub)
    rerun_now = False
    with mm._store_lock:
        data = _load(engine)
        commits: dict[str, Any] = data["commits"]
        mine = dict(commits.get(health.sha) or {})
        if health.state == "red" and rules.auto_ci_recovery and health.run_id is not None and not mine.get("rerun"):
            mine["rerun"] = True
            rerun_now = True
        health.overridden = bool(mine.get("override"))
        if health.state == "red":
            health.paused = not health.overridden
        elif health.state == "running" and mine.get("rerun"):
            health.paused = not health.overridden  # our own rerun of this commit is running: it is still red until it ends
        if mine:
            commits.pop(health.sha, None)
            commits[health.sha] = mine
        data["snapshot"] = health.model_dump()
        _save(engine, data)
    if health.state in ("green", "red") and any_run_id is not None:
        record_test_times(hub, engine, health.sha, any_run_id)
    if rerun_now and health.run_id is not None:
        try:
            hub.rerun_failed_jobs(health.run_id)
        except GitHubError as exc:  # the pause stands; the rerun is not tried again for this commit
            log.warning("merge: could not rerun the failed jobs of main at %s: %s", health.short_sha, exc)
        else:
            log.info("merge: main is red at %s (%s); reran the failed jobs once", health.short_sha,
                     ", ".join(health.checks_failed))
    return health


def record_test_times(hub: GitHub, engine: Engine, sha: str, run_id: int) -> None:
    """Store the test times of the finished CI run of the base head, once per commit (docs/ci.md, "Test time").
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
