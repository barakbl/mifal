"""#1488: the merge stage's local checks look at a part the profile does not know yet: two branches that are fine alone and do
not build together (a Go function declared in both) fail the checks after the merge. Real git, fake GitHub, a stub `go`."""

from __future__ import annotations

import os

from api_helpers import ctx_of
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_manager import merge, merge_on  # noqa: F401  (merge_on: autouse fixture)
from test_merge_stage import Resolver, conflicting_pr, git, set_resolver, stage, stage_env  # noqa: F401  (fixtures and helpers)
from test_new_parts import GO_MOD, add_go, stub_tools

from mifal import merge_stage, profile
from mifal.schemas import PartCommand

def two_go_branches(live, number: int, branch_func: str) -> None:
    """main gets `go/a.go` (func Foo), the PR branch gets `go/b.go` (func `branch_func`): each builds alone."""
    conflicting_pr(live, number)
    root = ctx_of(live).project.root
    branch = f"mifal/issue-{number}"
    add_go(root, "package main\n\nfunc Foo() {}\n\nfunc main() {}\n")
    (root / "go" / "main.go").rename(root / "go" / "a.go")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "main brings the Go program")
    git(root, "push", "-q", "origin", "main")
    git(root, "checkout", "-q", branch)
    (root / "go").mkdir(exist_ok=True)
    (root / "go" / "go.mod").write_text(GO_MOD)
    (root / "go" / "b.go").write_text(f"package main\n\nfunc {branch_func}() {{}}\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "the branch brings its own Go file")
    git(root, "push", "-q", "origin", branch)
    git(root, "checkout", "-q", "main")
    # the profile knows the repo as it was before any Go: a Python part
    prof = profile.load_profile(ctx_of(live).project)
    prof.parts = [PartCommand(part="server", language="Python", kind="lint", command="uvx ruff check server", source="baseline")]
    profile.save_profile(ctx_of(live).project, prof)


def test_two_branches_that_do_not_build_together_fail_the_checks_after_the_merge(live, stage_env, monkeypatch):
    _, _, pushes = stage_env
    monkeypatch.setenv("PATH", f"{stub_tools(ctx_of(live).project.root.parent / 'bin')}{os.pathsep}{os.environ['PATH']}")
    two_go_branches(live, 701, "Foo")
    resolver = Resolver("# demo\nfrom main\nfrom the branch\n")
    set_resolver(live, resolver)
    root = ctx_of(live).project.root
    git(root, "fetch", "-q", "origin")
    before = git(root, "rev-parse", "origin/mifal/issue-701")

    assert merge(live, 701) == {701: "merge_failed"}

    assert len(resolver.requests) == 1 + merge_stage.MAX_CHECK_FIX_ROUNDS  # the conflict, then the fix rounds
    assert "redeclared in this block" in resolver.requests[-1].prompt
    assert "typecheck check of the parts the profile does not cover" in resolver.requests[-1].prompt
    assert pushes == []
    git(root, "fetch", "-q", "origin")
    assert git(root, "rev-parse", "origin/mifal/issue-701") == before
    assert stage(live, 701)["category"] == "conflict" and "local check red" in stage(live, 701)["detail"]


def test_the_same_two_branches_with_different_names_merge(live, stage_env, monkeypatch):
    monkeypatch.setenv("PATH", f"{stub_tools(ctx_of(live).project.root.parent / 'bin')}{os.pathsep}{os.environ['PATH']}")
    two_go_branches(live, 702, "Bar")
    set_resolver(live, Resolver("# demo\nfrom main\nfrom the branch\n"))

    assert merge(live, 702) == {702: "merged"}
