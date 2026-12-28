"""#404: a re-verify of a repo whose CI runs the full suite checks the test command on a small sample, takes a test slot,
resumes an interrupted step, and is skipped when only CI flags or lockfile versions changed."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from engine_stubs import Harness, sh, wait_for
from test_phase6_runtime import Checks, harness, set_profile

from mifal import explorer, merge_manager
from mifal import profile as repo_profile
from mifal.runtime.check_slots import check_slot
from mifal.runtime.checks_runner import ScriptCheckRunner
from mifal.schemas import CheckRunResult, DetectedCommand, ExplorerOutput, VerifiedCommand

BOTH = "(cd server && env -u X uv run pytest -q -n 2) && (cd web && npm test)"
CI_YML = "on:\n  pull_request:\njobs:\n  test:\n    runs-on: x\n"


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def merge_on(monkeypatch):
    """The harness has no mifal home, so the global merge manager switch is stubbed."""
    monkeypatch.setattr(merge_manager, "enabled", lambda project: True)


def write(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)


def push(h: Harness, files: dict[str, str], message: str = "files") -> str:
    write(h.root, files)
    sh("git", "add", "-A", cwd=h.root)
    sh("git", "commit", "-m", message, cwd=h.root)
    sh("git", "push", "origin", "main", cwd=h.root)
    return sh("git", "rev-parse", "HEAD", cwd=h.root).strip()


TESTS = {f"src/{n}.test.ts": f"export const {n} = 1\n" + "// pad\n" * i for i, n in enumerate("abcde")}
NODE_REPO = {"package.json": '{"scripts": {"test": "echo ok", "lint": "echo lint"}}', **TESTS}


# ---- the prompt -------------------------------------------------------------------------------------------------


def test_the_prompt_with_full_ci_verifies_a_sample_and_without_it_is_unchanged(tmp_path):
    h = harness(tmp_path)
    full = explorer.explorer_brief(h.project, "verify", None, ci_full=True, sample=["server/tests/test_a.py"]).prompt
    assert "Verify `test` on a sample only" in full and "`server/tests/test_a.py`" in full
    assert explorer.SAMPLE_NOTE in full and "every command" not in full
    plain = explorer.explorer_brief(h.project, "verify", None).prompt
    assert "every command you will report" in plain and "sample" not in plain
    assert explorer.explorer_brief(h.project, "verify", None, ci_full=False).prompt == plain
    # a first full exploration never uses the sample
    first = explorer.explorer_brief(h.project, "full", None, ci_full=True).prompt
    assert "every command you will report" in first


def test_sample_tests_takes_the_smallest_files_per_part(tmp_path):
    write(tmp_path, {
        "server/tests/test_big.py": "x = 1\n" * 50, "server/tests/test_a.py": "a\n", "server/tests/test_b.py": "bb\n",
        "web/src/a.test.ts": "a", "web/src/b.test.tsx": "bb", "web/src/c.test.ts": "ccc", "web/src/util.ts": "",
        "web/e2e/x.spec.ts": "",
    })
    got = explorer.sample_tests(tmp_path, BOTH)
    assert got == ["server/tests/test_a.py", "server/tests/test_b.py", "web/src/a.test.ts", "web/src/b.test.tsx"]
    assert explorer.sample_tests(tmp_path, "make test") == []


# ---- verify() ----------------------------------------------------------------------------------------------------


class Spy:
    def __init__(self) -> None:
        self.calls: list[Any] = []

    async def run(self, req):
        self.calls.append(req)
        return CheckRunResult(status="pass", summary="ok", exit_code=0, duration_ms=1)


class _Ports:
    def __init__(self, checks: Any) -> None:
        self.checks = checks


def detected(**kinds: str) -> ExplorerOutput:
    return ExplorerOutput(summary_md="s", commands={
        k: DetectedCommand(command=c, confidence="high", note=explorer.SAMPLE_NOTE if k == "test" else "")
        for k, c in kinds.items()})  # type: ignore[arg-type]


def test_verify_narrows_the_test_command_and_takes_slots(tmp_path):
    h = harness(tmp_path)
    spy = Spy()
    sample = ["server/tests/test_a.py", "web/src/a.test.ts"]
    slots = explorer.SlotConfig(tmp_path / "locks", 2)
    res = run(explorer.verify(h.project, detected(test=BOTH, lint="npm run lint"), tmp_path, _Ports(spy), {},
                              tmp_path / "step", 60, mode="verify", test_sample=sample, slots=slots))
    test_req, lint_req = spy.calls
    cmd = test_req.env["MIFAL_TEST_CMD"]
    assert "pytest -q -n 2 tests/test_a.py" in cmd and "npm test -- src/a.test.ts" in cmd and "(cd web" in cmd
    assert "MIFAL_TEST_CMD" not in lint_req.env
    assert test_req.use_slot and not lint_req.use_slot
    assert test_req.slots_dir == tmp_path / "locks" and test_req.max_parallel == 2
    by = {r.kind: r for r in res}
    assert by["test"].command == BOTH  # the profile keeps the full command
    assert by["test"].note == "verified on 2 test files; CI runs the full suite"
    assert by["lint"].note == ""


def test_the_marks_of_mifal_are_not_hidden_in_the_install_output(tmp_path):
    """#1482: the verify env carries mifal's mark; its values (the project root among them) are not secrets to redact."""
    from mifal.runtime import leftovers

    h = harness(tmp_path)
    env = leftovers.marker_env(1, 1, "05-explore", tmp_path)
    out = ExplorerOutput(summary_md="s", commands={}, install=DetectedCommand(command='echo "at $MIFAL_ROOT"', confidence="high"))
    res = run(explorer.verify(h.project, out, tmp_path, _Ports(Spy()), env, tmp_path / "step", 60, mode="verify"))
    install = next(r for r in res if r.kind == "install")
    assert install.status == "pass"
    assert f"at {tmp_path}" in install.output_tail  # not "[redacted]"


def test_the_sample_leaves_out_opt_in_tests(tmp_path):
    write(tmp_path, {
        "server/tests/e2e/test_a.py": "a\n", "server/tests/test_b.py": "bbb\n", "server/tests/test_c.py": "cccccc\n",
    })
    assert explorer.sample_tests(tmp_path, "cd server && pytest -q") == ["server/tests/test_b.py", "server/tests/test_c.py"]


def test_the_sample_keeps_the_marker_filter_of_the_repo(tmp_path):
    """#1498: the repo's `addopts = -m "not e2e"` joins mifal's `not perf`; a plain `-m "not perf"` would switch it off."""
    write(tmp_path, {"pytest.ini": '[pytest]\naddopts = -m "not e2e"\n', "tests/test_a.py": "a\n"})
    h = harness(tmp_path)
    spy = Spy()
    explorer_run = run(explorer.verify(h.project, detected(test="pytest -q"), tmp_path, _Ports(spy), {}, tmp_path / "step",
                                       60, mode="verify", test_sample=["tests/test_a.py"]))
    assert "-m '(not e2e) and not perf'" in spy.calls[0].env["MIFAL_TEST_CMD"], spy.calls[0].env["MIFAL_TEST_CMD"]
    assert explorer_run[-1].status == "pass"


def test_a_sample_that_runs_no_test_leads_to_the_full_command_once(tmp_path):
    """#1498: pytest's exit code 5 on the sample is no failure; the full command runs, and the note drops "verified on"."""
    h = harness(tmp_path)
    seen: list[dict[str, str]] = []

    class Skipping:
        async def run(self, req):
            seen.append(dict(req.env))
            if "MIFAL_TEST_CMD" in req.env:
                return CheckRunResult(status="fail", summary="Tests failed (exit code 5)", exit_code=5, duration_ms=1,
                                      details={"command": req.env["MIFAL_TEST_CMD"], "output_tail": "1 skipped in 0.01s"})
            return CheckRunResult(status="pass", summary="ok", exit_code=0, duration_ms=1)

    res = run(explorer.verify(h.project, detected(test="pytest -q"), tmp_path, _Ports(Skipping()), {}, tmp_path / "step",
                              60, mode="verify", test_sample=["tests/test_a.py"]))
    assert ["MIFAL_TEST_CMD" in e for e in seen] == [True, False]
    assert res[-1].status == "pass" and "verified on" not in res[-1].note


def test_verify_without_a_sample_runs_the_full_command(tmp_path):
    h = harness(tmp_path)
    spy = Spy()
    run(explorer.verify(h.project, detected(test=BOTH), tmp_path, _Ports(spy), {}, tmp_path / "s", 60, mode="verify"))
    assert "MIFAL_TEST_CMD" not in spy.calls[0].env and spy.calls[0].slots_dir is None


def test_verify_keeps_the_commands_an_interrupted_attempt_finished(tmp_path):
    h = harness(tmp_path)
    spy = Spy()
    kept = VerifiedCommand(kind="test", command="npm test", status="pass", exit_code=0, duration_ms=5)
    seen: list[int] = []
    res = run(explorer.verify(
        h.project, detected(test="npm test", lint="npm run lint"), tmp_path, _Ports(spy), {}, tmp_path / "s", 60,
        mode="verify", done={"test": kept}, on_result=lambda rs: seen.append(len(rs)),
    ))
    assert len(spy.calls) == 1 and spy.calls[0].script.name.endswith("lint.sh")
    assert {r.kind: r.status for r in res} == {"test": "pass", "lint": "pass"} and seen == [1, 2]


def test_verify_passes_the_slot_queue_callback_to_the_slotted_checks(tmp_path):
    h = harness(tmp_path)
    spy = Spy()
    queue: list[int | None] = []
    slots = explorer.SlotConfig(tmp_path / "locks", 2, on_queue=queue.append)
    run(explorer.verify(h.project, detected(test="echo tests", lint="echo lint"), tmp_path, _Ports(spy), {},
                        tmp_path / "step", 60, mode="verify", slots=slots))
    test_req = spy.calls[0]
    assert test_req.on_queue is not None
    test_req.on_queue(2)
    assert queue == [2]


def test_the_verify_test_check_waits_for_a_slot_when_two_are_busy(tmp_path):
    async def main():
        h = harness(tmp_path)
        locks = tmp_path / "locks"
        locks.mkdir()
        waits: list[str] = []
        slots = explorer.SlotConfig(locks, 2, on_wait=waits.append)
        ports = _Ports(ScriptCheckRunner())
        async with check_slot(locks, 2), check_slot(locks, 2):
            task = asyncio.create_task(explorer.verify(
                h.project, detected(test="echo tests", lint="echo lint"), tmp_path, ports, {}, tmp_path / "s", 60,
                mode="verify", slots=slots))
            await wait_for(lambda: waits)
            assert not task.done() and waits == ["test"]  # the test check waits, lint is not slotted
        res = await asyncio.wait_for(task, 30)
        assert {r.kind: r.status for r in res} == {"test": "pass", "lint": "pass"} and waits == ["test"]

    run(main())


# ---- the run ---------------------------------------------------------------------------------------------------


def prepare(tmp_path: Path, *, ci: bool = True, plan: dict[str, list[str]] | None = None) -> Harness:
    h = harness(tmp_path, plan)
    push(h, {**NODE_REPO, **({".github/workflows/ci.yml": CI_YML} if ci else {})})
    return h


async def explore_twice(h: Harness):
    """A full explore (the profile), then a re-verify."""
    await h.rt.start()
    await h.rt.start_explore()
    await h.rt.run_until_idle(60)
    second = await h.rt.start_explore(mode="verify")
    await h.rt.run_until_idle(60)
    return h.rt.index.load("explore", second.seq)


def test_reverify_with_full_ci_runs_the_test_check_on_a_sample(tmp_path):
    async def main():
        h = prepare(tmp_path)
        rec = await explore_twice(h)
        assert rec.status == "succeeded", rec.error
        prompt = (h.paths.step_dir("explore", rec.seq, "01-explore") / "prompt.md").read_text()
        assert "Verify `test` on a sample only" in prompt and "every command" not in prompt
        test_calls = [c for c in h.checks.calls if "MIFAL_TEST_CMD" in c.env]
        assert len(test_calls) == 1 and test_calls[0].use_slot
        files = test_calls[0].env["MIFAL_TEST_CMD"].split(" -- ")[-1].split()
        assert 0 < len(files) <= 3
        verify = next(s for s in rec.steps if s.node_name == "Verify")
        assert f"verified on {len(files)} test files; CI runs the full suite" in verify.summary
        prof = repo_profile.load_profile(h.project)
        assert prof is not None and prof.commands["test"].command == "npm test"
        assert "CI runs the full suite" in prof.commands["test"].note
        await h.rt.stop()

    run(main())


def test_reverify_without_full_ci_is_unchanged(tmp_path):
    async def main():
        h = prepare(tmp_path, ci=False)
        rec = await explore_twice(h)
        assert rec.status == "succeeded", rec.error
        prompt = (h.paths.step_dir("explore", rec.seq, "01-explore") / "prompt.md").read_text()
        assert "every command you will report" in prompt and "sample" not in prompt
        assert not any("MIFAL_TEST_CMD" in c.env for c in h.checks.calls)
        verify = next(s for s in rec.steps if s.node_name == "Verify")
        assert "CI runs" not in verify.summary
        await h.rt.stop()

    run(main())


class BlockingLint(Checks):
    """Hangs the lint check of a verify run until `release` is set (a restart kills it)."""

    def __init__(self) -> None:
        super().__init__()
        self.block = False
        self.reached = asyncio.Event()

    async def run(self, req):
        if self.block and req.script.name.endswith("lint.sh"):
            self.reached.set()
            await asyncio.sleep(3600)
        return await super().run(req)


def test_an_interrupted_explore_run_resumes_at_its_step_and_keeps_finished_commands(tmp_path):
    async def main():
        h = harness(tmp_path)
        h.checks = BlockingLint()
        h.ports.checks = h.checks  # type: ignore[assignment]
        push(h, {**NODE_REPO, ".github/workflows/ci.yml": CI_YML})
        await h.rt.start()
        await h.rt.start_explore()
        await h.rt.run_until_idle(60)
        h.checks.block = True
        second = await h.rt.start_explore(mode="verify")
        await asyncio.wait_for(h.checks.reached.wait(), 30)  # test finished, lint hangs
        await h.rt.stop()  # a restart: the run is interrupted
        rec = h.rt.index.load("explore", second.seq)
        assert rec.status == "interrupted" and rec.steps[-1].node_name == "Verify"
        assert rec.steps[-1].status == "interrupted"

        h.checks.block = False
        h.checks.calls.clear()
        rt2 = h.make_runtime()
        rt2._baseline = h.rt._baseline
        await rt2.start()
        await rt2.run_until_idle(60)
        done = rt2.index.load("explore", second.seq)
        assert done.status == "succeeded", done.error
        names = [(s.node_name, s.status) for s in done.steps]
        assert names == [("Explore", "succeeded"), ("Verify", "interrupted"), ("Verify", "succeeded"),
                         ("Materialize", "succeeded")]
        # only lint ran again: the test command had finished before the restart
        assert [c.script.name.rsplit("-", 1)[-1] for c in h.checks.calls] == ["lint.sh"]
        await rt2.stop()

    run(main())


# ---- the skip ----------------------------------------------------------------------------------------------------


def test_a_change_of_ci_flags_only_starts_no_explore_run_and_says_so(tmp_path):
    async def main():
        h = harness(tmp_path)
        sha = push(h, {**NODE_REPO, ".github/workflows/ci.yml": CI_YML, "uv.lock": "v1\n"})
        set_profile(h, base_sha=sha, base_branch="main", status="verified")
        await h.rt.start()
        assert await h.rt.maybe_reverify(True) is None
        push(h, {".github/workflows/ci.yml": CI_YML + "# --reruns-delay 0\n", "uv.lock": "v2\n"}, "ci flags")
        assert await h.rt.maybe_reverify(False) is None
        assert not any(r.kind == "explore" for r in h.rt.index.active())
        prof = repo_profile.load_profile(h.project)
        assert prof is not None and prof.setup_note == "Setup changed (CI flags only): no re-verify needed"
        globs = repo_profile.setup_globs(prof)
        assert prof.setup_fingerprint == repo_profile.setup_fingerprint(h.git, "origin/main", globs)
        assert await h.rt.maybe_reverify(True) is None  # now current
        # a manifest change still starts the run
        push(h, {"package.json": '{"scripts": {"test": "echo other"}}'}, "manifest")
        started = await h.rt.maybe_reverify(False)
        assert started is not None and started.kind == "explore"
        await h.rt.stop()

    run(main())


def test_setup_change_is_ci_only_rules(tmp_path):
    h = harness(tmp_path)
    base = push(h, {".github/workflows/ci.yml": CI_YML, "package.json": "{}"})
    globs = repo_profile.setup_globs(None)
    ci = push(h, {".github/workflows/ci.yml": CI_YML + "#\n"}, "ci")
    pkg = push(h, {"package.json": '{"a": 1}'}, "pkg")
    assert repo_profile.setup_change_is_ci_only(h.git, base, ci, globs)
    assert not repo_profile.setup_change_is_ci_only(h.git, base, pkg, globs)  # a manifest changed too
    assert not repo_profile.setup_change_is_ci_only(h.git, base, base, globs)  # nothing changed
    assert not repo_profile.setup_change_is_ci_only(h.git, None, ci, globs)
    assert not repo_profile.setup_change_is_ci_only(h.git, "nope", ci, globs)
