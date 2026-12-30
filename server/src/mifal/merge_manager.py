"""Board merge manager: checks a board's PRs for conflicts and merges them on GitHub.

Per board (workflow) rules map the planner's risk level to `auto` (merge without a person) or `review` (merge only
after a person marked the task reviewed). Nothing merges from here: a PR that passes the gates gets a merge stage
(`merge_stage.py`, one item per task covering the PR and the merge). The stage rebases a conflicting branch, runs only
the tests mapped to the PR's files, force-pushes, waits for the required GitHub checks and then calls `_decide` once
more to merge. Rules live in the repo's `settings` table; review marks, outcomes, stage records, CI recovery and
mismatch notices live in their own tables (`merge_store.py`), keyed by ticket, run and commit.

Trust boundary: the risk level comes from the planner agent, which reads the issue text, so a crafted issue can talk
its way to `low`. The repo's risk rules score the diff too (`risk_diff.py`); in `enforce` mode the merge rules use the
stricter of the two (`level_for`), in `observe` mode the diff risk is only shown. A board that must never merge without
a person sets every level to `review`.

A review mark is tied to the PR, the commit it was given on (`head_sha`) and the run that made the PR. New commits on
the PR, a new run or a new PR make the mark stale: the manager then treats the task as unreviewed and drops the mark.
A merge drops the mark too."""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timezone
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from . import autonomy
from . import board as board_mod
from . import merge_store
from . import merge_summary
from . import net_gate
from .config import Project
from .db import RunRow
from .home import load_global_settings
from . import risk_diff
from .runtime import integration
from .runtime.commit_msg import cut_at_word
from .runtime import labels as risk_labels
from .github.undraft import undraft
from .runtime.paths import RuntimePaths
from .runtime.runindex import RunIndex, append_event, now_iso
from .runtime.ports import GhCheck, GhPr, GitHub, GitHubError
from .schemas import DiffFile, DiffRisk, MergeDefaults, MergeOutcome, MergeRules, MergeRunResult, MergeStageRecord, ReplacedPr, Risk, RiskRules
from .settings import get_setting, load_settings, set_setting

if TYPE_CHECKING:
    from .runtime.paths import RuntimePaths

log = logging.getLogger("mifal.merge")

RETARGET_KEY = "retarget_conflict"  # {str(issue): {"run": seq, "detail": "..."}}: moving onto main conflicted, no Fix could start
_RETRIES = 3  # GitHub answers `mergeable: null` while it computes it
_RETRY_DELAY_S = 1.0
_OK_STATES = {"clean", "has_hooks"}
_WAIT_INTERVAL_S = 30.0  # the merge stage: how often a PR waiting for its checks is looked at again
_CHECKS_IDLE_S = 10 * 60.0  # ... and how long it waits with no check running and the PR still not mergeable (the ceiling is the board rule `checks_max_wait_min`)

#: one merge run at a time per repo (keyed by the repo root)
_run_locks: dict[str, threading.Lock] = {}
_run_locks_guard = threading.Lock()
#: the other settings values (`merge_ci_seen`, `merge_turn_history`, `base_health`) and the line are read-modify-write:
#: one writer at a time (every writer is in this process). The merge tables (`merge_store.py`) need no lock.
_store_lock = threading.Lock()


#: how long a merge a person or the board manager asked for waits for the repo's run lock (the minute check holds it
#: while it asks GitHub); the minute tick itself never waits
LOCK_WAIT_S = 30.0
BUSY_MESSAGE = "mifal is still checking the merge line. Try again in a minute."
_waiting: dict[str, int] = {}  # per repo: calls now waiting for the run lock (under `_run_locks_guard`)


class MergeBusy(RuntimeError):
    """Another merge run is in progress (the lock stayed taken); `waited_s` is how long the call waited."""

    def __init__(self, message: str = BUSY_MESSAGE, waited_s: float = 0.0) -> None:
        super().__init__(message)
        self.waited_s = waited_s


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


def waiting(project: Project) -> int:
    """How many calls wait for the repo's run lock right now."""
    with _run_locks_guard:
        return _waiting.get(str(project.root), 0)


def _acquire_run_lock(project: Project, wait_s: float) -> threading.Lock:
    lock = run_lock(project)
    if wait_s <= 0:
        if lock.acquire(blocking=False):
            return lock
        raise MergeBusy(BUSY_MESSAGE, 0.0)
    key = str(project.root)
    started = time.monotonic()
    with _run_locks_guard:
        _waiting[key] = _waiting.get(key, 0) + 1
    try:
        got = lock.acquire(timeout=wait_s)
    finally:
        with _run_locks_guard:
            _waiting[key] -= 1
    if not got:
        raise MergeBusy(BUSY_MESSAGE, time.monotonic() - started)
    return lock


def rules_key(workflow_id: str) -> str:
    return f"merge_rules:{workflow_id}"


RISK_RULES_KEY = "risk_rules"  # the repo's rules for the risk from the diff (`RiskRules`), one per repo


def get_risk_rules(engine: Engine) -> RiskRules:
    """The saved rules, or the defaults (mode observe) when none were saved or the saved ones are invalid."""
    raw = get_setting(engine, RISK_RULES_KEY)
    if isinstance(raw, dict):
        try:
            return RiskRules.model_validate(raw)
        except ValueError:
            log.warning("merge: invalid stored risk rules, using defaults")
    return RiskRules()


def set_risk_rules(engine: Engine, rules: RiskRules) -> RiskRules:
    set_setting(engine, RISK_RULES_KEY, rules.model_dump(mode="json"))
    return rules


def level_for(engine: Engine, risk: Any, diff_risk: DiffRisk | None) -> str:
    """The level the merge rules use for a run: the Planner's, or the stricter of both when the repo enforces."""
    return risk_diff.merge_level(risk, diff_risk, get_risk_rules(engine).mode)


def current_level(project: Project, engine: Engine, number: int, run_seq: int, risk: Any = None) -> str:
    """The level of the run now (a merge stage re-scores the diff after a push). The run's stored Planner risk wins;
    `risk` is the fallback when the row has none."""
    with Session(engine) as s:
        row = s.exec(select(RunRow).where(RunRow.ticket == str(number), RunRow.seq == run_seq)).first()
    if row is None:
        return level_for(engine, risk, None)
    if row.risk_json:
        try:
            risk = Risk.model_validate_json(row.risk_json)
        except ValueError:
            pass
    return level_for(engine, risk, risk_diff.row_diff_risk(row))


def record_diff_risk(
    project: Project, engine: Engine, number: int, run_seq: int, diff_risk: DiffRisk, hub: GitHub | None = None,
) -> None:
    """The merge stage pushed a commit with Coder changes: keep the new diff risk and move the `mifal:risk:*` label."""
    index = RunIndex(project, engine)
    try:
        record = index.load(str(number), run_seq)
        labels: list[str] | None = None
        if hub is not None and diff_risk.mode != "off":
            change = risk_labels.on_risk(record.labels, risk_diff.effective(record.risk, diff_risk).level)
            try:
                if change.remove:
                    hub.remove_labels(number, list(change.remove))
                if change.add:
                    hub.add_labels(number, list(change.add))
                labels = risk_labels.apply(record.labels, change)
            except GitHubError as exc:
                log.warning("merge: could not update the risk label of #%s: %s", number, exc)
        index.set_diff_risk(str(number), run_seq, diff_risk, labels)
    except (OSError, ValueError) as exc:
        log.warning("merge: could not record the diff risk of #%s run %s: %s", number, run_seq, exc)


def rescore_diff(
    project: Project, engine: Engine, number: int, run_seq: int, files: list[DiffFile], head_sha: str,
    hub: GitHub | None = None,
) -> DiffRisk | None:
    """Score the diff of the head the merge stage pushed with the repo's rules. None when the rules are off."""
    rules = get_risk_rules(engine)
    if rules.mode == "off":
        return None
    try:
        migration = RunIndex(project, engine).load(str(number), run_seq).migration
    except (OSError, ValueError):
        migration = False
    diff_risk = risk_diff.score(files, rules, migration, head_sha)
    record_diff_risk(project, engine, number, run_seq, diff_risk, hub)
    return diff_risk


VIEWER_KEY = "viewer_login"


def cache_viewer(engine: Engine, login: str | None) -> None:
    """Remember the GitHub account mifal runs as, so the attention list (local state only) can read it."""
    if login and get_setting(engine, VIEWER_KEY) != login:
        set_setting(engine, VIEWER_KEY, login)


def cached_viewer(engine: Engine) -> str | None:
    value = get_setting(engine, VIEWER_KEY)
    return value if isinstance(value, str) and value else None


def viewer_login(gh: GitHub | None) -> str | None:
    """The GitHub account mifal runs as (the default auto-merge author), or None when GitHub can't say."""
    if gh is None:
        return None
    try:
        return gh.repo().viewer_login
    except GitHubError as exc:
        log.warning("merge: could not read the GitHub account: %s", exc)
        return None


def global_defaults(project: Project) -> MergeDefaults:
    """The levels and authors a board with no saved rules starts with (`mifal merge defaults`)."""
    settings = load_global_settings(project.home)
    return MergeDefaults(auto=settings.merge_default_auto, authors=settings.merge_default_authors)


def get_rules(
    engine: Engine, workflow_id: str, viewer: str | None = None, defaults: MergeDefaults | None = None
) -> MergeRules:
    """The board's saved rules over the defaults. `defaults` (the global ones) fill what the board never saved: the
    levels when it saved no rules, the `auto_authors` when it saved none. Authors with no global default are `viewer`
    (the account mifal runs as): out of the box only your own issues auto-merge."""
    raw = get_setting(engine, rules_key(workflow_id))
    defaults = defaults or MergeDefaults()
    default_authors = list(defaults.authors) or ([viewer] if viewer else [])
    if isinstance(raw, dict):
        try:
            parsed = MergeRules.model_validate(raw)
            update: dict[str, Any] = {"levels": {**defaults.levels(), **parsed.levels}}
            if "auto_authors" not in raw:
                update["auto_authors"] = default_authors
            return parsed.model_copy(update=update)
        except ValueError:
            log.warning("merge: invalid stored rules for %s, using defaults", workflow_id)
    return MergeRules(levels=defaults.levels(), auto_authors=default_authors)


def set_rules(engine: Engine, workflow_id: str, rules: MergeRules, defaults: MergeDefaults | None = None) -> MergeRules:
    """A body without `auto_authors` keeps whatever list the board has (saved, or the default)."""
    complete = rules.model_copy(update={"levels": {**(defaults or MergeDefaults()).levels(), **rules.levels}})
    data = complete.model_dump(mode="json")
    if "auto_authors" not in rules.model_fields_set:
        old = get_setting(engine, rules_key(workflow_id))
        if isinstance(old, dict) and isinstance(old.get("auto_authors"), list):
            data["auto_authors"] = old["auto_authors"]
        else:
            data.pop("auto_authors")
    set_setting(engine, rules_key(workflow_id), data)
    return get_rules(engine, workflow_id, None, defaults)


# ---- review marks --------------------------------------------------------------------------------


def review_marks(engine: Engine) -> dict[int, dict[str, Any]]:
    """Issue number -> {"pr", "sha", "run"}."""
    return merge_store.review_marks(engine)


def mark_matches_run(mark: dict[str, Any] | None, pr_number: int | None, run_seq: int | None) -> bool:
    """The mark was given on this run's PR. This is the board's view: only a merge run checks the commit."""
    return mark is not None and pr_number is not None and mark["pr"] == pr_number and mark["run"] == run_seq


def _write_mark(engine: Engine, number: int, mark: dict[str, Any] | None) -> None:
    if mark is None:
        merge_store.clear_mark(engine, number)
    else:
        merge_store.write_mark(engine, number, mark["pr"], mark["run"], mark["sha"])


def latest_run(engine: Engine, number: int, workflow_id: str) -> RunRow | None:
    """The task's latest run on this board, by the board's rule (a rerun of the reviews doesn't count)."""
    from .runtime import integration

    if integration.is_autonomous(engine, number) and integration.phase_of(engine, number) in ("pr", "checks", "fixing", "your_turn"):
        return None  # #1532: the owner's "reviewed" mark on the final PR of an autonomous umbrella comes only from Approve
    st = integration.state(engine, number)  # an integrated umbrella in `merging`: its final PR's review run counts
    final_pr = int(st["pr"]) if integration.phase_of(engine, number) == "merging" and st.get("pr") else None
    with Session(engine) as s:
        rows = list(s.exec(select(RunRow).where(RunRow.issue_number == number)).all())
    rows = [r for r in rows if r.kind != "review" or (final_pr is not None and r.pr_number == final_pr)]
    rows = [r for r in rows if r.workflow_id in (None, workflow_id)]
    return max(rows, key=lambda r: r.seq) if rows else None


def mark_reviewed(engine: Engine, gh: GitHub | None, number: int, workflow_id: str, on: bool = True) -> None:
    """Blocking when `on` (reads the PR's head commit from GitHub). Raises NothingToReview, MergeUnavailable and
    GitHubError."""
    if not on:
        merge_store.clear_mark(engine, number)
        return
    run_row = latest_run(engine, number, workflow_id)
    if run_row is None or run_row.pr_number is None:
        raise NothingToReview(f"#{number} has no PR yet, so there is nothing to review")
    if gh is None:
        raise MergeUnavailable("this repo is not connected to GitHub")
    pr = gh.get_pr(run_row.pr_number)
    if pr.state != "open":
        raise NothingToReview(f"PR #{pr.number} of #{number} is {pr.state}, so there is nothing to review")
    merge_store.write_mark(engine, number, pr.number, run_row.seq, pr.head_sha)


# ---- last outcome per task -----------------------------------------------------------------------


def mark_ready(engine: Engine, gh: GitHub | None, number: int, workflow_id: str) -> None:
    """Blocking (retries a GitHub error for about 20 s): the Mark ready button on a draft PR. Raises NothingToReview,
    MergeUnavailable and GitHubError."""
    run_row = latest_run(engine, number, workflow_id)
    if run_row is None or run_row.pr_number is None:
        raise NothingToReview(f"#{number} has no PR yet, so there is nothing to review")
    if gh is None:
        raise MergeUnavailable("this repo is not connected to GitHub")
    pr = gh.get_pr(run_row.pr_number)
    if pr.state != "open":
        raise NothingToReview(f"PR #{pr.number} of #{number} is {pr.state}, so there is nothing to mark ready")
    if pr.draft:
        undraft(gh, pr.number)


def merge_states(engine: Engine) -> dict[int, str]:
    """Issue number -> the latest outcome of the task's current run (a merged PR stays merged)."""
    return merge_store.merge_states(engine)


def _remember(engine: Engine, outcomes: list[MergeOutcome]) -> None:
    merge_store.remember_outcomes(engine, outcomes)


def retarget_note_holds(note: dict[str, Any], head_sha: str | None) -> bool:
    """The stored retarget text still describes the PR: it was made on the head commit the PR has now (a note without
    a head, from before this was kept, holds)."""
    seen = str(note.get("head") or "")
    return not seen or not head_sha or seen == head_sha


def _retarget_holds(hub: Any, note: dict[str, Any], pr_number: int) -> bool:
    """`retarget_note_holds` for the PR as GitHub has it now (one read, only for a card with a stored note). A read that
    fails keeps the note."""
    if not note.get("head"):
        return True
    try:
        return retarget_note_holds(note, hub.get_pr(pr_number).head_sha)
    except (GitHubError, OSError) as exc:
        log.info("merge: could not read PR #%s to check its retarget note: %s", pr_number, exc)
        return True


def retarget_conflicts(engine: Engine) -> dict[int, dict[str, Any]]:
    raw = get_setting(engine, RETARGET_KEY, {})
    if not isinstance(raw, dict):
        return {}
    return {int(k): v for k, v in raw.items() if str(k).isdigit() and isinstance(v, dict)}


def remember_retarget_conflict(engine: Engine, number: int, run_seq: int, detail: str, head: str = "") -> None:
    """The stacker could not move the card onto main and no Fix could start: the card is Can't merge with this text
    until a new run starts for the task (`clear_merge_state`) or the PR's head commit changes (`head` is the one it
    saw): a hand-made rebase is a new try."""
    with _store_lock:
        data: dict[str, Any] = {str(k): v for k, v in retarget_conflicts(engine).items()}
        data[str(number)] = {"run": run_seq, "detail": detail, "head": head}
        set_setting(engine, RETARGET_KEY, data)


def forget_retarget_conflict(engine: Engine, number: int) -> None:
    """The PR was moved onto the base branch by hand (`mifal issue rebase`): its "Can't merge: moving onto main" note is stale."""
    with _store_lock:
        conflicts: dict[str, Any] = {str(k): v for k, v in retarget_conflicts(engine).items()}
        if conflicts.pop(str(number), None) is not None:
            set_setting(engine, RETARGET_KEY, conflicts)


def clear_merge_state(engine: Engine, number: int) -> None:
    """A new run starts for the task: drop the card's merge state and stage record of the earlier PR.
    A merged PR stays merged. The stage rows and files (`merge/stages/<n>.json`) stay as history."""
    merge_store.clear_merge_state(engine, number)
    with _store_lock:
        conflicts: dict[str, Any] = {str(k): v for k, v in retarget_conflicts(engine).items()}
        if conflicts.pop(str(number), None) is not None:
            set_setting(engine, RETARGET_KEY, conflicts)


def remember_outcomes(engine: Engine, outcomes: list[MergeOutcome], head: str = "") -> None:
    """Replace the stored outcome of these tasks (the merge stage reports `merged` or `merge_failed` this way)."""
    merge_store.remember_outcomes(engine, outcomes, head)


# ---- merge stage records -------------------------------------------------------------------------


def stage_records(engine: Engine) -> dict[int, dict[str, Any]]:
    """Issue number -> the task's latest merge stage, see `merge_store.stage_records`."""
    return merge_store.stage_records(engine)


def outcome_details(engine: Engine) -> dict[int, dict[str, Any]]:
    """Issue number -> the task's latest outcome with its detail, see `merge_store.outcome_details`."""
    return merge_store.outcome_details(engine)


def write_stage(engine: Engine, number: int, record: dict[str, Any] | None, shown: bool = True) -> None:
    merge_store.write_stage(engine, number, record, shown)


def next_stage_number(paths: RuntimePaths, ticket: str, engine: Engine | None = None) -> int:
    """The number of the next stage of this ticket: one more than the highest, in the rows and on disk."""
    d = paths.merge_stages_dir(ticket)
    nums = [int(p.stem) for p in d.glob("*.json") if p.stem.isdigit()] if d.is_dir() else []
    on_disk = max(nums, default=0)
    return merge_store.next_stage_number(engine, int(ticket), on_disk) if engine is not None else on_disk + 1


def write_stage_file(paths: RuntimePaths, ticket: str, n: int, record: dict[str, Any]) -> None:
    """Save the full record of stage `n` as `merge/stages/<n>.json` (atomic: tmp + replace). A failure to write is
    logged, never raised: the stage's row in `merge_stages` is the source of the card."""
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
    for number, rec, shown in merge_store.running_stage_rows(engine):
        detail = "The merge was interrupted by a restart; merge again."
        closed_at = now_iso()
        steps = [({**s, "status": "failed", "finished_at": closed_at} if s.get("status") == "running" else s)
                 for s in rec.get("steps") or []]
        closed = {**rec, "status": "failed", "category": "error", "cause": "restart",
                  "detail": detail, "summary": merge_summary.RESTART, "steps": steps, "finished_at": closed_at}
        write_stage(engine, number, closed, shown=shown)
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


STABILITY_CHECK = "stability"  # the changed tests run repeatedly (ci.yml, docs/flaky-tests.md): a warning, never a gate
PHONE_AUDIT_CHECK = "phone-audit"  # the phone audit of web PRs (ci.yml, docs/phone-audit.md): required since #1376; `test` needs it. A PR without web changes skips it
# the audit runs in two parallel jobs (one per engine); `phone-audit` gathers them (ci.yml)
# (#1481: WebKit runs in 3 parts; `(webkit)` stays for the heads that ran before the split)
PHONE_AUDIT_RUN_CHECKS = (
    "phone-audit-run (chromium)", "phone-audit-run (webkit)",
    "phone-audit-run (webkit 1)", "phone-audit-run (webkit 2)", "phone-audit-run (webkit 3)",
)
OPTIONAL_CHECKS = frozenset({QUARANTINE_CHECK, STABILITY_CHECK})


NON_TEST_CHECKS = frozenset({"test", "lint", "changes", "typecheck", "build", PHONE_AUDIT_CHECK, *PHONE_AUDIT_RUN_CHECKS})  # the aggregate `test` job and the jobs that run no tests; the phone audit is slow, and a pending one must not hold the Coder back (it is still waited for before the merge)


def test_jobs(checks: list[GhCheck]) -> list[GhCheck]:
    """The counted checks that run tests: not the aggregate `test` job, and not lint, typecheck, build."""
    return [c for c in counted(checks) if c.name not in NON_TEST_CHECKS]


def collapse_names(names: list[str]) -> str:
    """`server (1)`, `server (2)`, `web (1)` -> `server (1..2), web (1)`: a matrix's jobs read as one range."""
    groups: dict[str, list[str]] = {}
    for n in names:
        m = re.fullmatch(r"(.+?) \((\d+)\)", n)
        groups.setdefault(m.group(1) if m else n, []).append(m.group(2) if m else "")
    out = []
    for base, idx in groups.items():
        idx = [i for i in idx if i]
        if not idx:
            out.append(base)
        elif len(idx) == 1:
            out.append(f"{base} ({idx[0]})")
        else:
            nums = sorted(idx, key=int)
            out.append(f"{base} ({nums[0]}..{nums[-1]})")
    return ", ".join(out)


def counted(checks: list[GhCheck]) -> list[GhCheck]:
    """The checks that can block a merge. The optional jobs (quarantine, stability) may fail, time out or still be
    running: none of them is ever waited for or counted as a failure."""
    return [c for c in checks if c.name not in OPTIONAL_CHECKS]


def _only_optional_not_green(pr: GhPr, checks: list[GhCheck]) -> bool:
    """`unstable` only because an optional job (quarantine, stability) is red or still running, and every other check
    passed: the PR can merge."""
    if pr.mergeable_state != "unstable":
        return False
    rest = counted(checks)
    return len(rest) < len(checks) and any(c.name in OPTIONAL_CHECKS and c.state != "success" for c in checks) \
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
    excused: frozenset[str] = frozenset(),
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
    waived = [c for c in failed if c.name in excused]  # #1527: red only on other tickets' contract tests
    failed = [c for c in failed if c.name not in excused]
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
    if waived:
        return "merged", "", (f"{_names([c for c in checks if c not in waived])} on {short}; {_names(waived)} red only on "
                              "contract tests of other tickets (#1527), which are red until those tickets are done")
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


#: #1527: (ticket, head) of a sub-PR into an umbrella branch whose CI is red only on other tickets' contract tests (set by the
#: merge stage's CI recovery after it read the report); `_decide` lets that head through the CI gate, nothing else.
CONTRACT_EXCUSED: dict[tuple[int, str], frozenset[str]] = {}  # (ticket, head) -> the failed checks that are only other tickets' contract tests (#1527)


def _decide(
    gh: GitHub, engine: Engine, rules: MergeRules, number: int, pr_number: int, run_seq: int, level: str,
    author: str | None = None, project: Project | None = None, bus: Any = None, stage: bool = False,
    expected_head: str | None = None, known_heads: Iterable[str] = (), seen: dict[str, Any] | None = None,
    own_succeeded: bool = False,
) -> tuple[MergeOutcome | None, bool]:
    """(outcome, merged by this call). A None outcome = the PR is closed without merging (nothing to do).

    `stage`: the gate in front of a merge stage. Review marks and risk rules apply as always, but a conflict, a
    branch that is behind or running checks do not stop it (the stage deals with them) and nothing is merged: a PR
    that may proceed comes back as `merging`.

    `own_succeeded`: the card's latest run succeeded. A draft PR on its `mifal/issue-N` branch is then marked ready
    here (the Done step could not): a draft on a succeeded run is never deliberate (#634)."""

    def out(kind: str, detail: str) -> MergeOutcome:
        return MergeOutcome(number=number, pr=pr_number, outcome=kind, detail=detail)  # type: ignore[arg-type]

    pr = _check_pr(gh, pr_number)
    if seen is not None:
        seen["base"] = pr.base  # the merge line the PR belongs to
        seen["head"] = pr.head_sha  # `_retry_red_ci` reuses this read
    if project is not None and pr.state != "open":
        _record_pr(project, engine, number, pr, bus)
    if pr.state == "merged":
        return out("merged", "The PR is already merged."), False
    if pr.state != "open":
        return None, False
    if own_succeeded and pr.draft and pr.head == f"mifal/issue-{number}":
        try:
            undraft(gh, pr_number, retry=False)  # no sleeping retries under the merge line's lock: the next pass tries again
            pr = _check_pr(gh, pr_number)
        except GitHubError as exc:
            return out("draft", f"The PR is a draft; mark it ready for review. Marking it ready failed: {str(exc)[:200]}"), False
        if project is not None:
            append_event(RuntimePaths(project), str(number), run_seq, "info",
                         f"Marked PR #{pr_number} ready (the Done step could not)", pr=pr_number)
        if bus is not None:
            bus.board()
    if expected_head is not None and pr.head_sha != expected_head:
        # The stage read the PR a moment ago and saw `expected_head`; this read sees another commit. Judging the new
        # head here would fail the stage with whatever state that commit has (no checks yet: "unstable"). Wait
        # instead: the stage's next look sees the new commit and ends with "a new commit arrived", or, right after its
        # own push, waits for GitHub to show the pushed commit.
        return out("pending", "The PR head moved while the merge was checked; looking again."), False
    conflicted = pr.mergeable is False or pr.mergeable_state == "dirty"
    if conflicted and not stage:
        return out("conflict", "The PR has merge conflicts."), False
    if pr.mergeable is None and not conflicted:
        return out("unknown", "GitHub has not worked out if the PR can merge yet; try again shortly."), False
    auto = rules.levels.get(level, "review") == "auto"  # type: ignore[call-overload]
    replaced, replaced_by = _replaced_head(project, engine, number, run_seq, pr_number) if project is not None else (None, run_seq)
    if replaced is not None:
        auto = False  # a run replaced the PR's head: a person looks at it, whatever the risk
    into_branch = integration.is_branch(pr.base) and not integration.is_branch(pr.head)  # a sub-PR into `mifal/umbrella-N`
    excused = CONTRACT_EXCUSED.get((number, pr.head_sha), frozenset()) if into_branch else frozenset()  # #1527
    if into_branch:
        auto = replaced is None or (replaced is not _UNREADABLE and integration.is_autonomous(engine, number))  # its reviews passed (the run succeeded); the final PR gets the rules, the net and the mark. An autonomous umbrella needs no mark (its second try replaces the head)
        trusted = True
    elif project is not None and (net := net_gate.merge_gate(project, gh, number, pr_number)) is not None:
        auto = net.ok and replaced is None  # a safety-net PR auto-merges only when the net gate passes (R43), never otherwise
        trusted = net.ok
    else:
        trusted = may_auto_merge(rules, author)
    if integration.is_branch(pr.head) and integration.is_autonomous(engine, number):
        auto = False  # the final PR of an autonomous umbrella goes to the base branch only with the owner's mark
    # #1526: a work ticket of an autonomous umbrella merges into the shared branch without GitHub's checks: all tests run
    # at the umbrella's gate, and the final PR still waits for them
    no_wait = into_branch and integration.autonomous_umbrella(engine, number) is not None
    ok_states = {*_OK_STATES, "unstable"} if no_wait else _OK_STATES
    needs_mark = not (auto and trusted)  # an `auto` rule only covers the issues of the listed authors
    if needs_mark:
        mark = review_marks(engine).get(number)
        if not _mark_holds(mark, pr, run_seq):
            if mark is not None:  # stale: new commits, a new run or a new PR since the review
                merge_store.clear_mark(engine, number)
                return out("needs_review", "The PR changed after it was marked reviewed; review it again."), False
            if replaced is _UNREADABLE:
                return out("needs_review", f"could not read run {run_seq} of #{number}: review before merging"), False
            if replaced is not None:
                by = f"run {replaced_by}"
                return out("needs_review", f"PR #{replaced.pr} was replaced by {by}: review before merging"), False
            if auto:
                who = f"@{author}" if author else "an unknown author"
                return out("needs_review", f"Risk {level} auto-merges only issues of the listed authors; this one is "
                                           f"by {who}: waiting for a person to mark the task reviewed."), False
            return out("needs_review", f"Risk {level}: waiting for a person to mark the task reviewed."), False
    if project is not None and not into_branch and (hold := autonomy.merge_hold(project, engine, number, run_seq)) is not None:
        return out("needs_review", hold), False  # issue #622: autonomy 3, high-risk decisions the owner has not approved
    if stage:
        read = gh.list_checks(pr.head_sha) if pr.mergeable_state == "unstable" and not no_wait else None  # one read for both
        if not conflicted and pr.mergeable_state not in ok_states and not (read and _only_optional_not_green(pr, read)) \
                and not (excused and pr.mergeable_state == "unstable"):  # #1527: the CI gate below checks what is excused
            kind, detail = _blocker(gh, pr, read)
            if kind not in ("behind", "pending"):  # the stage rebases a branch that is behind and waits for CI
                return out(kind, detail), False
        if no_wait:
            return out("merging", "Merging: rebases if needed, then merges without waiting for the GitHub checks "
                                  "(all tests run at the gate)."), False
        return out("merging", "Merging: rebases if needed, waits for the GitHub checks, then merges."), False
    read = gh.list_checks(pr.head_sha) if pr.mergeable_state == "unstable" and not no_wait else None
    if pr.mergeable_state not in ok_states and not (read and _only_optional_not_green(pr, read)) \
            and not (excused and pr.mergeable_state == "unstable"):  # #1527: the CI gate below checks what is excused
        kind, detail = _blocker(gh, pr, read)
        return out(kind, detail), False
    if needs_mark and not _mark_holds(review_marks(engine).get(number), pr, run_seq):
        return out("needs_review", "The review mark was withdrawn."), False  # read again just before merging
    accepted = ""
    if not no_wait and (gate := _ci_gate(gh, engine, rules, pr.head_sha, known_heads, excused)) is not None:
        if gate[0] != "merged":
            return out(gate[0], gate[1]), False
        accepted = gate[2]
    from . import base_health  # imports this module

    red = base_health.paused(gh, engine, rules)  # the last gate: every path that merges comes here
    if red is not None and red.branch == pr.base:  # only a PR into the red branch waits
        return out("base_red", f"Paused: main is red ({red.short_sha})"), False
    verified = _verified_sha(project, engine, number, run_seq) if project is not None else None
    if verified is None:
        log.debug("merge: run %s of #%s has no verified commit; merging without the commit check", run_seq, number)
    elif verified != pr.head_sha:
        return _mismatch(gh, engine, out, number, pr, verified), False
    try:
        title = f"{pr.title.strip()} (#{pr_number})" if (pr.title or "").strip() else None  # GitHub's own squash format
        message = squash_message(project, engine, number, run_seq) if rules.method in ("squash", "merge") else None
        gh.merge_pr(pr_number, rules.method, sha=expected_head or pr.head_sha, title=title, message=message)  # never a commit nobody checked
    except GitHubError as exc:
        if "HTTP 409" in str(exc):  # GitHub: the head moved between the check and the merge
            return _mismatch(gh, engine, out, number, pr, verified or "", moved=True), False
        return out("error", str(exc)[:300]), False
    if project is not None:
        merged_pr = pr.model_copy(update={"state": "merged", "merged_at": now_iso()})
        _record_pr(project, engine, number, merged_pr, bus)
        from . import brain_recheck  # queue the brain notes this merge touches (docs/brain.md §13); never raises

        brain_recheck.on_merged(project, engine, gh, merged_pr)
        from . import fact_checks  # queue the fact checks that name a file it changed (#1216); never raises

        fact_checks.on_merged(project, engine, gh, merged_pr)
        from . import challenger_followthrough  # a "fix the cause" ticket merged: its fact check runs next (#1218); never raises

        challenger_followthrough.on_merged(engine, number, datetime.now(timezone.utc), project.home)
    done = out("merged", f"Merged with {rules.method}.")
    done.checks = accepted
    return done, True


_UNREADABLE = ReplacedPr(pr=0, old_head="")  # a run record that could not be read: the gate fails closed


def _replaced_head(
    project: Project, engine: Engine, number: int, run_seq: int, pr_number: int | None = None,
) -> tuple[ReplacedPr | None, int]:
    """The note that a run's push replaced the head of an open PR (docs/merge-stage.md), with the run that holds it:
    the run's own, or one an earlier run of the same PR left (a later run on the branch builds on the replaced head).
    `_UNREADABLE` when a run record cannot be read, so the caller holds the PR for review."""
    index = RunIndex(project, engine)
    try:
        own = index.load(str(number), run_seq).replaced
    except (OSError, ValueError) as exc:
        log.warning("merge: could not read whether run %s of #%s replaced its PR: %s", run_seq, number, exc)
        return _UNREADABLE, run_seq
    if own is not None or pr_number is None:
        return own, run_seq
    try:
        for seq in sorted((x.seq for x in index.list(str(number)) if x.seq < run_seq), reverse=True):
            note = index.load(str(number), seq).replaced
            if note is not None and note.pr == pr_number:
                return note, seq
    except (OSError, ValueError) as exc:
        log.warning("merge: could not read an earlier run of #%s: %s", number, exc)
        return _UNREADABLE, run_seq
    return None, run_seq


replaced_head = _replaced_head  # public name for the hold text (`merge_hold`)
UNREADABLE = _UNREADABLE


def ci_passed_on(project: Project, engine: Engine, number: int, run_seq: int, head: str) -> bool:
    """The run's latest `ci` step passed on this PR head (#393): its checks were green when the run went on to Done."""
    try:
        steps = [x for x in RunIndex(project, engine).load(str(number), run_seq).steps if x.check_kind == "ci"]
    except (OSError, ValueError) as exc:
        log.warning("merge: could not read the CI step of #%s run %s: %s", number, run_seq, exc)
        return False
    last = max(steps, key=lambda x: x.index, default=None)
    # #1481: a step that ended early did not wait for CI: its pass is not a green CI
    return last is not None and last.outcome == "pass" and not last.ci_early and head in last.ci_heads


def _rerunning_after_ci(
    hub: GitHub, project: Project, engine: Engine, number: int, pr: int, run_seq: int, outcome: MergeOutcome,
) -> MergeOutcome:
    """A head whose `ci` step passed is never "Checks not passing" while its checks are being re-run (#393): a red
    check that is still pending again is waiting, not failing. A head that is simply red keeps today's outcome."""
    if outcome.outcome != "checks":
        return outcome
    head = hub.get_pr(pr).head_sha
    if not head or not ci_passed_on(project, engine, number, run_seq, head):
        return outcome
    running = [c for c in counted(hub.list_checks(head)) if c.state == "pending"]
    if not running:
        return outcome
    return MergeOutcome(number=number, pr=pr, outcome="pending",
                        detail=f"Waiting for CI: {_names(running)} {'is' if len(running) == 1 else 'are'} running again.")


SQUASH_MAX_LINES = 15
_SQUASH_LINE_MAX = 200


def squash_message(project: Project | None, engine: Engine, number: int, run_seq: int) -> str:
    """The body of the squash commit: what the Coder changed (its first summary, then a line per later round that
    changed code), a blank line, `Closes #N`. Just `Closes #N` when the record has no Coder summary."""
    closes = f"Closes #{number}"
    if project is None:
        return closes
    try:
        steps = RunIndex(project, engine).load(str(number), run_seq).steps
    except (OSError, ValueError) as exc:
        log.warning("merge: could not read the run record of #%s run %s for the commit message: %s", number, run_seq, exc)
        return closes
    lines: list[str] = []
    rounds = 0
    for step in sorted(steps, key=lambda s: s.index):
        summary = " ".join((step.summary or "").split())
        if step.role != "coder" or step.status != "succeeded" or not summary:
            continue
        if not lines:
            lines.append(cut_at_word(summary, _SQUASH_LINE_MAX))
            rounds = 1
        elif step.commit:
            rounds += 1
            lines.append(cut_at_word(f"Round {rounds}: {summary}", _SQUASH_LINE_MAX))
    if not lines:
        return closes
    return "\n".join(lines[:SQUASH_MAX_LINES]) + f"\n\n{closes}"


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
    if merge_store.note_mismatch(engine, number, pr.head_sha):
        try:
            gh.create_comment(number, f"mifal did not merge PR #{pr.number}. {detail} Re-run the task so the new head is "
                                      "checked, or merge it yourself on GitHub.")
        except GitHubError as exc:  # the outcome still shows on the board
            log.warning("merge: comment on #%s failed: %s", number, exc)
    return out("sha_mismatch", detail)  # type: ignore[no-any-return]


LINE_FIX_CATEGORIES = ("checks_feedback",)  # a stage failed this way sent the PR back to the Coder (Fix): it keeps its place
TURN_HISTORY_KEY = "merge_turn_history"  # per repo: how long the last turns took (start to merge, or to verify)
TURN_HISTORY_MAX = 20


class _Candidate:
    """A card of this board that the run looked at: what the turn pick needs."""

    def __init__(self, card: Any, card_run: Any, level: str, outcome: MergeOutcome | None, base: str | None,
                 stacked: int | None, eligible: bool) -> None:
        self.card, self.card_run, self.level, self.outcome = card, card_run, level, outcome
        self.base, self.stacked, self.eligible = base, stacked, eligible


def line_rows(engine: Engine, base: str | None = None) -> list[Any]:
    """The cards that are in a merge line (one line per base branch of the repo), in line order: lowest `merge_pos`
    first. Read fresh each time, so a reorder applies at once."""
    from .db import IssueRow

    q = select(IssueRow).where(col(IssueRow.merge_pos).is_not(None))
    if base is not None:
        q = q.where(IssueRow.merge_base == base)
    with Session(engine, expire_on_commit=False) as s:
        rows = list(s.exec(q))
    return sorted(rows, key=lambda r: (r.merge_pos if r.merge_pos is not None else 0.0, r.number))


def keeps_place(engine: Engine, number: int) -> bool:
    """The PR left the line to Fix (CI failed on its tests, failing tests or an unresolved conflict were sent to the
    Coder): it keeps its `merge_pos`, so after the fix it rejoins at its board position."""
    rec = stage_records(engine).get(number)
    return bool(rec and rec.get("status") == "failed" and not rec.get("rejoined")
                and (rec.get("category") in LINE_FIX_CATEGORIES or rec.get("fix")))


def line_rejoin(engine: Engine, number: int, run_seq: int) -> None:
    """A newer run of the card succeeded after it was sent to Fix: the fix is done, so the card is back in the line at
    its own position (`keeps_place` turns false) and shows in the line view while it waits for its turn."""
    rec = stage_records(engine).get(number)
    if rec is None or not keeps_place(engine, number):
        return
    if run_seq <= int(rec.get("run_seq") or 0):
        return  # the Fix run has not finished: the PR is still out of the line
    write_stage(engine, number, {**rec, "rejoined": True})


def line_join(engine: Engine, number: int, base: str) -> float:
    """The card passes the gates: it keeps its place in the line of `base`, or joins at the bottom."""
    from .db import IssueRow

    with _store_lock, Session(engine) as s:
        row = s.get(IssueRow, number)
        if row is None:
            return 0.0
        if row.merge_pos is not None and row.merge_base == base:
            return row.merge_pos
        top = max((r.merge_pos or 0.0 for r in s.exec(select(IssueRow).where(IssueRow.merge_base == base))
                   if r.merge_pos is not None), default=0.0)
        row.merge_pos, row.merge_base = top + 1.0, base
        s.add(row)
        s.commit()
        return row.merge_pos


def line_leave(engine: Engine, number: int, *, force: bool = False) -> None:
    """The card stops passing the gates, has no PR, merged or failed for good: it leaves the line and keeps no
    position. A PR that went to Fix keeps its place (`keeps_place`) unless `force`."""
    from .db import IssueRow

    if not force and keeps_place(engine, number):
        return
    with _store_lock, Session(engine) as s:
        row = s.get(IssueRow, number)
        if row is None or (row.merge_pos is None and row.merge_base is None):
            return
        row.merge_pos, row.merge_base = None, None
        s.add(row)
        s.commit()


def line_view(engine: Engine, runtime: Any) -> dict[int, dict[str, Any]]:
    """number -> {"pos", "after", "base"} for every card in a line: pos 1 = in turn (the holder, else the lowest
    `merge_pos`), `after` = the issue just ahead of it. A PR that went to Fix is out of the line for now."""
    by_base: dict[str, list[int]] = {}
    for row in line_rows(engine):
        if row.merge_base is None or keeps_place(engine, row.number):
            continue
        by_base.setdefault(row.merge_base, []).append(row.number)
    out: dict[int, dict[str, Any]] = {}
    for base, numbers in by_base.items():
        peek = getattr(runtime, "peek_line_holder", None) or getattr(runtime, "line_holder", None)  # a read never releases
        holder = peek(base) if peek is not None else None
        if holder:  # in turn (0: a Deploy page deploy holds the line, no issue does): the stage runs, or the merged PR is still being verified
            numbers = [holder, *[n for n in numbers if n != holder]]
        for i, n in enumerate(numbers):
            out[n] = {"pos": i + 1, "after": numbers[i - 1] if i else None, "base": base}
    return out


class LineMoveRefused(Exception):
    """A reorder of the merge line the rules refuse (nothing changed): `code` is `in_turn` (the card in turn cannot
    move), `above_turn` (nothing goes above the card in turn), `above_base` (a sub-ticket above its base PR),
    `below_stacked` (a base PR below its sub-ticket) or `stale` (the card, or the one it goes before, left the line)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def line_move(engine: Engine, runtime: Any, number: int, before: int | None) -> None:
    """A person drags a card of the line ahead of `before` (None = the end of the line): renumber the line's
    `merge_pos` 1.0, 2.0, ... Raises `LineMoveRefused`."""
    from .db import IssueRow

    with _store_lock:
        view = line_view(engine, runtime)
        me = view.get(number)
        if me is None:
            raise LineMoveRefused("stale", f"#{number} is not in the merge line any more. Nothing was moved.")
        if me["pos"] == 1:
            raise LineMoveRefused("in_turn", f"#{number} is in turn: it can't move.")
        base = me["base"]
        if before is not None:
            ahead = view.get(before)
            if ahead is None or ahead["base"] != base:
                raise LineMoveRefused("stale", f"#{before} is not in the merge line any more. Nothing was moved.")
            if ahead["pos"] == 1:
                raise LineMoveRefused("above_turn", f"Nothing goes above #{before}: it is in turn.")
        order = [r.number for r in line_rows(engine, base)]
        holder = next((n for n, e in view.items() if e["base"] == base and e["pos"] == 1), None)
        if holder in order:
            order = [holder, *[n for n in order if n != holder]]
        order.remove(number)
        order.insert(order.index(before) if before is not None else len(order), number)
        _check_stack_order(engine, order, number)
        with Session(engine) as s:
            for i, n in enumerate(order):
                row = s.get(IssueRow, n)
                if row is not None:
                    row.merge_pos = float(i + 1)
                    s.add(row)
            s.commit()


def _check_stack_order(engine: Engine, order: list[int], moved: int) -> None:
    """A sub-ticket stays below its base PR (`stack_on`) while both are in the line."""
    place = {n: i for i, n in enumerate(order)}
    with Session(engine) as s:
        rows = s.exec(select(RunRow).where(col(RunRow.ticket).in_([str(n) for n in order]),
                                           col(RunRow.kind).not_in(("review", "verify"))).order_by(RunRow.seq)).all()
    latest = {r.ticket: r for r in rows}  # the last seq of a ticket wins
    for n in order:
        row = latest.get(str(n))
        base = row.stack_on if row is not None else None
        if base is None or base not in place or place[n] >= place[base]:
            continue
        if n == moved:
            raise LineMoveRefused("above_base", f"#{n} can't go above #{base}, its base PR.")
        raise LineMoveRefused("below_stacked", f"#{base} can't go below #{n}, which is stacked on it.")


def record_turn(engine: Engine, number: int, pr: int, seconds: float) -> None:
    """A turn ended in a merge (or in the end of its Prod verify): keep how long it took, for the ETA."""
    with _store_lock:
        raw = get_setting(engine, TURN_HISTORY_KEY, [])
        history = [h for h in raw if isinstance(h, dict)] if isinstance(raw, list) else []
        history.append({"number": number, "pr": pr, "seconds": round(seconds, 1), "at": now_iso()})
        set_setting(engine, TURN_HISTORY_KEY, history[-TURN_HISTORY_MAX:])


def turn_history(engine: Engine) -> list[dict[str, Any]]:
    raw = get_setting(engine, TURN_HISTORY_KEY, [])
    return [h for h in raw if isinstance(h, dict)] if isinstance(raw, list) else []


def run(
    project: Project, engine: Engine, runtime: Any, workflow_id: str, only: int | None = None, bus: Any = None,
    by_person: bool = False, wait_s: float = 0.0,
) -> MergeRunResult:
    """Blocking (GitHub calls): callers use `asyncio.to_thread`. Raises MergeOff, MergeBusy, MergeUnavailable and the
    board's WorkflowNotFound / WorkflowInactive.

    Merges nothing itself, and starts a stage only for the card whose turn it is: the cards that pass the gates join
    the line of their repo and base branch (`merge_pos`, at the bottom), and when no PR of the line holds the turn the
    lowest `merge_pos` gets a merge stage (outcome `merging`); the others wait (`train`: "In line, #n"). `only` is a
    person pressing Retry merge on one task: a stage that failed on the same PR head is always started again.
    `by_person` is the dialog's Start merging (no `only`): a failed stage is retried when something changed
    (`_retry_reason`). The minute tick retries only after the checks went green, once per head.
    `wait_s` is how long to wait for the run lock (a person's press); 0 (the tick) refuses at once with MergeBusy."""
    ensure_enabled(project)
    hub = runtime.ports.github
    if hub is None:
        raise MergeUnavailable("this repo is not connected to GitHub")
    lock = _acquire_run_lock(project, wait_s)
    try:
        board = board_mod.build_board(project, engine, runtime, workflow_id)
        rules = get_rules(engine, workflow_id, viewer_login(hub), global_defaults(project))
        from . import base_health  # imports this module

        red = base_health.paused(hub, engine, rules)  # one read per run; also refreshes the board's snapshot
        outcomes: dict[int, MergeOutcome] = {}
        cands: dict[int, _Candidate] = {}
        default_base: str | None = None
        for card in sorted(board.cards, key=lambda c: c.number):
            card_run = card.run
            if only is not None and card.number != only:
                continue
            if card_run is None or card_run.pr is None or card_run.status != "succeeded":
                line_leave(engine, card.number)  # no PR or no finished run (a PR sent to Fix keeps its place)
                continue
            line_rejoin(engine, card.number, card_run.seq)  # the Fix run finished: back in the line view
            level = current_level(project, engine, card.number, card_run.seq, card_run.risk)  # no level: high
            stacked: int | None = None
            seen: dict[str, Any] = {}
            try:
                if runtime.merge_stage_active(card.number) and card_run.pr.state not in ("merged", "closed"):
                    outcome: MergeOutcome | None = MergeOutcome(
                        number=card.number, pr=card_run.pr.number, outcome="merging", detail="A merge is in progress.")
                elif (stuck := retarget_conflicts(engine).get(card.number)) is not None and stuck.get("run") == card_run.seq \
                        and card_run.stack_on is None and _retarget_holds(hub, stuck, card_run.pr.number):
                    outcome = MergeOutcome(number=card.number, pr=card_run.pr.number, outcome="conflict",
                                           detail=str(stuck.get("detail") or "Can't merge: moving onto main conflicts."))
                elif card_run.stack_hold is not None or (card_run.stack_on is not None):
                    # a stacked card waits in place while the next one goes: its base PR merges first
                    stacked = card_run.stack_on or 0
                    if card_run.stack_hold is not None:
                        detail = card_run.stack_hold.card_text()
                    else:
                        detail = f"after #{card_run.stack_on}, stacked"
                        if _base_merged(hub, engine, card_run):
                            detail = f"#{card_run.stack_on} merged: moving onto main"
                    outcome = MergeOutcome(number=card.number, pr=card_run.pr.number, outcome="train", detail=detail)
                    if default_base is None:
                        default_base = hub.default_branch()
                    seen["base"] = default_base
                else:
                    outcome, _ = _decide(hub, engine, rules, card.number, card_run.pr.number, card_run.seq, level,
                                         card.author, project, bus, stage=True, seen=seen, own_succeeded=True)
                    if outcome is not None and outcome.outcome == "checks":
                        outcome = _rerunning_after_ci(hub, project, engine, card.number, card_run.pr.number, card_run.seq, outcome)
                    if outcome is not None and outcome.outcome == "checks" and (only is not None or _tests_in_ci(project)):
                        # `tests_in: ci`: a head that went red after the run (a rerun, a new push) reaches the line here (#838, #854)
                        outcome = _retry_red_ci(hub, engine, rules, card.number, card_run.pr.number, outcome, seen.get("head"),
                                                once_per_head=only is None)
            except GitHubError as exc:
                outcome = MergeOutcome(number=card.number, pr=card_run.pr.number, outcome="error",
                                       detail=str(exc)[:300])
            running = outcome is not None and outcome.detail == "A merge is in progress."
            eligible = outcome is not None and stacked is None and not running and (
                outcome.outcome == "merging" or _waiting_went_red(engine, card.number, outcome))
            base = seen.get("base")
            if running:
                pass  # the holder of the turn: it keeps its place until it merges or fails
            elif (eligible or stacked is not None) and isinstance(base, str):
                line_join(engine, card.number, base)  # at the bottom of its line, or where it already is
            else:
                line_leave(engine, card.number)  # it stops passing the gates: no position until it passes again
            cands[card.number] = _Candidate(card, card_run, level, outcome, base if isinstance(base, str) else None,
                                            stacked, eligible)
            if outcome is not None:
                outcomes[card.number] = outcome
        bases = {c.base for c in cands.values() if c.base is not None and (c.eligible or c.stacked is not None)}
        for base in sorted(bases):
            _start_turn(hub, engine, runtime, workflow_id, base, cands, outcomes, red, only, by_person)
        _label_line(engine, runtime, cands, outcomes, red)
        result = list(outcomes.values())
        _remember(engine, result)
        return MergeRunResult(workflow=workflow_id, outcomes=result)
    finally:
        lock.release()


def _base_merged(hub: GitHub, engine: Engine, run: Any) -> bool:
    """The PR of the card's stack base is merged (its move onto main has not finished yet)."""
    with Session(engine) as s:
        base = s.exec(select(RunRow).where(RunRow.ticket == str(run.stack_on), col(RunRow.kind).not_in(("review", "verify")))
                      .order_by(col(RunRow.seq).desc()).limit(1)).first()
    if base is None or base.pr_number is None:
        return False
    if base.pr_state == "merged":
        return True
    try:
        return hub.get_pr(base.pr_number).state == "merged"
    except GitHubError:
        return False


def _start_turn(
    hub: GitHub, engine: Engine, runtime: Any, workflow_id: str, base: str, cands: dict[int, _Candidate],
    outcomes: dict[int, MergeOutcome], red: Any, only: int | None, by_person: bool,
) -> None:
    """When no PR of the line holds the turn, the next turn goes to the eligible card with the lowest `merge_pos`
    (read fresh). A stacked card is skipped and keeps its place; a card of another board that this run did not look at
    ends the pick (its own board's run decides it); red `main` starts no turn."""
    if (red is not None and red.branch == base) or runtime.line_holder(base) is not None:
        return
    active = {m.id for m in runtime.active_workflows()}
    for row in line_rows(engine, base):
        number = row.number
        c = cands.get(number)
        if c is None:
            if only is not None or row.workflow_id == workflow_id:
                continue  # not looked at in this run (Retry merge on one card): it cannot be judged here
            if row.workflow_id not in active or keeps_place(engine, number) or not _has_finished_pr(engine, number):
                continue
            break  # another board's card: its board's run starts it
        if c.stacked is not None or not c.eligible or c.outcome is None:
            continue
        if only is not None and number != only:
            continue
        source = "task" if only == number else "dialog" if by_person else "tick"
        try:
            started = _queue_stage(hub, engine, runtime, workflow_id, number, c.card_run.pr.number, c.card_run.seq,
                                   c.level, c.card.author, source=source, base=base)
        except GitHubError as exc:
            outcomes[number] = MergeOutcome(number=number, pr=c.card_run.pr.number, outcome="error",
                                            detail=str(exc)[:300])
            continue
        outcomes[number] = started
        if started.outcome != "merge_failed":
            break  # it holds the turn (or the runtime is down): the others wait


def _has_finished_pr(engine: Engine, number: int) -> bool:
    """The issue's latest run finished and made a PR (so its board can put the card in the line)."""
    with Session(engine) as s:
        run_ = s.exec(select(RunRow).where(RunRow.ticket == str(number), col(RunRow.kind).not_in(("review", "verify")))
                      .order_by(col(RunRow.seq).desc()).limit(1)).first()
    return run_ is not None and run_.status == "succeeded" and run_.pr_number is not None


def _label_line(engine: Engine, runtime: Any, cands: dict[int, _Candidate], outcomes: dict[int, MergeOutcome],
                red: Any) -> None:
    """The cards of the line that are not in turn wait: outcome `train` with their place ("In line, #3"); with red
    `main` the line is paused (`base_red`)."""
    view = line_view(engine, runtime)
    for number, c in cands.items():
        outcome = outcomes.get(number)
        if outcome is None or not c.eligible or number not in view or outcome.outcome != "merging":
            continue
        if red is not None and c.base == red.branch:
            outcomes[number] = MergeOutcome(number=number, pr=outcome.pr, outcome="base_red",
                                            detail=f"Paused: main is red ({red.short_sha})")
        elif view[number]["pos"] > 1 or runtime.line_holder(view[number]["base"]) not in (None, number):
            ahead = view[number]["after"]
            outcomes[number] = MergeOutcome(
                number=number, pr=outcome.pr, outcome="train",
                detail=f"In line, #{view[number]['pos']}" + (f", after #{ahead}" if ahead else ""))


def _retry_red_ci(
    hub: GitHub, engine: Engine, rules: MergeRules, number: int, pr_number: int, outcome: MergeOutcome,
    head: str | None = None, once_per_head: bool = False,
) -> MergeOutcome:
    """`once_per_head`: the minute loop, `tests_in: ci`: a head whose failed jobs were rerun or that went to the Coder is
    not picked again (a person's Retry merge is). Retry merge on a card whose CI is red: offer what CI recovery does (rerun the failed jobs) when a rerun is left,
    by turning the outcome into `merging` (the caller queues the stage); otherwise keep the `checks` outcome and say
    why nothing was offered."""
    from . import merge_ci

    if not rules.auto_ci_recovery:
        return outcome
    head = head or hub.get_pr(pr_number).head_sha  # the head `_decide` read, else read it
    st = merge_store.ci_state(engine, number, head) if once_per_head else None
    if st is not None and (st["rerun"] or st["feedback"]):
        return outcome.model_copy(update={"detail": f"{outcome.detail} This commit was already rerun or sent to the Coder."})
    if not merge_ci.rerun_available(engine, number, head):
        return outcome.model_copy(update={"detail": f"{outcome.detail} The failed jobs were already rerun on this commit."})
    return MergeOutcome(number=number, pr=pr_number, outcome="merging",
                        detail="CI failed: the failed jobs are rerun when no test failed or every failing test is known flaky "
                               "or outside this PR, then it merges when they pass; the Coder gets the other failing tests.")


def _tests_in_ci(project: Project) -> bool:
    return load_settings(project).tests_in == "ci"


def _waiting_went_red(engine: Engine, number: int, outcome: MergeOutcome) -> bool:
    """The stage is parked as Waiting for CI and the checks have since failed: a stage runs again so the normal
    `checks` path (CI recovery, the failure comment) applies instead of leaving the card amber."""
    if outcome.outcome != "checks":
        return False
    previous = stage_records(engine).get(number)
    return previous is not None and previous.get("status") == "failed" and bool(previous.get("waiting"))


def _queue_stage(
    hub: GitHub, engine: Engine, runtime: Any, workflow_id: str, number: int, pr_number: int, run_seq: int, level: str,
    author: str | None, *, source: str, base: str = "",
) -> MergeOutcome:
    """Start the task's merge stage. A stage that already failed on this PR head is started again when `source` allows
    it (`_retry_reason`); otherwise the outcome says why it was not (it would fail the same way, and the Coder is not
    free). `source`: "task" (Retry merge on the card: always), "dialog" (Start merging) or "tick" (the minute loop)."""
    from .merge_stage import StageRequest

    pr = hub.get_pr(pr_number)
    head = pr.head_sha
    base = base or pr.base
    previous = stage_records(engine).get(number)
    retry: str | None = None
    if previous is not None and previous.get("status") == "failed" and previous.get("head") == head:
        retry, skipped = _retry_reason(hub, previous, head, source)
        if skipped is not None:
            return MergeOutcome(number=number, pr=pr_number, outcome="merge_failed", detail=skipped)
    request = StageRequest(number=number, pr=pr_number, workflow_id=workflow_id, run_seq=run_seq, level=level,
                           author=author, head=head, retry=retry, base=base)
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


def gave_up(engine: Engine, number: int, after: str | None) -> str | None:
    """Why the merge line will not merge this PR any more by itself (#1571), else None. Needs a stored `merge_failed` or
    `sha_mismatch` outcome that is not older than `after` (the end of the run), no stage that is running, and no automatic
    retry still to come (a restart or a GitHub error is tried once more for each head)."""
    detail = outcome_details(engine).get(number)
    if detail is None or detail.get("outcome") not in ("merge_failed", "sha_mismatch"):
        return None
    since, at = _ts(after), _ts(detail.get("at"))
    if since is not None and (at is None or at < since):
        return None
    rec = stage_records(engine).get(number) or {}
    if rec.get("status") == "running":
        return None
    head = rec.get("head")
    if rec.get("cause") in ("restart", "github") and rec.get("auto_retried_head") != head:
        return None
    return str(rec.get("summary") or rec.get("detail") or detail.get("detail") or "the merge failed")[:300]


def _retry_reason(hub: GitHub, previous: dict[str, Any], head: str, source: str) -> tuple[str | None, str | None]:
    """A stage failed on this PR head. (the name of the stage's first step when it is started again, None) or (None,
    why it is not). A per-task retry always runs; a green rerun of the checks (the failure was `checks` or `timeout`)
    retries from the dialog and, once per head, from the tick; the dialog also retries when a check ran after the
    failure. A stage interrupted by a restart (`cause: "restart"`) retries the same way, once per head from the tick."""
    if source == "task":
        return "Retry merge", None
    if previous.get("stepped_aside"):  # it gave up its turn and kept its place: its next turn is the one retry
        return "Retry after stepping aside", None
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
