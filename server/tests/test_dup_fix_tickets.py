"""#496: no fix ticket for a result older than the fix of an earlier closed ticket, and one open flaky-fix ticket per test."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlmodel import Session

from mifal import base_red, flaky, flaky_tickets
from mifal.db import IssueRow, create_tables, make_engine
from mifal.github.fake import FakeGitHub

IDS = ["tests/t.py::test_x"]
TID = "tests/test_usage_limit.py::test_wait"
NOW = datetime.now(timezone.utc)
FIX = "f" * 40
OLD = "0" * 40  # does not contain the fix
NEW = "1" * 40  # contains the fix


class FakeGit:
    """is_ancestor from a fixed set of (ancestor, ref) pairs."""

    def __init__(self, pairs: set[tuple[str, str]]) -> None:
        self.pairs = pairs

    def is_ancestor(self, ancestor: str, ref: str, cwd=None) -> bool:
        return (ancestor, ref) in self.pairs


class Bus:
    def board(self, *a) -> None:
        pass


def rt(git):
    return SimpleNamespace(ports=SimpleNamespace(git=git), bus=Bus(), active_workflows=lambda: [])


@pytest.fixture
def engine(tmp_path):
    e = make_engine(tmp_path / "db.sqlite")
    create_tables(e)
    return e


@pytest.fixture
def hub():
    return FakeGitHub()


def run(coro):
    return asyncio.run(coro)


def close_with_fix(engine, hub, number: int, sha: str = FIX) -> None:
    """The ticket's PR merged as `sha` and the ticket is closed (the board has the row)."""
    pr = hub.create_pr(f"mifal/issue-{number}", "main", "fix", "")
    hub.merge_pr(pr.number)
    hub.state.prs[-1].merge_commit_sha = sha
    hub.close_issue(number)
    with Session(engine) as s:
        s.merge(IssueRow(number=number, state="closed"))
        s.commit()


def red_then_fixed(engine, hub, runtime) -> int:
    n = run(base_red.report(engine, hub, runtime, OLD, IDS))
    assert n is not None
    close_with_fix(engine, hub, n)
    return n


def test_red_on_a_commit_older_than_the_fix_opens_nothing(engine, hub):
    runtime = rt(FakeGit({(FIX, NEW)}))
    first = red_then_fixed(engine, hub, runtime)
    base_red.store(engine, OLD, IDS)

    assert run(base_red.report(engine, hub, runtime, OLD, IDS)) is None
    assert hub.list_open_issues() == []
    assert base_red.current(engine) is None and base_red.ids_for(engine, OLD) == []
    assert base_red.ticket_for(engine, IDS) == first


def test_the_baseline_ignores_a_stale_result(engine, hub):
    runtime = rt(FakeGit({(FIX, NEW)}))
    first = red_then_fixed(engine, hub, runtime)
    base_red.note_merged(engine, first, FIX)
    assert base_red.is_stale_result(engine, runtime.ports.git, OLD, IDS)
    assert not base_red.is_stale_result(engine, runtime.ports.git, NEW, IDS)


def test_red_on_a_commit_that_contains_the_fix_opens_a_new_ticket(engine, hub):
    runtime = rt(FakeGit({(FIX, NEW)}))
    first = red_then_fixed(engine, hub, runtime)
    again = run(base_red.report(engine, hub, runtime, NEW, IDS))
    assert again is not None and again != first
    assert [i.number for i in hub.list_open_issues()] == [again]


def test_a_second_run_on_the_same_sha_does_not_list_the_open_issues_again(engine, hub, monkeypatch):
    runtime = rt(None)
    n = run(base_red.report(engine, hub, runtime, OLD, IDS))
    calls = []
    real = hub.list_open_issues
    monkeypatch.setattr(hub, "list_open_issues", lambda *a, **k: calls.append(1) or real(*a, **k))
    assert run(base_red.report(engine, hub, runtime, OLD, IDS)) == n and len(calls) == 1
    assert run(base_red.report(engine, hub, runtime, OLD, IDS)) == n and run(base_red.report(engine, hub, runtime, OLD, IDS)) == n
    assert len(calls) == 1  # confirmed once for this sha


def test_without_git_a_red_result_is_handled_as_before(engine, hub):
    runtime = rt(None)
    first = red_then_fixed(engine, hub, runtime)
    assert run(base_red.report(engine, hub, runtime, OLD, IDS)) not in (None, first)


def add_flakes(engine, n=3, head="a"):
    for i in range(n):
        flaky.record_flake(engine, TID, pr=None, head=f"{head}{i}", run_url="", source="base", now=NOW - timedelta(hours=i), excerpt="E   assert 1 == 2")


def test_an_open_ticket_with_the_marker_gets_a_comment_not_a_second_ticket(engine, hub):
    add_flakes(engine)
    existing = hub.add_issue(flaky.FIX_TITLE.format(TID), "body\n" + flaky.marker_of(TID))
    assert flaky.get(engine, TID).fix_ticket is None
    assert run(flaky_tickets.open_due(engine, hub, rt(None), [TID])) == []
    assert [i.number for i in hub.list_open_issues()] == [existing.number]
    assert flaky.get(engine, TID).fix_ticket == existing.number
    assert any("More flakes" in c for c in hub.comment_bodies(existing.number))


def test_a_legacy_ticket_without_the_marker_is_found_by_its_title(engine, hub):
    add_flakes(engine)
    existing = hub.add_issue(flaky.FIX_TITLE.format(TID), "no marker")
    assert run(flaky_tickets.open_due(engine, hub, rt(None), [TID])) == []
    assert flaky.get(engine, TID).fix_ticket == existing.number


def test_a_new_ticket_carries_the_marker(engine, hub):
    add_flakes(engine)
    assert run(flaky_tickets.open_due(engine, hub, rt(None), [TID])) == [TID]
    [issue] = hub.list_open_issues()
    assert flaky.marker_of(TID) in issue.body


def test_mark_fixed_stamps_the_sha_once(engine):
    add_flakes(engine)
    flaky.set_fix_ticket(engine, TID, 5)
    assert flaky.mark_fixed(engine, 5, FIX) == [TID]
    assert flaky.mark_fixed(engine, 5, FIX) == []
    row = flaky.get(engine, TID)
    assert row.state == "unproven" and row.fixed_sha == FIX  # no proof of the fix: not "fixed" yet (#1519)


def test_flakes_on_commits_older_than_the_merged_fix_do_not_count(engine, hub):
    add_flakes(engine, head="old")
    flaky.set_fix_ticket(engine, TID, 5)
    flaky.set_fix_proof(engine, [TID], True)
    flaky.mark_fixed(engine, 5, FIX)
    for i in range(3):  # it flakes again: a new episode, but the two old ones are still on file
        flaky.record_flake(engine, TID, pr=None, head=f"new{i}", run_url="", source="base", now=NOW, excerpt="E   assert 1 == 2")
    # only one of the recorded flakes is on a commit that contains the fix (two are needed)
    git = FakeGit({(FIX, "new0")})
    assert run(flaky_tickets.open_due(engine, hub, rt(git), [TID])) == []
    assert hub.list_open_issues() == []
    # the second one contains the fix too: now it is due
    flaky.record_flake(engine, TID, pr=None, head="new3", run_url="", source="base", now=NOW, excerpt="E   assert 1 == 2")
    git.pairs.add((FIX, "new3"))
    assert run(flaky_tickets.open_due(engine, hub, rt(git), [TID])) == [TID]


def test_the_merged_fix_closes_the_duplicate_ticket(engine, hub):
    add_flakes(engine)
    a = hub.add_issue(flaky.FIX_TITLE.format(TID), flaky.marker_of(TID))
    b = hub.add_issue(flaky.FIX_TITLE.format(TID), flaky.marker_of(TID))
    other = hub.add_issue("something else", "")
    flaky.set_fix_ticket(engine, TID, b.number)
    ids = flaky.mark_fixed(engine, b.number, FIX)
    assert run(flaky_tickets.close_duplicates(engine, hub, b.number, ids, FIX)) == [a.number]
    assert {i.number for i in hub.list_open_issues()} == {b.number, other.number}
    assert any(f"#{b.number}" in c for c in hub.comment_bodies(a.number))


def test_the_more_flakes_comment_lists_only_the_latest_three_occurrences(engine, hub):
    add_flakes(engine, n=5)
    existing = hub.add_issue(flaky.FIX_TITLE.format(TID), "body\n" + flaky.marker_of(TID))
    run(flaky_tickets.open_due(engine, hub, rt(None), [TID]))
    comment = next(c for c in hub.comment_bodies(existing.number) if "More flakes" in c)
    assert "latest 3 of 5" in comment
    assert sum(1 for line in comment.splitlines() if line.startswith("- ")) == 3
