"""Fact checks (#1216, docs/challenger.md): the runner in a throwaway worktree, its environment, its clean-up, the
triggers and the toggle. A real git repo with a bare local `origin`; `now` is passed in everywhere; the timeout test
bounds the wait with the kill, it never asserts on elapsed time."""

from __future__ import annotations

import contextlib
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from engine_stubs import make_repo, sh
from sqlmodel import Session, select

from mifal import challenges as ch
from mifal import fact_check_sandbox as sbx
from mifal import fact_checks as fc
from mifal import features
from mifal.runtime import leftovers
from mifal.config import Project
from mifal.db import ChallengeEventRow, FactCheckRow, create_tables, make_engine
from mifal.home import Home, home_dir
from mifal.runtime.paths import RuntimePaths
from mifal.vcs.git import GitCli

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)


def at(days: float = 0) -> datetime:
    return NOW + timedelta(days=days)


@pytest.fixture(autouse=True)
def isolation(monkeypatch):
    """Where this system has no sandbox these tests run the scripts as they are: the isolation has its own tests
    (test_fact_check_sandbox.py)."""
    from mifal import fact_check_sandbox as sbx

    if not sbx.check().ok:
        monkeypatch.setattr(sbx, "check", lambda **_k: sbx.Status(True, "fake", "", None, sbx.Isolation("fake", "")))
        monkeypatch.setattr(sbx, "wrap", lambda _iso, argv, *_a, **_k: list(argv))


@pytest.fixture
def engine(tmp_path):
    e = make_engine(tmp_path / "repo.db")
    create_tables(e)
    yield e
    e.dispose()


@pytest.fixture
def home() -> Home:
    h = Home(home_dir())
    features.set_feature(h, ch.TOGGLE, "on", by="test")
    return h


@pytest.fixture
def repo(tmp_path) -> Path:
    root = tmp_path / "work" / "repo"
    make_repo(root)
    (root / "fact.txt").write_text("alpha\n")
    sh("git", "add", "-A", cwd=root)
    sh("git", "commit", "-m", "fact", cwd=root)
    sh("git", "push", "origin", "main", cwd=root)
    return root


@pytest.fixture
def git(repo) -> GitCli:
    return GitCli(repo)


@pytest.fixture
def paths(project: Project) -> RuntimePaths:
    return RuntimePaths(project)


def make(engine, script="true", **kw) -> int:
    return fc.create(engine, NOW, subject_kind="note", subject="repos/a/b/n", script=script, **{"author": "owner", **kw}).id or 0


def run(engine, git, paths, home, cid, now=NOW, **kw) -> FactCheckRow:
    return fc.run_check(engine, git, paths, "main", cid, now, home=home, **kw)


def worktrees(repo: Path) -> list[str]:
    return [ln for ln in sh("git", "worktree", "list", cwd=repo).splitlines() if ln]


def test_a_check_that_holds(engine, git, paths, home, repo):
    cid = make(engine, "grep -q alpha fact.txt && echo ok", expect_contains="ok")
    row = run(engine, git, paths, home, cid)
    assert row.last_result == "holds" and "ok" in row.last_output and row.last_at == NOW.isoformat()
    assert [r.result for r in fc.history(engine, cid)] == ["holds"]
    assert len(worktrees(repo)) == 1 and not list((paths.root / "fact-checks").iterdir())


def test_a_check_flips_after_a_fixture_commit_and_raises_one_event(engine, git, paths, home, repo, monkeypatch):
    with Session(engine) as s:
        from mifal.db import ChallengeRow

        s.add(ChallengeRow(target="brain", kind="B1", subject="x", title="?"))
        s.commit()
        challenge_id = s.exec(select(ChallengeRow.id)).one()
    seen: list[int] = []
    monkeypatch.setattr(fc, "on_flip", [lambda r: seen.append(r.id or 0)])  # this test's own list: no other hook, no clear()
    cid = fc.create(engine, NOW, subject_kind="challenge", subject=str(challenge_id), script="grep -q alpha fact.txt", author="owner").id or 0

    def verdict(day: int) -> str:
        row = run(engine, git, paths, home, cid, at(day))
        last = fc.history(engine, cid)[0]  # a failure shows the script's output, the copy error and the commit it ran on
        return f"{row.last_result}: {row.last_output} (exit {last.exit_code}, commit {last.commit[:9]})"

    assert verdict(0).startswith("holds"), "first run"
    assert verdict(1).startswith("holds"), "second run"
    assert seen == []
    (repo / "fact.txt").write_text("beta\n")
    sh("git", "commit", "-am", "change", cwd=repo)
    sh("git", "push", "origin", "main", cwd=repo)
    assert verdict(2).startswith("flipped"), "after the fixture commit"
    assert verdict(3).startswith("flipped"), "no second flip"
    assert seen == [cid]
    with Session(engine) as s:
        events = s.exec(select(ChallengeEventRow).where(ChallengeEventRow.kind == "fact_check_flipped")).all()
    assert len(events) == 1 and events[0].who == "rule" and events[0].challenge_id == challenge_id
    assert [r.result for r in fc.history(engine, cid)] == ["flipped", "flipped", "holds", "holds"]


def test_the_expected_exit_code_and_text(engine, git, paths, home):
    assert run(engine, git, paths, home, make(engine, "exit 3", expect_exit=3)).last_result == "holds"
    assert run(engine, git, paths, home, make(engine, "exit 3")).last_result == "flipped"
    assert run(engine, git, paths, home, make(engine, "echo hi", expect_contains="nope")).last_result == "flipped"


def test_a_check_that_errors(engine, git, paths, home, repo):
    row = fc.run_check(engine, git, paths, "no-such-branch", make(engine), NOW, home=home)
    assert row.last_result == "error" and "origin/no-such-branch" in row.last_output
    assert run(engine, git, paths, home, make(engine, "definitely-not-a-command-xyz")).last_result == "error"
    assert run(engine, git, paths, home, make(engine, "kill -9 $$")).last_result == "error"
    assert len(worktrees(repo)) == 1


def test_runaway_output_is_capped_and_reported_as_an_error(engine, git, paths, home, repo):
    row = run(engine, git, paths, home, make(engine, "yes"), timeout_override_s=20.0)
    assert row.last_result == "error" and len(row.last_output) <= fc.OUTPUT_TAIL
    assert not list((paths.root / "fact-checks").iterdir())


def pid_in(output: str) -> int:
    """A script cannot write outside its copy (#1265): it prints the pid and the test reads it from the output."""
    return int(re.search(r"PID=(\d+)", output).group(1))


def test_a_check_that_times_out_and_leaves_nothing_running(engine, git, paths, home, repo):
    cid = make(engine, "sleep 30 & echo PID=$!; sleep 30")
    row = run(engine, git, paths, home, cid, timeout_override_s=1.0)
    assert row.last_result == "timeout"
    assert_gone(pid_in(row.last_output))
    assert len(worktrees(repo)) == 1 and not list((paths.root / "fact-checks").iterdir())


def assert_gone(pid: int) -> None:
    iso = sbx.detect()
    if iso is not None and iso.kind == "bwrap":
        return  # the script has its own pid namespace: the number means nothing here, and the namespace ends with the check
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.05)
    pytest.fail(f"process {pid} is still running")


def test_a_background_child_does_not_outlive_a_finished_check(engine, git, paths, home):
    row = run(engine, git, paths, home, make(engine, "sleep 60 & echo PID=$!"))
    assert row.last_result == "holds"
    assert_gone(pid_in(row.last_output))


def test_the_environment_has_no_token_and_nothing_from_env_allow(engine, git, paths, home, monkeypatch):
    for name in ("GH_TOKEN", "GITHUB_TOKEN", "ANTHROPIC_API_KEY", "MIFAL_ALLOWED_THING"):
        monkeypatch.setenv(name, "secret-value")
    row = run(engine, git, paths, home, make(engine, "env; echo HOME=$HOME"))
    for name in ("GH_TOKEN", "GITHUB_TOKEN", "ANTHROPIC_API_KEY", "MIFAL_ALLOWED_THING", "secret-value"):
        assert name not in row.last_output
    assert "CI=1" in row.last_output


def test_minimal_env_is_built_from_scratch(monkeypatch, tmp_path):
    monkeypatch.setenv("GH_TOKEN", "x")
    env = fc.minimal_env(tmp_path)
    assert set(env) == {"PATH", "LANG", "HOME", "TMPDIR", "XDG_CACHE_HOME", "CI"} and env["HOME"] == str(tmp_path)


def test_one_check_at_a_time(engine, git, paths, home):
    cid = make(engine)
    assert fc._LOCK.acquire(blocking=False)
    try:
        with pytest.raises(ch.ChallengeError) as e:
            run(engine, git, paths, home, cid, wait=False)
    finally:
        fc._LOCK.release()
    assert e.value.status == 409 and "next:" in e.value.message
    assert run(engine, git, paths, home, cid, wait=False).last_result == "holds"


@pytest.mark.parametrize("kw", [{"timeout_s": 61}, {"timeout_s": 0}, {"script": " "}, {"files": ["../x"]}, {"files": ["/etc/x"]}])
def test_create_validates(engine, kw):
    with pytest.raises(ch.ChallengeError) as e:
        fc.create(engine, NOW, **{"subject_kind": "note", "subject": "n", "script": "true", **kw})
    assert e.value.status == 422 and e.value.message.startswith("error: ") and "next:" in e.value.message


def test_a_merge_marks_only_the_check_naming_a_changed_file_and_run_due_runs_it(engine, git, paths, home):
    a = make(engine, files=["server/src/x.py"])
    b = make(engine, files=["docs"])
    c = make(engine, files=["other.py"])
    for cid in (a, b, c):
        run(engine, git, paths, home, cid)
    assert fc.mark_files_changed(engine, ["server/src/x.py", "docs/a/b.md"], at(1), home=home) == [a, b]
    assert fc.run_due(engine, git, paths, "main", at(1), home=home) == [a, b]
    assert fc.get(engine, a).due_at is None and fc.run_due(engine, git, paths, "main", at(1), home=home) == []


def test_weekly_runs_only_the_checks_that_are_a_week_old(engine, git, paths, home):
    old, new = make(engine), make(engine)
    run(engine, git, paths, home, old, at(0))
    run(engine, git, paths, home, new, at(5))
    assert fc.run_due(engine, git, paths, "main", at(6.5), home=home) == []
    assert fc.run_due(engine, git, paths, "main", at(7), home=home) == [old]
    never = make(engine)
    assert fc.run_due(engine, git, paths, "main", at(7), home=home) == [never]


def test_with_the_toggle_off_nothing_runs_and_nothing_is_written(engine, git, paths, repo):
    cid = make(engine)
    off = Home(home_dir())
    features.set_feature(off, ch.TOGGLE, "off", by="test")
    with pytest.raises(ch.ChallengerOff):
        fc.run_check(engine, git, paths, "main", cid, NOW, home=off)
    assert fc.run_due(engine, git, paths, "main", NOW, home=off) == []
    assert fc.mark_files_changed(engine, ["x"], NOW, home=off) == []
    assert fc.get(engine, cid).last_result is None and fc.history(engine, cid) == []
    assert len(worktrees(repo)) == 1


def test_a_file_the_script_writes_is_not_limited_only_its_output_is(engine, git, paths, home):
    big = "dd if=/dev/zero of=big bs=1048576 count=2 2>/dev/null && ls -l big"
    assert run(engine, git, paths, home, make(engine, big)).last_result == "holds"


def test_an_exit_code_above_128_that_is_not_expected_is_an_error_not_a_flip(engine, git, paths, home):
    assert run(engine, git, paths, home, make(engine, "exit 137")).last_result == "error"
    assert run(engine, git, paths, home, make(engine, "exit 130", expect_exit=130)).last_result == "holds"
    assert run(engine, git, paths, home, make(engine, "exit 2")).last_result == "flipped"


def test_a_flip_after_a_timeout_or_an_error_is_still_a_flip(engine, git, paths, home, repo, monkeypatch):
    seen: list[int] = []
    monkeypatch.setattr(fc, "on_flip", [lambda r: seen.append(r.id or 0)])
    cid = make(engine, "grep -q alpha fact.txt")
    assert run(engine, git, paths, home, cid).last_result == "holds"
    run(engine, git, paths, home, cid, at(1), execute=lambda *a, **k: fc.RawResult("timeout"))
    run(engine, git, paths, home, cid, at(2), execute=lambda *a, **k: fc.RawResult("error"))
    (repo / "fact.txt").write_text("beta\n")
    sh("git", "commit", "-am", "change", cwd=repo)
    sh("git", "push", "origin", "main", cwd=repo)
    row = run(engine, git, paths, home, cid, at(3))
    assert row.last_result == "flipped", f"{row.last_result}: {row.last_output}"
    assert seen == [cid]


def test_the_script_cannot_change_the_owners_repo_or_push(engine, git, paths, home, repo):
    config_before = (repo / ".git" / "config").read_text()
    script = "git branch x; git config user.name y; git remote | wc -l; git push origin HEAD:refs/heads/z; git rev-parse --git-dir"
    row = run(engine, git, paths, home, make(engine, script))
    assert row.last_result in ("holds", "flipped")
    assert "x" not in sh("git", "branch", "--list", "x", cwd=repo)
    assert (repo / ".git" / "config").read_text() == config_before
    assert sh("git", "ls-remote", "--heads", "origin", "z", cwd=repo).strip() == ""
    assert len(worktrees(repo)) == 1 and not list((paths.root / "fact-checks").iterdir())


def test_a_child_in_its_own_session_is_reaped_by_its_marker(engine, git, paths, home, tmp_path, monkeypatch):
    monkeypatch.setattr(leftovers, "list_processes", leftovers.read_processes)
    py = "import os,time;os.setsid();open('pid','w').write(str(os.getpid()));time.sleep(120)"
    script = f"/usr/bin/python3 -c \"{py}\" & while [ ! -s pid ]; do :; done; echo PID=$(cat pid)"  # `pid` is in the copy
    row = run(engine, git, paths, home, make(engine, script), timeout_override_s=20.0)
    assert row.last_result == "holds", row.last_output
    assert_gone(pid_in(row.last_output))


def test_a_merge_that_marks_the_check_while_it_runs_is_not_lost(engine, git, paths, home):
    cid = make(engine, files=["a.py"])

    def slow(git_, paths_, base, check, timeout, **kw):
        fc.mark_files_changed(engine, ["a.py"], at(1), home=home)  # the merge lands while the script runs
        return fc.RawResult("holds", 0)

    assert run(engine, git, paths, home, cid, execute=slow).due_at == at(1).isoformat()
    assert run(engine, git, paths, home, cid).due_at is None


def test_run_due_runs_a_few_per_pass_under_the_git_hold(engine, git, paths, home):
    ids = [make(engine) for _ in range(5)]
    held: list[str] = []

    @contextlib.contextmanager
    def hold():
        held.append("in")
        yield
        held.append("out")

    ran = fc.run_due(engine, git, paths, "main", NOW, home=home, hold=hold)
    assert ran == ids[:3] and held == ["in", "out"] * 3
    assert fc.run_due(engine, git, paths, "main", NOW, home=home, hold=hold) == ids[3:]


def test_the_checks_a_merge_queued_go_first(engine, git, paths, home):
    ids = [make(engine, files=["z.py"] if i == 4 else []) for i in range(5)]
    for i in ids:
        run(engine, git, paths, home, i)
    fc.mark_files_changed(engine, ["z.py"], at(8), home=home)
    assert fc.run_due(engine, git, paths, "main", at(8), home=home, limit=2) == [ids[4], ids[0]]


def test_a_script_whose_output_closes_before_it_exits_keeps_its_exit_code(engine, git, paths, home):
    """The pipe reaches EOF while the process is still alive: the group must not be killed before it exits (-9, `error`)."""
    script = "exec >&-; i=0; while [ $i -lt 20000 ]; do i=$((i+1)); done; exit 3"
    row = run(engine, git, paths, home, make(engine, script, expect_exit=3))
    assert row.last_result == "holds", f"{row.last_result}: {row.last_output}"


def test_a_script_that_closes_its_output_and_works_on_still_flips(engine, git, paths, home):
    """The wait after the output closes is the check's own deadline, not a fixed grace: the `sleep` is in the script."""
    row = run(engine, git, paths, home, make(engine, "exec >/dev/null 2>&1; sleep 3; exit 1"))
    assert row.last_result == "flipped", f"{row.last_result}: {row.last_output}"


def test_a_script_that_closes_its_output_and_outlasts_the_deadline_times_out(engine, git, paths, home):
    row = run(engine, git, paths, home, make(engine, "exec >&- 2>&-; sleep 30"), timeout_override_s=1.0)
    assert row.last_result == "timeout", f"{row.last_result}: {row.last_output}"


@pytest.mark.parametrize(
    ("script", "kw", "result"),
    [
        ("exec >&- 2>&-; sleep 0.4; exit 0", {}, "holds"),
        ("exec >&- 2>&-; sleep 0.4; exit 1", {}, "flipped"),
        ("echo alpha; exec >&- 2>&-; sleep 0.4; exit 3", {"expect_exit": 3, "expect_contains": "alpha"}, "holds"),
    ],
)
def test_a_short_script_that_closes_its_output_early_keeps_its_exit_code(engine, git, paths, home, script, kw, result):
    row = run(engine, git, paths, home, make(engine, script, **kw))
    assert row.last_result == result, f"{row.last_result}: {row.last_output}"


# ---- the git lock a worker thread waits for (#1570) -----------------------------------------------------------------


class LoopThread:
    """An event loop that runs in a thread of its own, as the runtime's does."""

    def __init__(self) -> None:
        import asyncio
        import threading

        self.loop = asyncio.new_event_loop()
        self.lock = asyncio.Lock()
        self.thread = threading.Thread(target=self.loop.run_forever, name="mifal-test-loop")
        self.thread.start()

    def call(self, coro):
        import asyncio

        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(10)

    def stop(self) -> None:
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(10)
        self.loop.close()


@pytest.fixture
def looped():
    lt = LoopThread()
    try:
        yield lt
    finally:
        lt.stop()


def test_the_git_lock_is_taken_and_released_when_it_is_free(looped):
    hold = fc.hold_from_thread(looped.lock, looped.loop, limit_s=5.0, slice_s=0.05)
    with hold():
        assert looped.lock.locked()
    looped.call(looped.lock.acquire())  # released: the loop can take it again
    assert looped.lock.locked()


def test_a_git_lock_that_stays_held_ends_the_wait_at_the_limit_and_is_not_taken_late(looped):
    looped.call(looped.lock.acquire())  # another job holds it
    hold = fc.hold_from_thread(looped.lock, looped.loop, limit_s=0.2, slice_s=0.05)
    with pytest.raises(RuntimeError, match="git lock was not free after 0.2 seconds"):
        with hold():
            pytest.fail("the lock was not free")

    async def release():
        looped.lock.release()

    looped.call(release())
    # the request of the thread that gave up must not take the lock now
    assert looped.call(_free(looped.lock))


async def _free(lock) -> bool:
    import asyncio

    await asyncio.sleep(0)  # one turn of the loop, to let a late taker run
    await asyncio.sleep(0)
    return not lock.locked()


def test_a_loop_that_no_longer_runs_ends_the_wait_with_mifal_is_stopping():
    import asyncio

    loop = asyncio.new_event_loop()  # never started: nothing will ever take the lock
    try:
        with pytest.raises(RuntimeError, match="mifal is stopping"):
            with fc.hold_from_thread(asyncio.Lock(), loop, limit_s=30.0, slice_s=0.05)():
                pytest.fail("the loop does not run")
    finally:
        loop.close()
    with pytest.raises(RuntimeError, match="mifal is stopping"):  # a closed loop too
        with fc.hold_from_thread(asyncio.Lock(), loop, limit_s=30.0, slice_s=0.05)():
            pytest.fail("the loop is closed")


def test_a_loop_that_stops_while_the_thread_waits_ends_the_wait(looped):
    looped.call(looped.lock.acquire())
    hold = fc.hold_from_thread(looped.lock, looped.loop, limit_s=30.0, slice_s=0.05)
    looped.loop.call_soon_threadsafe(looped.loop.stop)
    looped.thread.join(10)
    with pytest.raises(RuntimeError, match="mifal is stopping"):
        with hold():
            pytest.fail("the loop stopped")
