"""The facts the board manager's brief carries (#473, docs/manager.md): a running step's output and result, what it waits
for, the machine, the run's PR and CI, the branch; the detector's wait rule; `rebase_onto_base` and `wait`.
Fake run files, a fake GitHub, a fake process list and load: no sleep, no real clock."""

from __future__ import annotations

import asyncio
import os
from datetime import timedelta
from types import SimpleNamespace

import pytest
from api_helpers import step
from manager_helpers import Spy, stub_ports
from test_manager_agent import go
from test_manager_detect import NOW, _ctx, ago, history, issue, run, turn_on  # noqa: F401
from test_manager_detect import ctx, rt  # noqa: F401  (fixtures)

from mifal.db import ManagerProblemRow
from mifal.github.fake import FakeGitHub
from mifal.runtime import progress
from mifal.runtime.baseline import BASELINE_TICKET
from mifal.runtime.manager import agent, detect, facts
from mifal.runtime.paths import RESULT_JSON
from mifal.runtime.ports import GitError, GhCheck, Ports
from mifal.schemas import CheckRunResult


class FakeGit:
    """The read-only part of the Git port the brief uses."""

    def __init__(self, commits=(), conflicts=(), merge_base="abc1234567") -> None:
        self.commits, self.conflicts, self._mb = list(commits), list(conflicts), merge_base

    def commits_ahead(self, base, head, cwd=None):
        return list(self.commits)

    def merge_base(self, a, b, cwd=None):
        return self._mb

    def merge_conflicts(self, a, b, cwd=None):
        return list(self.conflicts)


@pytest.fixture(autouse=True)
def machine(monkeypatch):
    monkeypatch.setattr(facts, "ps", lambda: [])
    monkeypatch.setattr(facts, "loadavg", lambda: (2.5, 8))


def running_tests(c, rt, number=7, *, started=80):
    """Ticket `number` with a Run tests step that has run for `started` minutes, and a 6-minute history of it."""
    issue(c, number)
    history(c, "n3", "Run tests", 6)
    run(c, number, 1, "running", steps=[step(1, "n3", "Run tests", "check", status="running", started_at=ago(started),
                                             check_kind="test")])
    record = rt.index.latest_for_issue(number)
    return record, rt.paths.step_dir(record.ticket, record.seq, record.steps[0].id)


def finish_tests(step_dir, *, failed=("tests/a.py::t1", "tests/a.py::t2"), age_min=0):
    step_dir.mkdir(parents=True, exist_ok=True)
    path = step_dir / RESULT_JSON
    path.write_text(CheckRunResult(
        status="fail" if failed else "pass", summary="s", exit_code=1, duration_ms=1_200_000, failed_tests=list(failed),
    ).model_dump_json())
    # The mtime comes from the fake clock NOW, not the real one: a real mtime drifts from NOW as the suite runs on.
    t = (NOW - timedelta(minutes=age_min)).timestamp()
    os.utime(path, (t, t))


def problem(kind="stuck_step", ticket=7) -> ManagerProblemRow:
    return ManagerProblemRow(key="k", kind=kind, ticket=ticket, summary="s", first_seen="2026-12-07T17:00:00+00:00")


def brief(rt, row=None, github=None, git=None) -> str:
    rt.ports = Ports(github=github, git=git, agents=Spy(), checks=None, fake=True)  # type: ignore[arg-type]
    return agent.build_brief(rt, row or problem())


# ---- a running step: result.json, output, process --------------------------------------------------


def test_a_running_step_with_a_result_shows_finished_with_n_failures_and_the_failed_ids(ctx, rt):
    record, d = running_tests(ctx, rt)
    finish_tests(d)
    (d / "stdout.log").write_text("collected 2314 items\n.F.F\n")
    text = brief(rt)
    assert "finished at" in text and "with status fail (2 failures) in 20 min" in text
    assert "tests/a.py::t1" in text and "tests/a.py::t2" in text
    assert "collected 2314 items" in text  # the end of stdout.log, though the step has no `files` yet
    assert "[stderr.log] does not exist yet" in text


def test_no_result_yet_and_empty_logs_are_said_plainly(ctx, rt):
    _, d = running_tests(ctx, rt)
    d.mkdir(parents=True, exist_ok=True)
    (d / "stdout.log").write_text("")
    text = brief(rt)
    assert "No result.json yet" in text and "the step printed nothing so far" in text


def test_the_last_progress_is_shown(ctx, rt):
    _, d = running_tests(ctx, rt)
    d.mkdir(parents=True, exist_ok=True)
    (d / progress.PROGRESS_FILE).write_text('{"phase": "server tests", "total": 100, "done": 40, "failed": 1}')
    assert "Last progress: 40 done, 1 failed of 100; phase server tests" in brief(rt)


def test_a_process_of_the_step_is_listed_with_pid_time_and_cpu(ctx, rt, monkeypatch):
    record, d = running_tests(ctx, rt)
    wt = str(rt.paths.worktree(record.ticket))
    monkeypatch.setattr(facts, "ps", lambda: [
        (4242, "01:20:11", 97.0, f"/usr/bin/python -m pytest {wt}/tests -q"), (1, "5-00:00", 0.0, "/sbin/launchd")])
    text = brief(rt)
    assert "pid 4242, running 01:20:11, CPU 97%" in text and "launchd" not in text


def test_no_process_names_the_step_and_the_test_processes_are_counted(ctx, rt, monkeypatch):
    running_tests(ctx, rt)
    monkeypatch.setattr(facts, "ps", lambda: [(9, "10:00", 5.0, "python -m pytest -q"), (10, "00:01", 0.0, "vim")])
    assert "No process names this step's worktree or directory. 1 test process(es)" in brief(rt)


# ---- what the step waits for ---------------------------------------------------------------------


def test_a_step_with_its_result_waits_for_the_baseline_and_says_so(ctx, rt):
    record, d = running_tests(ctx, rt)
    finish_tests(d)
    progress.begin(rt.project.root, BASELINE_TICKET, 0, "abcdef123456", None)
    try:
        text = brief(rt)
    finally:
        progress.finish(rt.project.root, BASELINE_TICKET, 0, "abcdef123456")
    assert "waiting for the baseline of the base branch (abcdef123456)" in text and "the wait is progressing" in text
    assert "baseline of abcdef123456: running" in text  # the machine part lists the baseline test run


def test_a_step_that_declares_its_wait_is_read_from_waiting_on(ctx, rt):
    from mifal.schemas import WaitingOn

    record, _ = running_tests(ctx, rt)
    step = record.steps[0]
    step.waiting_on = WaitingOn(kind="baseline", sha="abcdef123456", since=ago(3), done=412, total=1180, failed=3)
    wait = facts.step_wait(rt, record, step, NOW)
    assert wait is not None and wait.kind == "baseline" and wait.sha == "abcdef123456"
    assert "baseline 412 done, 3 failed of 1180" in wait.text() and "progressing" in wait.text()
    step.waiting_on = WaitingOn(kind="baseline", sha="abcdef123456", since=ago(3), ahead=2)
    assert "the baseline itself waits for a slot (2 ahead)" in facts.step_wait(rt, record, step, NOW).text()


def test_a_ci_step_that_waits_for_main_is_progressing_until_its_limit_and_then_stalled(ctx, rt):
    from mifal.schemas import WaitingOn

    record, _ = running_tests(ctx, rt)
    step = record.steps[0]
    step.waiting_on = WaitingOn(kind="main", sha="7aec988", since=ago(90))
    wait = facts.step_wait(rt, record, step, NOW)
    assert wait is not None and wait.kind == "main" and wait.moving and not wait.over_limit
    assert "waiting for the base branch to lose a failure it has too (7aec988)" in wait.text()
    step.waiting_on = WaitingOn(kind="main", sha="7aec988", since=ago(130))  # 2 h and 5 min of grace
    wait = facts.step_wait(rt, record, step, NOW)
    assert not wait.moving and wait.over_limit


def test_a_step_in_the_slot_queue_says_how_many_are_ahead(ctx, rt):
    record, _ = running_tests(ctx, rt)
    t = progress.begin(rt.project.root, record.ticket, record.seq, record.steps[0].id, None, waiting=True)
    t.on_queue(2)
    try:
        text = brief(rt)
    finally:
        progress.finish(rt.project.root, record.ticket, record.seq, record.steps[0].id)
    assert "waiting for a check slot, 2 check(s) ahead in the queue" in text


def test_a_step_that_waits_for_nothing_says_so(ctx, rt):
    running_tests(ctx, rt)
    assert "not waiting for a baseline or a check slot" in brief(rt)


def test_the_machine_part_has_load_slots_active_runs_and_test_runs(ctx, rt):
    running_tests(ctx, rt)
    text = brief(rt)
    assert "load average 2.5 on 8 CPUs; check slot limit" in text
    assert "- #7 run 1 running, at Run tests" in text and "Active runs: 1." in text


def test_the_usual_duration_is_one_number_the_detectors_too(ctx, rt):
    record, _ = running_tests(ctx, rt)
    text = brief(rt)
    assert "Usual duration of Run tests: 6 min (median of this step's last 5" in text
    [p] = detect.detect_stuck_steps(_ctx(ctx, rt))
    assert "(usually 6 min)" in p.summary


# ---- the PR and its CI ---------------------------------------------------------------------------


def with_pr(ctx, rt, *, conflict=False, checks=()):
    gh = FakeGitHub()
    pr = gh.create_pr("mifal/issue-7", "main", "t", "b")
    if conflict:
        with gh._mutate() as s:  # noqa: SLF001
            s.conflicts.append(pr.number)
    gh.set_checks(pr.head_sha, list(checks))
    return gh, pr


def test_a_run_with_a_pr_shows_mergeability_and_zero_check_runs(ctx, rt):
    gh, pr = with_pr(ctx, rt, conflict=True)
    issue(ctx, 7)
    run(ctx, 7, 1, "failed", finished=ago(5), error="ci", pr=pr.number)
    text = brief(rt, problem("run_failed"), github=gh)
    assert "mergeable False, mergeStateStatus dirty" in text and "GitHub starts no CI on a conflicting PR" in text
    assert "0 check run(s) on the head" in text and "(none started)" in text
    assert "GitHub answered one call in" in text


def test_the_checks_on_the_head_are_counted_by_state(ctx, rt):
    gh, pr = with_pr(ctx, rt, checks=[GhCheck(name="a", state="success"), GhCheck(name="b", state="pending")])
    issue(ctx, 7)
    run(ctx, 7, 1, "failed", finished=ago(5), error="ci", pr=pr.number)
    assert "2 check run(s) on the head" in brief(rt, problem("run_failed"), github=gh) and "1 success, 1 pending" in brief(
        rt, problem("run_failed"), github=gh)


def test_a_run_without_a_pr_has_no_ci_part(ctx, rt):
    running_tests(ctx, rt)
    assert "The run's PR" not in brief(rt, github=FakeGitHub())


def test_a_github_that_fails_the_probe_is_reported_not_raised(ctx, rt):
    gh = FakeGitHub()
    issue(ctx, 7)
    run(ctx, 7, 1, "failed", finished=ago(5), error="ci", pr=99)  # no such PR on the fake
    assert "GitHub probe failed now" in brief(rt, problem("run_failed"), github=gh)


# ---- the branch ----------------------------------------------------------------------------------


def with_branch(ctx, rt, commits, conflicts=()):
    issue(ctx, 7)
    run(ctx, 7, 1, "failed", finished=ago(5), error="ci")
    record = rt.index.latest_for_issue(7)
    record.branch = "mifal/issue-7"
    from mifal.runtime.runindex import save_record

    save_record(rt.paths, record)
    rt.index.upsert(record)
    return FakeGit(commits, conflicts)


def test_commits_named_for_another_ticket_are_flagged_with_the_conflicting_files(ctx, rt):
    git = with_branch(ctx, rt, [("c3333333", "mifal(#7): Coder (step 03)"), ("b2222222", "mifal(#454): Coder (step 05)"),
                                ("a1111111", "mifal(#454): Coder (step 03)")], conflicts=["docs/ci.md"])
    text = brief(rt, problem("run_failed"), git=git)
    assert "3 commit(s) ahead" in text
    assert "NAMED FOR #454, another ticket" in text and text.count("NAMED FOR #454") == 2
    assert "[own; on base: unknown]" in text and "carried, leading; on base: unknown]" in text
    assert "Suspect a stale stack" in text and "conflicts in: docs/ci.md" in text


class SplitGit(FakeGit):
    """Commits oldest first: carried #873, own, carried #873 (newest first in the list)."""

    def __init__(self, files=None, **kw):
        super().__init__(**kw)
        self.files = files or {}

    def is_on_base(self, base, sha, cwd=None):
        return sha.startswith("a")

    def show_file(self, ref, path, cwd=None):
        return self.files.get(path)


STRANDED = [("d4444444", "mifal(#873): Coder (step 05)"), ("c3333333", "mifal(#7): Coder (step 03)"),
            ("a1111111", "mifal(#873): Coder (step 03)")]


def test_the_brief_lists_the_commits_in_order_with_leading_and_on_base(ctx, rt):
    with_branch(ctx, rt, STRANDED)
    text = brief(rt, problem("run_failed"), git=SplitGit(commits=STRANDED))
    a, c, d = (text.index(x) for x in ("a111111 ", "c333333 ", "d444444 "))
    assert a < c < d
    assert "carried, leading; on base: yes]" in text and "[own; on base: no]" in text and "carried, NOT leading; on base: no]" in text
    assert "drops only the 1 leading carried commit(s)" in text and "d444444" in text.split("drops only")[1]


def test_the_brief_holds_an_excerpt_of_a_file_the_failure_names(ctx, rt):
    git = with_branch(ctx, rt, STRANDED)
    git = SplitGit(commits=STRANDED, files={"web/src/hooks.ts": "export const a = 1\nexport const a = 2\n"})
    record = rt.index.latest_for_issue(7)
    lines = facts.file_excerpt_lines(git, "origin/mifal/issue-7", ["error web/src/hooks.ts:2 duplicate", "gone/x.py missing"])
    text = "\n".join(lines)
    assert "[file web/src/hooks.ts at origin/mifal/issue-7" in text and "2: export const a = 2" in text
    assert "gone/x.py" not in text and record is not None


def test_a_clean_branch_has_no_flag(ctx, rt):
    git = with_branch(ctx, rt, [("c3333333", "mifal(#7): Coder (step 03)")])
    text = brief(rt, problem("run_failed"), git=git)
    assert "NAMED FOR" not in text and "Suspect a stale stack" not in text and "it merges cleanly" in text


def test_a_blocker_that_merged_is_reported(ctx, rt):
    git = with_branch(ctx, rt, [])
    issue(ctx, 5, state="closed")
    record = rt.index.latest_for_issue(7)
    record.stack_on = 5
    from mifal.runtime.runindex import save_record

    save_record(rt.paths, record)
    rt.index.upsert(record)
    text = brief(rt, problem("run_failed"), git=git)
    assert "merged or closed since: #5" in text and "still stacked on #5, which has merged" in text


def test_a_failing_part_is_left_out_and_the_rest_stays(ctx, rt):
    class Broken(FakeGit):
        def commits_ahead(self, *a, **k):
            raise RuntimeError("boom")

    with_branch(ctx, rt, [])
    text = brief(rt, problem("run_failed"), git=Broken())
    assert "# Problem: run_failed" in text and "The branch mifal/issue-7" not in text


def test_a_git_error_is_shown_as_unreadable(ctx, rt):
    class Err(FakeGit):
        def commits_ahead(self, *a, **k):
            raise GitError("bad ref")

    with_branch(ctx, rt, [])
    assert "could not read it: bad ref" in brief(rt, problem("run_failed"), git=Err())


# ---- the detector --------------------------------------------------------------------------------


def stuck_with_wait(ctx, rt, *, baseline_age_min=0.0, result_age_min=0):
    record, d = running_tests(ctx, rt, started=100)
    finish_tests(d, age_min=result_age_min)
    t = progress.begin(rt.project.root, BASELINE_TICKET, 0, "abcdef123456", None)
    t.on_progress({"done": 10, "failed": 0, "total": 100, "phase": "p", "current": None, "failures": [], "updated_at": None})
    t.data["last_move_at"] = ago(baseline_age_min)
    return record


def test_a_waiting_step_that_is_progressing_is_not_stuck(ctx, rt):
    stuck_with_wait(ctx, rt)
    assert len(detect.detect_stuck_steps(_ctx(ctx, rt))) == 1  # without a wait reader it is judged on time alone
    c = _ctx(ctx, rt)
    c.wait_of = lambda record, st: facts.step_wait(rt, record, st, c.now)
    try:
        assert detect.detect_stuck_steps(c) == []
    finally:
        progress.finish(rt.project.root, BASELINE_TICKET, 0, "abcdef123456")


def test_a_baseline_that_stopped_moving_is_flagged_with_the_wait(ctx, rt):
    stuck_with_wait(ctx, rt, baseline_age_min=30)
    c = _ctx(ctx, rt)
    c.wait_of = lambda record, st: facts.step_wait(rt, record, st, c.now)
    try:
        [p] = detect.detect_stuck_steps(c)
    finally:
        progress.finish(rt.project.root, BASELINE_TICKET, 0, "abcdef123456")
    assert "waiting for the baseline" in p.summary and "stalled" in p.summary
    assert p.detail["waiting"]["kind"] == "baseline" and p.detail["waiting"]["moving"] is False


def test_a_wait_past_its_limit_is_flagged_even_when_it_moves(ctx, rt):
    stuck_with_wait(ctx, rt, result_age_min=90)
    c = _ctx(ctx, rt)
    c.wait_of = lambda record, st: facts.step_wait(rt, record, st, c.now)
    try:
        [p] = detect.detect_stuck_steps(c)
    finally:
        progress.finish(rt.project.root, BASELINE_TICKET, 0, "abcdef123456")
    assert p.detail["waiting"]["over_limit"] is True


def test_the_sweep_wires_the_wait_reader(ctx, rt):
    from mifal.runtime.manager.sweep import sweep_once

    turn_on(ctx)
    stuck_with_wait(ctx, rt)
    try:
        sweep_once(rt)
    finally:
        progress.finish(rt.project.root, BASELINE_TICKET, 0, "abcdef123456")
    from test_manager_detect import problems

    assert problems(ctx, "stuck_step") == []


# ---- `wait` ---------------------------------------------------------------------------------------


def test_wait_changes_nothing_and_holds_the_problem_until_its_recheck_time(ctx, rt):
    from mifal.runtime.manager import actions, apply, store
    from test_manager_agent import events, waiting

    c = SimpleNamespace(id="test", engine=ctx.engine, project=ctx.project, runtime=rt, bus=ctx.bus)
    key = waiting(c, key="kw", kind="stuck_step", ticket=7, options=[
        {"action": "wait", "params": {"minutes": 30, "for": "the baseline"}, "label": "Wait", "why": "x"},
        {"action": "cancel_run", "params": {}, "label": "Cancel", "why": "x"}])
    msg = go(apply.apply_option(c, key, 0))
    assert "Waiting for the baseline" in msg and "30 min" in msg
    assert events(ctx.engine, "owner_choice", key)[-1] is not None
    now = rt.manager_clock()
    assert not agent._settled(rt, key, now + timedelta(minutes=29))  # noqa: SLF001
    assert agent._settled(rt, key, now + timedelta(minutes=31))  # noqa: SLF001
    assert actions.ACTIONS["wait"].undo is None
    assert store.get_problem(ctx.engine, key).state == "handling"


def test_wait_and_rebase_default_to_suggest():
    from mifal.runtime.manager import levels

    assert levels.default_level("wait") == "suggest" and levels.default_level("rebase_onto_base") == "suggest"
