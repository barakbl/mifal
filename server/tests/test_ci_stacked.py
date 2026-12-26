"""The GitHub CI step of a stacked run whose blocker merged while the run was in the Coder (#466): it moves the run onto
the repo's base branch before it pushes and opens the PR (not a 422 on the merged blocker's branch). Real git with a bare
origin and the fake GitHub; the blocker's merge happens when the child's Coder starts, so there is no timing."""

from __future__ import annotations

import asyncio
import subprocess
from typing import Any

import pytest
from engine_stubs import Harness
from test_ci_node import still_clock  # noqa: F401 - autouse: the CI step's clock and waits
from test_stacked_runs import Clone, coder, make, pr_of, remote, stack_events, umbrella

from mifal.github.transport import api_error, gh_error
from mifal.runtime.deliver import DeliverEnv, RunFailure, open_pr
from mifal.runtime.ports import GhCheck
from mifal.schemas import RunRecord
from mifal.templates import add_ci_node
from mifal.workflows import WorkflowStore

A, B = 2, 3  # the umbrella is #1; #3 is stacked on #2


class MergeWhenCoderStarts:
    """Wraps the agents: when the child's Coder first starts, the blocker's PR is squash-merged on origin (and its branch
    deleted, as GitHub does for a merged PR); `main_edit` may push a commit to main, `pr_base` opens the child's PR."""

    def __init__(
        self, h: Harness, *, delete_branch: bool, main_edit: tuple[str, str] | None = None, pr_base: str | None = None,
        resolve_by_merging: bool = False, when: str = "coder",
    ) -> None:
        self.when = when  # the role whose first start of the child's run triggers the merge (#1489: "reviewer")
        self.h, self.inner, self.done = h, h.agents, False
        self.delete_branch, self.main_edit, self.pr_base = delete_branch, main_edit, pr_base
        self.prompts: list[str] = []
        self.resolve_by_merging = resolve_by_merging

    async def run(self, req: Any, on_trace: Any) -> Any:
        if req.role == "coder" and req.ticket == str(B):
            self.prompts.append(req.prompt)
        if req.role == self.when and req.ticket == str(B):
            if not self.done:
                self.done = True
                clone = Clone(self.h)
                clone.squash_merge(self.h, f"mifal/issue-{A}", pr_of(self.h, A).number)
                if self.main_edit:
                    clone.push_commit("main", *self.main_edit)
                if self.delete_branch:
                    remote(self.h, "branch", "-D", f"mifal/issue-{A}")
                if self.pr_base:
                    self.h.gh.create_pr(f"mifal/issue-{B}", self.pr_base, "early PR", "body", True)
        if self.resolve_by_merging and req.role == "coder" and req.ticket == str(B) and len(self.prompts) == 2:
            wt = str(self.h.paths.worktree(str(B)))  # the Coder does what the task says: merge origin/main, resolve
            for cmd in (["fetch", "origin"], ["merge", "-X", "theirs", "--no-edit", "origin/main"]):
                subprocess.run(["git", *cmd], cwd=wt, check=True, capture_output=True)
        return await self.inner.run(req, on_trace)


def stacked_ci(tmp_path, **kw: Any) -> Harness:
    h = make(tmp_path, **kw)
    store = WorkflowStore(h.project)
    graph = add_ci_node(store.latest("default").graph)
    assert graph is not None
    store.set_active("default", store.publish("default", graph, note="ci").version)
    umbrella(h, 2)
    return h


async def run_with_green_ci(h: Harness) -> None:
    """Every PR's head gets green checks as soon as it exists (the CI of the fake repo)."""
    stop = asyncio.Event()

    async def green() -> None:
        while not stop.is_set():
            for pr in h.gh.state.prs:
                if not h.gh.list_checks(pr.head_sha):
                    h.gh.set_checks(pr.head_sha, [GhCheck(name="server", state="success", url="")])
            await asyncio.sleep(0.005)

    task = asyncio.create_task(green())
    try:
        await h.run_to_idle(120)
    finally:
        stop.set()
        await task


def ci_outcomes(rec: RunRecord) -> list[str | None]:
    return [s.outcome for s in rec.steps if s.check_kind == "ci"]


@pytest.mark.parametrize("delete_branch", [False, True])
def test_a_blocker_that_merged_in_the_coder_moves_the_run_onto_main_before_the_pr_opens(tmp_path, delete_branch):
    async def main():
        h = stacked_ci(tmp_path)
        h.ports.agents = hook = MergeWhenCoderStarts(h, delete_branch=delete_branch, main_edit=("other.txt", "x\n"))  # type: ignore[assignment]
        await h.rt.start()
        await run_with_green_ci(h)
        assert hook.done
        rb = h.record(B)
        assert rb.status == "succeeded", rb.error
        assert rb.stack_on is None and rb.stack_base_sha is None and rb.base_branch == "main"
        assert rb.base_sha == remote(h, "rev-parse", "main")
        assert pr_of(h, B).base == "main"  # opened on main: GitHub would answer 422 for the merged blocker's branch
        assert [e["message"] for e in stack_events(h, B, "stack.retargeted")] == [f"Retargeted onto main (was stacked on #{A})"]
        assert ci_outcomes(rb) == ["pass"]
        assert remote(h, "rev-list", "--count", f"main..mifal/issue-{B}") == "1"  # only its own commit on top of main
        await h.rt.stop()

    asyncio.run(main())


@pytest.mark.parametrize("pr_base", [f"mifal/issue-{A}", "main"])
def test_a_pr_that_exists_on_the_merged_blockers_branch_or_already_on_main_ends_on_main(tmp_path, pr_base):
    async def main():
        h = stacked_ci(tmp_path)
        h.ports.agents = MergeWhenCoderStarts(h, delete_branch=True, pr_base=pr_base)  # type: ignore[assignment]
        await h.rt.start()
        await run_with_green_ci(h)
        rb = h.record(B)
        assert rb.status == "succeeded", rb.error
        assert rb.stack_on is None and rb.base_branch == "main"
        prs = [p for p in h.gh.state.prs if p.head == f"mifal/issue-{B}"]
        assert [p.base for p in prs] == ["main"] and len(stack_events(h, B, "stack.retargeted")) == 1
        await h.rt.stop()

    asyncio.run(main())


def test_a_rebase_conflict_goes_back_to_the_coder_with_the_files_and_does_not_fail_the_run_at_the_step(tmp_path):
    async def main():
        h = stacked_ci(tmp_path, responses=[coder(A, "shared.txt", "A\n"), coder(B, "shared.txt", "B\n")])
        h.ports.agents = hook = MergeWhenCoderStarts(h, delete_branch=True, main_edit=("shared.txt", "A2\n"))  # type: ignore[assignment]
        await h.rt.start()
        await run_with_green_ci(h)
        rb = h.record(B)
        first = next(s for s in rb.steps if s.check_kind == "ci")
        assert first.outcome == "fail" and "shared.txt" in first.summary
        assert not stack_events(h, B, "stack.retargeted")
        assert len(hook.prompts) >= 2  # the Coder ran again
        assert "shared.txt" in hook.prompts[1] and "resolve the conflicts" in hook.prompts[1]
        assert sum(rb.retries.values()) == 0  # a conflict is not a CI failure (#579)
        assert not [p for p in h.gh.state.prs if p.head == f"mifal/issue-{B}"]  # nothing was opened on the merged base
        await h.rt.stop()

    asyncio.run(main())


def test_after_the_coder_resolved_the_conflict_the_next_ci_round_opens_the_pr_on_main(tmp_path):
    async def main():
        h = stacked_ci(tmp_path, responses=[coder(A, "shared.txt", "A\n"), coder(B, "shared.txt", "B\n")])
        h.ports.agents = hook = MergeWhenCoderStarts(  # type: ignore[assignment]
            h, delete_branch=True, main_edit=("shared.txt", "A2\n"), resolve_by_merging=True,
        )
        await h.rt.start()
        await run_with_green_ci(h)
        rb = h.record(B)
        assert rb.status == "succeeded", rb.error
        assert ci_outcomes(rb) == ["fail", "pass"] and len(hook.prompts) == 2
        assert sum(rb.retries.values()) == 0  # the conflict used up no retry (#579)
        assert rb.stack_on is None and rb.base_branch == "main"
        assert pr_of(h, B).base == "main"
        assert len(stack_events(h, B, "stack.retargeted")) == 1
        await h.rt.stop()

    asyncio.run(main())


def test_the_same_files_conflicting_after_the_coders_round_stop_the_run_with_the_files_named(tmp_path):
    async def main():
        h = stacked_ci(tmp_path, responses=[coder(A, "shared.txt", "A\n"), coder(B, "shared.txt", "B\n")])
        h.ports.agents = MergeWhenCoderStarts(h, delete_branch=True, main_edit=("shared.txt", "A2\n"))  # type: ignore[assignment]
        await h.rt.start()
        await run_with_green_ci(h)
        rb = h.record(B)
        assert rb.status == "failed" and rb.error is not None and rb.error.reason == "git_error", (rb.status, rb.error)
        assert "shared.txt" in rb.error.message and "again after the Coder's round" in rb.error.message
        assert sum(rb.retries.values()) == 0
        await h.rt.stop()

    asyncio.run(main())


def test_a_blocker_that_has_not_merged_keeps_the_pr_on_its_branch(tmp_path):
    async def main():
        h = stacked_ci(tmp_path)
        await h.rt.start()
        await run_with_green_ci(h)
        rb = h.record(B)
        assert rb.status == "succeeded", rb.error
        assert rb.stack_on == A and rb.base_branch == f"mifal/issue-{A}"
        assert pr_of(h, B).base == f"mifal/issue-{A}"
        assert not stack_events(h, B, "stack.retargeted")
        await h.rt.stop()

    asyncio.run(main())


def test_a_422_shows_githubs_own_error_text():
    body = '{"message":"Validation Failed","errors":[{"resource":"PullRequest","field":"base","code":"invalid"}]}'
    err = gh_error("POST", "repos/o/r/pulls", body, "gh: Validation Failed (HTTP 422)")
    assert "HTTP 422" in str(err) and "Validation Failed: base invalid" in str(err)
    body = '{"message":"Validation Failed","errors":[{"message":"base branch is invalid"},"another"]}'
    assert "base branch is invalid; another" in str(gh_error("POST", "p", body, "HTTP 422"))
    assert "HTTP 422" in str(api_error(422, "Validation Failed: base invalid", "POST", "p"))


def test_open_pr_puts_githubs_422_text_in_the_run_failure():
    class Gh:
        def create_pr(self, *a: Any) -> Any:
            raise gh_error("POST", "repos/o/r/pulls", '{"message":"Validation Failed","errors":[{"message":"base invalid"}]}',
                           "HTTP 422")

    rec = RunRecord.model_construct(stack_on=None, stack_pr=None, base_branch="mifal/issue-9")
    rec.issue = type("I", (), {"number": 5})()  # type: ignore[assignment]
    env = DeliverEnv(paths=None, git=None, github=Gh(), emit=lambda *a, **k: None)  # type: ignore[arg-type]
    with pytest.raises(RunFailure) as exc:
        asyncio.run(open_pr(env, rec, "t", "mifal/issue-5"))
    assert "base invalid" in exc.value.message and exc.value.reason == "github_error"


def test_a_run_stacked_on_an_open_blocker_passes_the_ci_step_at_once_and_says_why(tmp_path):
    """No workflow runs for a PR on the blocker's branch, so the step must not wait for checks that never come (#922)."""
    async def main():
        h = stacked_ci(tmp_path)
        await h.rt.start()
        stop = asyncio.Event()

        async def green_on_main() -> None:  # the repo's CI runs for PRs to main only: the blocker's PR gets checks, #3's never
            while not stop.is_set():
                for pr in h.gh.state.prs:
                    if pr.base == "main" and not h.gh.list_checks(pr.head_sha):
                        h.gh.set_checks(pr.head_sha, [GhCheck(name="server", state="success", url="")])
                await asyncio.sleep(0.005)

        task = asyncio.create_task(green_on_main())
        try:
            await h.run_to_idle(120)
        finally:
            stop.set()
            await task
        rb = h.record(B)
        assert rb.status == "succeeded", rb.error
        assert rb.stack_on == A and pr_of(h, B).base == f"mifal/issue-{A}"
        (ci,) = [s for s in rb.steps if s.check_kind == "ci" and s.outcome == "pass"]
        assert f"Stacked on #{A}" in ci.summary and "CI is not run while stacked; it runs after the PR moves onto the base branch" in ci.summary
        assert ci.ci_heads
        await h.rt.stop()

    asyncio.run(main())


def test_no_ci_reasons_name_a_non_main_base_before_the_draft_guess():
    from types import SimpleNamespace

    from mifal.runtime.ci_node import _no_ci_reasons

    pr = SimpleNamespace(base="mifal/issue-873", draft=True, mergeable=True, mergeable_state="clean")
    why = _no_ci_reasons(pr, [GhCheck(name="x", state="pending", url="u/actions/runs/1/job/2")], "main")
    assert why.startswith(": the PR targets `mifal/issue-873`, not `main`; the workflows may only run for PRs to `main`")
    assert why.index("not `main`") < why.index("draft")
    on_main = SimpleNamespace(base="main", draft=True, mergeable=True, mergeable_state="clean")
    assert "targets" not in _no_ci_reasons(on_main, [], "main")


def test_no_ci_reasons_give_the_uncovered_base_as_the_only_reason():
    from types import SimpleNamespace

    from mifal.runtime.ci_node import _no_ci_reasons

    pr = SimpleNamespace(base="mifal/umbrella-951", draft=True, mergeable=True, mergeable_state="clean")
    note = "`ci.yml` runs on pull requests to `main` only; this PR targets `mifal/umbrella-951`"
    assert _no_ci_reasons(pr, [], "main", note) == ": " + note
