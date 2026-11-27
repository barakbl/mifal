"""Board merge manager: checks a board's PRs for conflicts and merges them on GitHub.

Per board (workflow) rules map the planner's risk level to `auto` (merge without a person) or `review` (merge only
after a person marked the task reviewed). A conflicting PR is flagged here; the engine's merge tick then starts a conflict
run (the Coder merges the base in and resolves it), see "conflict holds" below. Rules, review marks and the last
outcome per task live in the repo's `settings` table (no migration).

Trust boundary: the risk level comes from the planner agent, which reads the issue text, so a crafted issue can talk
its way to `low`. A board that must never merge without a person sets every level to `review`.

A review mark is tied to the PR, the commit it was given on (`head_sha`) and the run that made the PR. New commits on
the PR, a new run or a new PR make the mark stale: the manager then treats the task as unreviewed and drops the mark.
A merge drops the mark too."""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from . import board as board_mod
from .config import Project
from .db import RunRow
from .home import load_global_settings
from .runtime.runindex import RunIndex, now_iso
from .runtime.ports import GhCheck, GhPr, GitHub, GitHubError
from .schemas import MergeOutcome, MergeRules, MergeRunResult
from .settings import get_setting, set_setting

log = logging.getLogger("mifal.merge")

REVIEWED_KEY = "merge_reviewed"  # {str(issue): {"pr": int, "sha": str, "run": int}}
STATE_KEY = "merge_state"  # {str(issue): outcome}
CONFLICT_KEY = "merge_conflict"  # {str(issue): {"pr": int, "run": int}}: tasks whose conflict run holds the queue
CONFLICT_TRIES_KEY = "merge_conflict_tries"  # {str(issue): head sha}: the PR head a conflict run was started for
MISMATCH_NOTICE_KEY = "merge_sha_notified"  # {str(issue): head sha}: the PR head a mismatch notice was posted for
_RETRIES = 3  # GitHub answers `mergeable: null` while it computes it
_RETRY_DELAY_S = 1.0
_OK_STATES = {"clean", "has_hooks"}
_WAIT_INTERVAL_S = 30.0  # `wait_for_checks`: how often a waiting PR is checked again
_WAIT_MAX_S = 15 * 60.0  # ... and how long it is waited for
_WAIT_LOCK_S = 5.0  # how long a waiter queues behind another merge run per tick
WAIT_MESSAGE = "Waiting for CI, merges when it passes."

#: one merge run at a time per repo (keyed by the repo root)
_run_locks: dict[str, threading.Lock] = {}
_run_locks_guard = threading.Lock()
#: marks and states are read-modify-write JSON values: one writer at a time (every writer is in this process)
_store_lock = threading.Lock()


#: (repo root, issue) -> (PR head sha, cancel event) of the background waits
_waiters: dict[tuple[str, int], tuple[str, threading.Event]] = {}
_waiters_guard = threading.Lock()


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


def remember_outcomes(engine: Engine, outcomes: list[MergeOutcome]) -> None:
    """Replace the stored outcome of these tasks (the engine marks a conflict as `resolving`)."""
    _remember(engine, outcomes)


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


def _names(checks: list[GhCheck]) -> str:
    return ", ".join(c.name for c in checks)


def _blocker(gh: GitHub, pr: GhPr) -> tuple[str, str]:
    """Why a PR whose `mergeable_state` is not clean can't merge: (outcome kind, detail). Reads the head commit's
    checks with one GitHub call, and only when the state does not already say it (draft, behind)."""
    state = pr.mergeable_state
    if state == "draft":
        return "draft", "The PR is a draft; mark it ready for review."
    if state == "behind":
        return "behind", "The branch is behind the base branch; update it first."
    checks = gh.list_checks(pr.head_sha)
    failed = [c for c in checks if c.state == "failure"]
    if failed:
        return "checks", f"CI failed: {_names(failed)}."
    running = [c for c in checks if c.state == "pending"]
    if running:
        verb = "is" if len(running) == 1 else "are"
        return "pending", f"Waiting for CI: {_names(running)} {verb} still running."
    if state == "blocked":
        return "blocked", "Blocked: required reviews or branch rules are not met."
    return "blocked", f"Not merged: the PR is {state or 'not ready'} (branch rules or checks)."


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
    author: str | None = None, project: Project | None = None, bus: Any = None,
) -> tuple[MergeOutcome | None, bool]:
    """(outcome, merged by this call). A None outcome = the PR is closed without merging (nothing to do)."""

    def out(kind: str, detail: str) -> MergeOutcome:
        return MergeOutcome(number=number, pr=pr_number, outcome=kind, detail=detail)  # type: ignore[arg-type]

    pr = _check_pr(gh, pr_number)
    if project is not None and pr.state != "open":
        _record_pr(project, engine, number, pr, bus)
    if pr.state == "merged":
        return out("merged", "The PR is already merged."), False
    if pr.state != "open":
        return None, False
    if pr.mergeable is False or pr.mergeable_state == "dirty":
        if number in conflict_holds(engine):
            return out("resolving", "Resolving merge conflict automatically"), False
        if tried_sha(engine, number) == pr.head_sha:
            return out("conflict", "The PR has merge conflicts. Automatic resolution failed; resolve it by hand "
                                   "or retry the run."), False
        return out("conflict", "The PR has merge conflicts."), False
    if pr.mergeable is None:
        return out("unknown", "GitHub has not worked out if the PR can merge yet; try again shortly."), False
    auto = rules.levels.get(level, "review") == "auto"  # type: ignore[call-overload]
    trusted = may_auto_merge(rules, author)
    needs_mark = not (auto and trusted)  # an `auto` rule only covers the issues of the listed authors
    if needs_mark:
        mark = review_marks(engine).get(number)
        if not _mark_holds(mark, pr, run_seq):
            if mark is not None:  # stale: new commits, a new run or a new PR since the review
                _write_mark(engine, number, None)
                return out("needs_review", "The PR changed after it was marked reviewed; review it again."), False
            if auto:
                who = f"@{author}" if author else "an unknown author"
                return out("needs_review", f"Risk {level} auto-merges only issues of the listed authors; this one is "
                                           f"by {who}: waiting for a person to mark the task reviewed."), False
            return out("needs_review", f"Risk {level}: waiting for a person to mark the task reviewed."), False
    if pr.mergeable_state not in _OK_STATES:
        kind, detail = _blocker(gh, pr)
        return out(kind, detail), False
    if needs_mark and not _mark_holds(review_marks(engine).get(number), pr, run_seq):
        return out("needs_review", "The review mark was withdrawn."), False  # read again just before merging
    verified = _verified_sha(project, engine, number, run_seq) if project is not None else None
    if verified is None:
        log.debug("merge: run %s of #%s has no verified commit; merging without the commit check", run_seq, number)
    elif verified != pr.head_sha:
        return _mismatch(gh, engine, out, number, pr, verified), False
    try:
        gh.merge_pr(pr_number, rules.method, sha=pr.head_sha)
    except GitHubError as exc:
        if "HTTP 409" in str(exc):  # GitHub: the head moved between the check and the merge
            return _mismatch(gh, engine, out, number, pr, verified or "", moved=True), False
        return out("error", str(exc)[:300]), False
    if project is not None:
        _record_pr(project, engine, number, pr.model_copy(update={"state": "merged", "merged_at": now_iso()}), bus)
    return out("merged", f"Merged with {rules.method}."), True


def _verified_sha(project: Project, engine: Engine, number: int, run_seq: int) -> str | None:
    """The commit the run delivered (its checks and reviews ran on it), or None for a run from before it was stored."""
    try:
        return RunIndex(project, engine).load(str(number), run_seq).verified_sha
    except (OSError, ValueError) as exc:
        log.warning("merge: could not read the verified commit of #%s run %s: %s", number, run_seq, exc)
        return None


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
            gh.create_comment(number, f"mifal did not merge PR #{pr.number}. {detail}")
        except GitHubError as exc:  # the outcome still shows on the board
            log.warning("merge: comment on #%s failed: %s", number, exc)
    return out("sha_mismatch", detail)  # type: ignore[no-any-return]


def run(
    project: Project, engine: Engine, runtime: Any, workflow_id: str, only: int | None = None, bus: Any = None
) -> MergeRunResult:
    """Blocking (GitHub calls): callers use `asyncio.to_thread`. Raises MergeOff, MergeBusy, MergeUnavailable and the
    board's WorkflowNotFound / WorkflowInactive."""
    ensure_enabled(project)
    gh = runtime.ports.github
    if gh is None:
        raise MergeUnavailable("this repo is not connected to GitHub")
    lock = run_lock(project)
    if not lock.acquire(blocking=False):
        raise MergeBusy("a merge run is already in progress")
    try:
        board = board_mod.build_board(project, engine, runtime, workflow_id)
        rules = get_rules(engine, workflow_id, viewer_login(gh))
        outcomes: list[MergeOutcome] = []
        for card in sorted(board.cards, key=lambda c: c.number):
            card_run = card.run
            if card_run is None or card_run.pr is None or card_run.status != "succeeded":
                continue
            if only is not None and card.number != only:
                continue
            level = card_run.risk.level if card_run.risk else "high"  # no risk level: the safest rule
            merged_now = False
            try:
                outcome, merged_now = _decide(gh, engine, rules, card.number, card_run.pr.number, card_run.seq, level,
                                              card.author, project, bus)
            except GitHubError as exc:
                outcome = MergeOutcome(number=card.number, pr=card_run.pr.number, outcome="error",
                                       detail=str(exc)[:300])
            if outcome is None or outcome.outcome == "merged":
                clear_conflict_hold(engine, card.number)  # merged or closed: the queue may go on
            if outcome is None:
                continue
            if outcome.outcome == "pending" and rules.wait_for_checks:
                outcome = _start_wait(project, engine, gh, workflow_id, card.number, outcome, card_run.seq, level,
                                      card.author, bus)
            outcomes.append(outcome)
            if merged_now:
                _write_mark(engine, card.number, None)  # the mark has done its job
                _announce(gh, outcome)
        _remember(engine, outcomes)
        return MergeRunResult(workflow=workflow_id, outcomes=outcomes)
    finally:
        lock.release()


def _announce(gh: GitHub, outcome: MergeOutcome) -> None:
    try:
        gh.create_comment(outcome.number, f"mifal merged PR #{outcome.pr}. {outcome.detail}")
    except GitHubError as exc:  # the merge happened; a missing comment is not worth failing the run
        log.warning("merge: comment on #%s failed: %s", outcome.number, exc)


# ---- waiting for running checks ------------------------------------------------------------------


def cancel_waits(project: Project) -> None:
    """Stop every background wait of this repo."""
    root = str(project.root)
    with _waiters_guard:
        for (r, _), (_, event) in _waiters.items():
            if r == root:
                event.set()


def _start_wait(
    project: Project, engine: Engine, gh: GitHub, workflow_id: str, number: int, outcome: MergeOutcome,
    run_seq: int, level: str, author: str | None, bus: Any,
) -> MergeOutcome:
    """Start (or keep) the background wait of a PR whose only blocker is running checks. Returns the `pending` outcome."""
    waiting = MergeOutcome(number=number, pr=outcome.pr, outcome="pending", detail=WAIT_MESSAGE)
    try:
        sha = gh.get_pr(outcome.pr).head_sha
    except GitHubError:
        return outcome  # could not tell the commit: report the plain pending outcome, no wait
    key = (str(project.root), number)
    with _waiters_guard:
        old = _waiters.get(key)
        if old is not None and old[1].is_set():
            old = None
        if old is not None and old[0] == sha:
            return waiting  # already waiting on this commit
        if old is not None:
            old[1].set()
        cancel = threading.Event()
        _waiters[key] = (sha, cancel)
    threading.Thread(
        target=_wait_loop, name=f"merge-wait-{number}", daemon=True,
        args=(project, engine, gh, workflow_id, key, cancel, sha, outcome.pr, run_seq, level, author, bus),
    ).start()
    return waiting


def _wait_loop(
    project: Project, engine: Engine, gh: GitHub, workflow_id: str, key: tuple[str, int], cancel: threading.Event,
    sha: str, pr_number: int, run_seq: int, level: str, author: str | None, bus: Any,
) -> None:
    number = key[1]
    deadline = time.monotonic() + _WAIT_MAX_S
    final: MergeOutcome | None = None
    merged = False
    try:
        while True:
            if cancel.wait(_WAIT_INTERVAL_S):
                return
            if not enabled(project):
                return
            rules = get_rules(engine, workflow_id, viewer_login(gh))
            if not rules.wait_for_checks:
                return
            try:
                pr = gh.get_pr(pr_number)
                if pr.state != "open":
                    _record_pr(project, engine, number, pr, bus)
                if pr.state != "open" or pr.head_sha != sha:
                    return  # closed, merged or a new commit: the next merge run decides afresh
                lock = run_lock(project)
                if not lock.acquire(timeout=_WAIT_LOCK_S):
                    outcome: MergeOutcome | None = None
                else:
                    try:
                        if cancel.is_set():
                            return
                        outcome, merged = _decide(gh, engine, rules, number, pr_number, run_seq, level, author, project, bus)
                        if merged and outcome is not None:
                            _write_mark(engine, number, None)
                            clear_conflict_hold(engine, number)
                            _announce(gh, outcome)
                    finally:
                        lock.release()
            except GitHubError as exc:
                final = MergeOutcome(number=number, pr=pr_number, outcome="error", detail=str(exc)[:300])
                return
            if outcome is not None and outcome.outcome != "pending":
                final = outcome
                return
            if time.monotonic() >= deadline:
                final = MergeOutcome(number=number, pr=pr_number, outcome="pending",
                                     detail="Still waiting after 15 minutes; merge again when CI finishes.")
                return
    except Exception:  # a thread must not die silently
        log.exception("merge: wait for #%s failed", number)
        final = MergeOutcome(number=number, pr=pr_number, outcome="error", detail="The wait for CI failed.")
    finally:
        if final is not None:
            _remember(engine, [final])
            if bus is not None:
                bus.board(workflow_id)
        with _waiters_guard:  # last: a waiter in the table means its outcome may still be coming
            if _waiters.get(key, (None, None))[1] is cancel:
                del _waiters[key]
