"""The nightly flake hunt (docs/flaky-tests.md, "Nightly flake hunt"): `.github/workflows/flake-hunt.yml` runs the whole
server suite without the retry (plain and in random order; a run started by hand adds the chaos delay) and uploads one
JUnit report each. Its job `new-tests` runs the tests added in the last 7 days many times with another seed each time
(`scripts/new_tests_hunt.py`) and uploads a JSON report, `flake-hunt-new`. Every test that failed in a pass is recorded in
the flaky-test registry as an occurrence with `source: "nightly"`, its failure text and, from the new-tests job, its seed;
it counts towards the fix ticket like a retry in a PR. The hunt is never required, so a failure in it never blocks a PR;
this module only reads it."""

from __future__ import annotations

import asyncio
import json
import logging
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from . import flaky, flaky_guard, merge_ci
from . import merge_manager as mm
from .runtime import junit
from .runtime.ports import GitHubError

if TYPE_CHECKING:
    from .runtime.engine import Runtime

log = logging.getLogger("mifal.flaky")

WORKFLOW = "flake-hunt.yml"
MODES = ("plain", "chaos", "random")  # the artifacts are `flake-hunt-<mode>`; a pass that did not run has none
NEW_ARTIFACT = "flake-hunt-new"  # the report of the new-tests job (JSON, not JUnit)
STATE_KEY = "flake_hunt"  # {"seen": [workflow run ids already read]}
KEEP_SEEN = 30
LOOKBACK = 3  # finished runs looked at in one pass


def artifact(mode: str) -> str:
    return f"flake-hunt-{mode}"


def failures_of(hub: Any, run_id: int) -> tuple[dict[str, tuple[str, str]], bool]:
    """`({test id: (mode, failure text)}, complete)`: the first pass in which each test failed. `complete` is False when a
    report could not be read (GitHub error), so the run is read again next time. Raises nothing."""
    found: dict[str, tuple[str, str]] = {}
    complete = True
    for mode in MODES:
        try:
            report = hub.run_report(run_id, artifact(mode))
            if report is None:
                continue
            results = junit.parse_junit(report)
        except GitHubError as exc:
            log.warning("flake hunt: could not read %s of run %s: %s", artifact(mode), run_id, exc)
            complete = False
            continue
        except ValueError as exc:
            log.warning("flake hunt: %s of run %s is unreadable: %s", artifact(mode), run_id, exc)
            continue
        for r in results:
            if r.failed and r.nodeid not in found:
                text = junit.failure_text(report, [r.nodeid])
                found[r.nodeid] = (mode, text.split("\n", 1)[1].strip() if "\n" in text else text)
    return found, complete


def new_failures(hub: Any, run_id: int) -> tuple[dict[str, tuple[int | None, str]], bool]:
    """`({test id: (seed, failure text)}, complete)` from the new-tests job's report: the first failing seed of each test.
    `complete` is False when the report could not be read (GitHub error). A run without the artifact gives ({}, True)."""
    try:
        report = hub.run_report(run_id, NEW_ARTIFACT)
        if report is None:
            return {}, True
        data = json.loads(report)
    except GitHubError as exc:
        log.warning("flake hunt: could not read %s of run %s: %s", NEW_ARTIFACT, run_id, exc)
        return {}, False
    except ValueError as exc:
        log.warning("flake hunt: %s of run %s is unreadable: %s", NEW_ARTIFACT, run_id, exc)
        return {}, True
    found: dict[str, tuple[int | None, str]] = {}
    for f in (data.get("failures") if isinstance(data, dict) else None) or []:
        if not isinstance(f, dict) or not isinstance(f.get("nodeid"), str):
            continue
        seed = f.get("seed")
        found[f["nodeid"]] = (seed if isinstance(seed, int) else None, str(f.get("text") or ""))
    return found, True


async def ingest(rt: "Runtime") -> list[str]:
    """Record the failures of the finished hunts not read yet; returns the test ids recorded. A run's failures are
    recorded once (per commit, by the registry). A GitHub error on the list call (a repo without the workflow gives a
    404) is logged as a warning and gives []."""
    hub = rt.ports.github
    if hub is None:
        return []
    try:
        runs = await asyncio.to_thread(hub.list_workflow_runs, WORKFLOW, LOOKBACK)
    except GitHubError as exc:
        log.warning("flake hunt: cannot list %s runs: %s", WORKFLOW, exc)
        return []
    state = mm.get_setting(rt.engine, STATE_KEY, {})
    seen: list[int] = [int(x) for x in (state.get("seen") or [])] if isinstance(state, dict) else []
    recorded: list[str] = []
    # the stage-less `CiRecovery`: it opens the fix ticket and comments on it; there is no PR and no git here
    recovery = merge_ci.CiRecovery(SimpleNamespace(engine=rt.engine, hub=hub, rt=rt, git=None,
                                                    req=SimpleNamespace(number=0, pr=None)))  # type: ignore[arg-type]
    for run in reversed(runs):  # oldest first
        if run.id in seen:
            continue
        found, complete = await asyncio.to_thread(failures_of, hub, run.id)
        fresh, fresh_ok = await asyncio.to_thread(new_failures, hub, run.id)
        complete = complete and fresh_ok
        seeds: dict[str, int | None] = {}
        for tid, (seed, text) in fresh.items():  # a test both jobs found keeps the entry with the seed
            found[tid] = ("new", text)
            seeds[tid] = seed
        allowed = set(flaky_guard.admit(
            rt.engine, "nightly", run.head_sha, [flaky.clean_id(t) for t in found],
            excerpts={flaky.clean_id(t): v[1] for t, v in found.items()}, on_change=recovery._attention,
            event=lambda kind, msg: log.warning("flake hunt: %s", msg)))
        for test_id, (mode, text) in found.items():
            if flaky.clean_id(test_id) not in allowed:
                continue
            note = f"[{mode}] {text}"[-flaky.EXCERPT_CAP:]
            await recovery._flake(test_id, run.head_sha, run.url, "nightly", False, note, seed=seeds.get(test_id))
            recorded.append(test_id)
        if complete:
            seen.append(run.id)
    mm.set_setting(rt.engine, STATE_KEY, {"seen": seen[-KEEP_SEEN:]})
    return recorded
