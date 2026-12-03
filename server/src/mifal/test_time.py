"""Test time (docs/ci.md, "Test time"): the time of each server test file in the CI run of every base-branch commit, and
the comparison that warns on a PR which adds too much. The numbers come from the JUnit report CI uploads (`server-junit`),
which has the time of every test whatever the shard, so a shard split never counts as growth. No GitHub here."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy.engine import Engine
from sqlmodel import Session, select

from . import flaky
from .db import TestCaseTime, TestFileTime
from .runtime import junit

SLOW_TEST_S = 5.0  # a new test over this many seconds is named in the warning
DEFAULT_BUDGET_S = 20
KEEP = timedelta(days=90)
GROWTH_WINDOW = timedelta(days=7)
MARKER = "<!-- mifal:test-time:"
TOP = 10


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)  # SQLite returns naive datetimes


def per_file(results: list[junit.CaseTime]) -> dict[str, tuple[float, int]]:
    """file -> (summed seconds, tests)."""
    out: dict[str, list[float]] = defaultdict(lambda: [0.0, 0])
    for r in results:
        f = junit.file_of(r.nodeid)
        out[f][0] += r.seconds
        out[f][1] += 1
    return {f: (round(v[0], 3), int(v[1])) for f, v in out.items()}


def record(engine: Engine, sha: str, results: list[junit.CaseTime], now: datetime | None = None) -> bool:
    """Store the per-file times of `sha` once (False when it is already stored or the report has no tests), keep the
    per-test times of this newest commit only, and drop file rows older than 90 days."""
    now = now or datetime.now(timezone.utc)
    if not results:
        return False
    with Session(engine) as s:
        if s.exec(select(TestFileTime).where(TestFileTime.sha == sha).limit(1)).first() is not None:
            return False
        for f, (seconds, tests) in per_file(results).items():
            s.add(TestFileTime(sha=sha, file=f, seconds=seconds, tests=tests, recorded_at=now))
        for old in s.exec(select(TestCaseTime).where(TestCaseTime.sha != sha)).all():
            s.delete(old)
        for r in results:
            s.merge(TestCaseTime(sha=sha, test_id=r.nodeid, seconds=r.seconds))
        for old_file in s.exec(select(TestFileTime).where(TestFileTime.recorded_at < now - KEEP)).all():
            s.delete(old_file)
        s.commit()
    return True


def recorded(engine: Engine, sha: str) -> bool:
    with Session(engine) as s:
        return s.exec(select(TestFileTime).where(TestFileTime.sha == sha).limit(1)).first() is not None


@dataclass
class Commit:
    sha: str
    at: datetime
    files: dict[str, float] = field(default_factory=dict)

    @property
    def total(self) -> float:
        return sum(self.files.values())


def commits(engine: Engine) -> list[Commit]:
    """Every stored commit, oldest first."""
    with Session(engine) as s:
        rows = s.exec(select(TestFileTime)).all()
    by: dict[str, Commit] = {}
    for r in rows:
        c = by.setdefault(r.sha, Commit(r.sha, _aware(r.recorded_at)))
        c.files[r.file] = r.seconds
    return sorted(by.values(), key=lambda c: c.at)


@dataclass
class Base:
    sha: str
    files: dict[str, float]
    cases: dict[str, float]


def base(engine: Engine) -> Base | None:
    """The newest stored commit with its per-test times; None when nothing is stored."""
    allc = commits(engine)
    if not allc:
        return None
    newest = allc[-1]
    with Session(engine) as s:
        rows = s.exec(select(TestCaseTime).where(TestCaseTime.sha == newest.sha)).all()
    return Base(newest.sha, dict(newest.files), {r.test_id: r.seconds for r in rows})


@dataclass
class Comparison:
    added_s: float = 0.0
    slow: list[tuple[str, float]] = field(default_factory=list)  # new tests over SLOW_TEST_S, slowest first
    budget_s: int = DEFAULT_BUDGET_S

    @property
    def warn(self) -> bool:
        return self.added_s > self.budget_s or bool(self.slow)


def compare(pr: list[junit.CaseTime], base_: Base, budget_s: int = DEFAULT_BUDGET_S) -> Comparison:
    """What the PR's report adds to the base's. Files the PR report lacks (a skipped shard) never subtract, and the
    sums are of per-test times, so how CI splits the tests into jobs does not matter."""
    pr_files = per_file(pr)
    added = sum(seconds - base_.files.get(f, 0.0) for f, (seconds, _n) in pr_files.items())
    slow = sorted(((t.nodeid, t.seconds) for t in pr if t.nodeid not in base_.cases and t.seconds > SLOW_TEST_S),
                  key=lambda x: -x[1])
    return Comparison(added_s=round(added, 1), slow=slow, budget_s=budget_s)


def warning_text(c: Comparison) -> str:
    """"Adds 34 s of tests" (the run page and the card)."""
    return f"Adds {max(0, round(c.added_s))} s of tests"


def comment_body(c: Comparison, head: str) -> str:
    lines = [f"{MARKER}{head[:7]} -->", f"**{warning_text(c)}.** "
             f"The test time budget of this repo is {c.budget_s} s per PR"
             + (f", and this PR is over it." if c.added_s > c.budget_s else ".")]
    if c.slow:
        lines += ["", f"New tests that take more than {SLOW_TEST_S:g} s:"]
        lines += [f"- `{flaky.clean_id(t)}`: {s:.1f} s" for t, s in c.slow[:10]]
    lines += ["", "This is a warning only: the merge is not blocked."]
    return "\n".join(lines)


def series(engine: Engine, now: datetime | None = None) -> dict[str, object]:
    """What the Logs page shows: the total over time, the slowest files and the files that grew most in 7 days."""
    now = now or datetime.now(timezone.utc)
    allc = [c for c in commits(engine) if c.at >= now - KEEP]
    totals = [{"sha": c.sha, "short_sha": c.sha[:7], "at": c.at.strftime("%Y-%m-%dT%H:%M:%SZ"),
               "seconds": round(c.total, 1)} for c in allc]
    slowest: list[dict[str, object]] = []
    growth: list[dict[str, object]] = []
    if allc:
        newest = allc[-1]
        slowest = [{"file": f, "seconds": round(v, 1)}
                   for f, v in sorted(newest.files.items(), key=lambda x: -x[1])[:TOP]]
        older = [c for c in allc[:-1] if c.at <= newest.at - GROWTH_WINDOW]
        ref = older[-1] if older else (allc[0] if len(allc) > 1 else None)
        if ref is not None:
            deltas = [(f, v, v - ref.files.get(f, 0.0)) for f, v in newest.files.items()]
            growth = [{"file": f, "seconds": round(v, 1), "delta_s": round(d, 1)}
                      for f, v, d in sorted(deltas, key=lambda x: -x[2])[:TOP] if d > 0]
    return {"totals": totals, "slowest": slowest, "growth": growth}
