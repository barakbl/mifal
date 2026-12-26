"""Check time (#1486, docs/ci.md, "Check time"): the job times of the base branch's commits, and `slow_check`: a job that takes
at least 50 % and 5 minutes longer than two weeks ago. Fake GitHub, no sleep, a fixed "now"."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from test_manager_detect import problems, turn_on  # noqa: F401
from test_manager_loop import ctx, rt  # noqa: F401  (fixtures)

from mifal import base_health, check_times
from mifal.github.fake import FakeGitHub
from mifal.runtime.manager import store
from mifal.runtime.manager.sweep import sweep_once
from mifal.runtime.ports import GhCheck
from mifal.schemas import MergeRules

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)
JOB = "phone-audit-run (webkit)"


def job(name: str, minutes: float, end: datetime, state: str = "success") -> GhCheck:
    start = end - timedelta(minutes=minutes)
    return GhCheck(name=name, state=state, started_at=start.isoformat(), completed_at=end.isoformat())  # type: ignore[arg-type]


def commit(engine, n: int, days_ago: float, minutes: float, name: str = JOB) -> None:
    end = NOW - timedelta(days=days_ago)
    assert check_times.record(engine, f"{n:040x}", [job(name, minutes, end)], now=end)


def history(engine, old: float, new: float, slow_from: int = 4) -> None:
    """Four commits 11 to 14 days ago, two in between, and `slow_from` of the newest at `new` minutes."""
    for i, days in enumerate((14, 13, 12, 11)):
        commit(engine, i, days, old)
    commit(engine, 10, 7, old)
    commit(engine, 11, 6, old)
    for i in range(slow_from):
        commit(engine, 20 + i, 3 - i * 0.5, new)


def test_a_job_that_went_from_17_to_27_minutes_is_slow_from_the_first_slow_commit(ctx):
    history(ctx.engine, 17, 27)
    [slow] = check_times.slow_jobs(ctx.engine, NOW)
    assert slow.job == JOB and round(slow.old_s / 60) == 17 and round(slow.new_s / 60) == 27
    assert slow.since_sha == f"{20:040x}"  # the first commit after which every commit is over the limit


def test_the_start_of_the_slowdown_is_the_first_of_the_commits_that_stay_over(ctx):
    for i, days in enumerate((14, 13, 12, 11)):
        commit(ctx.engine, i, days, 17)
    commit(ctx.engine, 10, 5, 27)  # one slow commit, then a fast one: not the start
    commit(ctx.engine, 11, 4, 17)
    for i in range(3):
        commit(ctx.engine, 20 + i, 3 - i, 27)
    [slow] = check_times.slow_jobs(ctx.engine, NOW)
    assert slow.since_sha == f"{20:040x}"


def test_a_check_that_was_always_long_is_not_slow(ctx):
    history(ctx.engine, 40, 41)
    assert check_times.slow_jobs(ctx.engine, NOW) == []


def test_fifty_percent_but_under_five_minutes_is_not_slow(ctx):
    history(ctx.engine, 4, 7)  # +75 %, but 3 minutes
    assert check_times.slow_jobs(ctx.engine, NOW) == []


def test_five_minutes_but_under_fifty_percent_is_not_slow(ctx):
    history(ctx.engine, 60, 66)
    assert check_times.slow_jobs(ctx.engine, NOW) == []


def test_without_a_record_from_two_weeks_ago_nothing_is_said(ctx):
    for i in range(5):
        commit(ctx.engine, i, 3 - i * 0.5, 27)  # all new: the job has no past to compare with
    assert check_times.slow_jobs(ctx.engine, NOW) == []
    commit(ctx.engine, 90, 12, 17)  # one old commit is not enough (at least 3)
    assert check_times.slow_jobs(ctx.engine, NOW) == []


def test_a_commit_is_stored_once_and_skipped_or_pending_jobs_are_not(ctx):
    end = NOW - timedelta(days=1)
    checks = [job("lint", 3, end), job("skipped", 0, end), job("running", 5, end, state="pending")]
    checks[2].completed_at = ""
    assert check_times.record(ctx.engine, "a" * 40, checks, now=end)
    assert not check_times.record(ctx.engine, "a" * 40, checks, now=end)
    assert check_times._load(ctx.engine)[0]["jobs"] == {"lint": 180.0}  # noqa: SLF001


def test_the_store_keeps_30_days_and_400_commits(ctx):
    commit(ctx.engine, 1, 40, 5)
    commit(ctx.engine, 2, 1, 5)
    # the first commit is older than 30 days at the time of the second: dropped
    assert [c["sha"] for c in check_times._load(ctx.engine)] == [f"{2:040x}"]  # noqa: SLF001
    for i in range(3, 410):
        end = NOW - timedelta(hours=1) + timedelta(seconds=i)
        check_times.record(ctx.engine, f"{i:040x}", [job("lint", 5, end)], now=end)
    assert len(check_times._load(ctx.engine)) == check_times.MAX_COMMITS  # noqa: SLF001


def test_the_merge_pass_stores_the_job_times_of_the_base_head(ctx):
    gh = FakeGitHub()
    sha = gh.get_ref_sha(gh.default_branch())
    end = datetime.now(timezone.utc)
    gh.set_checks(sha, [job("server (1)", 9, end), job("lint", 2, end)])
    base_health.evaluate(gh, ctx.engine, MergeRules())
    [stored] = check_times._load(ctx.engine)  # noqa: SLF001
    assert stored["sha"] == sha and stored["jobs"] == {"server (1)": 540.0, "lint": 120.0}
    base_health.evaluate(gh, ctx.engine, MergeRules())  # the next pass reads the same commit: stored once
    assert len(check_times._load(ctx.engine)) == 1  # noqa: SLF001


def test_a_failure_to_store_never_breaks_the_merge_pass(ctx, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(check_times, "record", boom)
    gh = FakeGitHub()
    sha = gh.get_ref_sha(gh.default_branch())
    gh.set_checks(sha, [job("lint", 2, datetime.now(timezone.utc))])
    assert base_health.evaluate(gh, ctx.engine, MergeRules()).sha == sha


def test_the_manager_names_the_job_the_times_and_from_which_commit(ctx, rt):
    turn_on(ctx)
    history(ctx.engine, 17, 27)
    rt.manager_clock.now = NOW
    sweep_once(rt)
    [card] = [p for p in problems(ctx, "slow_check") if store.data_of(p).get("cause_card")]
    text = " ".join(store.data_of(card)["evidence"])
    assert JOB in card.summary and "27 min" in text and "17 min" in text and f"{20:040x}"[:7] in text
    assert card.ticket is None
    sweep_once(rt)
    assert [c.key for c in problems(ctx, "slow_check")] == [card.key]
    again = problems(ctx, "slow_check")
    assert len(again) == 1


def test_jobs_that_got_slow_at_the_same_commit_are_one_cause(ctx, rt):
    turn_on(ctx)
    for i, days in enumerate((14, 13, 12, 11)):
        end = NOW - timedelta(days=days)
        check_times.record(ctx.engine, f"{i:040x}", [job("server (1)", 17, end), job("server (2)", 17, end)], now=end)
    for i in range(3):
        end = NOW - timedelta(days=3 - i)
        check_times.record(ctx.engine, f"{20 + i:040x}", [job("server (1)", 27, end), job("server (2)", 28, end)], now=end)
    rt.manager_clock.now = NOW
    sweep_once(rt)
    cards = [p for p in problems(ctx, "slow_check") if store.data_of(p).get("cause_card")]
    assert len(cards) == 1 and sorted(store.data_of(cards[0])["sigs"]) == ["slow:server (1)", "slow:server (2)"]


def test_a_red_head_with_a_job_still_running_is_stored_only_when_every_job_has_ended(ctx):
    gh = FakeGitHub()
    sha = gh.get_ref_sha(gh.default_branch())
    end = datetime.now(timezone.utc)
    audit_done = job("phone-audit-run (webkit)", 30, end)
    gh.set_checks(sha, [job("lint", 2, end, "failure"), GhCheck(name="phone-audit-run (webkit)", state="pending")])  # type: ignore[arg-type]
    base_health.evaluate(gh, ctx.engine, MergeRules(auto_ci_recovery=False))
    assert check_times._load(ctx.engine) == []  # noqa: SLF001  (the long job would be lost for this commit)
    gh.set_checks(sha, [job("lint", 2, end, "failure"), audit_done])
    base_health.evaluate(gh, ctx.engine, MergeRules(auto_ci_recovery=False))
    [stored] = check_times._load(ctx.engine)  # noqa: SLF001
    assert stored["jobs"] == {"lint": 120.0, "phone-audit-run (webkit)": 1800.0}


def test_a_job_that_stays_slow_after_the_fix_merged_is_not_reported_as_gone_or_forgotten(ctx, rt):
    from mifal.runtime.manager import causes

    turn_on(ctx)
    history(ctx.engine, 17, 27)
    rt.manager_clock.now = NOW
    sweep_once(rt)
    [card] = [p for p in problems(ctx, "slow_check") if store.data_of(p).get("cause_card")]
    merged = NOW - timedelta(days=1)
    causes._mutate(ctx.engine, card.key, ticket_no=5, merged_at=merged.isoformat(), watch_until=(merged + timedelta(days=14)).isoformat())  # noqa: SLF001
    sweep_once(rt)  # the newest three commits all ran before the merge: they say nothing about the fix
    assert causes.get(ctx.engine, card.key)["outcome"] == ""
    for i, days in enumerate((0.6, 0.4, 0.2)):  # three commits with the fix, still slow
        commit(ctx.engine, 30 + i, days, 27)
    sweep_once(rt)
    assert causes.get(ctx.engine, card.key)["outcome"] == "came_back"
    new = [p for p in problems(ctx, "slow_check") if p.key != card.key and store.data_of(p).get("cause_card")]
    assert len(new) == 1 and new[0].summary.startswith("Came back")
