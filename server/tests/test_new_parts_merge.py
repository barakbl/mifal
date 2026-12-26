"""#1488: the merge stage's local checks look at a part the profile does not know yet: two branches that are fine alone and do
not build together (a Go function declared in both) fail the checks after the merge. Real git, fake GitHub, a stub `go`."""

from __future__ import annotations

import os

from api_helpers import ctx_of
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_manager import merge, merge_on  # noqa: F401  (merge_on: autouse fixture)
from test_merge_manager import seed
from test_merge_stage import Resolver, conflicting_pr, git, set_resolver, stage, stage_env  # noqa: F401  (fixtures and helpers)
from test_new_parts import GO_MOD, add_go, stub_tools

from mifal import merge_stage, profile
from mifal.schemas import PartCommand

def two_go_branches(live, number: int, branch_func: str, *, conflict: bool = True, learned: bool = False,
                   red_base: bool = False) -> None:
    """main gets `go/a.go` (func Foo), the PR branch gets `go/b.go` (func `branch_func`): each builds alone.
    `red_base`: main does not build on its own. `conflict`: the branch also conflicts with main in README.md (else it rebases cleanly). `learned`: delivery of the first
    Go ticket has put `go` into `profile.parts` before this merge (the profile's commands still do not run it)."""
    if conflict:
        conflicting_pr(live, number)
    else:
        seed(live, number, "low")
    root = ctx_of(live).project.root
    branch = f"mifal/issue-{number}"
    if not conflict:
        git(root, "checkout", "-q", "-b", branch)
        (root / "go").mkdir(exist_ok=True)
        (root / "go" / "go.mod").write_text(GO_MOD)
        (root / "go" / "b.go").write_text(f"package main\n\nfunc {branch_func}() {{}}\n")
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "the branch brings its own Go file")
        git(root, "push", "-q", "origin", branch)
        git(root, "checkout", "-q", "main")
    add_go(root, "package main\n\nfunc Foo() {}\n\nfunc main() {}\n")
    (root / "go" / "main.go").rename(root / "go" / "a.go")
    if red_base:  # the base itself does not build: a.go and c.go declare Foo
        (root / "go" / "c.go").write_text("package main\n\nfunc Foo() {}\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "main brings the Go program")
    git(root, "push", "-q", "origin", "main")
    if conflict:
        git(root, "checkout", "-q", branch)
        (root / "go").mkdir(exist_ok=True)
        (root / "go" / "go.mod").write_text(GO_MOD)
        (root / "go" / "b.go").write_text(f"package main\n\nfunc {branch_func}() {{}}\n")
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "the branch brings its own Go file")
        git(root, "push", "-q", "origin", branch)
        git(root, "checkout", "-q", "main")
    # the profile knows the repo as it was before any Go: a Python part
    project = ctx_of(live).project
    prof = profile.load_profile(project)
    prof.parts = [PartCommand(part="server", language="Python", kind="lint", command="uvx ruff check server", source="baseline")]
    profile.save_profile(project, prof)
    if learned:  # the first Go ticket was delivered: the base has go/ and the profile lists it
        profile.sync_parts(project, root, sha="delivered")
        assert any(r.part == "go" and r.kind == "typecheck" for r in profile.load_profile(project).parts)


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


def test_the_checks_after_the_merge_also_look_at_a_part_the_profile_already_lists(live, stage_env, monkeypatch):
    """Delivery put `go` into profile.parts, but the profile's commands never run it: listed is not covered."""
    _, _, pushes = stage_env
    monkeypatch.setenv("PATH", f"{stub_tools(ctx_of(live).project.root.parent / 'bin')}{os.pathsep}{os.environ['PATH']}")
    two_go_branches(live, 703, "Foo", learned=True)
    resolver = Resolver("# demo\nfrom main\nfrom the branch\n")
    set_resolver(live, resolver)

    assert merge(live, 703) == {703: "merge_failed"}

    assert "redeclared in this block" in resolver.requests[-1].prompt and pushes == []


def test_a_clean_rebase_onto_a_moved_base_is_checked_too(live, stage_env, monkeypatch):
    """No textual conflict at all: the two branches rebase cleanly and still declare the same name."""
    _, _, pushes = stage_env
    monkeypatch.setenv("PATH", f"{stub_tools(ctx_of(live).project.root.parent / 'bin')}{os.pathsep}{os.environ['PATH']}")
    two_go_branches(live, 704, "Foo", conflict=False, learned=True)
    resolver = Resolver("")
    set_resolver(live, resolver)
    root = ctx_of(live).project.root
    git(root, "fetch", "-q", "origin")
    before = git(root, "rev-parse", "origin/mifal/issue-704")

    assert merge(live, 704) == {704: "merge_failed"}

    assert len(resolver.requests) == merge_stage.MAX_CHECK_FIX_ROUNDS  # no conflict round: only the fix rounds of the check
    assert "redeclared in this block" in resolver.requests[-1].prompt
    assert pushes == []
    git(root, "fetch", "-q", "origin")
    assert git(root, "rev-parse", "origin/mifal/issue-704") == before
    assert "local check red" in stage(live, 704)["detail"]


def test_a_clean_rebase_with_different_names_merges(live, stage_env, monkeypatch):
    monkeypatch.setenv("PATH", f"{stub_tools(ctx_of(live).project.root.parent / 'bin')}{os.pathsep}{os.environ['PATH']}")
    two_go_branches(live, 705, "Bar", conflict=False, learned=True)
    resolver = Resolver("")
    set_resolver(live, resolver)

    assert merge(live, 705) == {705: "merged"}
    assert resolver.requests == []


def test_a_part_that_is_red_on_the_base_does_not_block_the_merge(live, stage_env, monkeypatch):
    monkeypatch.setenv("PATH", f"{stub_tools(ctx_of(live).project.root.parent / 'bin')}{os.pathsep}{os.environ['PATH']}")
    two_go_branches(live, 706, "Bar", conflict=False, learned=True, red_base=True)
    resolver = Resolver("")
    set_resolver(live, resolver)

    assert merge(live, 706) == {706: "merged"}
    assert resolver.requests == []
