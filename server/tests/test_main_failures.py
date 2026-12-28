"""What CI said about main's last commits (#1507, docs/ci.md, "A failure main has too"): the store the CI step compares with.
Fake GitHub, a scratch database."""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlmodel import SQLModel

from mifal import base_health, db, main_failures
from mifal.github.fake import FakeGitHub
from mifal.runtime.ports import GhCheck, GitHubError

LINE = "Error: /dashboard | 768 | light | overlap: the bars overlap by 11 px"
ID = "/dashboard | 768 | light | overlap"
FLAKE_TEST = "tests/test_hunt.py::test_red_on_purpose"
JUNIT = ('<testsuites><testsuite><testcase classname="tests.test_hunt" name="test_red_on_purpose">'
         '<failure message="boom">E   boom</failure></testcase></testsuite></testsuites>')


def url(run: int) -> str:
    return f"https://github.com/acme/widgets/actions/runs/{run}/job/1"


@pytest.fixture()
def engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'm.db'}")
    SQLModel.metadata.create_all(eng, tables=db.REPO_TABLES)
    return eng


def red(hub: FakeGitHub, sha: str, run: int, log: str = LINE) -> None:
    hub.set_checks(sha, [GhCheck(name="phone-audit-run (webkit 2)", state="failure", url=url(run))])
    hub.set_run_log(run, log)


def test_a_finished_red_commit_is_stored_with_the_failure_of_the_real_case(engine):
    hub = FakeGitHub()
    red(hub, "7aec9887", 11)
    assert main_failures.note(hub, engine, "main", "7aec9887")
    (row,) = main_failures.entries(engine, "main")
    assert row["sha"] == "7aec9887" and row["now"] == [ID] and row["had"] == [ID]


def test_a_commit_whose_checks_still_run_is_not_stored(engine):
    hub = FakeGitHub()
    hub.set_checks("a1", [GhCheck(name="test", state="pending", url=url(1))])
    assert not main_failures.note(hub, engine, "main", "a1")
    assert main_failures.entries(engine, "main") == []


def test_an_unchanged_commit_reads_nothing_and_red_then_green_keeps_what_it_had(engine):
    hub = FakeGitHub()
    red(hub, "a1", 11)
    main_failures.note(hub, engine, "main", "a1")
    hub.set_run_log(11, "")  # a read now would find nothing: an unchanged commit is not read again
    assert main_failures.note(hub, engine, "main", "a1")
    assert main_failures.entries(engine, "main")[0]["now"] == [ID]
    hub.set_checks("a1", [GhCheck(name="phone-audit-run (webkit 2)", state="success", url=url(11), completed_at="2026-12-26T10:00:00Z")])
    main_failures.note(hub, engine, "main", "a1")  # the re-run was green
    (row,) = main_failures.entries(engine, "main")
    assert row["now"] == [] and row["had"] == [ID]


def test_five_commits_are_kept_newest_first_and_a_commit_older_than_that_with_an_audit_stays(engine):
    hub = FakeGitHub()
    shas = [f"c{i}" for i in range(8)]  # c0 is the newest
    for i, sha in enumerate(shas):
        hub.set_checks(sha, [GhCheck(name="test", state="success", url=url(100 + i))])
    # the nightly audit ran on c6 only (a `schedule` run), and found the overlap
    hub.set_checks("c6", [
        GhCheck(name="test", state="success", url=url(106)),
        GhCheck(name=main_failures.mm.PHONE_AUDIT_CHECK, state="failure", url=url(200)),
    ])
    hub.set_run_log(200, LINE)
    hub.set_run_event(200, "schedule")
    main_failures.refresh(hub, engine, "main", shas[3:])  # what was seen while c6 was recent
    main_failures.refresh(hub, engine, "main", shas)  # three commits later
    rows = main_failures.entries(engine, "main")
    assert [r["sha"] for r in rows] == ["c0", "c1", "c2", "c3", "c4", "c6"]
    assert rows[-1]["audited"] and rows[-1]["now"] == [ID]


def test_a_browser_finding_of_a_nightly_run_counts_and_a_test_of_the_flake_hunt_does_not(engine):
    hub = FakeGitHub()
    hub.set_checks("d1", [
        GhCheck(name="test", state="success", url=url(1)),
        GhCheck(name="phone-audit-run (webkit 2)", state="failure", url=url(2)),
        GhCheck(name="hunt", state="failure", url=url(3)),
    ])
    hub.set_run_log(2, LINE)
    hub.set_run_event(2, "schedule")
    hub.set_run_report(3, "server-junit", JUNIT)
    hub.set_run_event(3, "workflow_dispatch")
    main_failures.note(hub, engine, "main", "d1")
    (row,) = main_failures.entries(engine, "main")
    assert row["now"] == [ID]
    assert not any(FLAKE_TEST in i or "test_red_on_purpose" in i for i in row["had"])


def test_a_github_error_stores_nothing_and_does_not_raise(engine):
    class Broken(FakeGitHub):
        def list_checks(self, sha):  # type: ignore[override]
            raise GitHubError("GitHub returned HTTP 502")

    assert not main_failures.note(Broken(), engine, "main", "e1")
    assert main_failures.entries(engine, "main") == []


def test_the_merge_manager_stores_the_failure_before_it_re_runs_the_failed_jobs(engine):
    hub = FakeGitHub()
    with hub._mutate() as s:
        s.trees["f1"] = dict(next(iter(s.trees.values()), {}))
        s.refs["main"] = "f1"
    red(hub, "f1", 11)
    from mifal.schemas import MergeRules

    base_health.evaluate(hub, engine, MergeRules())
    assert hub.state.reruns == [11]  # the failed jobs were re-run ...
    (row,) = main_failures.entries(engine, "main")
    assert row["sha"] == "f1" and row["had"] == [ID]  # ... and what failed was kept first


def test_a_red_nightly_run_alone_does_not_pause_merging_but_its_finding_is_kept(engine):
    hub = FakeGitHub()
    with hub._mutate() as s:
        s.trees["g1"] = dict(next(iter(s.trees.values()), {}))
        s.refs["main"] = "g1"
    hub.set_checks("g1", [
        GhCheck(name="test", state="success", url=url(1)),
        GhCheck(name="phone-audit-run (webkit 2)", state="failure", url=url(2)),
    ])
    hub.set_run_log(2, LINE)
    hub.set_run_event(2, "schedule")
    from mifal.schemas import MergeRules

    health = base_health.evaluate(hub, engine, MergeRules())
    assert health.state == "green" and not health.paused
    assert main_failures.entries(engine, "main")[0]["now"] == [ID]


def test_a_nightly_audit_that_finishes_on_a_stored_commit_after_main_moved_is_read(engine):
    hub = FakeGitHub()
    for i, sha in enumerate(["n1", "n0"]):  # n0 is the newest
        hub.set_checks(sha, [GhCheck(name="test", state="success", url=url(300 + i))])
    main_failures.refresh(hub, engine, "main", ["n0", "n1"])
    assert [e["now"] for e in main_failures.entries(engine, "main")] == [[], []]
    hub.set_checks("n1", [
        GhCheck(name="test", state="success", url=url(301)),
        GhCheck(name=main_failures.mm.PHONE_AUDIT_CHECK, state="failure", url=url(310)),
    ])
    hub.set_run_log(310, LINE)
    hub.set_run_event(310, "schedule")
    main_failures.refresh(hub, engine, "main", ["n0", "n1"])  # n1 is no longer main's newest
    old = next(e for e in main_failures.entries(engine, "main") if e["sha"] == "n1")
    assert old["now"] == [ID] and old["audited"]
