"""Issue #1563: Go and Playwright in the contract of an autonomous umbrella: the two new errors of the contract ticket, builds that
run once, vitest by test name, and the Go tests of other tickets left out of a ticket's tests. Tests that need `go` are skipped
with a reason when it is missing; no clock, no model."""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_umbrella_contract_run import started, take_lock

from mifal.runtime import contract_runners as cr
from mifal.runtime import umbrella_contract as uc
from mifal.runtime.executor import RunExecutor
from mifal.schemas import Promise, UmbrellaContract

needs_go = pytest.mark.skipif(shutil.which("go") is None, reason="go is not installed")

HEAD = "promises:\n"


def promise(pid: str, check: str, kind: str = "new", ticket: int = 1) -> str:
    return f"  - id: {pid}\n    text: t\n    kind: {kind}\n    check: {check}\n    tickets: [{ticket}]\n"


def write(root: Path, rel: str, text: str) -> None:
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_text(text)


GO_TEST = 'package store\nimport "testing"\nfunc TestMove(t *testing.T) {}\nfunc TestOther(t *testing.T) { t.Fatal("red") }\n'
ROW = 'tests:\n  - {paths: ["go/**"], run: "cd go && go test ./..."}\n'


def test_a_check_no_command_can_run_is_an_error_with_the_line_and_a_row_to_write(tmp_path):
    write(tmp_path, "go/store/note_test.go", GO_TEST)
    write(tmp_path, "go/go.mod", "module m\n")
    write(tmp_path, "spec/note_spec.rb", "x\n")
    contract = uc.parse(HEAD + promise("C1", "go/store/note_test.go::TestMove") + promise("C2", "spec/note_spec.rb"))
    errors = uc.check_checks(contract, tmp_path, "pytest")
    assert len(errors) == 2 and errors[0].startswith("contract.yaml line 2: C1: no command can run `go/store/note_test.go::TestMove`")
    assert "tests:" in errors[0] and "go test ./..." in errors[0] and "line 7: C2" in errors[1] and "person:" in errors[1]
    ok = uc.parse(HEAD + promise("C1", "go/store/note_test.go::TestMove") + ROW)
    assert uc.check_checks(ok, tmp_path, "pytest") == []


def test_a_go_check_with_no_such_test_says_so(tmp_path):
    write(tmp_path, "go/store/note_test.go", GO_TEST)
    write(tmp_path, "go/go.mod", "module m\n")
    contract = uc.parse(HEAD + promise("C1", "go/store/note_test.go::TestGone") + ROW)
    assert "has no `func TestGone(`" in uc.check_checks(contract, tmp_path, None)[0]


def test_the_same_check_twice_asks_for_file_and_name(tmp_path):
    write(tmp_path, "tests/test_a.py", "def test_a():\n    pass\n")
    contract = uc.parse(HEAD + promise("C1", "tests/test_a.py") + promise("C2", "tests/test_a.py"))
    errors = uc.check_checks(contract, tmp_path, "pytest")
    assert errors == ["contract.yaml line 7: C2 has the same check as C1. Write `tests/test_a.py::<test name>` so each promise has its own test"]
    named = uc.parse(HEAD + promise("C1", "tests/test_a.py::test_a") + promise("C2", "tests/test_a.py::test_b"))
    assert uc.check_checks(named, tmp_path, "pytest") == []


def test_person_promises_missing_files_and_dropped_ones_are_not_errors(tmp_path):
    text = HEAD + promise("C1", '"person: look"') + promise("C2", '"person: look"') + promise("C3", "gone/test_x.py")
    text += promise("C4", "gone/test_x.py") + "    dropped: true\n"
    assert uc.check_checks(uc.parse(text), tmp_path, None) == []


def test_vitest_and_jest_run_one_test_by_its_title():
    contract = UmbrellaContract(promises=[])
    builds, cmds = uc._command_for(contract, "web/a.test.ts::moves (a) note", "npx vitest run", None)  # noqa: SLF001
    assert builds == [] and cmds[0].command == r"npx vitest run web/a.test.ts -t 'moves \(a\) note'"
    assert uc._command_for(contract, "web/a.test.ts", "npx vitest run", None)[1][0].command == "npx vitest run web/a.test.ts"  # noqa: SLF001


def test_a_playwright_file_gets_playwright_and_a_vitest_script_cannot_run_it(tmp_path):
    write(tmp_path, "web/e2e/note.spec.ts", "import { test } from '@playwright/test'\n")
    write(tmp_path, "web/package.json", '{"scripts": {"test": "vitest run", "e2e": "playwright test"}}')
    contract = UmbrellaContract.model_validate({"promises": [], "tests": [{"paths": ["web/**"], "run": "cd web && npm run build && npx playwright test"}]})
    builds, cmds = uc._command_for(contract, "web/e2e/note.spec.ts::moves a note", None, tmp_path)  # noqa: SLF001
    assert [(b.cwd, b.command) for b in builds] == [("web", "npm run build")]
    assert (cmds[0].cwd, cmds[0].command) == ("web", "npx playwright test e2e/note.spec.ts -g '(^| )moves a note( @\\S+)*$'")
    assert uc._command_for(UmbrellaContract(promises=[]), "web/e2e/note.spec.ts", "cd web && npm test", tmp_path)[1] == []  # noqa: SLF001
    _, via_script = uc._command_for(UmbrellaContract(promises=[]), "web/e2e/note.spec.ts", "cd web && npm run e2e", tmp_path)  # noqa: SLF001
    assert via_script[0].command == "npm run e2e -- e2e/note.spec.ts"


def test_a_build_of_a_row_runs_once_for_two_promises_and_a_failed_build_is_not_checked(tmp_path):
    write(tmp_path, "go/go.mod", "module m\n\ngo 1.21\n")
    write(tmp_path, "go/store/a_test.go", 'package store\nimport "testing"\nfunc TestA(t *testing.T) {}\nfunc TestB(t *testing.T) {}\n')
    env = {**os.environ, "GOCACHE": str(tmp_path / ".gocache"), "GOFLAGS": ""}

    def go(build: str):
        run = f'cd go && {build} && go test ./...'
        c = UmbrellaContract.model_validate({"promises": [], "tests": [{"paths": ["go/**"], "run": run}]})
        memo: dict = {}
        out = [asyncio.run(uc.run_check(Promise(id=f"C{i}", text="t", kind="new", check=f"go/store/a_test.go::Test{n}", tickets=[1]), c, tmp_path, env, None, 120, memo))
               for i, n in ((1, "A"), (2, "B"))]
        return out

    if shutil.which("go") is None:
        pytest.skip("go is not installed")
    counter = tmp_path / "builds.txt"
    got = go("echo x >> ../builds.txt")
    assert [r.state for r in got] == ["met", "met"] and counter.read_text() == "x\n"
    failed = go("false")
    assert all(r.state == "not_checked" and "build before the test failed" in r.reason for r in failed)


async def lock_go_contract(tmp_path, monkeypatch):
    h, out, (a, b), worktree = await started(tmp_path, monkeypatch)
    assert take_lock(h, out, worktree)
    text = (HEAD + promise("C1", "go/store/a_test.go::TestA", ticket=a) + promise("C2", "go/store/b_test.go", ticket=b)
            + promise("C3", "go/store/c_test.go::TestKept", "stays", ticket=b) + ROW)
    contract = uc.parse(text)
    uc.update(h.engine, out.umbrella, lambda d: d["lock"].__setitem__("contract", contract.model_dump(mode="json")))
    return h, out, a, b


def test_the_go_tests_of_other_tickets_are_in_the_skip_and_the_tickets_own_are_not(tmp_path, monkeypatch):
    async def main():
        h, out, a, b = await lock_go_contract(tmp_path / "h", monkeypatch)
        root = tmp_path / "tree"
        write(root, "go/store/b_test.go", "package store\nfunc TestB1(t *testing.T) {}\nfunc TestB2(t *testing.T) {}\nfunc TestKept(t *testing.T) {}\n")
        # work ticket `a`: C2 (all of b_test.go, new) is left out; its own C1 is not
        assert uc.go_skip(h.engine, a, root) == "^(TestB1|TestB2|TestKept)$"
        # work ticket `b`: C1 is another ticket's red test, C2 and C3 are its own
        assert uc.go_skip(h.engine, b, root) == "^TestA$"
        # the contract ticket leaves out every `new` promise
        assert uc.go_skip(h.engine, out.contract_ticket, root) == "^(TestA|TestB1|TestB2|TestKept)$"
        await h.rt.stop()

    asyncio.run(main())


def test_a_kept_promise_that_names_a_test_of_a_left_out_file_keeps_that_test(tmp_path, monkeypatch):
    async def main():
        h, out, a, b = await lock_go_contract(tmp_path / "h", monkeypatch)
        contract = uc.parse(HEAD + promise("C1", "go/store/a_test.go::TestA", ticket=a) + promise("C2", "go/store/b_test.go", ticket=b)
                            + promise("C3", "go/store/b_test.go::TestB2", "stays", ticket=a) + ROW)
        uc.update(h.engine, out.umbrella, lambda d: d["lock"].__setitem__("contract", contract.model_dump(mode="json")))
        root = tmp_path / "tree"
        write(root, "go/store/b_test.go", "package store\nfunc TestB1(t *testing.T) {}\nfunc TestB2(t *testing.T) {}\n")
        assert uc.go_skip(h.engine, a, root) == "^TestB1$"  # TestB2 is a kept promise of this ticket
        await h.rt.stop()

    asyncio.run(main())


def executor_with(h, number: int, root: Path, monkeypatch):
    class Stub(RunExecutor):  # the worktree is a property of the real one
        worktree = root  # type: ignore[assignment]

    ex = Stub.__new__(Stub)
    ex.record = SimpleNamespace(issue=SimpleNamespace(number=number))
    ex.env = SimpleNamespace(engine=h.engine)
    ex._profile = lambda: SimpleNamespace(commands={"test": SimpleNamespace(command="GOFLAGS=-count=1 go test ./...")})  # type: ignore[method-assign]
    ex._left_out_promises = lambda: [object()]  # type: ignore[method-assign]
    return ex


def test_the_tests_step_sets_goflags_and_keeps_what_was_there(tmp_path, monkeypatch):
    async def main():
        h, out, a, b = await lock_go_contract(tmp_path / "h", monkeypatch)
        root = tmp_path / "tree"
        write(root, "go/store/b_test.go", "package store\nfunc TestB1(t *testing.T) {}\n")
        ex = executor_with(h, a, root, monkeypatch)
        env = {"GOFLAGS": "-race"}
        await ex._skip_other_go_tests("test", env)
        assert env["GOFLAGS"] == "-race -skip=^TestB1$"
        assert env["MIFAL_TEST_CMD"] == "GOFLAGS='-count=1 -skip=^TestB1$' go test ./..."  # a command that sets GOFLAGS itself
        other: dict[str, str] = {}
        await ex._skip_other_go_tests("lint", other)  # only a tests step
        assert other == {}
        ex._left_out_promises = lambda: []  # type: ignore[method-assign]
        none: dict[str, str] = {}
        await ex._skip_other_go_tests("test", none)
        assert none == {}
        await h.rt.stop()

    asyncio.run(main())


@needs_go
def test_the_contract_ticket_passes_while_a_new_go_promise_is_red(tmp_path, monkeypatch):
    async def main():
        h, out, a, b = await lock_go_contract(tmp_path / "h", monkeypatch)
        root = tmp_path / "tree"
        write(root, "go/go.mod", "module m\n\ngo 1.21\n")
        write(root, "go/store/a_test.go", 'package store\nimport "testing"\nfunc TestA(t *testing.T) { t.Fatal("red until the ticket is done") }\n')
        write(root, "go/store/b_test.go", 'package store\nimport "testing"\nfunc TestB1(t *testing.T) { t.Fatal("red") }\nfunc TestB2(t *testing.T) { t.Fatal("red") }\nfunc TestKept(t *testing.T) {}\n')
        write(root, "go/run.sh", "#!/bin/bash\ngo test ./...\n")
        ex = executor_with(h, out.contract_ticket, root, monkeypatch)
        for command in ("go test ./...", "bash run.sh", "GOFLAGS=-count=1 go test ./..."):
            env = {"GOFLAGS": "", "GOCACHE": str(tmp_path / ".gocache")}
            ex._profile = lambda command=command: SimpleNamespace(commands={"test": SimpleNamespace(command=command)})  # type: ignore[method-assign]
            await ex._skip_other_go_tests("test", env)
            line = env.get("MIFAL_TEST_CMD", command)
            got = subprocess.run(line, shell=True, cwd=root / "go", capture_output=True, text=True, env={**os.environ, **env})
            assert got.returncode == 0, (command, got.stdout + got.stderr)
        # a work ticket keeps its own promise: TestA is not skipped for ticket `a`, TestB1/TestB2 are
        ex = executor_with(h, a, root, monkeypatch)
        env = {"GOFLAGS": "", "GOCACHE": str(tmp_path / ".gocache")}
        await ex._skip_other_go_tests("test", env)
        got = subprocess.run("go test ./...", shell=True, cwd=root / "go", capture_output=True, text=True, env={**os.environ, **env})
        assert got.returncode != 0 and "TestA" in got.stdout and "TestB1" not in got.stdout
        await h.rt.stop()

    asyncio.run(main())


def test_a_go_row_with_a_bracket_around_go_test_is_an_error_that_says_how_to_write_it(tmp_path):
    write(tmp_path, "go/store/note_test.go", GO_TEST)
    write(tmp_path, "go/go.mod", "module m\n")
    row = 'tests:\n  - {paths: ["go/**"], run: "(cd go; go test ./...)"}\n'
    contract = uc.parse(HEAD + promise("C1", "go/store/note_test.go::TestMove") + row)
    [error] = uc.check_checks(contract, tmp_path, None)
    assert error.startswith("contract.yaml line 2: C1: the `go test` command `(cd go; go test ./...)` can't be taken apart")
    assert "cd go && go test ./..." in error
    # the same row without the bracket runs
    fixed = uc.parse(HEAD + promise("C1", "go/store/note_test.go::TestMove") + ROW)
    assert uc.check_checks(fixed, tmp_path, None) == []


def test_two_playwright_promises_with_titles_that_end_alike_get_different_commands(tmp_path):
    write(tmp_path, "web/e2e/note.spec.ts", "import { test } from '@playwright/test'\ntest('moves a note', async () => {})\ntest('really moves a note', async () => {})\n")
    write(tmp_path, "web/package.json", '{"scripts": {"e2e": "playwright test"}}')
    contract = uc.UmbrellaContract.model_validate({"promises": [], "tests": [{"paths": ["web/**"], "run": "cd web && npx playwright test"}]})
    _, short = uc._command_for(contract, "web/e2e/note.spec.ts::moves a note", None, tmp_path)  # noqa: SLF001
    _, long = uc._command_for(contract, "web/e2e/note.spec.ts::really moves a note", None, tmp_path)  # noqa: SLF001
    assert "(?<!really )moves a note" in short[0].command and "(?<!" not in long[0].command
