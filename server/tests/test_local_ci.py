"""Local CI (#333): the full suite on the exact commit in a detached worktree, posted as the `test` commit status.
Real git, the fake GitHub and a stub shell."""

from __future__ import annotations

import asyncio
import re
import subprocess
from pathlib import Path

import pytest
from api_helpers import ctx_of
from sqlmodel import Session
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_manager import fake, merge, merge_on, state_of  # noqa: F401  (fixtures)
from test_merge_stage import PYTEST, Resolver, conflicting_pr, set_resolver, stage_env  # noqa: F401  (fixture)

from mifal import base_health, local_ci
from mifal.db import FlakyTest
from mifal.local_ci import Job
from mifal.profile import save_profile
from mifal.runtime.checks_runner import ShellResult
from mifal.schemas import RepoProfile, RepoSettings, VerifiedCommand
from mifal.settings import save_repo_settings

REPORT = """<testsuite>
<testcase classname="tests.test_a" name="test_one" time="0.1"/>
<testcase classname="tests.test_a" name="test_two" time="0.2"/>
<testcase classname="tests.test_a" name="test_flaky" time="0.1"/>
<testcase classname="tests.test_a" name="test_flaky" time="0.1"/>
</testsuite>"""
FAILING = """<testsuite>
<testcase classname="tests.test_a" name="test_one" time="0.1"/>
<testcase classname="tests.test_a" name="test_bad" time="0.1"><failure message="boom">boom</failure></testcase>
</testsuite>"""
FLAKY_ID = "tests/test_a.py::test_flaky"


def sh(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def turn_on(live, on: bool = True) -> None:
    ctx = ctx_of(live)
    save_repo_settings(ctx.project, RepoSettings(local_ci=on))


def two_shas(live) -> tuple[str, str]:
    root = ctx_of(live).project.root
    first = sh(root, "rev-parse", "HEAD")
    sh(root, "commit", "-q", "--allow-empty", "-m", "second")
    return first, sh(root, "rev-parse", "HEAD")


def pin_main(live, sha: str) -> None:
    with fake(live)._mutate() as s:
        s.trees[sha] = dict(fake(live).DEMO_TREE)
        s.refs["main"] = sha


class Shell:
    """A stand-in for `run_shell`: the suite writes a JUnit report where PYTEST_ADDOPTS says."""

    def __init__(self, monkeypatch, report: str = REPORT, exit_code: int = 0) -> None:
        self.report, self.exit_code = report, exit_code
        self.ran: list[tuple[str, Path, dict[str, str]]] = []
        self.running = self.peak = 0
        self.gate: asyncio.Event | None = None  # the first suite run waits for it
        self.fail: set[str] = set()  # commands (lint, typecheck) that exit 2
        monkeypatch.setattr(local_ci, "run_shell", self)

    async def __call__(self, command, *, cwd, env, timeout_s, cap=0):
        self.ran.append((command, cwd, dict(env)))
        if command in self.fail:
            return ShellResult(2, f"error: {command} broke")
        if command != PYTEST:
            return ShellResult(0, "")
        self.running += 1
        self.peak = max(self.peak, self.running)
        try:
            if self.gate is not None:
                gate, self.gate = self.gate, None
                await gate.wait()
            m = re.search(r"--junitxml=(\S+)", env["PYTEST_ADDOPTS"])
            Path(m.group(1)).write_text(self.report)
            return ShellResult(self.exit_code, "FAILED tests/test_a.py::test_bad - boom" if self.exit_code else "ok")
        finally:
            self.running -= 1


MAIN_NOTE = "main tested"


def main_is_tested(live) -> None:
    """A background sync pass would queue the fake `main` head (not a real commit) and report an error: give it a status."""
    hub = fake(live)
    hub.post_status(hub.get_ref_sha("main"), "success", MAIN_NOTE)


LINT, TYPECHECK = "npm run lint", "npm run typecheck"


def profile(live, install: str | None = None, lint: str | None = None, typecheck: str | None = None) -> None:
    commands = {"test": VerifiedCommand(kind="test", command=PYTEST, status="pass")}
    if lint:
        commands["lint"] = VerifiedCommand(kind="lint", command=lint, status="pass")
    if typecheck:
        commands["typecheck"] = VerifiedCommand(kind="typecheck", command=typecheck, status="pass")
    save_profile(ctx_of(live).project, RepoProfile(
        status="verified", install=VerifiedCommand(kind="install", command=install, status="pass") if install else None,
        commands=commands))


async def idle(ci) -> None:
    while ci._queue or ci._current is not None:
        await asyncio.sleep(0.01)


def statuses(live, sha: str | None = None) -> list[tuple[str, str]]:
    return [(s["sha"][:7], s["state"]) for s in fake(live).state.statuses if sha is None or s["sha"] == sha]


def test_pending_then_success_on_the_right_sha_in_a_clean_worktree(live, monkeypatch):
    turn_on(live)
    profile(live, install="uv sync --frozen")
    shell = Shell(monkeypatch)
    sha, _ = two_shas(live)
    ci = ctx_of(live).runtime.local_ci

    async def go():
        assert await ci.enqueue(sha, "pr", "main", pr=7)
        await idle(ci)

    asyncio.run(go())

    posted = fake(live).state.statuses
    assert [(s["sha"], s["state"], s["context"]) for s in posted] == [(sha, "pending", "test"), (sha, "success", "test")]
    assert re.fullmatch(r"3 passed, 1 flaky, \d+s", posted[-1]["description"])
    assert [c for c, _, _ in shell.ran] == ["uv sync --frozen", PYTEST]  # the install first, then the suite
    wt = shell.ran[0][1]
    assert wt != ctx_of(live).runtime.paths.worktree("7") and "ci" in wt.parts
    assert not wt.exists()  # removed afterwards
    opts = shell.ran[1][2]["PYTEST_ADDOPTS"]
    assert '--reruns 1' in opts and 'not quarantine' in opts
    assert [c.state for c in fake(live).list_checks(sha) if c.name == "test"] == ["success"]
    assert ci._pending() == {}


def test_a_failing_suite_posts_failure_and_the_flaky_registry_is_fed(live, monkeypatch):
    turn_on(live)
    profile(live)
    Shell(monkeypatch, report=REPORT.replace("</testsuite>", "") + FAILING.split("\n", 1)[1], exit_code=1)
    sha, _ = two_shas(live)
    ci = ctx_of(live).runtime.local_ci

    async def go():
        await ci.enqueue(sha, "pr", "main", pr=7)
        await idle(ci)

    asyncio.run(go())

    assert statuses(live) == [(sha[:7], "pending"), (sha[:7], "failure")]
    assert "1 failed" in fake(live).state.statuses[-1]["description"]
    with Session(ctx_of(live).engine) as s:
        row = s.get(FlakyTest, FLAKY_ID)
    assert row is not None and "ci-local" in row.occurrences_json


def test_main_is_tested_after_a_merge_and_a_red_status_reads_as_red_main(live, monkeypatch):
    turn_on(live)
    profile(live)
    Shell(monkeypatch, report=FAILING, exit_code=1)
    sha, _ = two_shas(live)
    pin_main(live, sha)
    ci = ctx_of(live).runtime.local_ci

    async def go():
        await ci.enqueue_main(sha)
        await idle(ci)

    asyncio.run(go())

    assert statuses(live, sha) == [(sha[:7], "pending"), (sha[:7], "failure")]
    health = base_health.read(fake(live))
    assert health.state == "red" and health.checks_failed == ["test"]


def test_a_pending_status_left_by_a_crash_is_resolved_on_startup(live, monkeypatch):
    turn_on(live)
    profile(live)
    Shell(monkeypatch)
    old, head = two_shas(live)
    pr = fake(live).create_pr("feature", "main", "T", "")
    fake(live).set_head_sha(pr.number, head)
    ci = ctx_of(live).runtime.local_ci
    ci._mark(Job(sha=head, kind="pr", branch="feature", pr=pr.number))
    ci._mark(Job(sha=old, kind="pr", branch="feature", pr=pr.number))

    async def go():
        await ci.resume()
        await idle(ci)

    asyncio.run(go())

    assert statuses(live, old) == [(old[:7], "error")]  # no longer a head: closed, not pending forever
    assert statuses(live, head)[-1] == (head[:7], "success")  # still the head: run again
    assert ci._pending() == {}


def test_a_newer_pr_head_cancels_the_older_run(live, monkeypatch):
    turn_on(live)
    profile(live)
    shell = Shell(monkeypatch)
    shell.gate = asyncio.Event()  # the first run never ends on its own
    old, new = two_shas(live)
    ci = ctx_of(live).runtime.local_ci

    async def go():
        await ci.enqueue(old, "pr", "main", pr=7)
        while not shell.ran or shell.ran[-1][0] != PYTEST:
            await asyncio.sleep(0.01)
        await ci.enqueue(new, "pr", "main", pr=7)
        await idle(ci)

    asyncio.run(go())

    assert statuses(live, old) == [(old[:7], "pending"), (old[:7], "error")]
    assert "Superseded" in [s for s in fake(live).state.statuses if s["sha"] == old][-1]["description"]
    assert statuses(live, new) == [(new[:7], "pending"), (new[:7], "success")]
    assert shell.peak == 1


def test_sync_queues_a_persons_heads_one_at_a_time_and_skips_mifal_and_tested_heads(live, monkeypatch):
    turn_on(live)
    profile(live)
    shell = Shell(monkeypatch)
    first, second = two_shas(live)
    root = ctx_of(live).project.root
    sh(root, "commit", "-q", "--allow-empty", "-m", "third")
    third = sh(root, "rev-parse", "HEAD")
    sh(root, "commit", "-q", "--allow-empty", "-m", "fourth")
    fourth = sh(root, "rev-parse", "HEAD")
    pin_main(live, fourth)
    g = fake(live)
    a, b, mine, done = (g.create_pr(h, "main", h, "") for h in ("alice", "bob", "mifal/issue-9", "carol"))
    for pr, sha in ((a, first), (b, second), (mine, third), (done, third)):
        g.set_head_sha(pr.number, sha)
    g.post_status(fourth, "success", "ok")  # main already has its status
    g.post_status(third, "success", "ok")  # so has this head; and a `mifal/*` head is the merge stage's
    ci = ctx_of(live).runtime.local_ci

    async def go():
        await ci.sync(g)
        await idle(ci)

    asyncio.run(go())

    tested = {s["sha"] for s in g.state.statuses if s["state"] == "pending"}
    assert tested == {first, second}
    assert shell.peak == 1
    assert [s for s in g.state.statuses if s["sha"] == third and s["state"] != "success"] == []


def test_the_merge_stage_runs_the_full_suite_and_accepts_the_test_status(live, stage_env, monkeypatch):
    ran, _, pushes = stage_env
    turn_on(live)
    profile(live)
    main_is_tested(live)
    shell = Shell(monkeypatch)
    pr = conflicting_pr(live, 311)
    set_resolver(live, Resolver("# demo\nfrom main\nfrom the branch\n"))

    assert merge(live, 311) == {311: "merged"}

    assert state_of(live, pr) == "merged"
    assert ran == []  # no targeted tests: the full suite replaced them
    assert [c for c, _, _ in shell.ran].count(PYTEST) >= 1
    pushed = [s for s in fake(live).state.statuses if s["state"] == "success" and s["description"] != MAIN_NOTE]
    assert pushed and pushed[0]["sha"] == fake(live).get_pr(pr).head_sha  # posted on the head it merged
    assert pushes == [("mifal/issue-311", True)]


def test_a_failing_full_suite_blocks_the_push_and_posts_no_success(live, stage_env, monkeypatch):
    ran, _, pushes = stage_env
    turn_on(live)
    profile(live)
    main_is_tested(live)
    Shell(monkeypatch, report=FAILING, exit_code=1)
    pr = conflicting_pr(live, 312)
    set_resolver(live, Resolver("# demo\nresolved\n"))

    assert merge(live, 312) == {312: "merge_failed"}

    assert state_of(live, pr) == "open" and pushes == []
    assert not [s for s in fake(live).state.statuses if s["state"] == "success" and s["description"] != MAIN_NOTE]


def send_to_fix_calls(live, monkeypatch) -> list[tuple[int, int, str]]:
    calls: list[tuple[int, int, str]] = []

    async def fake_feedback(number, pr, text):
        calls.append((number, pr, text))
        return True

    monkeypatch.setattr(ctx_of(live).runtime, "start_checks_feedback_run", fake_feedback)
    return calls


@pytest.mark.parametrize("broken", [LINT, TYPECHECK])
def test_a_lint_or_typecheck_failure_stops_before_the_tests_and_goes_to_fix(live, stage_env, monkeypatch, broken):
    ran, _, pushes = stage_env
    turn_on(live)
    profile(live, lint=LINT, typecheck=TYPECHECK)
    main_is_tested(live)
    shell = Shell(monkeypatch)
    shell.fail.add(broken)
    fixes = send_to_fix_calls(live, monkeypatch)
    pr = conflicting_pr(live, 321)
    set_resolver(live, Resolver("# demo\nresolved\n"))

    assert merge(live, 321) == {321: "merge_failed"}

    cmds = [c for c, _, _ in shell.ran]
    assert PYTEST not in cmds  # fail fast: the tests never ran
    assert cmds == ([LINT] if broken == LINT else [LINT, TYPECHECK])
    assert state_of(live, pr) == "open" and pushes == []
    assert len(fixes) == 1 and fixes[0][:2] == (321, pr) and f"{broken} broke" in fixes[0][2]
    assert "lint or typecheck fails" in fixes[0][2]
    assert not [s for s in fake(live).state.statuses if s["state"] == "success" and s["description"] != MAIN_NOTE]
    assert not [s for s in fake(live).state.statuses if s["context"] == "test"
                and s["description"] != MAIN_NOTE]  # no `test` status on a commit that was never tested


def test_lint_and_test_pass_and_both_statuses_land_on_the_pushed_sha(live, stage_env, monkeypatch):
    _, _, pushes = stage_env
    turn_on(live)
    profile(live, install="uv sync --frozen", lint=LINT, typecheck=TYPECHECK)
    main_is_tested(live)
    shell = Shell(monkeypatch)
    pr = conflicting_pr(live, 322)
    set_resolver(live, Resolver("# demo\nfrom main\nfrom the branch\n"))

    assert merge(live, 322) == {322: "merged"}

    assert [c for c, _, _ in shell.ran][:4] == ["uv sync --frozen", LINT, TYPECHECK, PYTEST]
    head = fake(live).get_pr(pr).head_sha
    got = {s["context"]: s for s in fake(live).state.statuses if s["state"] == "success" and s["description"] != MAIN_NOTE}
    assert set(got) == {"lint", "test"} and got["lint"]["sha"] == got["test"]["sha"] == head
    assert re.fullmatch(r"lint \+ typecheck passed, \d+s", got["lint"]["description"])
    assert pushes == [("mifal/issue-322", True)]


def test_a_profile_without_lint_posts_no_lint_status(live, stage_env, monkeypatch):
    turn_on(live)
    profile(live)
    main_is_tested(live)
    shell = Shell(monkeypatch)
    pr = conflicting_pr(live, 323)
    set_resolver(live, Resolver("# demo\nfrom main\nfrom the branch\n"))

    assert merge(live, 323) == {323: "merged"}

    assert PYTEST in [c for c, _, _ in shell.ran]
    assert {s["context"] for s in fake(live).state.statuses if s["description"] != MAIN_NOTE} == {"test"}
    assert state_of(live, pr) == "merged"


def test_a_profile_with_only_a_typecheck_still_posts_lint(live, monkeypatch):
    turn_on(live)
    profile(live, typecheck=TYPECHECK)
    shell = Shell(monkeypatch)
    sha, _ = two_shas(live)
    ci = ctx_of(live).runtime.local_ci

    async def go():
        job = Job(sha=sha, kind="pr", branch="main", pr=9)
        assert await ci.ensure_published(job, lint=True) is not None

    asyncio.run(go())

    assert [c for c, _, _ in shell.ran] == [TYPECHECK, PYTEST]
    assert [(s["context"], s["state"]) for s in fake(live).state.statuses] == [
        ("test", "pending"), ("lint", "pending"), ("lint", "success"), ("test", "success")]


def test_a_lint_failure_on_the_pr_head_posts_lint_failure_and_closes_the_test_pending(live, monkeypatch):
    turn_on(live)
    profile(live, lint=LINT)
    shell = Shell(monkeypatch)
    shell.fail.add(LINT)
    sha, _ = two_shas(live)
    ci = ctx_of(live).runtime.local_ci

    async def go():
        return await ci.ensure_published(Job(sha=sha, kind="pr", branch="main", pr=9), lint=True)

    result = asyncio.run(go())

    assert result is not None and result.stage == "lint" and not result.ok
    assert [c for c, _, _ in shell.ran] == [LINT]
    by_ctx = {s["context"]: s for s in fake(live).state.statuses if s["state"] != "pending"}
    assert by_ctx["lint"]["state"] == "failure" and by_ctx["test"]["state"] == "failure"
    assert by_ctx["lint"]["sha"] == sha and re.fullmatch(r"lint failed \(exit 2\), \d+s", by_ctx["lint"]["description"])
    assert ci._pending() == {}


def test_an_interrupted_run_closes_a_pending_lint_too(live, monkeypatch):
    turn_on(live)
    profile(live, lint=LINT)
    sha, _ = two_shas(live)
    ci = ctx_of(live).runtime.local_ci

    async def go():
        await ci.begin(Job(sha=sha, kind="pr", branch="main", pr=9), lint=True)
        await ci.finish(sha, "error", "Superseded by a newer commit")

    asyncio.run(go())

    assert [(s["context"], s["state"]) for s in fake(live).state.statuses] == [
        ("test", "pending"), ("lint", "pending"), ("lint", "error"), ("test", "error")]
    assert ci._pending() == {}


def test_with_the_setting_off_nothing_changes(live, stage_env, monkeypatch):
    ran, _, _ = stage_env
    shell = Shell(monkeypatch)
    pr = conflicting_pr(live, 313)
    set_resolver(live, Resolver("# demo\nfrom main\nfrom the branch\n"))

    assert merge(live, 313) == {313: "merged"}

    assert [c for c, _ in ran] == [f"{PYTEST} tests/test_feature.py tests/test_other.py"]  # the targeted tests, as before
    assert shell.ran == [] and fake(live).state.statuses == []

    async def go():
        await ctx_of(live).runtime.local_ci.sync(fake(live))

    asyncio.run(go())
    assert fake(live).state.statuses == []


@pytest.mark.parametrize("state,expected", [("pending", "pending"), ("success", "success"), ("failure", "failure"),
                                            ("error", "failure")])
def test_the_fake_status_reads_back_as_a_check(live, state, expected):
    sha, _ = two_shas(live)
    fake(live).post_status(sha, state, "d", "http://x")
    [check] = fake(live).list_checks(sha)
    assert (check.name, check.state, check.url) == ("test", expected, "http://x")
