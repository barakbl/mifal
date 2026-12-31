"""Follow-up triage (docs/phase2.md "Follow-up triage"): no duplicates, close what the code already changed, and one
cleanup ticket a week from the pending rows.

Pure functions on the repo DB and the clone, with the clock passed in. `tick` is what the runtime calls about once a
minute; its state (last pass, cleanup ticket, a short event list for the page's 7-day summary) is the repo `settings`
row `follow_up_triage`."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import subprocess
import threading
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import update as sa_update
from sqlalchemy.engine import Engine
from sqlmodel import Session, col, select

from . import triage as triage_mod
from .db import FollowUp, IssueRow
from .repo_base import base_branch_of
from .settings import get_setting, load_settings, set_setting
from .vcs import git_safe

if TYPE_CHECKING:
    from .runtime.engine import Runtime

log = logging.getLogger("mifal.followup_triage")

SETTING_KEY = "follow_up_triage"
REASON_REMOVED = "file removed"
REASON_CHANGED = "code changed since"
CONTEXT_LINES = 5
MAX_TICKET_ROWS = 12
PASS_EVERY = timedelta(hours=24)
SUMMARY_DAYS = 7
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_GIT_TIMEOUT_S = 15
_IMPACT_RANK = {"high": 0, "medium": 1, "low": 2}
_NON_WORD = re.compile(r"[^\w\s]", re.UNICODE)


def _utc(now: datetime | None) -> datetime:
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc)


# ---- duplicates ------------------------------------------------------------------------------


def normalize(summary: str) -> str:
    """Lowercase, punctuation dropped, whitespace collapsed: two reviewers' wording of one finding compare equal."""
    return " ".join(_NON_WORD.sub(" ", summary.lower()).split())


def _seen_runs(row: FollowUp) -> list[str]:
    try:
        runs = json.loads(row.seen_runs or "[]")
    except ValueError:
        return []
    return [r for r in runs if isinstance(r, str)] if isinstance(runs, list) else []


def _add_runs(row: FollowUp, runs: list[str]) -> None:
    have = _seen_runs(row)
    own = f"{row.run_ticket}/{row.run_seq}"
    for r in runs:
        if r not in have and r != own:
            have.append(r)
    row.seen_runs = json.dumps(have)


def find_duplicate(s: Session, file: str | None, summary: str) -> FollowUp | None:
    """The oldest pending row with the same file (both without a file counts as the same) and the same normalised
    summary."""
    want = normalize(summary)
    stmt = select(FollowUp).where(FollowUp.status == "pending").order_by(col(FollowUp.id))
    stmt = stmt.where(col(FollowUp.file).is_(None) if not file else FollowUp.file == file)
    for row in s.exec(stmt).all():
        if normalize(row.summary) == want:
            return row
    return None


def bump_seen(row: FollowUp, run_ticket: str, run_seq: int) -> None:
    """The same finding again from another run: count it and remember the run (the row is not stored twice)."""
    row.seen += 1
    _add_runs(row, [f"{run_ticket}/{run_seq}"])


def merge_duplicates(engine: Engine) -> list[int]:
    """The one-time pass: pending rows with one file and one normalised summary become the oldest of them, which
    carries the count and the runs; the others are deleted. Safe to run again (a second run finds nothing). Returns
    the deleted ids."""
    removed: list[int] = []
    with Session(engine) as s:
        groups: dict[tuple[str | None, str], list[FollowUp]] = {}
        for row in s.exec(select(FollowUp).where(FollowUp.status == "pending").order_by(col(FollowUp.id))).all():
            groups.setdefault((row.file or None, normalize(row.summary)), []).append(row)
        for rows in groups.values():
            keep, rest = rows[0], rows[1:]
            for r in rest:
                keep.seen += r.seen
                _add_runs(keep, [f"{r.run_ticket}/{r.run_seq}", *_seen_runs(r)])
                if r.id is not None:
                    removed.append(r.id)
                s.delete(r)
            if rest:
                s.add(keep)
        s.commit()
    return removed


# ---- state -----------------------------------------------------------------------------------


def _state(engine: Engine) -> dict[str, Any]:
    raw = get_setting(engine, SETTING_KEY, None)
    return raw if isinstance(raw, dict) else {}


def _record(state: dict[str, Any], now: datetime, kind: str, n: int) -> None:
    """Adds an event (kept for the 7-day summary, older ones dropped)."""
    if n <= 0:
        return
    cutoff = (now - timedelta(days=SUMMARY_DAYS)).isoformat()
    events = [e for e in state.get("events", []) if isinstance(e, dict) and str(e.get("at", "")) >= cutoff]
    events.append({"at": now.isoformat(), "kind": kind, "n": n})
    state["events"] = events


def summary(engine: Engine, now: datetime | None = None) -> dict[str, int]:
    """What triage did in the last 7 days, and how many high-impact items are pending."""
    now = _utc(now)
    cutoff = (now - timedelta(days=SUMMARY_DAYS)).isoformat()
    out = {"duplicates_merged": 0, "closed_removed": 0, "closed_changed": 0, "cleanup_tickets": 0}
    keys = {"duplicates": "duplicates_merged", "closed_removed": "closed_removed",
            "closed_changed": "closed_changed", "cleanup_ticket": "cleanup_tickets"}
    for e in _state(engine).get("events", []):
        if isinstance(e, dict) and str(e.get("at", "")) >= cutoff and e.get("kind") in keys:
            out[keys[e["kind"]]] += int(e.get("n", 0))
    with Session(engine) as s:
        high = s.exec(select(FollowUp.id).where(FollowUp.status == "pending", FollowUp.impact == "high")).all()
    return {**out, "high_pending": len(high)}


# ---- git -------------------------------------------------------------------------------------


class PassStopped(Exception):
    """The runtime is stopping: the pass ends at once and writes nothing, so the next start does it all again."""


#: set by `tick_blocking` to the runtime's stop signal (the worker thread's own context); None outside the pass
_stop: ContextVar[threading.Event | None] = ContextVar("followup_triage_stop", default=None)


def _check_stop() -> None:
    ev = _stop.get()
    if ev is not None and ev.is_set():
        raise PassStopped


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes] | None:
    _check_stop()
    try:
        return git_safe.run(
            ["git", "-C", str(root), *args], capture_output=True, timeout=_GIT_TIMEOUT_S, stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def resolve_ref(root: Path, base: str) -> str | None:
    """`base` if it exists in the clone, else `origin/<base>`, else None."""
    for ref in (base, f"origin/{base}"):
        p = _git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
        if p is not None and p.returncode == 0:
            return ref
    return None


def head_of(root: Path, ref: str) -> str | None:
    p = _git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    return p.stdout.decode().strip() if p is not None and p.returncode == 0 else None


_MISSING_PATH = re.compile(
    r"^fatal: path '.*' does not exist in '.*'$"
    r"|^fatal: path '.*' exists on disk, but not in '.*'$"
    r"|^fatal: Not a valid object name",
    re.MULTILINE,
)


def _file_state(root: Path, ref: str, path: str) -> bool | None:
    """True when `path` exists at `ref`, False when it does not, None when git cannot say."""
    p = _git(root, "cat-file", "-e", f"{ref}:{path}")
    if p is None:
        return None
    if p.returncode == 0:
        return True
    err = p.stderr.decode("utf-8", "replace")
    return False if _MISSING_PATH.search(err) else None


def _pr_merge_commit(root: Path, ref: str, pr: int) -> str | None:
    """The earliest commit on `ref` whose message names `#<pr>` (a squash or merge commit ends with it)."""
    p = _git(root, "log", ref, "-E", f"--grep=#{pr}([^0-9]|$)", "--format=%H")
    if p is None or p.returncode != 0:
        return None
    shas = p.stdout.decode().split()
    return shas[-1] if shas else None


def _is_ancestor(root: Path, a: str, b: str) -> bool:
    p = _git(root, "merge-base", "--is-ancestor", a, b)
    return p is not None and p.returncode == 0


def _blame_shas(root: Path, ref: str, path: str, line: int) -> set[str] | None:
    """The commits that last wrote the lines within CONTEXT_LINES of `line`; None when blame cannot answer."""
    first = max(1, line - CONTEXT_LINES)
    p = _git(root, "blame", "--porcelain", "-L", f"{first},{line + CONTEXT_LINES}", ref, "--", path)
    if p is None or p.returncode != 0:
        return None
    shas = set()
    for ln in p.stdout.decode("utf-8", "replace").splitlines():
        m = re.match(r"^([0-9a-f]{40}) \d+ \d+", ln)
        if m:
            shas.add(m.group(1))
    return shas or None


def _safe_path(row: FollowUp) -> str | None:
    path = (row.file or "").strip().lstrip("/")
    if not path or ".." in path.split("/") or path.startswith("-"):
        return None
    return path


def _memo(memo: dict[tuple[Any, ...], Any], fn: Any, *args: Any) -> Any:
    """`fn(*args)` once per pass: the git answers do not change while one pass judges its rows (#780)."""
    key = (fn.__name__, *args)
    if key not in memo:
        memo[key] = fn(*args)
    return memo[key]


def _judge(
    root: Path, ref: str, head: str, row: FollowUp, merge_of: dict[int, str | None],
    memo: dict[tuple[Any, ...], Any] | None = None,
) -> str | None:
    """The reason triage closes `row` on `ref`, or None. `memo` caches the git answers (file state, blame, ancestry)
    across the rows of one pass."""
    memo = {} if memo is None else memo
    path = _safe_path(row)
    if path is None or row.triage_sha == head:
        return None  # judged (reopened) at this very commit
    exists = _memo(memo, _file_state, root, ref, path)
    if exists is None:
        return None
    if not exists:
        if row.triage_sha and _memo(memo, _file_state, root, row.triage_sha, path) is False:
            return None  # it was already gone when the row was reopened
        return REASON_REMOVED
    if not (row.line and row.pr_number):
        return None
    if row.pr_number not in merge_of:
        merge_of[row.pr_number] = _pr_merge_commit(root, ref, row.pr_number)
    merge = merge_of[row.pr_number]
    if merge is None:
        return None
    shas = _memo(memo, _blame_shas, root, ref, path, row.line)
    if shas is None:
        return None
    for sha in shas:
        if sha == merge or not _memo(memo, _is_ancestor, root, merge, sha):
            continue  # the PR's own commit, or older than the merge
        if row.triage_sha and _memo(memo, _is_ancestor, root, sha, row.triage_sha):
            continue  # already there when the row was reopened
        return REASON_CHANGED
    return None


def close_changed(engine: Engine, root: Path, ref: str, now: datetime | None = None) -> dict[str, int]:
    """Closes the pending rows whose file is gone from `ref`, or whose lines (5 each way) were changed by a commit
    after the row's PR merged. Only rows of closed source tickets (their PR is merged) are looked at; a row with no
    file, line or PR, or one git cannot answer for, stays. Returns the counts by kind."""
    now = _utc(now)
    head = head_of(root, ref)
    counts = {"closed_removed": 0, "closed_changed": 0}
    if head is None:
        return counts
    merge_of: dict[int, str | None] = {}
    memo: dict[tuple[Any, ...], Any] = {}
    # Read and detach first, so git runs with no session (and so no write lock) open (#1307).
    with Session(engine) as s:
        rows = list(s.exec(select(FollowUp).where(FollowUp.status == "pending", col(FollowUp.file).is_not(None))).all())
        closed = {n for n in (int(r.run_ticket) for r in rows if r.run_ticket.isdigit())
                  if (i := s.get(IssueRow, n)) is not None and i.state == "closed"}
        s.expunge_all()
    verdicts: list[tuple[int, str]] = []
    for row in rows:
        _check_stop()
        if not row.run_ticket.isdigit() or int(row.run_ticket) not in closed or row.id is None:
            continue
        reason = _judge(root, ref, head, row, merge_of, memo)
        if reason is not None:
            verdicts.append((row.id, reason))
    _check_stop()
    if not verdicts:
        return counts
    with Session(engine) as s:
        for row_id, reason in verdicts:
            # only a row that is still pending: the owner may have closed or ticketed it meanwhile
            res = s.exec(sa_update(FollowUp).where(col(FollowUp.id) == row_id, col(FollowUp.status) == "pending").values(
                status="closed", closed_reason=reason, closed_by="triage", closed_at=now))
            if res.rowcount == 1:
                counts["closed_removed" if reason == REASON_REMOVED else "closed_changed"] += 1
        s.commit()
    return counts


def reopen(s: Session, row: FollowUp, head: str | None) -> None:
    """Back to pending; `triage_sha` keeps triage from closing it again for what it already judged."""
    row.status, row.closed_reason, row.closed_by, row.closed_at = "pending", None, None, None
    row.triage_sha = head
    s.add(row)


# ---- the weekly cleanup ticket ---------------------------------------------------------------


def pick_cleanup_rows(engine: Engine) -> tuple[str, list[FollowUp]]:
    """(label, rows): the group with the most value among pending effort-S rows not in a ticket yet: the file with 3
    or more rows (most rows, then most impact), else the category with the most rows. High impact first, at most 12."""
    with Session(engine) as s:
        rows = list(s.exec(select(FollowUp).where(
            FollowUp.status == "pending", FollowUp.effort == "S", col(FollowUp.group_ticket).is_(None),
        ).order_by(col(FollowUp.id))).all())
        s.expunge_all()

    def score(group: list[FollowUp]) -> tuple[int, int]:
        return len(group), sum(2 - _IMPACT_RANK.get(r.impact or "", 2) for r in group)

    by_file: dict[str, list[FollowUp]] = {}
    by_cat: dict[str, list[FollowUp]] = {}
    for r in rows:
        if r.file:
            by_file.setdefault(r.file, []).append(r)
        if r.category:
            by_cat.setdefault(r.category, []).append(r)
    files = {k: v for k, v in by_file.items() if len(v) >= 3}
    if files:
        key = max(files, key=lambda k: (*score(files[k]), k))
        label, group = key, files[key]
    elif by_cat:
        key = max(by_cat, key=lambda k: (*score(by_cat[k]), k))
        label, group = f"{key} items", by_cat[key]
    else:
        return "", []
    group.sort(key=lambda r: (_IMPACT_RANK.get(r.impact or "", 3), r.id or 0))
    return label, group[:MAX_TICKET_ROWS]


def _plain(text: str) -> str:
    return text.replace("<!--", "<! --")


def cleanup_body(rows: list[FollowUp]) -> str:
    lines = ["Small follow-ups from reviews, grouped by mifal. Tick each one off as it is done.", ""]
    for r in rows:
        where = f"`{_plain(r.file)}" + (f":{r.line}`" if r.line else "`") if r.file else "(no file)"
        fix = r.detail.removeprefix("Suggested fix:").strip() if r.detail else ""
        item = f"- [ ] {where} — {_plain(' '.join(r.summary.split()))}"
        if fix:
            item += f" (suggested fix: {_plain(' '.join(fix.split()))})"
        lines.append(item)
    return "\n".join(lines)


def _last_ticket_open(rt: Runtime, number: int | None) -> bool | None:
    """True when the last cleanup issue is still open, False when closed or none, None when GitHub cannot say."""
    if number is None:
        return False
    github = rt.ports.github
    if github is None:
        return None
    try:
        return github.get_issue(number).state == "open"
    except Exception:  # noqa: BLE001 - unknown is "skip this week", never "open another"
        log.warning("could not read cleanup ticket #%s", number, exc_info=True)
        return None


def weekly_ticket(rt: Runtime, state: dict[str, Any], now: datetime) -> int | None:
    """Opens the week's cleanup issue when it is due. Returns its number, or None. Blocking (GitHub, DB)."""
    _check_stop()
    settings = load_settings(rt.project)
    if not settings.follow_up_cleanup:
        return None
    if settings.follow_up_cleanup_day not in WEEKDAYS or now.weekday() < WEEKDAYS.index(settings.follow_up_cleanup_day):
        return None  # a week with no ticket is due from the configured day on, so a down day does not skip it
    iso = now.isocalendar()
    week = f"{iso.year}-W{iso.week:02d}"
    if state.get("last_cleanup_week") == week:
        return None
    open_ = _last_ticket_open(rt, state.get("cleanup_ticket"))
    _check_stop()  # nothing is claimed yet
    if open_ is not False:
        return None
    github = rt.ports.github
    if github is None:
        return None
    label, rows = pick_cleanup_rows(rt.engine)
    if not rows:
        return None
    active = rt.active_workflows()
    from .runtime.sync import pick_default_workflow

    wf = pick_default_workflow(rt.project, active)
    meta = next((m for m in active if m.id == wf), active[0] if active else None)
    labels = list(meta.filter_labels) if meta is not None else []
    ids = [r.id for r in rows if r.id is not None]
    with Session(rt.engine) as s:  # claim first, like "Create ticket": a second tick cannot take the same rows
        claim = sa_update(FollowUp).where(col(FollowUp.id).in_(ids), col(FollowUp.status) == "pending").values(status="ticket")
        if s.exec(claim).rowcount != len(ids):  # type: ignore[attr-defined]
            s.rollback()
            return None
        s.commit()
    title = f"Follow-up cleanup: {label}"[:200]
    try:
        issue = github.create_issue(title, cleanup_body(rows), labels)
    except Exception:  # noqa: BLE001 - back to pending, tried again on the next tick today
        log.warning("could not open the cleanup ticket", exc_info=True)
        with Session(rt.engine) as s:
            s.exec(sa_update(FollowUp).where(col(FollowUp.id).in_(ids)).values(status="pending"))  # type: ignore[call-overload]
            s.commit()
        return None
    # save the number first: a crash after this cannot open a second ticket. Fresh read, weekly keys only.
    fresh = _state(rt.engine)
    fresh["cleanup_ticket"] = issue.number
    fresh["last_cleanup_week"] = week
    _record(fresh, now, "cleanup_ticket", 1)
    set_setting(rt.engine, SETTING_KEY, fresh)
    state["cleanup_ticket"] = issue.number
    state["last_cleanup_week"] = week
    state["events"] = fresh.get("events", [])
    with Session(rt.engine) as s:
        s.exec(sa_update(FollowUp).where(col(FollowUp.id).in_(ids)).values(  # type: ignore[call-overload]
            ticket_number=issue.number, ticket_url=issue.url, group_ticket=issue.number))
        s.commit()
    try:  # the issue exists and is saved: a failure here must never put the follow-ups back
        triage_mod.mark_mifal_created(rt.engine, issue.number)
    except Exception:  # noqa: BLE001
        log.warning("could not mark the cleanup ticket as created by mifal", exc_info=True)
    return issue.number


# ---- the tick --------------------------------------------------------------------------------


def run_pass(rt: Runtime, now: datetime, *, force: bool = False) -> dict[str, int] | None:
    """The close pass when the base head moved since the last one or the last pass is a day old. Blocking."""
    state = _state(rt.engine)
    _check_stop()
    base = base_branch_of(rt.project, rt.ports.github)
    _check_stop()
    root = rt.project.root
    ref = resolve_ref(root, base)
    head = head_of(root, ref) if ref else None
    if ref is None or head is None:
        return None
    last = state.get("last_pass_at")
    due = force or head != state.get("last_head") or not last or now - datetime.fromisoformat(last) >= PASS_EVERY
    if not due:
        return None
    counts = close_changed(rt.engine, root, ref, now)
    state = _state(rt.engine)  # fresh: nothing else writes it, but keep the read-modify-write short
    state["last_pass_at"], state["last_head"] = now.isoformat(), head
    for kind, n in counts.items():
        _record(state, now, kind, n)
    set_setting(rt.engine, SETTING_KEY, state)
    return counts


def run_duplicates_once(rt: Runtime, now: datetime | None = None) -> list[int] | None:
    """The one-time duplicate merge (None when it already ran)."""
    now = _utc(now)
    state = _state(rt.engine)
    if state.get("duplicates_done"):
        return None
    removed = merge_duplicates(rt.engine)
    state = _state(rt.engine)
    state["duplicates_done"] = True
    _record(state, now, "duplicates", len(removed))
    set_setting(rt.engine, SETTING_KEY, state)
    return removed


def tick_blocking(rt: Runtime, now: datetime | None = None) -> None:
    now = _utc(now)
    token = _stop.set(getattr(rt, "stop_signal", None))
    try:
        run_pass(rt, now)
        _check_stop()
        weekly_ticket(rt, _state(rt.engine), now)  # saves its own state
    except PassStopped:
        log.info("follow-up triage pass stopped: the runtime is stopping; the next start does it again")
    finally:
        _stop.reset(token)


async def tick(rt: Runtime, now: datetime | None = None) -> None:
    """Owner only, never raises (except cancellation): the close pass and the weekly ticket."""
    try:
        await asyncio.to_thread(tick_blocking, rt, now)
    except Exception:
        log.exception("follow-up triage tick failed")
