"""Check time (docs/ci.md, "Check time"): how long each job of the base branch's CI took on each commit, and the
comparison that says when a job got much slower (the board manager's `slow_check`, docs/manager.md).

The times come from the checks the merge pass reads anyway (`base_health`): no GitHub call here. Stored as JSON under the
settings key `check_times`: the newest 400 commits of the last 30 days, each with its time and the seconds of every job."""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.engine import Engine

from . import merge_manager as mm
from .runtime.ports import GhCheck
from .settings import get_setting, set_setting

KEY = "check_times"
KEEP = timedelta(days=30)
MAX_COMMITS = 400
#: a job that ran for less than this did not run (a skipped job)
MIN_JOB_S = 10
#: the newest commits that make "now", and how old the commits that make "two weeks ago" are
NOW_COMMITS = 3
OLD_FROM, OLD_TO = timedelta(days=10), timedelta(days=18)
OLD_MIN_COMMITS = 3
#: a job is slow at this many times the old time and this many seconds more (both)
SLOW_FACTOR = 1.5
SLOW_EXTRA_S = 5 * 60


@dataclass
class SlowJob:
    job: str
    old_s: float
    new_s: float
    #: the first commit after which every commit is over the limit, and its time
    since_sha: str
    since_at: str
    #: when the oldest of the newest commits ran: a round started after this ran with every one of them
    latest_from_at: str = ""


def _when(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        at = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo is not None else at.replace(tzinfo=timezone.utc)


def _load(engine: Engine) -> list[dict[str, Any]]:
    data = get_setting(engine, KEY, None)
    commits = data.get("commits") if isinstance(data, dict) else None
    return [c for c in commits if isinstance(c, dict) and isinstance(c.get("jobs"), dict)] if isinstance(commits, list) else []


def durations(checks: list[GhCheck]) -> tuple[dict[str, float], datetime | None]:
    """Job name -> seconds of the finished jobs that ran, and when the last of them ended."""
    jobs: dict[str, float] = {}
    last: datetime | None = None
    for c in checks:
        start, end = _when(c.started_at), _when(c.completed_at)
        if c.state == "pending" or start is None or end is None:
            continue
        seconds = (end - start).total_seconds()
        if seconds < MIN_JOB_S:
            continue  # skipped (or cancelled at once): it says nothing about how long the job takes
        jobs[c.name] = max(jobs.get(c.name, 0.0), seconds)
        last = end if last is None or end > last else last
    return jobs, last


def record(engine: Engine, sha: str, checks: list[GhCheck], now: datetime | None = None) -> bool:
    """Store the job times of `sha` once. False when it is stored already or no job has a time."""
    now = now or datetime.now(timezone.utc)
    jobs, last = durations(checks)
    if not jobs:
        return False
    with mm._store_lock:
        commits = _load(engine)
        if any(c.get("sha") == sha for c in commits):
            return False
        commits.append({"sha": sha, "at": (last or now).isoformat(), "jobs": {k: round(v, 1) for k, v in jobs.items()}})
        cutoff = now - KEEP
        commits = [c for c in commits if (_when(c.get("at")) or now) >= cutoff]
        commits.sort(key=lambda c: str(c.get("at")))
        set_setting(engine, KEY, {"commits": commits[-MAX_COMMITS:]})
    return True


def _over(old: float, value: float) -> bool:
    return value >= old * SLOW_FACTOR and value - old >= SLOW_EXTRA_S


def slow_jobs(engine: Engine, now: datetime) -> list[SlowJob]:
    """The jobs whose newest 3 times are over the limit against the median of the commits 10 to 18 days old (at least 3)."""
    commits = sorted(_load(engine), key=lambda c: str(c.get("at")))
    dated = [(at, c) for c in commits if (at := _when(c.get("at"))) is not None]
    old_commits = [c for at, c in dated if OLD_FROM <= now - at <= OLD_TO]
    out: list[SlowJob] = []
    for job in sorted({j for _, c in dated for j in c["jobs"]}):
        mine = [(at, c) for at, c in dated if job in c["jobs"]]
        old = [c["jobs"][job] for c in old_commits if job in c["jobs"]]
        if len(old) < OLD_MIN_COMMITS or len(mine) < NOW_COMMITS:
            continue
        base = statistics.median(old)
        recent = statistics.median([float(c["jobs"][job]) for _, c in mine[-NOW_COMMITS:]])
        if not _over(base, recent):
            continue
        since = mine[-NOW_COMMITS]
        for at, c in reversed(mine):  # walk back while the commits are still over the limit
            if not _over(base, float(c["jobs"][job])):
                break
            since = (at, c)
        out.append(SlowJob(job, base, recent, str(since[1].get("sha") or ""), since[0].isoformat(),
                       mine[-NOW_COMMITS][0].isoformat()))
    return out
