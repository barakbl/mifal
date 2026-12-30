"""#1488: a part that appears after the repo was explored (a Go program in `go/` with its own `go.mod`) gets checks.

The tools are stubs on PATH (`go`, `uvx`): no real one runs. Files only are read to find the parts; no model is called."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from engine_stubs import Harness, sh
from sqlmodel import Session
from test_parts import WEB_CMDS, make_repo
from test_phase6_profile import step_dir

from mifal import check_parts, part_checks, parts as parts_mod, profile
from mifal.config import Project, load_project
from mifal.db import make_engine
from mifal.explorer import check_script, materialize
from mifal.initialize import seed_repo
from mifal.runtime import part_step, part_trial
from mifal.runtime.checks_runner import ScriptCheckRunner
from mifal.schemas import CheckRunResult, DetectedCommand, ExplorerOutput, PartCommand, RepoProfile, RepoSettings
from mifal.settings import save_repo_settings

GO_MOD = "module example.com/tool\n\ngo 1.22\n"
GO_MAIN = "package main\n\nfunc main() {}\n"

GO_STUB = """#!/bin/sh
# a stub `go`: vet passes (it is scoped to the diff); `go test` compiles, and a top-level func declared twice does not build
case "$1" in
  vet) exit 0 ;;
  test)
    dups=$(cat ./*.go 2>/dev/null | grep -h '^func ' | sort | uniq -d)
    if [ -n "$dups" ]; then echo "./b.go:3:6: $dups redeclared in this block"; exit 1; fi
    case "$*" in *run*) exit 0 ;; esac
    MODE
    ;;
esac
exit 0
"""
MODES = {
    "ok": 'echo "ok  \texample.com/tool\t0.001s"; exit 0',
    "fail": 'echo "--- FAIL: TestSum (0.00s)"; echo FAIL; exit 1',
    "broken": 'echo "go: cannot find main module"; exit 1',
    "none": 'echo "?   \texample.com/tool\t[no test files]"; exit 0',
}


def stub_tools(bin_dir: Path, go_mode: str = "ok") -> Path:
    """`go` (see GO_STUB) and `uvx` (a linter that finds nothing) in `bin_dir`."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    for name, body in {"go": GO_STUB.replace("MODE", MODES[go_mode]), "uvx": "#!/bin/sh\nexit 0\n", "shellcheck": "#!/bin/sh\nexit 0\n"}.items():
        (bin_dir / name).write_text(body)
        (bin_dir / name).chmod(0o755)
    return bin_dir


def add_go(root: Path, body: str = GO_MAIN, folder: str = "go") -> None:
    (root / folder).mkdir(exist_ok=True)
    (root / folder / "go.mod").write_text(GO_MOD)
    (root / folder / "main.go").write_text(body)


@pytest.fixture
def proj(tmp_path: Path) -> Project:
    root = make_repo(tmp_path / "widgets")
    seed_repo(load_project(root))
    return load_project(root)


@pytest.fixture
def engine(proj):
    e = make_engine(proj.db_path)
    yield e
    e.dispose()


def explored(proj: Project, engine, tmp_path: Path) -> RepoProfile:
    """The repo as an explore leaves it: web + server + scripts, the per-part lint and typecheck scripts, `profile.parts`."""
    out = ExplorerOutput(summary_md="# widgets", commands=dict(WEB_CMDS), reviewers=["code"])
    materialize(proj, out, engine, step_dir(tmp_path))
    prof = profile.load_profile(proj)
    assert prof is not None and prof.parts
    return prof


def script_text(proj: Project, kind: str) -> str:
    prof = profile.load_profile(proj)
    return (proj.checks_dir / prof.commands[kind].check_path).read_text()


# -- the pure part: documents, unchecked code, the rows of a tree ------------------------------------------------------------


def test_documents_are_text_and_doc_files_only():
    for doc in ("README.md", "docs/a.rst", "notes.txt", "LICENSE", "CHANGELOG", "docs/guide.mdx"):
        assert part_checks.is_document(doc), doc
    for other in ("go/main.go", "logo.png", "requirements.txt", "requirements-dev.txt", "CMakeLists.txt", "package.json", "config.yml"):
        assert not part_checks.is_document(other), other
    assert part_checks.all_documents(["README.md", "docs/a.md"])
    assert not part_checks.all_documents(["README.md", "go/main.go"])
    assert not part_checks.all_documents([]) and not part_checks.all_documents(None)


def test_unchecked_names_the_part_and_counts_the_files(tmp_path):
    root = make_repo(tmp_path / "r")
    rows = parts_mod.plan_coverage(root, WEB_CMDS)
    changed = [f"go/f{i}.go" for i in range(38)] + ["go/go.mod", "README.md", "server/app.py"]
    # the Go part has no tests; the documents and the Python file (which has tests) are not named
    add_go(root)
    groups = part_checks.unchecked(changed, part_checks.refresh_rows(rows, root, WEB_CMDS, keep_removed=True), "test")
    assert part_checks.unchecked_text(groups) == "not checked: go/ (Go), 39 files"
    unknown = part_checks.unchecked(changed, rows, "lint")
    assert part_checks.unchecked_text(unknown) == "not checked: other files, 38 files"


def test_refresh_adds_a_new_part_and_drops_a_removed_one(tmp_path):
    root = make_repo(tmp_path / "r")
    old = parts_mod.plan_coverage(root, WEB_CMDS)
    add_go(root)
    new = part_checks.refresh_rows(old, root, WEB_CMDS, branch="mifal/issue-9")
    go = {r.kind: r for r in new if r.part == "go"}
    assert go["lint"].command == "go vet ./..." and go["lint"].source == "baseline" and go["lint"].pending_branch == "mifal/issue-9"
    assert go["typecheck"].command.startswith("go test -vet=off -run") and go["test"].source == "none" and go["test"].note == ""
    assert [r for r in new if r.part == "web"] == [r for r in old if r.part == "web"]  # the others are as they were
    shutil.rmtree(root / "go")
    assert part_checks.refresh_rows(new, root, WEB_CMDS) == old
    assert any(r.part == "go" for r in part_checks.refresh_rows(new, root, WEB_CMDS, keep_removed=True))  # delivery only adds


def test_usual_test_commands(tmp_path):
    (tmp_path / "go").mkdir()
    add_go(tmp_path)
    (tmp_path / "rs").mkdir()
    (tmp_path / "rs" / "Cargo.toml").write_text('[package]\nname = "x"\n')
    (tmp_path / "js").mkdir()
    (tmp_path / "js" / "package.json").write_text(json.dumps({"scripts": {"test": "vitest"}}))
    by_dir = {p.dir: parts_mod.usual_test_command(p, tmp_path) for p in parts_mod.detect_parts(tmp_path)}
    assert by_dir == {"go": "go test ./...", "rs": "cargo test", "js": "npm test"}


# -- the summary: documents only, unchecked code only, both ----------------------------------------------------------


def ctx_of(tmp_path: Path, rows: list[PartCommand], kind: str, changed: list[str], command: str = "",
           labels_cmd: str | None = "same") -> part_step.PartsCtx:
    return part_step.PartsCtx(kind, rows, RepoProfile(status="unverified", parts=rows), changed, tmp_path, command, "widgets",
                              labels_cmd=command if labels_cmd == "same" else labels_cmd)


def skipped(summary: str) -> CheckRunResult:
    return CheckRunResult(status="pass", summary=summary, details={"skipped": True, "parts": []})


def test_summary_only_documents_says_docs_only(tmp_path):
    rows = parts_mod.plan_coverage(make_repo(tmp_path / "r"), WEB_CMDS)
    got = part_step.finish(ctx_of(tmp_path, rows, "lint", ["README.md", "docs/a.md"]), skipped(part_step.DOCS_ONLY), None)
    assert got is not None and got.summary == "skipped: no code changed (docs only)" and "not_checked" not in got.details


def test_summary_only_unchecked_code_never_says_docs_only(tmp_path):
    root = make_repo(tmp_path / "r")
    rows = part_checks.refresh_rows(parts_mod.plan_coverage(root, WEB_CMDS), root, WEB_CMDS)
    add_go(root)
    # a rows list that knows no Go part, with a script that says "docs only" (an old or edited one)
    changed = [f"go/f{i}.go" for i in range(38)]
    got = part_step.finish(ctx_of(tmp_path, rows, "lint", changed), skipped(part_step.DOCS_ONLY), None)
    assert got is not None
    assert "docs only" not in got.summary
    assert got.summary == "skipped: no part's files changed · not checked: other files, 38 files"
    assert got.details["not_checked"] == [{"part": "other files", "files": 38}]


def test_summary_with_documents_and_unchecked_code_names_only_the_code(tmp_path):
    root = make_repo(tmp_path / "r")
    rows = parts_mod.plan_coverage(root, WEB_CMDS)
    add_go(root)
    with_go = part_checks.refresh_rows(rows, root, WEB_CMDS)
    got = part_step.finish(ctx_of(tmp_path, with_go, "test", ["README.md", "go/main.go", "go/go.mod", "docs/a.md"]),
                           CheckRunResult(status="pass", summary="Tests passed", details={}), None)
    assert got is not None
    assert got.summary == "Tests passed · not checked: go/ (Go), 2 files"  # the two documents are not counted


def test_a_passing_test_step_names_the_parts_it_tested(tmp_path):
    rows = parts_mod.plan_coverage(make_repo(tmp_path / "r"), WEB_CMDS)
    ctx = ctx_of(tmp_path, rows, "test", ["server/app.py"], WEB_CMDS["test"].command)
    got = part_step.finish(ctx, CheckRunResult(status="pass", summary="Tests passed", details={}), None)
    assert got is not None and got.summary == "Tests passed (server/, web/)"
    one = [r for r in rows if r.part == "server"]
    got = part_step.finish(ctx_of(tmp_path, one, "test", ["server/app.py"], "cd server && pytest"),
                           CheckRunResult(status="pass", summary="Tests passed", details={}), None)
    assert got is not None and got.summary == "Tests passed"  # one part: nothing to name


def test_a_narrowed_test_step_names_only_the_parts_of_the_command_it_ran(tmp_path):
    rows = parts_mod.plan_coverage(make_repo(tmp_path / "r"), WEB_CMDS)
    ok = CheckRunResult(status="pass", summary="Tests passed", details={})
    # a web-only change: MIFAL_TEST_CMD runs the web tests only, so "server/" must not be named
    narrowed = ctx_of(tmp_path, rows, "test", ["web/src/a.ts"], WEB_CMDS["test"].command, labels_cmd="cd web && npm test -- a.test.ts")
    assert part_step._main_labels(narrowed) == ["web/"]
    assert part_step.finish(narrowed, ok, None).summary == "Tests passed"
    # selected tests with no command of their own: no part can be named
    mapped = ctx_of(tmp_path, rows, "test", ["server/app.py"], WEB_CMDS["test"].command, labels_cmd=None)
    assert part_step._main_labels(mapped) == [] and part_step.finish(mapped, ok, None).summary == "Tests passed"
    # an extra part that ran is still named next to the narrowed run
    extra = part_step.Extra(ran=["go/"], tested={("go", "Go")})
    got = part_step.finish(mapped, ok, extra)
    assert got.summary == "Tests passed · also ran the tests of go/", got.summary


def test_no_test_ran_keeps_its_reason_when_an_uncovered_part_ran_its_tests(tmp_path):  # #1498
    rows = parts_mod.plan_coverage(make_repo(tmp_path / "r"), WEB_CMDS)
    ctx = ctx_of(tmp_path, rows, "test", ["server/app.py"], WEB_CMDS["test"].command, labels_cmd=None)
    nothing = CheckRunResult(status="pass", summary="No test ran: `tests/e2e/test_x.py` skipped itself.", details={})
    got = part_step.finish(ctx, nothing, part_step.Extra(ran=["go/"], tested={("go", "Go")}), ran_nothing=True)
    assert got is not None and got.summary == (
        "No test ran: `tests/e2e/test_x.py` skipped itself. · also ran the tests of go/"), got.summary
    assert "Tests passed" not in got.summary
    # an extra part with a summary that ran nothing: never "Tests passed ()"
    got = part_step.finish(ctx, nothing, part_step.Extra(summary="go/ has no test command"), ran_nothing=True)
    assert got is not None and got.summary.startswith("No test ran:") and "Tests passed" not in got.summary
    got = part_step.finish(ctx, skipped("No test command detected; nothing to run"), part_step.Extra(summary="go/ has no test"))
    assert got is not None and "()" not in got.summary and got.summary.startswith("go/ has no test")


def test_a_whole_command_rerun_is_not_a_skipped_main_run(tmp_path):  # #1498
    rows = parts_mod.plan_coverage(make_repo(tmp_path / "r"), WEB_CMDS)
    ctx = ctx_of(tmp_path, rows, "test", ["server/app.py"], WEB_CMDS["test"].command)
    ok = CheckRunResult(status="pass", summary="Tests passed", details={})
    got = part_step.finish(ctx, ok, None, ran_nothing=False)
    assert got is not None and got.summary == "Tests passed (server/, web/)"


# -- the profile follows the parts -------------------------------------------------------------------------------------------


def test_a_new_part_updates_the_scripts_and_is_offered_tests(proj, engine, tmp_path):
    explored(proj, engine, tmp_path)
    assert "go vet" not in script_text(proj, "lint")
    add_go(proj.root)
    rows, notes = profile.sync_parts(proj, proj.root, sha="abc")
    assert "go vet ./..." in script_text(proj, "lint") and "go test -vet=off" in script_text(proj, "typecheck")
    assert any("covers every part" in n for n in notes)
    prof = profile.load_profile(proj)
    assert prof.parts_sha == "abc" and {r.part for r in prof.parts} >= {"go"}
    assert prof.coverage_notice is not None and any("go/ (Go) has no tests configured" in n for n in prof.coverage_notice.notes)
    assert (proj.checks_dir / ".history").is_dir()  # the old script text is kept
    # nothing changes the second time
    again, notes = profile.sync_parts(proj, proj.root, sha="abc")
    assert notes == [] and again == rows


def test_an_edited_script_is_kept_and_the_new_text_is_offered(proj, engine, tmp_path):
    explored(proj, engine, tmp_path)
    path = proj.checks_dir / profile.load_profile(proj).commands["lint"].check_path
    mine = path.read_text() + "\necho 'my own line' >&2\n"
    path.write_text(mine)
    add_go(proj.root)
    profile.sync_parts(proj, proj.root, sha="abc")
    assert path.read_text() == mine
    [update] = profile.load_profile(proj).pending_check_updates
    assert update.kind == "lint" and "go vet ./..." in (proj.root / update.new_text_path).read_text()
    with Session(make_engine(proj.db_path)) as session:
        assert profile.accept_check_update(proj, session, update.id)
    assert "go vet ./..." in path.read_text()


def test_an_edited_script_still_does_not_cover_a_part_the_profile_learns_later(proj, engine, tmp_path):
    explored(proj, engine, tmp_path)
    path = proj.checks_dir / profile.load_profile(proj).commands["lint"].check_path
    path.write_text(path.read_text() + "\necho 'my own line' >&2\n")
    add_go(proj.root)
    profile.sync_parts(proj, proj.root, sha="abc")  # delivery: the profile now lists go, the kept script does not
    prof = profile.load_profile(proj)
    assert any(r.part == "go" and r.kind == "lint" for r in prof.parts)
    rows = part_checks.refresh_rows(prof.parts, proj.root, {})
    ctx = part_step.PartsCtx("lint", rows, prof, ["go/main.go"], tmp_path, prof.commands["lint"].command, "widgets")
    assert part_step.render_script(ctx, path) == path  # kept as it is
    todo = part_checks.uncovered(ctx.rows, "lint", ctx.command, ctx.changed, script_parts=ctx.script_parts)
    assert [r.part for r in todo] == ["go"]
    # a script mifal wrote covers what the profile lists
    assert "go" in {p for p, _ in check_parts.script_covers(check_script("lint", prof.commands["lint"].command, "widgets", rows))}


def test_removing_a_part_removes_its_checks(proj, engine, tmp_path):
    explored(proj, engine, tmp_path)
    add_go(proj.root)
    profile.sync_parts(proj, proj.root, sha="one")
    assert "go vet" in script_text(proj, "lint")
    shutil.rmtree(proj.root / "go")
    rows, _ = profile.sync_parts(proj, proj.root, sha="two")
    assert not any(r.part == "go" for r in rows)
    assert "go vet" not in script_text(proj, "lint") and "go test -vet=off" not in script_text(proj, "typecheck")
    assert not any(r.part == "go" for r in profile.load_profile(proj).parts)


def go_only_repo(proj: Project, engine, tmp_path: Path) -> Path:
    out = ExplorerOutput(summary_md="# w", commands={"lint": DetectedCommand(command="cd go && go vet ./...", confidence="high")}, reviewers=["code"])
    for folder in ("web", "scripts", "server"):
        shutil.rmtree(proj.root / folder)
    add_go(proj.root)
    materialize(proj, out, engine, step_dir(tmp_path))
    path = proj.checks_dir / profile.load_profile(proj).commands["lint"].check_path
    assert path.is_file()
    return path


def test_the_command_and_script_lose_the_folder_of_a_removed_part(proj, engine, tmp_path):
    path = go_only_repo(proj, engine, tmp_path)
    shutil.rmtree(proj.root / "go")
    (proj.root / "x").mkdir()
    (proj.root / "x" / "pyproject.toml").write_text('[project]\nname = "x"\n')  # the repo still has a part: Python
    profile.sync_parts(proj, proj.root, sha="two")
    assert "go vet" not in path.read_text() and "uvx ruff" in path.read_text()
    assert "go" not in profile.load_profile(proj).commands["lint"].command.split()


def test_a_rebuilt_command_keeps_the_folder_each_part_runs_in(proj, engine, tmp_path):
    path = go_only_repo(proj, engine, tmp_path)
    add_go(proj.root, folder="tools")
    profile.sync_parts(proj, proj.root, sha="one")
    shutil.rmtree(proj.root / "go")
    profile.sync_parts(proj, proj.root, sha="two")
    command = profile.load_profile(proj).commands["lint"].command
    assert command == "(cd tools && go vet ./...)", command
    assert "go vet" in path.read_text()


def test_the_offered_script_for_an_edited_kind_with_no_part_left_prints_a_result(proj, engine, tmp_path):
    path = go_only_repo(proj, engine, tmp_path)
    path.write_text(path.read_text() + "\necho 'mine' >&2\n")
    shutil.rmtree(proj.root / "go")
    (proj.root / "docs" / "a.md").write_text("# a\n")
    profile.sync_parts(proj, proj.root, sha="two")
    [update] = profile.load_profile(proj).pending_check_updates
    offered = tmp_path / "offered.sh"
    offered.write_text((proj.root / update.new_text_path).read_text())
    done = subprocess.run(["bash", str(offered)], capture_output=True, text=True, timeout=30)
    got = json.loads(done.stdout)
    assert got["status"] == "pass" and got["details"]["skipped"] is True


def test_a_kind_with_no_part_left_loses_its_script_and_command(proj, engine, tmp_path):
    path = go_only_repo(proj, engine, tmp_path)
    shutil.rmtree(proj.root / "go")
    (proj.root / "docs" / "a.md").write_text("# a\n")
    profile.sync_parts(proj, proj.root, sha="two")
    assert not path.exists() and "lint" not in profile.load_profile(proj).commands
    assert list((proj.checks_dir / ".history").glob(path.name + ".*"))  # the old text is kept


def test_delivery_adds_pending_rows_and_the_base_confirms_them(proj, engine, tmp_path):
    explored(proj, engine, tmp_path)
    add_go(proj.root)
    profile.sync_parts(proj, proj.root, branch="mifal/issue-5")  # the run delivered: the part is the branch's
    assert {r.pending_branch for r in profile.load_profile(proj).parts if r.part == "go"} == {"mifal/issue-5"}
    base = proj.root.parent / "base"
    base.mkdir()
    shutil.copytree(proj.root / "web", base / "web")  # the base has no Go yet and the branch is still open
    shutil.copytree(proj.root / "server", base / "server")
    shutil.copytree(proj.root / "scripts", base / "scripts")
    profile.sync_parts(proj, base, sha="b1", branch_alive=lambda b: True)
    assert any(r.part == "go" for r in profile.load_profile(proj).parts)  # kept while its branch exists: no flapping
    profile.sync_parts(proj, base, sha="b2", branch_alive=lambda b: False)
    assert not any(r.part == "go" for r in profile.load_profile(proj).parts)  # the branch is gone and never merged
    profile.sync_parts(proj, proj.root, branch="mifal/issue-5")
    profile.sync_parts(proj, proj.root, sha="b3")  # merged: the base has go/
    assert {r.pending_branch for r in profile.load_profile(proj).parts if r.part == "go"} == {""}


# -- trying the usual test command ---------------------------------------------------------------------------------------------


def git_repo_with_go(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    sh("git", "init", "-b", "main", cwd=root)
    sh("git", "config", "user.email", "t@example.com", cwd=root)
    sh("git", "config", "user.name", "Test", cwd=root)
    add_go(root)
    sh("git", "add", "-A", cwd=root)
    sh("git", "commit", "-m", "init", cwd=root)
    return root


@pytest.mark.parametrize("mode,ok,failed,reason", [
    ("ok", True, False, ""), ("fail", False, True, "exits with 1"), ("broken", False, False, "cannot find main module"),
    ("none", False, False, "it found no tests"),
])
def test_trying_go_tests_in_a_throwaway_worktree(tmp_path, monkeypatch, mode, ok, failed, reason):
    monkeypatch.setenv("PATH", f"{stub_tools(tmp_path / 'bin', mode)}{os.pathsep}{os.environ['PATH']}")
    root = git_repo_with_go(tmp_path)
    part = parts_mod.Part("go", "Go", "go.mod")

    async def go():
        with part_trial.throwaway_worktree(root, tmp_path / "trial") as tree:
            assert (tree / "go" / "go.mod").is_file()
            return await part_trial.try_command(tree, part, "go test ./...", dict(os.environ), 60)

    trial = asyncio.run(go())
    assert (trial.ok, trial.tests_failed) == (ok, failed) and reason in trial.reason
    assert not (tmp_path / "trial").exists()  # the worktree is gone again
    assert "trial" not in sh("git", "worktree", "list", cwd=root)


def test_a_missing_tool_is_a_reason_not_a_failure(tmp_path):
    trial = part_trial.classify("cargo test", 127, "bash: cargo: command not found")
    assert not trial.ok and not trial.tests_failed and trial.reason == "`cargo` is not installed here"
    assert part_trial.classify("cargo test", 101, "test result: FAILED. 1 passed; 1 failed").tests_failed
    assert part_trial.classify("npm test", 1, "Error: something").tests_failed is False
    assert part_trial.classify("npm test", None, "", timed_out=True, timeout_s=9).reason == "timed out after 9 s"


# -- a ticket that brings the part: Lint, Typecheck and Run tests of that ticket cover it ----------------------------------


def commit_repo_files(h: Harness) -> None:
    make_repo(h.tmp / "scratch")  # the layout: web, server, scripts, docs
    for name in ("server", "web", "scripts", "docs"):
        shutil.copytree(h.tmp / "scratch" / name, h.root / name)
    sh("git", "add", "-A", cwd=h.root)
    sh("git", "commit", "-m", "layout", cwd=h.root)
    sh("git", "push", "origin", "main", cwd=h.root)


def coder_adds(files: dict[str, str]) -> dict:
    return {"match": {"role": "coder"}, "edits": [{"path": p, "content": c} for p, c in files.items()]}


def ticket_with_go(tmp_path: Path, monkeypatch, *, go_mode: str = "ok", files: dict[str, str] | None = None, tests_in: str = "local"):
    monkeypatch.setenv("PATH", f"{stub_tools(tmp_path / 'bin', go_mode)}{os.pathsep}{os.environ['PATH']}")
    out = ExplorerOutput(summary_md="# widgets", reviewers=["code"], commands={
        "test": DetectedCommand(command="(cd server && python3 -c pass)", confidence="high"),
    })

    async def main():
        h = Harness(tmp_path / "h", responses=[coder_adds(files or {"go/go.mod": GO_MOD, "go/main.go": GO_MAIN})])
        h.ports.checks = ScriptCheckRunner()
        commit_repo_files(h)
        shutil.rmtree(h.root / "web")  # a Python repo (server/, scripts/) that is about to get a Go program
        sh("git", "rm", "-rq", "web", cwd=h.root)
        sh("git", "commit", "-qm", "no web", cwd=h.root)
        sh("git", "push", "origin", "main", cwd=h.root)
        materialize(h.project, out, h.engine, step_dir(tmp_path))
        before = profile.load_profile(h.project)
        assert before is not None and not any(r.part == "go" for r in before.parts)
        if tests_in != "local":
            save_repo_settings(h.project, RepoSettings(tests_in=tests_in))
            h.rt = h.make_runtime()
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle(90)
        rec = h.record(n)
        steps = {s.node_name: s for s in rec.steps}
        await h.rt.stop()
        return h, rec, steps

    return asyncio.run(main())


def test_the_ticket_that_brings_go_is_linted_typechecked_and_tested_as_go(tmp_path, monkeypatch):
    h, rec, steps = ticket_with_go(tmp_path, monkeypatch)
    assert rec.status == "succeeded", rec.error
    lint, typecheck, tests = steps["Lint"], steps["Typecheck"], steps["Run tests"]
    assert "Go" in lint.summary and "docs only" not in lint.summary and "go vet ./..." in json.dumps(read_result(h, rec, lint))
    assert typecheck.status == "succeeded" and typecheck.summary and "skipped" not in typecheck.summary and "Go" in typecheck.summary
    assert tests.summary == "Tests passed (server/, go/)", tests.summary
    parts = read_result(h, rec, tests)["details"]["parts"]
    assert [(p["part"], p["status"]) for p in parts] == [("go", "pass")]


def test_under_tests_in_ci_the_summary_still_names_the_code_no_check_looked_at(tmp_path, monkeypatch):
    h, rec, steps = ticket_with_go(tmp_path, monkeypatch, tests_in="ci")
    assert rec.status == "succeeded", rec.error
    tests = steps["Run tests"]
    assert tests.summary.startswith("Tests run in CI"), tests.summary
    assert "not checked: go/ (Go), 2 files" in tests.summary and "docs only" not in tests.summary
    # the step ends as skipped, yet the text reaches the PR text and the next reviewers' brief (#1488)
    from types import SimpleNamespace

    from mifal.runtime import brief
    from mifal.runtime.deliver import pr_body

    assert tests.status == "skipped"
    body = pr_body(SimpleNamespace(paths=h.paths), rec)  # type: ignore[arg-type]
    row = next(line for line in body.splitlines() if line.startswith("| Run tests |"))
    assert "| skipped |" in row and "not checked: go/ (Go), 2 files" in row
    after = max(s.index for s in rec.steps) + 1
    ctx = SimpleNamespace(run=rec, role="reviewer", step=SimpleNamespace(index=after), run_dir=h.paths.run_dir(rec.ticket, rec.seq))
    entries = [full for full, _short in brief._progress(ctx)]  # type: ignore[arg-type]
    mine = next(e for e in entries if "Run tests" in e.splitlines()[0])
    assert "not checked: go/ (Go), 2 files" in mine and "**skipped**" in mine


def test_a_skipped_check_without_the_text_stays_out_of_the_pr_checks_table(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from mifal.runtime.deliver import pr_body

    h, rec, steps = ticket_with_go(tmp_path, monkeypatch, tests_in="ci")
    tests = steps["Run tests"]
    tests.summary = "Tests run in CI"
    body = pr_body(SimpleNamespace(paths=h.paths), rec)  # type: ignore[arg-type]
    assert not any(line.startswith("| Run tests | skipped") for line in body.splitlines())


def read_result(h: Harness, rec, step) -> dict:
    return json.loads((h.paths.step_dir(rec.ticket, rec.seq, step.id) / "result.json").read_text())


def test_go_tests_that_fail_in_the_bringing_ticket_fail_its_tests_step(tmp_path, monkeypatch):
    h, rec, steps = ticket_with_go(tmp_path, monkeypatch, go_mode="fail")
    tests = next(s for s in rec.steps if s.node_name == "Run tests")
    assert tests.outcome == "fail" and "Tests failed: go/ (Go)" in tests.summary and "--- FAIL" in tests.summary + json.dumps(read_result(h, rec, tests))


def test_go_tests_that_cannot_run_are_a_notice_and_the_ticket_goes_on(tmp_path, monkeypatch):
    h, rec, steps = ticket_with_go(tmp_path, monkeypatch, go_mode="broken")
    assert rec.status == "succeeded", rec.error
    tests = steps["Run tests"]
    assert tests.status == "succeeded" and tests.outcome == "pass"
    assert tests.summary == "Tests passed · not checked: go/ (Go), 2 files: `go test ./...` exits with 1: go: cannot find main module"


def test_the_runner_skips_a_part_whose_folder_is_gone_and_says_so(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", f"{stub_tools(tmp_path / 'bin')}{os.pathsep}{os.environ['PATH']}")
    root = make_repo(tmp_path / "r")
    add_go(root)
    rows = parts_mod.plan_coverage(root, WEB_CMDS)
    shutil.rmtree(root / "go")
    script = tmp_path / "lint.sh"
    script.write_text(check_script("lint", WEB_CMDS["lint"].command, "r", rows))
    listing = tmp_path / "changed.txt"
    listing.write_text("go/main.go\nserver/app.py\n")
    done = subprocess.run(["bash", str(script)], cwd=root, capture_output=True, text=True, timeout=60,
                          env={**os.environ, "MIFAL_CHANGED_FILES": str(listing)})
    got = json.loads(done.stdout)
    by = {p["part"]: p["status"] for p in got["details"]["parts"]}
    assert by["go"] == "skipped" and got["status"] == "pass"


def test_the_runner_says_docs_only_only_for_documents(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", f"{stub_tools(tmp_path / 'bin')}{os.pathsep}{os.environ['PATH']}")
    root = make_repo(tmp_path / "r")
    rows = parts_mod.plan_coverage(root, WEB_CMDS)
    script = tmp_path / "lint.sh"
    script.write_text(check_script("lint", WEB_CMDS["lint"].command, "r", rows))

    def summary(*changed: str) -> str:
        listing = tmp_path / "changed.txt"
        listing.write_text("".join(f"{f}\n" for f in changed))
        done = subprocess.run(["bash", str(script)], cwd=root, capture_output=True, text=True, timeout=60,
                              env={**os.environ, "MIFAL_CHANGED_FILES": str(listing)})
        return json.loads(done.stdout)["summary"]

    assert summary("README.md", "docs/a.md") == "skipped: no code changed (docs only)"
    assert summary("README.md", "go/main.go") == "skipped: no part's files changed"


# -- the runtime job: the base moved, or a run delivered ------------------------------------------------------------------------


def base_moved_with_go(tmp_path: Path, monkeypatch, go_mode: str):
    """A Harness repo that was explored (web, server, scripts) and whose base then gained `go/`."""
    monkeypatch.setenv("PATH", f"{stub_tools(tmp_path / 'bin', go_mode)}{os.pathsep}{os.environ['PATH']}")
    h = Harness(tmp_path / "h")
    commit_repo_files(h)
    out = ExplorerOutput(summary_md="# widgets", commands=dict(WEB_CMDS), reviewers=["code"])
    materialize(h.project, out, h.engine, step_dir(tmp_path))
    add_go(h.root)
    sh("git", "add", "-A", cwd=h.root)
    sh("git", "commit", "-qm", "a Go program", cwd=h.root)
    sh("git", "push", "origin", "main", cwd=h.root)
    return h


def test_the_base_moving_adds_the_part_and_a_working_test_command_is_kept(tmp_path, monkeypatch):
    h = base_moved_with_go(tmp_path, monkeypatch, "ok")
    assert asyncio.run(h.rt._parts_sync.run()) is True
    prof = profile.load_profile(h.project)
    go = {r.kind: r for r in prof.parts if r.part == "go"}
    assert go["test"].extra and go["test"].source == "repo" and go["test"].command == "go test ./..."
    assert prof.parts_sha == sh("git", "rev-parse", "origin/main", cwd=h.root)
    assert "go vet ./..." in (h.project.checks_dir / prof.commands["lint"].check_path).read_text()
    assert not any("go/ (Go) has no tests" in n for n in prof.coverage_notice.notes)
    assert asyncio.run(h.rt._parts_sync.run()) is False  # the same commit again: nothing to do
    # an explore plans the parts again and keeps what was proved
    from mifal.explorer import carry_extra
    replanned = parts_mod.plan_coverage(h.root, {})
    assert next(r for r in replanned if r.part == "go" and r.kind == "test").source == "none"
    assert next(r for r in carry_extra(replanned, prof.parts) if r.part == "go" and r.kind == "test").extra


def test_a_test_command_that_does_not_work_is_a_notice_with_the_reason(tmp_path, monkeypatch):
    h = base_moved_with_go(tmp_path, monkeypatch, "broken")
    assert asyncio.run(h.rt._parts_sync.run()) is True
    prof = profile.load_profile(h.project)
    test = next(r for r in prof.parts if r.part == "go" and r.kind == "test")
    assert not test.extra and test.source == "none" and test.note.startswith(part_checks.TRIED)
    [note] = [n for n in prof.coverage_notice.notes if n.startswith("go/ (Go) has no tests")]
    assert note == "go/ (Go) has no tests configured: tried `go test ./...`: exits with 1: go: cannot find main module"
    assert asyncio.run(h.rt._parts_sync.run()) is False  # not tried again until the next explore
    assert part_checks.untried_test_rows(prof.parts, h.root) == []


def test_a_command_that_names_no_tool_does_not_vouch_for_a_part_that_is_new_in_the_ticket(tmp_path):
    root = make_repo(tmp_path / "r")
    old = parts_mod.plan_coverage(root, {})
    add_go(root)
    rows = part_checks.refresh_rows(old, root, {})
    assert part_checks.new_parts(old, rows) == {("go", "Go")}
    changed = ["go/main.go", "go/go.mod"]
    new = ctx_of(tmp_path, rows, "lint", changed, "make lint")
    new.new_parts = part_checks.new_parts(old, rows)
    text, groups = part_step._not_checked(new, None)  # noqa: SLF001
    assert text == "not checked: go/ (Go), 2 files" and groups == [{"part": "go/ (Go)", "files": 2}]
    # the same repo when the profile knew the part before: as it is today
    known = ctx_of(tmp_path, rows, "lint", changed, "make lint")
    known.new_parts = part_checks.new_parts(rows, rows)
    assert known.new_parts == set() and part_step._not_checked(known, None) == ("", [])  # noqa: SLF001
    # a command that names its tool reaches the part (or not) by itself, as before
    named = ctx_of(tmp_path, rows, "lint", changed, "go vet ./...")
    named.new_parts = part_checks.new_parts(old, rows)
    assert part_step._not_checked(named, None) == ("", [])  # noqa: SLF001
    # a part this ticket brought, kept as pending by its branch, is still new in the feedback round
    pending = [r.model_copy(update={"pending_branch": "mifal/issue-9"}) if r.part == "go" else r for r in rows]
    assert part_checks.new_parts(pending, rows, "mifal/issue-9") == {("go", "Go")}
    assert part_checks.new_parts(pending, rows, "mifal/issue-10") == set()


def test_exploring_again_keeps_a_proven_test_row_when_the_only_new_row_is_the_parts_own_script(tmp_path):
    from mifal.explorer import carry_extra

    root = tmp_path / "r"
    (root / "web").mkdir(parents=True)
    (root / "web" / "package.json").write_text(json.dumps({"scripts": {"test": "vitest"}}))
    own = parts_mod.plan_coverage(root, {})
    web_test = next(r for r in own if r.part == "web" and r.kind == "test")
    assert web_test.source == "repo" and web_test.command == "npm test"
    proved = [web_test.model_copy(update={"extra": True})]
    assert next(r for r in carry_extra(own, proved, root, {}) if r.kind == "test").extra
    # without the folder, as the old call had it: lost
    assert not next(r for r in carry_extra(own, proved) if r.kind == "test").extra
    # a repo-wide command that names the part is the repo's word now
    cmds = {"test": DetectedCommand(command="cd web && npm test -- --run", confidence="high")}
    named = parts_mod.plan_coverage(root, cmds)
    assert not next(r for r in carry_extra(named, proved, root, cmds) if r.kind == "test").extra
    # the command of the part changed: not proved any more
    other = [web_test.model_copy(update={"extra": True, "command": "pnpm test"})]
    assert not next(r for r in carry_extra(own, other, root, {}) if r.kind == "test").extra
