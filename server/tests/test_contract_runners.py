"""Issue #1563: Go and Playwright promises of an autonomous umbrella: the command of one promise, the `GOFLAGS` skip that leaves
other tickets' Go tests out, and what `go test` output says. Tests that need `go` are skipped with a reason when it is missing."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from mifal.runtime import contract_runners as cr
from mifal.runtime import umbrella_contract as uc

needs_go = pytest.mark.skipif(shutil.which("go") is None, reason="go is not installed")


def test_the_names_of_a_go_test_file():
    text = "package a\nfunc TestA(t *testing.T) {}\nfunc TestMain(m *testing.M) {}\nfunc Testlower(t *testing.T) {}\nfunc Test_b(t *testing.T) {}\n// func TestC(\n"
    assert cr.go_tests(text) == ["TestA", "Test_b"]


def test_go_patterns():
    assert cr.go_pattern(["TestMove"]) == "^TestMove$"
    assert cr.go_pattern(["TestA", "TestB"]) == "^(TestA|TestB)$"
    assert cr.go_pattern(["TestMove/a b", "TestX"]) == "^TestMove$/^a_b$|^TestX$"
    assert " " not in cr.go_pattern(["TestMove/a b c"])


def test_the_command_of_a_go_promise_is_the_one_of_the_ticket_table():
    assert cr.go_command("go test ./...", ["TestMove"], "./store") == "go test -v -count=1 -run '^TestMove$' ./store"
    assert cr.go_command("go test ./...", ["TestA", "TestB"], ".") == "go test -v -count=1 -run '^(TestA|TestB)$' ."


def test_go_flags_stay_and_the_rest_of_the_base_goes():
    cmd = cr.go_command("GOFLAGS=-mod=vendor go test -race -tags integration -run Old -v -count=3 ./a ./b | tee out.log", ["TestA"], "./x")
    assert cmd == "GOFLAGS=-mod=vendor go test -v -count=1 -run '^TestA$' -race -tags integration ./x"
    assert cr.go_command("make test", ["TestA"], ".") is None


def test_the_command_of_a_playwright_promise_escapes_the_title_only():
    assert cr.playwright_command("npx playwright test", "e2e/note.spec.ts", "moves a note") == (
        "npx playwright test e2e/note.spec.ts -g '(^| )moves a note( @\\S+)*$'")
    assert cr.playwright_command("npx playwright test", "e2e/n.spec.ts", "a (b).c/d") == r"npx playwright test e2e/n.spec.ts -g '(^| )a \(b\)\.c\/d( @\S+)*$'"
    assert cr.playwright_command("npm run e2e", "e2e/n.spec.ts", None) == "npm run e2e -- e2e/n.spec.ts"


def shell_value(command: str, env: dict[str, str] | None = None) -> str:
    """The `GOFLAGS` a shell sees after `command` ran (the command ends in `printenv GOFLAGS`-like output)."""
    out = subprocess.run(["bash", "-c", command], capture_output=True, text=True, env={**os.environ, "GOFLAGS": "", **(env or {})}, check=True)
    return out.stdout.strip()


def test_add_go_skip_keeps_the_flags_and_joins_an_own_skip():
    assert cr.add_go_skip("", "^A$") == "-skip=^A$"
    assert cr.add_go_skip("-race -mod=vendor", "^A$") == "-race -mod=vendor -skip=^A$"
    assert cr.add_go_skip("-skip=^B$ -race", "^A$") == "-skip=^B$|^A$ -race"


@pytest.mark.parametrize("command, expect", [
    ("GOFLAGS= printenv GOFLAGS", "-skip=^A$"),
    ("GOFLAGS=-race printenv GOFLAGS", "-race -skip=^A$"),
    ('GOFLAGS="-race -tags x" printenv GOFLAGS', "-race -tags x -skip=^A$"),
    ("GOFLAGS='-mod=vendor' printenv GOFLAGS", "-mod=vendor -skip=^A$"),
    ("export GOFLAGS=-race; printenv GOFLAGS", "-race -skip=^A$"),
    ("(env GOFLAGS=-race printenv GOFLAGS)", "-race -skip=^A$"),
    ("X=-race; GOFLAGS=$X printenv GOFLAGS", "-race -skip=^A$"),
])
def test_skip_in_command_reaches_the_value_the_shell_passes_on(command, expect):
    assert shell_value(cr.skip_in_command(command, "^A$")) == expect


def test_a_command_without_goflags_is_unchanged():
    assert cr.skip_in_command("cd go && go test ./...", "^A$") == "cd go && go test ./..."


def test_go_output_is_classified():
    ok = "=== RUN   TestA\n--- PASS: TestA (0.00s)\nPASS\nok  \tm\t0.1s\n"
    assert cr.classify_go(0, ok, ok)[0] == "met"
    assert cr.classify_go(0, "ok  \tm\t0.1s [no tests to run]\n", "")[0] == "not_checked"
    assert cr.classify_go(0, "?   \tm\t[no test files]\n", "")[0] == "not_checked"
    assert cr.classify_go(0, "--- SKIP: TestA (0.00s)\nok m 0.1s\n", "")[0] == "not_checked"
    parent_skipped = "--- SKIP: TestA/x (0.00s)\n--- PASS: TestA (0.00s)\nok m 0.1s\n"
    assert cr.classify_go(0, parent_skipped, "")[0] == "not_checked"
    assert cr.classify_go(1, "--- FAIL: TestA (0.00s)\nFAIL\nFAIL\tm\t0.1s\n", "")[0] == "not_met"
    assert cr.classify_go(1, "FAIL\tm [build failed]\n", "")[0] == "not_met"
    assert cr.classify_go(1, "FAIL\tm [setup failed]\n", "")[0] == "not_checked"
    assert cr.classify_go(1, "panic: test timed out after 1s\nFAIL\tm\t1.0s\n", "")[0] == "not_checked"
    assert cr.classify_go(1, "go: go.mod file not found in current directory\n", "")[0] == "not_checked"


def test_a_playwright_run_that_could_not_start_is_not_checked():
    out = "Error: browserType.launch: Executable doesn't exist at /x\n"
    assert uc.classify("npx playwright test e2e/a.spec.ts", 1, out).state == "not_checked"
    assert uc.classify("npx playwright test e2e/a.spec.ts", 1, "1) a.spec.ts › moves\n  Error: expect(received)").state == "not_met"
    assert uc.classify("npx playwright test e2e/a.spec.ts -g 'x'", 1, "Error: No tests found").state == "not_checked"


# ---------------------------------------------------------------- real go

MOD = "module example.com/m\n\ngo 1.21\n"
GOOD = 'package store\nimport "testing"\nfunc TestMove(t *testing.T) {}\nfunc TestBad(t *testing.T) { t.Fatal("red") }\nfunc TestSkipped(t *testing.T) { t.Skip("later") }\n'


def make_module(tmp_path: Path) -> Path:
    (tmp_path / "go" / "store").mkdir(parents=True)
    (tmp_path / "go" / "go.mod").write_text(MOD)
    (tmp_path / "go" / "store" / "note_test.go").write_text(GOOD)
    return tmp_path


def run_go(root: Path, cmd: str, env: dict[str, str] | None = None) -> uc.PromiseResult:
    cwd = root / cmd[0]
    res = subprocess.run(cmd[1], shell=True, cwd=cwd, capture_output=True, text=True,
                         env={**os.environ, "GOFLAGS": "", "GOCACHE": str(root / ".gocache"), **(env or {})})
    return uc.classify(cmd[1], res.returncode, res.stdout + res.stderr)


def command_of(root: Path, check: str, base: str = "cd go && go test ./...") -> tuple[str, str]:
    contract = uc.UmbrellaContract(promises=[], tests=[])
    builds, cmds = uc._command_for(contract, check, base, root)  # noqa: SLF001
    assert builds == [] and len(cmds) == 1
    return cmds[0].cwd, cmds[0].command


@needs_go
def test_a_go_promise_is_met_not_met_or_not_checked(tmp_path):
    root = make_module(tmp_path)
    assert command_of(root, "go/store/note_test.go::TestMove") == ("go", "go test -v -count=1 -run '^TestMove$' ./store")
    assert run_go(root, command_of(root, "go/store/note_test.go::TestMove")).state == "met"
    assert run_go(root, command_of(root, "go/store/note_test.go::TestBad")).state == "not_met"
    assert run_go(root, command_of(root, "go/store/note_test.go::TestSkipped")).state == "not_checked"
    assert run_go(root, command_of(root, "go/store/note_test.go::TestNobody")).state == "not_checked"  # no matching test


@needs_go
def test_a_file_promise_runs_the_tests_of_the_file(tmp_path):
    root = make_module(tmp_path)
    (root / "go" / "store" / "other_test.go").write_text('package store\nimport "testing"\nfunc TestOther(t *testing.T) {}\n')
    cmd = command_of(root, "go/store/other_test.go")
    assert cmd[1] == "go test -v -count=1 -run '^TestOther$' ./store"
    assert run_go(root, cmd).state == "met"


@needs_go
def test_a_package_without_test_files_and_a_build_error(tmp_path):
    root = make_module(tmp_path)
    (root / "go" / "empty").mkdir()
    (root / "go" / "empty" / "a.go").write_text("package empty\n")
    res = subprocess.run("go test -v -count=1 -run '^TestX$' ./empty", shell=True, cwd=root / "go", capture_output=True, text=True,
                         env={**os.environ, "GOCACHE": str(root / ".gocache")})
    assert uc.classify("go test", res.returncode, res.stdout + res.stderr).state == "not_checked"
    (root / "go" / "store" / "broken_test.go").write_text("package store\nimport \"testing\"\nfunc TestBroken(t *testing.T) { missing() }\n")
    assert run_go(root, ("go", "go test -v -count=1 -run '^TestMove$' ./store")).state == "not_met"


@needs_go
@pytest.mark.parametrize("how", ["plain", "script", "own_goflags"])
def test_the_skip_leaves_a_red_test_out_in_every_form_of_the_test_command(tmp_path, how):
    root = make_module(tmp_path)
    skip = cr.go_pattern(["TestBad"])
    env = {"GOCACHE": str(root / ".gocache"), "GOFLAGS": cr.add_go_skip("", skip)}
    base = {"plain": "go test ./...", "script": "bash run.sh", "own_goflags": "GOFLAGS=-count=1 go test ./..."}[how]
    (root / "go" / "run.sh").write_text("#!/bin/bash\ngo test ./...\n")
    if how == "own_goflags":
        base = cr.skip_in_command(base, skip)
        env["GOFLAGS"] = ""  # the command overrides the environment, so the text carries the skip
    got = subprocess.run(base, shell=True, cwd=root / "go", capture_output=True, text=True, env={**os.environ, **env})
    assert got.returncode == 0, got.stdout + got.stderr
    unskipped = subprocess.run("go test ./...", shell=True, cwd=root / "go", capture_output=True, text=True,
                               env={**os.environ, "GOCACHE": env["GOCACHE"], "GOFLAGS": ""})
    assert unskipped.returncode != 0


@needs_go
def test_a_subtest_nobody_wrote_is_not_checked(tmp_path):
    root = make_module(tmp_path)
    (root / "go" / "store" / "sub_test.go").write_text(
        'package store\nimport "testing"\nfunc TestTable(t *testing.T) { t.Run("a case", func(t *testing.T) {}) }\n')
    ran = ("go", "go test -v -count=1 -run '^TestTable$/^a_case$' ./store")
    res = subprocess.run(ran[1], shell=True, cwd=root / "go", capture_output=True, text=True,
                         env={**os.environ, "GOFLAGS": "", "GOCACHE": str(root / ".gocache")})
    assert uc.classify(ran[1], res.returncode, res.stdout + res.stderr, expect="TestTable/a case").state == "met"
    gone = "go test -v -count=1 -run '^TestTable$/^nope$' ./store"
    res = subprocess.run(gone, shell=True, cwd=root / "go", capture_output=True, text=True,
                         env={**os.environ, "GOFLAGS": "", "GOCACHE": str(root / ".gocache")})
    assert uc.classify(gone, res.returncode, res.stdout + res.stderr, expect="TestTable/nope").state == "not_checked"


def test_a_subtest_needs_its_own_pass_line():
    out = "=== RUN   TestT\n--- PASS: TestT (0.00s)\nok  \tm\t0.1s\n"
    assert cr.classify_go(0, out, out, "TestT/nope")[0] == "not_checked"
    out2 = "--- PASS: TestT (0.00s)\n    --- PASS: TestT/a_case (0.00s)\nok  \tm\t0.1s\n"
    assert cr.classify_go(0, out2, out2, "TestT/a case")[0] == "met"


def test_a_playwright_command_stops_at_a_pipe_and_keeps_its_export_chain():
    assert cr.playwright_command("npx playwright test | tee out.log", "e2e/a.spec.ts", None) == "npx playwright test e2e/a.spec.ts"
    got = cr.playwright_command("export X=1 && npx playwright test > out.log 2>&1", "e2e/a.spec.ts", "moves")
    assert got == "export X=1 && npx playwright test e2e/a.spec.ts -g '(^| )moves( @\\S+)*$'"


def test_a_failing_assertion_that_says_already_used_is_not_met_for_vitest_and_jest():
    out = "AssertionError: email is already used\n"
    assert uc.classify("npx vitest run a.test.ts", 1, out).state == "not_met"
    assert uc.classify("npx jest a.test.js", 1, out).state == "not_met"
    assert uc.classify("npm run e2e -- a.spec.ts", 1, out).state == "not_met"
    assert uc.classify("npm run e2e -- a.spec.ts", 1, "Error: http://localhost:3000 is already used, make sure that nothing is running on the port",
                       playwright=True).state == "not_checked"


def test_a_go_command_keeps_an_export_prefix_as_text(tmp_path):
    (tmp_path / "go" / "store").mkdir(parents=True)
    (tmp_path / "go" / "go.mod").write_text(MOD)
    (tmp_path / "go" / "store" / "note_test.go").write_text(GOOD)
    contract = uc.UmbrellaContract(promises=[], tests=[])
    _, cmds = uc._command_for(contract, "go/store/note_test.go::TestMove", "export X=1 && cd go && go test ./...", tmp_path)  # noqa: SLF001
    assert [c.command for c in cmds] == ["export X=1 && go test -v -count=1 -run '^TestMove$' ./store"]


def test_a_jest_file_in_an_e2e_folder_without_an_import_still_gets_jest(tmp_path):
    (tmp_path / "test" / "e2e").mkdir(parents=True)
    (tmp_path / "test" / "e2e" / "api.test.js").write_text("test('a', () => { expect(1).toBe(1) })\n")
    contract = uc.UmbrellaContract(promises=[], tests=[])
    _, cmds = uc._command_for(contract, "test/e2e/api.test.js", "npx jest", tmp_path)  # noqa: SLF001
    assert cmds and "jest" in cmds[0].command and "api.test.js" in cmds[0].command


def test_a_playwright_command_keeps_variables_and_drops_a_file_descriptor_before_a_pipe():
    got = cr.playwright_command("npx playwright test 2>&1 | tee out.log", "e2e/a.spec.ts", None)
    assert got == "npx playwright test e2e/a.spec.ts"
    got = cr.playwright_command('export PATH="$PWD/node_modules/.bin:$PATH" && BASE=$URL npx playwright test', "e2e/a.spec.ts", None)
    assert got == 'export PATH="$PWD/node_modules/.bin:$PATH" && BASE=$URL npx playwright test e2e/a.spec.ts'
    got = cr.playwright_command(". ./env.sh >/dev/null && npx playwright test", "e2e/a.spec.ts", None)
    assert got == ". ./env.sh >/dev/null && npx playwright test e2e/a.spec.ts"


def test_a_go_command_keeps_an_assignment_with_a_variable_verbatim():
    got = cr.go_command("GOCACHE=$PWD/.cache go test ./...", ["TestA"], "./store")
    assert got == "GOCACHE=$PWD/.cache go test -v -count=1 -run '^TestA$' ./store"


@pytest.mark.parametrize("base", ["go vet ./...; go test ./...", "go vet ./... || go test ./...", "go vet ./...\ngo test ./..."])
def test_a_go_check_with_a_base_that_cannot_be_split_gives_no_command_and_the_error(tmp_path, base):
    (tmp_path / "go" / "store").mkdir(parents=True)
    (tmp_path / "go" / "go.mod").write_text(MOD)
    (tmp_path / "go" / "store" / "note_test.go").write_text(GOOD)
    contract = uc.UmbrellaContract(promises=[], tests=[])
    assert uc._command_for(contract, "go/store/note_test.go::TestMove", base, tmp_path) == ([], [])  # noqa: SLF001
    text = ("version: 1\npromises:\n  - id: C1\n    text: a\n    kind: new\n    check: go/store/note_test.go::TestMove\n")
    errors = uc.check_checks(uc.parse(text), tmp_path, base)
    assert len(errors) == 1 and "no command can run" in errors[0]


def _grep_matches(grep: str, title: str) -> bool:
    return re.search(grep, title) is not None  # the same regex Python and JavaScript read alike


def test_a_playwright_name_is_chosen_by_its_whole_title():
    text = "test('moves a note', async () => {})\ntest.only(\"moves a note back\", () => {})\ntest(`really moves a note`, () => {})\n"
    titles = cr.playwright_titles(text)
    assert titles == ["moves a note", "moves a note back", "really moves a note"]
    grep = cr.playwright_grep("moves a note", titles)
    assert _grep_matches(grep, "chromium note.spec.ts moves a note")
    assert _grep_matches(grep, "chromium note.spec.ts board moves a note @slow @ui")  # a describe before it, tags after
    assert not _grep_matches(grep, "chromium note.spec.ts moves a note back")
    assert not _grep_matches(grep, "chromium note.spec.ts really moves a note")
    assert _grep_matches(cr.playwright_grep("really moves a note", titles), "chromium note.spec.ts really moves a note")


def test_goflags_with_a_command_substitution_stays_a_command_that_runs(tmp_path):
    (tmp_path / "f").write_text("-count=1")
    for command in ("GOFLAGS=$(cat f) env", 'GOFLAGS="$(cat f) -v" env', "GOFLAGS=`cat f` env", "(GOFLAGS=${X:--v} env)"):
        out = cr.skip_in_command(command, "^TestA$") + " | grep ^GOFLAGS"
        done = subprocess.run(["bash", "-c", out], cwd=tmp_path, capture_output=True, text=True, timeout=60)
        assert done.returncode == 0, (out, done.stderr)
        assert "-skip=^TestA$" in done.stdout, out
    got = subprocess.run(["bash", "-c", cr.skip_in_command("GOFLAGS=$(cat f) env", "^TestA$") + " | grep ^GOFLAGS"], cwd=tmp_path,
                         capture_output=True, text=True, timeout=60).stdout
    assert got.strip() == "GOFLAGS=-count=1 -skip=^TestA$"  # what the command had stays
    assert cr.skip_in_command("GOFLAGS=$(cat f go test", "^TestA$") == "GOFLAGS=$(cat f go test"  # broken already: left as it is
    assert cr.skip_in_command("GOFLAGS=-race go test", "^TestA$") == "GOFLAGS='-race -skip=^TestA$' go test"


def test_a_go_command_with_a_bracket_open_before_go_test_cannot_be_taken_apart():
    assert cr.go_command("(cd go; go test ./...)", ["TestA"], "./store") is None
    assert cr.go_command("{ cd go; go test ./...; }", ["TestA"], "./store") is None
    assert cr.go_command("GOFLAGS=$(cat f) go test ./...", ["TestA"], "./store") is not None
