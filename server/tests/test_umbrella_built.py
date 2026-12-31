"""Issue #1585: built files are made once. A lane or work ticket never commits what `built:` names; the final check builds on the
shared branch and commits the result once. Real git with a bare origin, FakeGitHub. No model, no clock, no sleep."""

from __future__ import annotations

import asyncio
import sys
from typing import Any

from test_autonomous_never_ask import rows
from test_stacked_runs import git, remote
from test_umbrella_gate import PASS, gate_ready, push_file
from test_umbrella_tickets import GREEN

from mifal.profile import save_profile
from mifal.runtime import umbrella_contract as uc, umbrella_gate as gate
from mifal.schemas import RepoProfile, VerifiedCommand

WRITE = f"{sys.executable} -c \"import pathlib; p = pathlib.Path('dist/app.js'); p.parent.mkdir(exist_ok=True); p.write_text('built')\""
FAIL = f"{sys.executable} -c \"raise SystemExit(3)\""
ME = ["-c", "user.email=a@example.com", "-c", "user.name=Agent"]


def set_profile(h: Any, build: str | None) -> None:
    commands = {"test": VerifiedCommand(kind="test", command=PASS, status="pass")}  # type: ignore[arg-type]
    if build:
        commands["build"] = VerifiedCommand(kind="build", command=build, status="pass")  # type: ignore[arg-type]
    save_profile(h.project, RepoProfile(status="verified", commands=commands))  # type: ignore[arg-type]


def lock_built(h: Any, umbrella: int, built: list[str]) -> None:
    uc.update(h.engine, umbrella, lambda d: d["lock"]["contract"].__setitem__("built", built))


def touching(h: Any, branch: str, rel: str) -> list[str]:
    return remote(h, "log", "--format=%H", branch, "--", rel).split()


def work_tree(h: Any, out: Any, name: str):
    """A work ticket's worktree on a branch made from the shared branch."""
    git_port = h.rt.ports.git
    git_port.fetch(out.branch)
    path = h.tmp / name
    git_port.ensure_worktree(path, f"mifal/issue-{name}", f"origin/{out.branch}", False)
    return path


# -- a lane or work ticket does not commit built files ------------------------------------------------


def test_changed_added_and_deleted_built_files_go_back_and_the_rest_is_kept_also_after_the_agent_committed_them(tmp_path, monkeypatch):
    async def main():
        h, out, t, _ = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        lock_built(h, out.umbrella, ["dist/**"])
        push_file(h, out, "dist/app.js", "v1")
        push_file(h, out, "dist/old.js", "old")
        push_file(h, out, "src/a.txt", "a")
        wt = work_tree(h, out, "w1")
        (wt / "dist/app.js").write_text("mine")  # changed
        (wt / "dist/new.js").write_text("new")  # added
        (wt / "dist/old.js").unlink()  # deleted
        (wt / "src/b.txt").write_text("b")
        git(wt, *ME, "add", "-A")
        git(wt, *ME, "commit", "-q", "-m", "the agent committed all of it")  # also what the agent committed itself
        (wt / "dist/late.js").write_text("late")  # untracked, after the commit
        back = uc.put_built_back(h.engine, h.rt.index, h.rt.ports.git, t, wt)
        assert sorted(back) == ["dist/app.js", "dist/late.js", "dist/new.js", "dist/old.js"]
        assert h.rt.ports.git.commit_all(wt, "step")
        assert git(wt, "diff", "--name-only", f"origin/{out.branch}") == "src/b.txt"
        assert (wt / "dist/app.js").read_text() == "v1" and (wt / "dist/old.js").read_text() == "old"
        await h.rt.stop()

    asyncio.run(main())


def test_a_renamed_built_file_goes_back_to_its_old_name(tmp_path, monkeypatch):
    async def main():
        h, out, t, _ = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        lock_built(h, out.umbrella, ["dist/**"])
        body = "".join(f"line {i}\n" for i in range(30))
        push_file(h, out, "dist/index-abc.js", body)
        wt = work_tree(h, out, "w2")
        git(wt, *ME, "mv", "dist/index-abc.js", "dist/index-def.js")
        (wt / "dist/index-def.js").write_text(body + "extra\n")
        git(wt, *ME, "add", "-A")
        git(wt, *ME, "commit", "-q", "-m", "renamed by the agent")
        back = uc.put_built_back(h.engine, h.rt.index, h.rt.ports.git, t, wt)
        assert sorted(back) == ["dist/index-abc.js", "dist/index-def.js"]
        assert (wt / "dist/index-abc.js").read_text() == body and not (wt / "dist/index-def.js").exists()
        h.rt.ports.git.commit_all(wt, "step")
        assert git(wt, "diff", "--name-only", f"origin/{out.branch}") == ""
        await h.rt.stop()

    asyncio.run(main())


def test_during_a_merge_built_files_go_back_to_the_branch_being_merged_in(tmp_path, monkeypatch):
    async def main():
        h, out, t, _ = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        lock_built(h, out.umbrella, ["dist/**"])
        wt = work_tree(h, out, "w2")  # made before the shared branch got its build
        push_file(h, out, "dist/app.js", "v2")  # the gate's build
        h.rt.ports.git.fetch(out.branch)
        git(wt, *ME, "merge", "--no-commit", "--no-ff", f"origin/{out.branch}")
        assert h.rt.ports.git.merging(wt)
        (wt / "dist/app.js").write_text("the coder's own build")
        assert uc.put_built_back(h.engine, h.rt.index, h.rt.ports.git, t, wt) == ["dist/app.js"]
        assert (wt / "dist/app.js").read_text() == "v2"
        await h.rt.stop()

    asyncio.run(main())


def test_nothing_is_put_back_without_built_in_the_contract_or_for_a_ticket_outside_the_umbrella(tmp_path, monkeypatch):
    async def main():
        h, out, t, _ = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        push_file(h, out, "dist/app.js", "v1")
        wt = work_tree(h, out, "w3")
        (wt / "dist/app.js").write_text("mine")
        assert uc.put_built_back(h.engine, h.rt.index, h.rt.ports.git, t, wt) == []  # no `built:`
        lock_built(h, out.umbrella, ["dist/**"])
        assert uc.put_built_back(h.engine, h.rt.index, h.rt.ports.git, 999, wt) == []  # not a ticket of the umbrella
        assert (wt / "dist/app.js").read_text() == "mine"
        await h.rt.stop()

    asyncio.run(main())


# -- the gate builds once --------------------------------------------------------------------------------


def test_a_build_in_the_final_check_commits_the_built_file_once_and_a_second_round_adds_no_commit(tmp_path, monkeypatch):
    async def main():
        h, out, t, _ = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        set_profile(h, WRITE)
        lock_built(h, out.umbrella, ["dist/**"])
        assert await gate._build(h.rt, out.umbrella, out.branch) == []  # noqa: SLF001
        assert remote(h, "show", f"{out.branch}:dist/app.js") == "built" and len(touching(h, out.branch, "dist/app.js")) == 1
        assert await gate._build(h.rt, out.umbrella, out.branch) == []  # noqa: SLF001
        assert len(touching(h, out.branch, "dist/app.js")) == 1
        await h.rt.stop()

    asyncio.run(main())


def test_only_files_that_match_built_are_committed(tmp_path, monkeypatch):
    async def main():
        h, out, t, _ = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        set_profile(h, WRITE + " && echo junk > junk.txt")
        lock_built(h, out.umbrella, ["dist/**"])
        assert await gate._build(h.rt, out.umbrella, out.branch) == []  # noqa: SLF001
        assert touching(h, out.branch, "dist/app.js") and touching(h, out.branch, "junk.txt") == []
        await h.rt.stop()

    asyncio.run(main())


def test_no_build_command_writes_a_log_row_and_goes_on(tmp_path, monkeypatch):
    async def main():
        h, out, t, _ = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        set_profile(h, None)
        lock_built(h, out.umbrella, ["dist/**"])
        assert await gate._build(h.rt, out.umbrella, out.branch) == []  # noqa: SLF001
        assert any("No build command" in e.text for e in rows(h, out.umbrella, "gate"))
        assert touching(h, out.branch, "dist/app.js") == []
        await h.rt.stop()

    asyncio.run(main())


def test_a_failing_build_is_a_problem_that_gets_a_fix_ticket_and_commits_nothing(tmp_path, monkeypatch):
    async def main():
        h, out, t, _ = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        set_profile(h, FAIL)
        lock_built(h, out.umbrella, ["dist/**"])
        [problem] = await gate._build(h.rt, out.umbrella, out.branch)  # noqa: SLF001
        assert (problem["key"], problem["kind"], problem["state"]) == ("build:failed", "command", "not_met")
        assert touching(h, out.branch, "dist/app.js") == []
        await h.rt.stop()

    asyncio.run(main())


def test_a_contract_without_built_runs_no_build(tmp_path, monkeypatch):
    async def main():
        h, out, t, _ = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        set_profile(h, WRITE)
        assert await gate._build(h.rt, out.umbrella, out.branch) == []  # noqa: SLF001
        assert touching(h, out.branch, "dist/app.js") == [] and rows(h, out.umbrella, "gate") == []
        await h.rt.stop()

    asyncio.run(main())
