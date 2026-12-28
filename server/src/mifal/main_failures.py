"""What CI said about main's last commits (#1507, docs/ci.md, "A failure main has too").

A pull request that fails with a failure main has too must not go back to the Coder for it. So mifal keeps, for each base
branch, the failures of the last `KEEP` commits whose CI finished, in the form `ci_failures.signature()` gives (so
`same_failure()` compares them). A failure can show only sometimes, so the newest commit alone is not enough: an entry has
`now` (the failures of its latest attempt) and `had` (every attempt's failures: a re-run erases the failure it fixed).

Since #1508 a push to main runs no phone audit, only the nightly and manual runs do. Those runs are read for their browser
findings only: the Flake hunt in them is red on purpose. The newest commit with such a run is kept even when it is older
than `KEEP` commits.

Never raises: a GitHub error stores nothing, and the next read tries again."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.engine import Engine

from . import base_health, merge_ci
from . import merge_manager as mm
from .runtime import ci_failures, junit
from .runtime.ports import GhCheck, GitHub, GitHubError

log = logging.getLogger("mifal.merge")

STATE_KEY = "main_failures"  # {branch: [{sha, seen_at, fingerprint, now, had, audited}], newest commit first}
KEEP = 5  # commits with a finished CI
LOOK_BACK = 15  # commits looked at to find `KEEP` finished ones


def _load(engine: Engine) -> dict[str, Any]:
    raw = mm.get_setting(engine, STATE_KEY, {})
    return dict(raw) if isinstance(raw, dict) else {}


def entries(engine: Engine, branch: str) -> list[dict[str, Any]]:
    """The stored commits of `branch`, newest first."""
    rows = _load(engine).get(branch)
    return [dict(e) for e in rows if isinstance(e, dict) and e.get("sha")] if isinstance(rows, list) else []


def _fingerprint(checks: list[GhCheck]) -> list[list[str]]:
    return sorted([c.name, c.state, c.completed_at] for c in checks)


def _failures(hub: GitHub, sha: str, checks: list[GhCheck], by_run: dict[int | None, list[GhCheck]], background: set[int | None]) -> list[str]:
    """The failures of the finished checks of one commit: every failing test of the push runs, the browser findings of
    the nightly and manual ones."""
    out: list[str] = []
    for run_id, group in by_run.items():
        failed = [c for c in group if c.state == "failure"]
        if not failed or run_id is None:
            continue
        read = merge_ci.read_report_sync(hub, sha, checks=group)
        ids = ci_failures.signature(read)
        if run_id in background:
            ids = [i for i in read.failed_now if junit.is_browser_id(i)]
        out += [i for i in ids if i not in out]
    return out


def note(hub: GitHub, engine: Engine, branch: str, sha: str, checks: list[GhCheck] | None = None) -> bool:
    """Read the CI of one commit of `branch` and store its failures when it has finished and changed since it was last
    read. True when the commit is stored (finished). Never raises."""
    try:
        return _note(hub, engine, branch, sha, checks)
    except GitHubError as exc:
        log.warning("main failures: could not read the checks of %s: %s", sha[:7], exc)
    except Exception:  # noqa: BLE001 - what main had never fails the CI step or the merge manager
        log.exception("main failures: could not read the checks of %s", sha[:7])
    return False


def _note(hub: GitHub, engine: Engine, branch: str, sha: str, checks: list[GhCheck] | None) -> bool:
    counted = mm.counted(hub.list_checks(sha) if checks is None else checks)
    by_run: dict[int | None, list[GhCheck]] = {}
    for c in counted:
        by_run.setdefault(merge_ci.run_id_in(c.url), []).append(c)
    background = {rid for rid in by_run if rid is not None and base_health._run_event(hub, rid) in base_health.BACKGROUND_EVENTS}
    front = [c for rid, group in by_run.items() if rid not in background for c in group]
    if not front or any(c.state == "pending" for c in front):
        return False  # no CI, or not finished
    done = [c for c in counted if c.state != "pending"]
    audited = any(c.name == mm.PHONE_AUDIT_CHECK and c.state != "pending" for rid in background for c in by_run[rid])
    fingerprint = _fingerprint(done)
    old = next((e for e in entries(engine, branch) if e["sha"] == sha), None)
    if old is not None and old.get("fingerprint") == fingerprint:
        return True
    finished_runs = {rid: [c for c in group if c.state != "pending"] for rid, group in by_run.items()}
    now = _failures(hub, sha, done, finished_runs, background)
    had = list(dict.fromkeys([*((old or {}).get("had") or []), *now]))
    row = {"sha": sha, "seen_at": datetime.now(timezone.utc).isoformat(), "fingerprint": fingerprint, "now": now,
           "had": had, "audited": audited or bool((old or {}).get("audited"))}
    with mm._store_lock:
        data = _load(engine)
        rows = [e for e in entries(engine, branch) if e["sha"] != sha]
        at = next((i for i, e in enumerate(entries(engine, branch)) if e["sha"] == sha), 0)  # a re-read keeps its place
        rows.insert(at, row)
        data[branch] = _trim(rows)
        mm.set_setting(engine, STATE_KEY, data)
    return True


def _trim(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The first `KEEP`, and the newest audited one when it is older."""
    kept = rows[:KEEP]
    older = next((e for e in rows[KEEP:] if e.get("audited")), None)
    if older is not None and not any(e.get("audited") for e in kept):
        kept.append(older)
    return kept


def refresh(hub: GitHub, engine: Engine, branch: str, commits: list[str]) -> None:
    """Read the CI of the commits of `branch` (`commits`, newest first): until `KEEP` with a finished CI are known, at
    most `LOOK_BACK` commits. A stored commit is read again too (a nightly audit finishes after main moved on); `note` reads
    no report or log when its checks did not change. Never raises."""
    have = {e["sha"] for e in entries(engine, branch)}
    found = 0
    for sha in commits[:LOOK_BACK]:
        if found >= KEEP:
            break
        if not note(hub, engine, branch, sha) and sha not in have:
            continue  # not finished; a stored commit whose re-read failed still counts
        found += 1
    order = {sha: i for i, sha in enumerate(commits)}
    with mm._store_lock:
        data = _load(engine)
        rows = entries(engine, branch)
        rows.sort(key=lambda e: order.get(e["sha"], len(order)))  # stable: stored commits outside the list stay behind
        data[branch] = _trim(rows)
        mm.set_setting(engine, STATE_KEY, data)
