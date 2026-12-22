"""Main moved during a run and conflicts with its branch: solved before the reviews start (docs/workflows.md, "Main moved
during the run"). Real git with a bare origin, FakeGitHub, scripted agents."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, Callable

import pytest
from engine_stubs import Harness
from test_keep_both import conflict
from test_stacked_runs import Clone, coder, git

from mifal.runtime.executor import _MAIN_MERGES_MAX, RunExecutor
from mifal.vcs.git import GitCli


class Hooked:
    """The fake agents; `before(round)` runs when the Coder starts its round, `after(round)` when it ends."""

    def __init__(self, h: Harness, before: Callable[[int], None] | None = None, after: Callable[[int], None] | None = None) -> None:
        self.inner, self.before, self.after = h.agents, before, after
        self.prompts: list[str] = []

    async def run(self, req: Any, on_trace: Any) -> Any:
        if req.role != "coder":
            return await self.inner.run(req, on_trace)
        self.prompts.append(req.prompt)
        if self.before:
            await asyncio.to_thread(self.before, len(self.prompts))
        out = await self.inner.run(req, on_trace)
        if self.after:
            await asyncio.to_thread(self.after, len(self.prompts))
        return out


def someone(h: Harness) -> Callable[[str, str], str]:
    """Someone else, who pushes a file to main; returns the new head."""
    clones: list[Clone] = []

    def push(path: str, content: str) -> str:
        if not clones:
            clones.append(Clone(h))
        return clones[0].push_commit("main", path, content)

    return push


async def finished(h: Harness) -> Any:
    await h.rt.start()
    n = h.issue()
    await h.run_to_idle()
    rec = h.record(n)
    await h.rt.stop()
    return rec


def names(rec: Any, role: str) -> list[str]:
    return [s.node_name for s in rec.steps if s.role == role]


def on_branch(h: Harness, path: str) -> str:
    return git(h.bare, "show", f"mifal/issue-1:{path}")


def test_a_conflict_goes_to_the_coder_before_any_review(tmp_path):
    h = Harness(tmp_path, responses=[coder(1, "shared.txt", "mine\n")])
    push = someone(h)
    h.ports.agents = hook = Hooked(h, before=lambda n: n == 1 and push("shared.txt", "theirs\n"))
    rec = asyncio.run(finished(h))
    assert rec.status == "succeeded", rec.error
    assert len(hook.prompts) == 2 and len(names(rec, "reviewer")) == len(set(names(rec, "reviewer")))  # one round of reviews
    assert "Merge main and resolve the conflicts" in hook.prompts[1] and "- `shared.txt`" in hook.prompts[1]
    assert "Why this step runs: `main` moved during the run" in hook.prompts[1] and "Failing tests" not in hook.prompts[1]
    first_review = min(s.index for s in rec.steps if s.role == "reviewer")
    assert max(s.index for s in rec.steps if s.role == "coder") < first_review
    main_sha = git(h.bare, "rev-parse", "main")
    assert rec.main_merges == [main_sha] and rec.base_sha == main_sha and rec.retries == {}
    assert git(h.bare, "merge-base", "main", "mifal/issue-1") == main_sha and "<<<" not in on_branch(h, "shared.txt")


def test_lines_that_both_sides_added_need_no_coder_and_the_checks_run_on_the_result(tmp_path):
    h = Harness(tmp_path, responses=[coder(1, "list.md", "start\n- mine\n")])
    push = someone(h)
    push("list.md", "start\n")
    git(h.root, "pull", "-q", "origin", "main")
    h.ports.agents = hook = Hooked(h, before=lambda n: push("list.md", "start\n- theirs\n"))
    rec = asyncio.run(finished(h))
    assert rec.status == "succeeded", rec.error
    assert len(hook.prompts) == 1 and rec.main_merges == [git(h.bare, "rev-parse", "main")]
    assert on_branch(h, "list.md") == "start\n- theirs\n- mine"
    assert git(h.bare, "diff", "--numstat", "main...mifal/issue-1", "--", "list.md") == "1\t0\tlist.md"  # only its own line
    (note,) = [e["message"] for e in h.events(1) if "moved and conflicted" in e["message"]]
    assert note == "main moved and conflicted with this branch; kept the lines both sides added in list.md; the checks run on the result"


def test_main_that_moves_while_the_checks_run_is_seen_before_the_reviews(tmp_path):
    h = Harness(tmp_path, responses=[coder(1, "shared.txt", "mine\n")])
    push = someone(h)
    h.ports.agents = hook = Hooked(h)
    inner, moved = h.ports.checks, []

    class Checks:
        async def run(self, req: Any) -> Any:
            out = await inner.run(req)
            if not moved:
                moved.append(await asyncio.to_thread(push, "shared.txt", "theirs\n"))
            return out

        def __getattr__(self, name: str) -> Any:
            return getattr(inner, name)

    h.ports.checks = Checks()  # type: ignore[assignment]
    rec = asyncio.run(finished(h))
    assert rec.status == "succeeded", rec.error
    assert rec.main_merges == moved and len(hook.prompts) == 2
    assert len(names(rec, "reviewer")) == len(set(names(rec, "reviewer")))
    second = max(s.index for s in rec.steps if s.role == "coder")
    assert [s.node_name for s in rec.steps if s.node_type == "check" and s.index > second]  # the checks run again


def test_main_that_merges_cleanly_changes_nothing(tmp_path):
    h = Harness(tmp_path, responses=[coder(1, "mine.txt", "mine\n")])
    push = someone(h)
    h.ports.agents = hook = Hooked(h, before=lambda n: push("theirs.txt", "theirs\n"))
    rec = asyncio.run(finished(h))
    assert rec.status == "succeeded", rec.error
    assert rec.main_merges == [] and len(hook.prompts) == 1
    assert git(h.bare, "rev-list", "--merges", "--count", "main..mifal/issue-1") == "0"


def test_a_main_that_keeps_moving_does_not_keep_the_run_going(tmp_path):
    h = Harness(tmp_path, responses=[coder(1, "shared.txt", "mine {attempt}\n")])
    push = someone(h)
    h.ports.agents = hook = Hooked(h, before=lambda n: push("shared.txt", f"theirs {n}\n"))
    rec = asyncio.run(finished(h))
    assert rec.status == "succeeded", rec.error
    assert len(rec.main_merges) == _MAIN_MERGES_MAX and len(hook.prompts) == _MAIN_MERGES_MAX + 1


def test_a_coder_that_leaves_the_markers_fails_the_run_instead_of_pushing_them(tmp_path):
    h = Harness(tmp_path, responses=[coder(1, "shared.txt", "mine\n")])
    push = someone(h)
    left: list[str] = []

    def put_back(n: int) -> None:
        if n == 2:
            path = h.paths.worktree("1") / "shared.txt"
            path.write_text(left[0])

    def look(n: int) -> None:
        if n == 1:
            push("shared.txt", "theirs\n")
        else:
            left.append((h.paths.worktree("1") / "shared.txt").read_text())

    h.ports.agents = Hooked(h, before=look, after=put_back)
    rec = asyncio.run(finished(h))
    assert rec.status == "failed" and rec.error is not None and rec.error.message == "Merge conflicts are not resolved in: shared.txt"
    assert "<<<<<<< " in left[0]


@pytest.mark.parametrize("told", [False, True])
def test_after_a_restart_the_coder_is_told_about_the_unfinished_merge(tmp_path, told):
    repo, files = conflict(tmp_path, "a.py", "x = 1\n", "x = 2\n", "x = 3\n")
    main_sha = git(repo, "rev-parse", "main")
    ex = object.__new__(RunExecutor)
    ex.env = SimpleNamespace(ports=SimpleNamespace(git=GitCli(repo)))  # type: ignore[assignment]
    ex.record = SimpleNamespace(main_merges=[main_sha], base_branch="main", feedback=None, ticket="1")  # type: ignore[assignment]
    ex.paths = SimpleNamespace(worktree=lambda _ticket: repo)  # type: ignore[assignment]
    ex._step_change = {"05-coder": "the task"} if told else {}
    asyncio.run(ex._unfinished_merge(SimpleNamespace(id="05-coder")))  # type: ignore[arg-type]
    if told:
        assert ex._step_change == {"05-coder": "the task"}
    else:
        assert "- `a.py`" in ex._step_change["05-coder"] and "main writes" in ex._step_change["05-coder"]
