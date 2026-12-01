"""Board merge manager: checks a board's PRs for conflicts and merges them on GitHub.

Per board (workflow) rules map the planner's risk level to `auto` (merge without a person) or `review` (merge only
after a person marked the task reviewed). Nothing merges from here: a PR that passes the gates gets a merge stage
(`merge_stage.py`, one item per task covering the PR and the merge). The stage rebases a conflicting branch, runs only
the tests mapped to the PR's files, force-pushes, waits for the required GitHub checks and then calls `_decide` once
more to merge. Rules, review marks, the last outcome per task and the stage records live in the repo's `settings`
table (no migration).

Trust boundary: the risk level comes from the planner agent, which reads the issue text, so a crafted issue can talk
its way to `low`. A board that must never merge without a person sets every level to `review`.

A review mark is tied to the PR, the commit it was given on (`head_sha`) and the run that made the PR. New commits on
the PR, a new run or a new PR make the mark stale: the manager then treats the task as unreviewed and drops the mark.
A merge drops the mark too."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from datetime import datetime, timezone
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from . import board as board_mod
from . import merge_summary
from . import prod_verify
from .config import Project
from .db import RunRow
from .home import load_global_settings
from .runtime.runindex import RunIndex, now_iso
from .runtime.ports import GhCheck, GhPr, GitHub, GitHubError
from .schemas import MergeOutcome, MergeRules, MergeRunResult, MergeStageRecord, ReplacedPr
from .settings import get_setting, set_setting

if TYPE_CHECKING:
    from .runtime.paths import RuntimePaths

log = logging.getLogger("mifal.merge")

REVIEWED_KEY = "merge_reviewed"  # {str(issue): {"pr": int, "sha": str, "run": int}}
STATE_KEY = "merge_state"  # {str(issue): outcome}
STAGE_KEY = "merge_stage"  # {str(issue): stage record}: the latest merge stage of a task, see `merge_stage.py`
CONFLICT_KEY = "merge_conflict"  # {str(issue): {"pr": int, "run": int}}: tasks whose conflict run holds the queue
CONFLICT_TRIES_KEY = "merge_conflict_tries"  # {str(issue): head sha}: the PR head a conflict run was started for
MISMATCH_NOTICE_KEY = "merge_sha_notified"  # {str(issue): head sha}: the PR head a mismatch notice was posted for
_RETRIES = 3  # GitHub answers `mergeable: null` while it computes it
_RETRY_DELAY_S = 1.0
_OK_STATES = {"clean", "has_hooks"}
_WAIT_INTERVAL_S = 30.0  # the merge stage: how often a PR waiting for its checks is looked at again
_CHECKS_IDLE_S = 10 * 60.0  # ... and how long it waits with no check running and the PR still not mergeable (the ceiling is the board rule `checks_max_wait_min`)

#: one merge run at a time per repo (keyed by the repo root)
_run_locks: dict[str, threading.Lock] = {}
_run_locks_guard = threading.Lock()
#: marks and states are read-modify-write JSON values: one writer at a time (every writer is in this process)
_store_lock = threading.Lock()


class MergeBusy(RuntimeError):
    """Another merge run is in progress."""


class MergeUnavailable(RuntimeError):
    """The repo has no GitHub connection."""


class NothingToReview(ValueError):
    """The task has no open PR, so there is nothing to mark reviewed."""


class MergeOff(RuntimeError):
    """The merge manager is turned off in the global settings."""


OFF_MESSAGE = "The merge manager is off. Turn it on in Settings."


def enabled(project: Project) -> bool:
    """The global switch (`GlobalSettings.merge_manager`), off by default."""
    return load_global_settings(project.home).merge_manager


def ensure_enabled(project: Project) -> None:
    if not enabled(project):
        raise MergeOff(OFF_MESSAGE)


def run_lock(project: Project) -> threading.Lock:
    key = str(project.root)
    with _run_locks_guard:
        return _run_locks.setdefault(key, threading.Lock())


def rules_key(workflow_id: str) -> str:
    return f"merge_rules:{workflow_id}"


def viewer_login(gh: GitHub | None) -> str | None:
    """The GitHub account mifal runs as (the default auto-merge author), or None when GitHub can't say."""
    if gh is None:
        return None
    try:
        return gh.repo().viewer_login
    except GitHubError as exc:
        log.warning("merge: could not read the GitHub account: %s", exc)
        return None


def get_rules(engine: Engine, workflow_id: str, viewer: str | None = None) -> MergeRules:
    """The board's saved rules over the defaults. `auto_authors` that were never saved default to `viewer` (the
    account mifal runs as): out of the box only your own issues auto-merge."""
    raw = get_setting(engine, rules_key(workflow_id))
    default_authors = [viewer] if viewer else []
    if isinstance(raw, dict):
        try:
            parsed = MergeRules.model_validate(raw)
            update: dict[str, Any] = {"levels": {**MergeRules().levels, **parsed.levels}}
            if "auto_authors" not in raw:
                update["auto_authors"] = default_authors
            return parsed.model_copy(update=update)
        except ValueError:
            log.warning("merge: invalid stored rules for %s, using defaults", workflow_id)
    return MergeRules(auto_authors=default_authors)


def set_rules(engine: Engine, workflow_id: str, rules: MergeRules) -> MergeRules:
    """A body without `auto_authors` keeps whatever list the board has (saved, or the default)."""
    complete = rules.model_copy(update={"levels": {**MergeRules().levels, **rules.levels}})
    data = complete.model_dump(mode="json")
    if "auto_authors" not in rules.model_fields_set:
        old = get_setting(engine, rules_key(workflow_id))
        if isinstance(old, dict) and isinstance(old.get("auto_authors"), list):
            data["auto_authors"] = old["auto_authors"]
        else:
            data.pop("auto_authors")
    set_setting(engine, rules_key(workflow_id), data)
    return get_rules(engine, workflow_id)


# ---- review marks --------------------------------------------------------------------------------


def review_marks(engine: Engine) -> dict[int, dict[str, Any]]:
    """Issue number -> {"pr", "sha", "run"}. Any other shape (such as a bare list of numbers) carries no commit, so it
    reads as no mark: the safe side, the task needs marking again."""
    raw = get_setting(engine, REVIEWED_KEY, {})
    if not isinstance(raw, dict):
        return {}
    out: dict[int, dict[str, Any]] = {}
    for k, v in raw.items():
        if str(k).isdigit() and isinstance(v, dict) and isinstance(v.get("pr"), int) and isinstance(v.get("run"), int):
            out[int(k)] = {"pr": v["pr"], "sha": str(v.get("sha") or ""), "run": v["run"]}
    return out


def mark_matches_run(mark: dict[str, Any] | None, pr_number: int | None, run_seq: int | None) -> bool:
    """The mark was given on this run's PR. This is the board's view: only a merge run checks the commit."""
    return mark is not None and pr_number is not None and mark["pr"] == pr_number and mark["run"] == run_seq


def _write_mark(engine: Engine, number: int, mark: dict[str, Any] | None) -> None:
    with _store_lock:
        marks: dict[str, Any] = {str(k): v for k, v in review_marks(engine).items()}
        if mark is None:
            marks.pop(str(number), None)
        else:
            marks[str(number)] = mark
        set_setting(engine, REVIEWED_KEY, marks)


def latest_run(engine: Engine, number: int, workflow_id: str) -> RunRow | None:
    """The task's latest run on this board, by the board's rule (a rerun of the reviews doesn't count)."""
    with Session(engine) as s:
        rows = list(s.exec(select(RunRow).where(RunRow.issue_number == number, col(RunRow.kind) != "review")).all())
    rows = [r for r in rows if r.workflow_id in (None, workflow_id)]
    return max(rows, key=lambda r: r.seq) if rows else None


def mark_reviewed(engine: Engine, gh: GitHub | None, number: int, workflow_id: str, on: bool = True) -> None:
    """Blocking when `on` (reads the PR's head commit from GitHub). Raises NothingToReview, MergeUnavailable and
    GitHubError."""
    if not on:
        _write_mark(engine, number, None)
        return
    run_row = latest_run(engine, number, workflow_id)
    if run_row is None or run_row.pr_number is None:
        raise NothingToReview(f"#{number} has no PR yet, so there is nothing to review")
    if gh is None:
        raise MergeUnavailable("this repo is not connected to GitHub")
    pr = gh.get_pr(run_row.pr_number)
    if pr.state != "open":
        raise NothingToReview(f"PR #{pr.number} of #{number} is {pr.state}, so there is nothing to review")
    _write_mark(engine, number, {"pr": pr.number, "sha": pr.head_sha, "run": run_row.seq})


# ---- conflict holds ------------------------------------------------------------------------------
# While a task's PR is being conflict-resolved and re-verified, fresh queued tasks do not start (so they open no PRs
# that could conflict with it in turn). The hold ends when the PR is merged or closed (the merge manager clears it),
# when the conflict run fails or is cancelled (a person takes over), or when the merge manager is turned off.


def conflict_holds(engine: Engine) -> dict[int, dict[str, int]]:
    raw = get_setting(engine, CONFLICT_KEY, {})
    if not isinstance(raw, dict):
        return {}
    return {int(k): {"pr": v["pr"], "run": v["run"]} for k, v in raw.items()
            if str(k).isdigit() and isinstance(v, dict) and isinstance(v.get("pr"), int)
            and isinstance(v.get("run"), int)}


def set_conflict_hold(engine: Engine, number: int, pr: int, run_seq: int) -> None:
    with _store_lock:
        holds: dict[str, Any] = {str(k): v for k, v in conflict_holds(engine).items()}
        holds[str(number)] = {"pr": pr, "run": run_seq}
        set_setting(engine, CONFLICT_KEY, holds)


def clear_conflict_hold(engine: Engine, number: int | None = None) -> bool:
    """Drop the hold of one task (all when `number` is None). True when something was dropped."""
    with _store_lock:
        holds: dict[str, Any] = {str(k): v for k, v in conflict_holds(engine).items()}
        if number is None:
            dropped = bool(holds)
            holds = {}
        else:
            dropped = holds.pop(str(number), None) is not None
        if dropped:
            set_setting(engine, CONFLICT_KEY, holds)
        return dropped


def tried_sha(engine: Engine, number: int) -> str | None:
    raw = get_setting(engine, CONFLICT_TRIES_KEY, {})
    value = raw.get(str(number)) if isinstance(raw, dict) else None
    return value if isinstance(value, str) else None


def remember_try(engine: Engine, number: int, sha: str) -> None:
    with _store_lock:
        raw = get_setting(engine, CONFLICT_TRIES_KEY, {})
        tries: dict[str, Any] = dict(raw) if isinstance(raw, dict) else {}
        tries[str(number)] = sha
        set_setting(engine, CONFLICT_TRIES_KEY, tries)


def active_conflict_holds(engine: Engine, index: Any) -> list[int]:
    """The tasks whose hold still blocks the queue. A hold whose latest run failed or was cancelled (or is gone) is
    cleared here: the conflict could not be resolved, so people take over and the queue must not stay stuck."""
    active: list[int] = []
    for number in conflict_holds(engine):
        latest = index.latest_for_issue(number)
        if latest is None or latest.status in ("failed", "cancelled"):
            clear_conflict_hold(engine, number)
            with _store_lock:  # the card must stop saying "resolving": a person has to step in
                states: dict[str, Any] = {str(k): v for k, v in merge_states(engine).items()}
                if states.get(str(number)) == "resolving":
                    states[str(number)] = "conflict"
                    set_setting(engine, STATE_KEY, states)
        else:
            active.append(number)
    return active


# ---- last outcome per task -----------------------------------------------------------------------


def merge_states(engine: Engine) -> dict[int, str]:
    raw = get_setting(engine, STATE_KEY, {})
    if not isinstance(raw, dict):
        return {}
    return {int(k): v for k, v in raw.items() if str(k).isdigit() and isinstance(v, str)}


def _remember(engine: Engine, outcomes: list[MergeOutcome]) -> None:
    if not outcomes:
        return
    with _store_lock:
        states: dict[str, Any] = {str(k): v for k, v in merge_states(engine).items()}
        for o in outcomes:
            states[str(o.number)] = o.outcome
        set_setting(engine, STATE_KEY, states)


def clear_merge_state(engine: Engine, number: int) -> None:
    """A new run starts for the task: drop the card's merge state, stage record and conflict hold of the earlier PR.
    A merged PR stays merged. The stage files (`merge/stages/<n>.json`) stay: they belong to the run that made them."""
    with _store_lock:
        states: dict[str, Any] = {str(k): v for k, v in merge_states(engine).items()}
        if states.get(str(number)) == "merged":
            return
        if states.pop(str(number), None) is not None:
            set_setting(engine, STATE_KEY, states)
        records: dict[str, Any] = {str(k): v for k, v in stage_records(engine).items()}
        if records.pop(str(number), None) is not None:
            set_setting(engine, STAGE_KEY, records)
    clear_conflict_hold(engine, number)


def remember_outcomes(engine: Engine, outcomes: list[MergeOutcome]) -> None:
    """Replace the stored outcome of these tasks (the merge stage reports `merged` or `merge_failed` this way)."""
    _remember(engine, outcomes)


# ---- merge stage records -------------------------------------------------------------------------


def stage_records(engine: Engine) -> dict[int, dict[str, Any]]:
    """Issue number -> the task's latest merge stage: {"status": running|succeeded|failed, "pr", "head" (the PR head it
    started on), "detail", "category" (conflict|tests|checks|timeout|error), "steps": [{"name", "status", "detail",
    "started_at", "finished_at"}], "started_at", "finished_at", "n" (its file `merge/stages/<n>.json`, which keeps every
    stage; this record is only the board's latest-stage view)}."""
    raw = get_setting(engine, STAGE_KEY, {})
    if not isinstance(raw, dict):
        return {}
    return {int(k): v for k, v in raw.items() if str(k).isdigit() and isinstance(v, dict)}


def write_stage(engine: Engine, number: int, record: dict[str, Any] | None) -> None:
    with _store_lock:
        records: dict[str, Any] = {str(k): v for k, v in stage_records(engine).items()}
        if record is None:
            records.pop(str(number), None)
        else:
            records[str(number)] = record
        set_setting(engine, STAGE_KEY, records)


def next_stage_number(paths: RuntimePaths, ticket: str) -> int:
    """The number of the next stage file of this ticket: one more than the highest existing."""
    d = paths.merge_stages_dir(ticket)
    nums = [int(p.stem) for p in d.glob("*.json") if p.stem.isdigit()] if d.is_dir() else []
    return max(nums, default=0) + 1


def write_stage_file(paths: RuntimePaths, ticket: str, n: int, record: dict[str, Any]) -> None:
    """Save the full record of stage `n` as `merge/stages/<n>.json` (atomic: tmp + replace). A failure to write is
    logged, never raised: the board's record in the settings is the source of the card."""
    d = paths.merge_stages_dir(ticket)
    target = d / f"{n}.json"
    tmp = d / f".{n}.json.tmp"
    try:
        d.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps({**record, "n": n}, indent=2), encoding="utf-8")
        os.replace(tmp, target)
    except OSError as exc:
        log.warning("merge: could not write %s: %s", target, exc)


def list_stages(paths: RuntimePaths, ticket: str) -> list[MergeStageRecord]:
    """Every merge stage of the task, oldest first. An unreadable or invalid file is skipped with a warning."""
    d = paths.merge_stages_dir(ticket)
    if not d.is_dir():
        return []
    out: list[MergeStageRecord] = []
    for p in d.glob("*.json"):
        if not p.stem.isdigit():
            continue
        try:
            out.append(MergeStageRecord.model_validate(json.loads(p.read_text(encoding="utf-8"))))
        except (OSError, ValueError) as exc:  # ValidationError is a ValueError
            log.warning("merge: skipping unreadable stage file %s: %s", p, exc)
    return sorted(out, key=lambda s: s.n)


def interrupt_stages(engine: Engine, paths: RuntimePaths | None = None) -> list[int]:
    """A stage that was running when the server stopped is over: mark it failed so the card offers a retry. With
    `paths` the stage's file under the ticket is closed the same way."""
    changed: list[int] = []
    for number, rec in stage_records(engine).items():
        if rec.get("status") != "running":
            continue
        detail = "The merge was interrupted by a restart; merge again."
        closed_at = now_iso()
        steps = [({**s, "status": "failed", "finished_at": closed_at} if s.get("status") == "running" else s)
                 for s in rec.get("steps") or []]
        closed = {**rec, "status": "failed", "category": "error", "cause": "restart",
                  "detail": detail, "summary": merge_summary.RESTART, "steps": steps, "finished_at": closed_at}
        write_stage(engine, number, closed)
        if paths is not None and isinstance(rec.get("n"), int):
            write_stage_file(paths, str(number), rec["n"], closed)
        remember_outcomes(engine, [MergeOutcome(number=number, pr=int(rec.get("pr") or 0), outcome="merge_failed",
                                                detail=detail)])
        changed.append(number)
    return changed


# ---- the run -------------------------------------------------------------------------------------


def _check_pr(gh: GitHub, number: int) -> GhPr:
    pr = gh.get_pr(number)
    for _ in range(_RETRIES - 1):
        if pr.state != "open" or pr.mergeable is not None:
            break
        time.sleep(_RETRY_DELAY_S)
        pr = gh.get_pr(number)
    return pr


def _mark_holds(mark: dict[str, Any] | None, pr: GhPr, run_seq: int) -> bool:
    """The mark covers exactly what would merge: this PR, this run, this commit."""
    return (mark_matches_run(mark, pr.number, run_seq) and mark is not None and bool(mark["sha"])
            and mark["sha"] == pr.head_sha)


def may_auto_merge(rules: MergeRules, author: str | None) -> bool:
    """The issue's author is on the board's auto-merge list (GitHub logins are case-insensitive)."""
    return author is not None and author.lower() in {a.lower() for a in rules.auto_authors}


QUARANTINE_CHECK = "quarantine"  # a check of an older CI layout (the quarantined tests now run as a non-blocking step of `server (1)`, ci.yml); kept so an old PR head still merges


def counted(checks: list[GhCheck]) -> list[GhCheck]:
    """The checks that can block a merge: the quarantine job is allowed to fail and is never one of them."""
    return [c for c in checks if c.name != QUARANTINE_CHECK]


def _only_quarantine_red(pr: GhPr, checks: list[GhCheck]) -> bool:
    """`unstable` because only the (non-required) quarantine job is red, everything else passed: the PR can merge."""
    if pr.mergeable_state != "unstable":
        return False
    rest = counted(checks)
    return len(rest) < len(checks) and any(c.name == QUARANTINE_CHECK and c.state == "failure" for c in checks) \
        and all(c.state == "success" for c in rest)


def _names(checks: list[GhCheck]) -> str:
    return ", ".join(c.name for c in checks)


def _blocker(gh: GitHub, pr: GhPr, read: list[GhCheck] | None = None) -> tuple[str, str]:
    """Why a PR whose `mergeable_state` is not clean can't merge: (outcome kind, detail). Reads the head commit's
    checks with one GitHub call, and only when the state does not already say it (draft, behind)."""
    state = pr.mergeable_state
    if state == "draft":
        return "draft", "The PR is a draft; mark it ready for review."
    if state == "behind":
        return "behind", "The branch is behind the base branch; update it first."
    checks = counted(read if read is not None else gh.list_checks(pr.head_sha))
    failed = [c for c in checks if c.state == "failure"]
    if failed:
        return "checks", f"CI failed: {_names(failed)}."
    running = [c for c in checks if c.state == "pending"]
    if running:
        verb = "is" if len(running) == 1 else "are"
        return "pending", f"Waiting for CI: {_names(running)} {verb} still running."
    if state == "blocked":
        return "blocked", "Blocked: required reviews or branch rules are not met."
    if state == "unstable" and checks and all(c.state == "success" for c in checks):
        # every check passed: GitHub has not recomputed the PR's state since they finished (it lags a little).
        # Waiting is right; a merge stage that read it as blocked would fail a green PR.
        return "pending", "Waiting for GitHub to update the PR after its checks finished."
    return "blocked", f"Not merged: the PR is {state or 'not ready'} (branch rules or checks)."


CI_SEEN_KEY = "merge_ci_seen"  # sticky: the repo has had a check at least once (a head with none is then "not started")


def _ci_seen(engine: Engine) -> bool:
    return bool(get_setting(engine, CI_SEEN_KEY, False))


def _ci_gate(
    gh: GitHub, engine: Engine, rules: MergeRules, head: str, known_heads: Iterable[str] = (),
) -> tuple[str, str, str] | None:
    """A merge needs finished checks on the exact head when the repo has CI (docs/merge-stage.md). Returns None when
    there is no CI to wait for, else (kind, detail, accepted check names): `pending` and `checks` stop the merge, and
    `merged` (never merges by itself) means every counted check on the head passed."""
    short = head[:7]
    checks = counted(gh.list_checks(head))
    base_names: set[str] = set()
    try:
        base_names = {c.name for c in counted(gh.list_checks(gh.get_ref_sha(gh.default_branch())))}
    except GitHubError as exc:  # the base is a hint about CI, not a reason to stop: the head's own checks decide
        log.warning("merge: could not read the checks of the base branch: %s", exc)
    seen = bool(checks) or bool(base_names) or _ci_seen(engine)
    if not seen:
        for earlier in known_heads:
            if earlier != head and counted(gh.list_checks(earlier)):
                seen = True
                break
    if not seen:
        return None
    if not _ci_seen(engine):
        with _store_lock:
            set_setting(engine, CI_SEEN_KEY, True)
    if not checks:
        return "pending", f"Waiting for CI to start on {short}.", ""
    failed = [c for c in checks if c.state == "failure"]
    if failed:
        return "checks", f"CI failed: {_names(failed)}.", ""
    running = [c for c in checks if c.state == "pending"]
    if running:
        verb = "is" if len(running) == 1 else "are"
        return "pending", f"Waiting for CI: {_names(running)} {verb} still running.", ""
    have = {c.name for c in checks}
    missing = [n for n in rules.required_checks if n in base_names and n not in have]
    if missing:
        return "pending", f"Waiting for required checks on {short}: {', '.join(missing)} (not started).", ""
    return "merged", "", f"{_names(checks)} on {short}"


def _record_pr(project: Project, engine: Engine, number: int, pr: GhPr, bus: Any = None) -> None:
    """Save what GitHub says about the PR (state, merge time) on every run of the issue that has it."""
    try:
        changed = RunIndex(project, engine).set_pr_state(number, pr.number, pr.state, pr.merged_at)
    except (OSError, ValueError) as exc:  # the merge happened or not regardless; a missing record is not worth failing
        log.warning("merge: could not record the state of PR #%s: %s", pr.number, exc)
        return
    if bus is not None:
        for r in changed:
            bus.run(r.ticket, r.seq)


def _decide(
    gh: GitHub, engine: Engine, rules: MergeRules, number: int, pr_number: int, run_seq: int, level: str,
    author: str | None = None, project: Project | None = None, bus: Any = None, stage: bool = False,
    expected_head: str | None = None, known_heads: Iterable[str] = (),
) -> tuple[MergeOutcome | None, bool]:
    """(outcome, merged by this call). A None outcome = the PR is closed without merging (nothing to do).

    `stage`: the gate in front of a merge stage. Review marks and risk rules apply as always, but a conflict, a
    branch that is behind or running checks do not stop it (the stage deals with them) and nothing is merged: a PR
    that may proceed comes back as `merging`."""

    def out(kind: str, detail: str) -> MergeOutcome:
        return MergeOutcome(number=number, pr=pr_number, outcome=kind, detail=detail)  # type: ignore[arg-type]

    pr = _check_pr(gh, pr_number)
    if project is not None and pr.state != "open":
        _record_pr(project, engine, number, pr, bus)
    if pr.state == "merged":
        return out("merged", "The PR is already merged."), False
    if pr.state != "open":
        return None, False
    if expected_head is not None and pr.head_sha != expected_head:
        # The stage read the PR a moment ago and saw `expected_head`; this read sees another commit. Judging the new
        # head here would fail the stage with whatever state that commit has (no checks yet: "unstable"). Wait
        # instead: the stage's next look sees the new commit and ends with "a new commit arrived", or, right after its
        # own push, waits for GitHub to show the pushed commit.
        return out("pending", "The PR head moved while the merge was checked; looking again."), False
    conflicted = pr.mergeable is False or pr.mergeable_state == "dirty"
    if conflicted and not stage:
        if number in conflict_holds(engine):
            return out("resolving", "Resolving merge conflict automatically"), False
        if tried_sha(engine, number) == pr.head_sha:
            return out("conflict", "The PR has merge conflicts. Automatic resolution failed; resolve it by hand "
                                   "or retry the run."), False
        return out("conflict", "The PR has merge conflicts."), False
    if pr.mergeable is None and not conflicted:
        return out("unknown", "GitHub has not worked out if the PR can merge yet; try again shortly."), False
    auto = rules.levels.get(level, "review") == "auto"  # type: ignore[call-overload]
    replaced = _replaced_head(project, engine, number, run_seq) if project is not None else None
    if replaced is not None:
        auto = False  # a run replaced the PR's head: a person looks at it, whatever the risk
    trusted = may_auto_merge(rules, author)
    needs_mark = not (auto and trusted)  # an `auto` rule only covers the issues of the listed authors
    if needs_mark:
        mark = review_marks(engine).get(number)
        if not _mark_holds(mark, pr, run_seq):
            if mark is not None:  # stale: new commits, a new run or a new PR since the review
                _write_mark(engine, number, None)
                return out("needs_review", "The PR changed after it was marked reviewed; review it again."), False
            if replaced is not None:
                return out("needs_review", f"PR #{replaced.pr} was replaced by run {run_seq}: review before merging"), False
            if auto:
                who = f"@{author}" if author else "an unknown author"
                return out("needs_review", f"Risk {level} auto-merges only issues of the listed authors; this one is "
                                           f"by {who}: waiting for a person to mark the task reviewed."), False
            return out("needs_review", f"Risk {level}: waiting for a person to mark the task reviewed."), False
    if stage:
        read = gh.list_checks(pr.head_sha) if pr.mergeable_state == "unstable" else None  # one read for both
        if not conflicted and pr.mergeable_state not in _OK_STATES and not (read and _only_quarantine_red(pr, read)):
            kind, detail = _blocker(gh, pr, read)
            if kind not in ("behind", "pending"):  # the stage rebases a branch that is behind and waits for CI
                return out(kind, detail), False
        return out("merging", "Merging: rebases if needed, waits for the GitHub checks, then merges."), False
    read = gh.list_checks(pr.head_sha) if pr.mergeable_state == "unstable" else None
    if pr.mergeable_state not in _OK_STATES and not (read and _only_quarantine_red(pr, read)):
        kind, detail = _blocker(gh, pr, read)
        return out(kind, detail), False
    if needs_mark and not _mark_holds(review_marks(engine).get(number), pr, run_seq):
        return out("needs_review", "The review mark was withdrawn."), False  # read again just before merging
    accepted = ""
    if (gate := _ci_gate(gh, engine, rules, pr.head_sha, known_heads)) is not None:
        if gate[0] != "merged":
            return out(gate[0], gate[1]), False
        accepted = gate[2]
    from . import base_health  # imports this module

    if (red := base_health.paused(gh, engine, rules)) is not None:  # the last gate: every path that merges comes here
        return out("base_red", f"Paused: main is red ({red.short_sha})"), False
    verified = _verified_sha(project, engine, number, run_seq) if project is not None else None
    if verified is None:
        log.debug("merge: run %s of #%s has no verified commit; merging without the commit check", run_seq, number)
    elif verified != pr.head_sha:
        return _mismatch(gh, engine, out, number, pr, verified), False
    try:
        gh.merge_pr(pr_number, rules.method, sha=expected_head or pr.head_sha)  # never a commit nobody checked
    except GitHubError as exc:
        if "HTTP 409" in str(exc):  # GitHub: the head moved between the check and the merge
            return _mismatch(gh, engine, out, number, pr, verified or "", moved=True), False
        return out("error", str(exc)[:300]), False
    if project is not None:
        _record_pr(project, engine, number, pr.model_copy(update={"state": "merged", "merged_at": now_iso()}), bus)
    done = out("merged", f"Merged with {rules.method}.")
    done.checks = accepted
    return done, True


def _replaced_head(project: Project, engine: Engine, number: int, run_seq: int) -> ReplacedPr | None:
    """The run's note that its push replaced the head of an open PR (docs/merge-stage.md), if it has one."""
    try:
        return RunIndex(project, engine).load(str(number), run_seq).replaced
    except (OSError, ValueError) as exc:
        log.warning("merge: could not read whether run %s of #%s replaced its PR: %s", run_seq, number, exc)
        return None


def _verified_sha(project: Project, engine: Engine, number: int, run_seq: int) -> str | None:
    """The commit the run delivered (its checks and reviews ran on it), or None for a run from before it was stored."""
    try:
        return RunIndex(project, engine).load(str(number), run_seq).verified_sha
    except (OSError, ValueError) as exc:
        log.warning("merge: could not read the verified commit of #%s run %s: %s", number, run_seq, exc)
        return None


def record_verified_sha(project: Project, engine: Engine, number: int, run_seq: int, sha: str) -> None:
    """The merge stage rebased the PR and its targeted tests passed on `sha`: that is now the verified commit."""
    try:
        RunIndex(project, engine).set_verified_sha(str(number), run_seq, sha)
    except (OSError, ValueError) as exc:
        log.warning("merge: could not record the verified commit of #%s run %s: %s", number, run_seq, exc)


def _mismatch(
    gh: GitHub, engine: Engine, out: Any, number: int, pr: GhPr, verified: str, moved: bool = False
) -> MergeOutcome:
    """The PR head is not the verified commit: do not merge, and tell a person once per head commit."""
    if moved:
        detail = "The PR head moved while merging; manual intervention needed."
    else:
        detail = f"PR head {pr.head_sha[:7]} does not match the verified commit {verified[:7]}; manual intervention needed."
    with _store_lock:
        raw = get_setting(engine, MISMATCH_NOTICE_KEY, {})
        seen: dict[str, Any] = dict(raw) if isinstance(raw, dict) else {}
        fresh = seen.get(str(number)) != pr.head_sha
        if fresh:
            seen[str(number)] = pr.head_sha
            set_setting(engine, MISMATCH_NOTICE_KEY, seen)
    if fresh:
        try:
            gh.create_comment(number, f"mifal did not merge PR #{pr.number}. {detail} Re-run the task so the new head is "
                                      "checked, or merge it yourself on GitHub.")
        except GitHubError as exc:  # the outcome still shows on the board
            log.warning("merge: comment on #%s failed: %s", number, exc)
    return out("sha_mismatch", detail)  # type: ignore[no-any-return]


def run(
    project: Project, engine: Engine, runtime: Any, workflow_id: str, only: int | None = None, bus: Any = None,
    by_person: bool = False,
) -> MergeRunResult:
    """Blocking (GitHub calls): callers use `asyncio.to_thread`. Raises MergeOff, MergeBusy, MergeUnavailable and the
    board's WorkflowNotFound / WorkflowInactive.

    Merges nothing itself: a task that passes the gates gets a merge stage (outcome `merging`). `only` is a person
    pressing Retry merge on one task: a stage that failed on the same PR head is always started again. `by_person` is
    the dialog's Start merging (no `only`): a failed stage is retried when something changed (`_retry_reason`). The
    minute tick retries only after the checks went green, once per head."""
    ensure_enabled(project)
    hub = runtime.ports.github
    if hub is None:
        raise MergeUnavailable("this repo is not connected to GitHub")
    lock = run_lock(project)
    if not lock.acquire(blocking=False):
        raise MergeBusy("a merge run is already in progress")
    try:
        board = board_mod.build_board(project, engine, runtime, workflow_id)
        rules = get_rules(engine, workflow_id, viewer_login(hub))
        train = _train_on(project, engine, runtime, workflow_id)
        from . import base_health  # imports this module

        red = base_health.paused(hub, engine, rules)  # one read per run; also refreshes the board's snapshot
        outcomes: list[MergeOutcome] = []
        for card in sorted(board.cards, key=lambda c: c.number):
            card_run = card.run
            if card_run is None or card_run.pr is None or card_run.status != "succeeded":
                continue
            if only is not None and card.number != only:
                continue
            level = card_run.risk.level if card_run.risk else "high"  # no risk level: the safest rule
            try:
                if runtime.merge_stage_active(card.number):
                    outcome: MergeOutcome | None = MergeOutcome(
                        number=card.number, pr=card_run.pr.number, outcome="merging", detail="A merge is in progress.")
                elif card_run.stack_hold is not None:  # stacked umbrellas: the stack is paused
                    outcome = MergeOutcome(number=card.number, pr=card_run.pr.number, outcome="train",
                                           detail=f"{card_run.stack_hold.reason}: the stack is paused.")
                elif card_run.stack_on is not None:  # bottom-up: the base PR merges first, then this one is retargeted
                    outcome = MergeOutcome(number=card.number, pr=card_run.pr.number, outcome="train",
                                           detail=f"Waiting for #{card_run.stack_on} to merge first (stacked).")
                elif train and card_run.pr.state not in ("merged", "closed") and (hold := train_hold(runtime, card.number)) is not None:
                    outcome = MergeOutcome(number=card.number, pr=card_run.pr.number, outcome="train", detail=hold)
                else:
                    outcome, _ = _decide(hub, engine, rules, card.number, card_run.pr.number, card_run.seq, level,
                                         card.author, project, bus, stage=True)
                    if only is not None and outcome is not None and outcome.outcome == "checks":
                        outcome = _retry_red_ci(hub, engine, rules, card.number, card_run.pr.number, outcome)
                    if red is not None and outcome is not None and outcome.outcome == "merging":
                        outcome = MergeOutcome(number=card.number, pr=card_run.pr.number, outcome="base_red",
                                               detail=f"Paused: main is red ({red.short_sha})")
                    elif outcome is not None and (outcome.outcome == "merging" or _waiting_went_red(engine, card.number, outcome)):
                        outcome = _queue_stage(hub, engine, runtime, workflow_id, card.number, card_run.pr.number,
                                               card_run.seq, level, card.author,
                                               source="task" if only is not None else "dialog" if by_person else "tick")
            except GitHubError as exc:
                outcome = MergeOutcome(number=card.number, pr=card_run.pr.number, outcome="error",
                                       detail=str(exc)[:300])
            if outcome is None or outcome.outcome == "merged":
                clear_conflict_hold(engine, card.number)  # merged or closed: the queue may go on
            if outcome is None:
                continue
            outcomes.append(outcome)
        _remember(engine, outcomes)
        return MergeRunResult(workflow=workflow_id, outcomes=outcomes)
    finally:
        lock.release()


def _train_on(project: Project, engine: Engine, runtime: Any, workflow_id: str) -> bool:
    """Prod verify merges one PR at a time per repo (docs/prod.md): true when this board verifies after merging."""
    try:
        graph = runtime.load_active(workflow_id)[1].graph
    except Exception:  # noqa: BLE001 - an unusable workflow: the board build above would already have failed
        return False
    return prod_verify.verify_enabled(project, engine, graph, workflow_id)


def train_hold(runtime: Any, number: int) -> str | None:
    """Why the PR of task `number` waits for the merge train: a verify run of this repo is queued, running or waiting
    for approval, or another task's merge is in progress. None = it may go on."""
    for run_ in prod_verify.open_verify_runs(runtime.index):
        if run_.ticket == str(number):  # the task's own verify run does not hold its own merge outcome
            continue
        return prod_verify.train_detail(run_)
    with runtime._stages_guard:
        others = sorted(n for n in runtime._stages if n != number)
    if others:
        return f"waiting for the train (#{others[0]} merging)"
    return None


def _retry_red_ci(
    hub: GitHub, engine: Engine, rules: MergeRules, number: int, pr_number: int, outcome: MergeOutcome,
) -> MergeOutcome:
    """Retry merge on a card whose CI is red: offer what CI recovery does (rerun the failed jobs) when a rerun is left,
    by turning the outcome into `merging` (the caller queues the stage); otherwise keep the `checks` outcome and say
    why nothing was offered."""
    from . import merge_ci

    if not rules.auto_ci_recovery:
        return outcome
    head = hub.get_pr(pr_number).head_sha
    if not merge_ci.rerun_available(engine, number, head):
        return outcome.model_copy(update={"detail": f"{outcome.detail} The failed jobs were already rerun on this commit."})
    return MergeOutcome(number=number, pr=pr_number, outcome="merging",
                        detail="CI failed: the failed jobs are rerun, then it merges when they pass.")


def _waiting_went_red(engine: Engine, number: int, outcome: MergeOutcome) -> bool:
    """The stage is parked as Waiting for CI and the checks have since failed: a stage runs again so the normal
    `checks` path (CI recovery, the failure comment) applies instead of leaving the card amber."""
    if outcome.outcome != "checks":
        return False
    previous = stage_records(engine).get(number)
    return previous is not None and previous.get("status") == "failed" and bool(previous.get("waiting"))


def _queue_stage(
    hub: GitHub, engine: Engine, runtime: Any, workflow_id: str, number: int, pr_number: int, run_seq: int, level: str,
    author: str | None, *, source: str,
) -> MergeOutcome:
    """Start the task's merge stage. A stage that already failed on this PR head is started again when `source` allows
    it (`_retry_reason`); otherwise the outcome says why it was not (it would fail the same way, and the Coder is not
    free). `source`: "task" (Retry merge on the card: always), "dialog" (Start merging) or "tick" (the minute loop)."""
    from .merge_stage import StageRequest

    head = hub.get_pr(pr_number).head_sha
    previous = stage_records(engine).get(number)
    retry: str | None = None
    if previous is not None and previous.get("status") == "failed" and previous.get("head") == head:
        retry, skipped = _retry_reason(hub, previous, head, source)
        if skipped is not None:
            return MergeOutcome(number=number, pr=pr_number, outcome="merge_failed", detail=skipped)
    request = StageRequest(number=number, pr=pr_number, workflow_id=workflow_id, run_seq=run_seq, level=level,
                           author=author, head=head, retry=retry)
    write_stage(engine, number, {
        "status": "running", "pr": pr_number, "head": head, "detail": "Starting the merge.", "category": None,
        "steps": [], "started_at": now_iso(), "finished_at": None,
        # once per head: the tick's retry after a green rerun survives the new record
        "auto_retried_head": head if source == "tick" and retry else (previous or {}).get("auto_retried_head"),
    })
    if not runtime.queue_merge_stage(request):
        write_stage(engine, number, previous)
        return MergeOutcome(number=number, pr=pr_number, outcome="error",
                            detail="The runtime is not running, so the merge could not start.")
    return MergeOutcome(number=number, pr=pr_number, outcome="merging",
                        detail="Merging: rebases if needed, waits for the GitHub checks, then merges.")


def _ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _retry_reason(hub: GitHub, previous: dict[str, Any], head: str, source: str) -> tuple[str | None, str | None]:
    """A stage failed on this PR head. (the name of the stage's first step when it is started again, None) or (None,
    why it is not). A per-task retry always runs; a green rerun of the checks (the failure was `checks` or `timeout`)
    retries from the dialog and, once per head, from the tick; the dialog also retries when a check ran after the
    failure. A stage interrupted by a restart (`cause: "restart"`) retries the same way, once per head from the tick."""
    if source == "task":
        return "Retry merge", None
    category = previous.get("category")
    checks = counted(hub.list_checks(head))
    green = category in ("checks", "checks_unmapped", "timeout") and bool(checks) and all(c.state == "success" for c in checks)
    github_error = category == "error" and previous.get("cause") == "github"  # GitHub did not answer: nothing else is wrong
    if category == "error" and previous.get("cause") == "restart":  # the server stopped mid-stage: nothing is wrong
        if source == "tick" and previous.get("auto_retried_head") == head:
            return None, str(previous.get("detail") or "The last merge failed.")  # once per head
        return "Retry after restart", None
    if github_error and source == "tick":
        if previous.get("auto_retried_head") == head:
            return None, str(previous.get("detail") or "The last merge failed.")
        return "Retry after GitHub error", None
    if green and source == "tick" and previous.get("auto_retried_head") == head:
        return None, str(previous.get("detail") or "The last merge failed.")  # the one automatic retry is used up
    if green:
        return "Retry after checks passed", None
    if previous.get("waiting") and any(c.state == "failure" for c in checks):
        return "Retry after checks finished", None  # was Waiting for CI; the checks failed: the normal `checks` path
    if source == "tick":
        return None, str(previous.get("detail") or "The last merge failed.")
    failed_at = _ts(previous.get("finished_at"))
    newest = max((t for t in (_ts(c.completed_at) for c in checks) if t is not None), default=None)
    if newest is not None and failed_at is not None and newest > failed_at:
        return "Retry after new checks", None
    title = _stage_title(category)
    if category in ("checks", "checks_unmapped", "timeout"):
        why = ("checks still failing" if any(c.state == "failure" for c in checks) else
               "checks still running" if any(c.state == "pending" for c in checks) else "no new checks since")
    else:
        why = "nothing changed since"
    return None, f"Not retried: failed on this commit ({title}); {why}. Retry merge on the card starts it anyway."


def _stage_title(category: Any) -> str:
    from .merge_stage import _CATEGORY_TITLE

    return _CATEGORY_TITLE.get(str(category), _CATEGORY_TITLE["error"])


def _announce(gh: GitHub, outcome: MergeOutcome) -> None:
    try:
        gh.create_comment(outcome.number, f"mifal merged PR #{outcome.pr}. {outcome.detail}")
    except GitHubError as exc:  # the merge happened; a missing comment is not worth failing the run
        log.warning("merge: comment on #%s failed: %s", outcome.number, exc)
