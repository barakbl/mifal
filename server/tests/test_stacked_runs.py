"""Stacked umbrellas (docs/workflows.md, "Stacked umbrellas"): a sub-ticket starts on top of its blocker's branch once
the blocker passed review, is restacked when the blocker moves, merges bottom-up and pauses when a blocker fails.
Real git with a bare origin, FakeGitHub, scripted agents."""

from __future__ import annotations

import asyncio
import contextvars
import subprocess
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from engine_stubs import Harness, sh, wait_for
from sqlmodel import Session

from mifal.db import IssueRow, utcnow
from mifal import features
from mifal.home import load_global_settings, open_home, save_global_settings
from mifal.runtime.runindex import now_iso, save_record
from mifal.schemas import RunError
from mifal.workflows import WorkflowStore

UMBRELLA = 1  # the umbrella is the first issue of every test; its sub-tickets are #2, #3, #4


def coder(ticket: int, path: str, content: str, **extra: Any) -> dict[str, Any]:
    return {"match": {"role": "coder", "ticket": str(ticket)}, "edits": [{"path": path, "content": content}], **extra}


def make(tmp_path: Path, *, stack: bool = True, responses: list[dict[str, Any]] | None = None, **settings: Any) -> Harness:
    own = {"match": {"role": "coder"}, "edits": [{"path": "f-{ticket}.txt", "content": "ticket {ticket}\n"}]}
    h = Harness(
        tmp_path, defaults={}, responses=[*(responses or []), own],  # the first rule that matches wins
        runtime_settings={"max_concurrent": 4, "stack_umbrellas": stack, **settings},
    )
    home = open_home()
    object.__setattr__(h.project, "home", home.root)
    features.set_feature(home, "mifal-167-umbrellas", "on", by="test")
    WorkflowStore(h.project).update_meta("default", backlog="all")  # the unclaimed umbrella stays on the board
    return h


def umbrella(h: Harness, children: int, labels: tuple[str, ...] = ()) -> list[int]:
    """The umbrella #1 and `children` sub-tickets chained one after the other (#3 blocked by #2, ...)."""
    assert h.issue("Umbrella", labels=labels) == UMBRELLA
    kids = [h.issue(f"Part {i + 1}") for i in range(children)]
    h.gh.set_sub_issues(UMBRELLA, kids)
    for blocker, blocked in zip(kids, kids[1:]):
        h.gh.set_blockers(blocked, [blocker])
    return kids


def row(h: Harness, number: int) -> IssueRow:
    with Session(h.engine) as s:
        r = s.get(IssueRow, number)
        assert r is not None
        s.expunge(r)
        return r


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def remote(h: Harness, *args: str) -> str:
    return git(h.bare, *args)


class Clone:
    """A second clone of origin: what a person or the blocker's merge stage does to a branch behind mifal's back."""

    def __init__(self, h: Harness) -> None:
        self.dir = h.tmp / "clone"
        sh("git", "clone", str(h.bare), str(self.dir), cwd=h.tmp)
        sh("git", "config", "user.email", "p@example.com", cwd=self.dir)
        sh("git", "config", "user.name", "Person", cwd=self.dir)

    def push_commit(self, branch: str, path: str, content: str) -> str:
        git(self.dir, "fetch", "origin")
        git(self.dir, "checkout", "-q", "-B", branch, f"origin/{branch}")
        (self.dir / path).write_text(content)
        git(self.dir, "add", "-A")
        git(self.dir, "commit", "-q", "-m", f"change {path}")
        git(self.dir, "push", "-q", "origin", branch)
        return git(self.dir, "rev-parse", "HEAD")

    def squash_merge(self, h: Harness, branch: str, pr: int) -> None:
        """What GitHub does when the PR is squash-merged: one new commit on main, and the PR is `merged`."""
        git(self.dir, "fetch", "origin")
        git(self.dir, "checkout", "-q", "-B", "main", "origin/main")
        git(self.dir, "merge", "--squash", f"origin/{branch}")
        git(self.dir, "commit", "-q", "-m", f"{branch} (#{pr})")
        git(self.dir, "push", "-q", "origin", "main")
        h.gh.merge_pr(pr)


def branch_files(h: Harness, ref: str, base: str) -> list[str]:
    return sorted(remote(h, "diff", "--name-only", f"{base}...{ref}").splitlines())


def pr_of(h: Harness, number: int):
    return h.gh.find_pr(f"mifal/issue-{number}")


async def settle(h: Harness) -> None:
    """Sync and run until nothing is queued or running, then let a stack tick finish."""
    await h.run_to_idle()
    await h.rt.stack.tick()
    await h.rt.run_until_idle(30)


def stack_events(h: Harness, number: int, kind: str) -> list[dict[str, Any]]:
    return [e for seq in h.paths.list_seqs(str(number)) for e in h.events(number, seq) if e["type"] == kind]


async def first_done(h: Harness, number: int) -> None:
    """Sync and wait until the ticket's run succeeded (a blocked ticket stays queued, so `run_until_idle` never ends)."""
    await h.rt.sync_now()
    await wait_for(lambda: h.rt.index.latest_for_issue(number) is not None and h.record(number).status == "succeeded")


async def stacked_pair(tmp_path: Path, **kw: Any) -> Harness:
    h = make(tmp_path, **kw)
    umbrella(h, 2)
    await h.rt.start()
    await settle(h)
    return h


# -- when to stack ------------------------------------------------------------------------------


def test_a_sub_ticket_starts_when_its_blocker_passes_review_from_the_blockers_branch_with_a_stacked_pr(tmp_path):
    async def main():
        h = make(tmp_path)
        a, b = umbrella(h, 2)

        class Spy:
            def __init__(self, inner):
                self.inner, self.requests = inner, []

            async def run(self, req, on_trace):
                self.requests.append(req)
                return await self.inner.run(req, on_trace)

        spy = h.ports.agents = Spy(h.agents)  # type: ignore[assignment]
        await h.rt.start()
        await settle(h)
        ra, rb = h.record(a), h.record(b)
        assert ra.status == "succeeded" and rb.status == "succeeded"
        assert ra.stack_on is None and rb.stack_on == a
        head_a = remote(h, "rev-parse", f"mifal/issue-{a}")
        assert rb.base_branch == f"mifal/issue-{a}" and rb.stack_base_sha == head_a == rb.base_sha
        assert rb.stack_pr == pr_of(h, a).number
        # the stacked PR is opened on the blocker's branch, closes its own issue and says what it is stacked on
        pr = pr_of(h, b)
        assert pr.base == f"mifal/issue-{a}"
        assert pr.body.startswith(f"Closes #{b}\n") and f"Stacked on #{pr_of(h, a).number}" in pr.body
        # the branch holds the blocker's work, but the diff is only this ticket's
        assert remote(h, "merge-base", "--is-ancestor", head_a, f"mifal/issue-{b}") == ""
        assert branch_files(h, f"mifal/issue-{b}", f"mifal/issue-{a}") == [f"f-{b}.txt"]
        assert h.git.has_diff(h.paths.worktree(str(b)), rb.base_sha)
        stat = h.git.diff_stat(h.paths.worktree(str(b)), rb.base_sha)
        assert [s[0] for s in stat] == [f"f-{b}.txt"]
        reviews = [r for r in spy.requests if r.ticket == str(b) and r.role == "reviewer"]
        assert reviews and all(f"f-{b}.txt" in r.prompt and f"f-{a}.txt" not in r.prompt for r in reviews)
        planner = next(r for r in spy.requests if r.ticket == str(b) and r.role == "planner")
        assert f"stacked** on #{a} (PR #{pr_of(h, a).number})" in planner.prompt
        assert not any("stacked**" in r.prompt for r in spy.requests if r.ticket == str(a))
        await h.rt.stop()

    asyncio.run(main())


def test_a_sub_ticket_with_two_open_blockers_waits(tmp_path):
    async def main():
        h = make(tmp_path)
        a, b = umbrella(h, 2)
        extra = h.issue("Another blocker", labels=())  # never runs, stays open
        h.gh.set_sub_issues(UMBRELLA, [a, b, extra])
        h.gh.set_blockers(b, [a, extra])
        await h.rt.start()
        await first_done(h, a)
        await wait_for(lambda: row(h, b).blocked_open == 2)
        await asyncio.sleep(0.4)  # time for a wrong start
        rb = h.record(b)
        assert rb.status == "queued" and not rb.started_at and rb.stack_on is None
        # one is left: it stacks
        h.gh.close_issue(extra)
        await h.rt.sync_now()
        await wait_for(lambda: h.record(b).status == "succeeded")
        assert h.record(b).stack_on == a
        await h.rt.stop()

    asyncio.run(main())


def test_a_blocker_in_another_workflow_does_not_stack(tmp_path):
    async def main():
        h = make(tmp_path)
        h.add_workflow("other", trigger="mifal:other")
        assert h.issue("Umbrella", labels=()) == UMBRELLA
        a = h.issue("Part 1")
        b = h.issue("Part 2", labels=("mifal:other",))
        h.gh.set_sub_issues(UMBRELLA, [a, b])
        h.gh.set_blockers(b, [a])
        await h.rt.start()
        await first_done(h, a)
        assert h.record(a).workflow_id == "default"
        await asyncio.sleep(0.4)
        rb = h.record(b)
        assert rb.workflow_id == "other" and rb.status == "queued" and not rb.started_at and rb.stack_on is None
        await h.rt.stop()

    asyncio.run(main())


def test_no_stacking_with_the_setting_off_or_with_the_no_stack_label(tmp_path):
    async def main(sub: str, **kw: Any) -> None:
        h = make(tmp_path / sub, **kw)
        a, b = umbrella(h, 2, labels=("mifal:no-stack",) if sub == "label" else ())
        await h.rt.start()
        await first_done(h, a)
        await asyncio.sleep(0.4)
        rb = h.record(b)  # as before: it waits while its blocker is open
        assert rb.status == "queued" and not rb.started_at and rb.stack_on is None
        h.gh.close_issue(a)
        await h.rt.sync_now()
        await wait_for(lambda: h.record(b).status == "succeeded")
        assert h.record(b).stack_on is None and h.record(b).base_branch == "main"
        await h.rt.stop()

    asyncio.run(main("off", stack=False))
    asyncio.run(main("label"))


def test_the_slot_hint_counts_ready_sub_tickets_per_umbrella(tmp_path):
    async def main():
        h = make(tmp_path, max_concurrent=1)
        assert h.issue("Umbrella", labels=()) == UMBRELLA
        kids = [h.issue(f"Part {i}") for i in range(3)]  # no blockers: all could start now
        h.gh.set_sub_issues(UMBRELLA, kids)
        await h.rt.start()
        await h.rt.sync_now()
        h.rt._wake.set()
        await wait_for(lambda: h.rt.status().waiting_for_slot.get(UMBRELLA) == 2)  # one runs, two wait for the slot
        await h.rt.run_until_idle(60)
        assert h.rt.status().waiting_for_slot == {}
        await h.rt.stop()

    asyncio.run(main())


# -- restack ------------------------------------------------------------------------------------


def test_a_blocker_push_restacks_the_branch_without_a_new_review(tmp_path):
    async def main():
        h = await stacked_pair(tmp_path)
        a, b = 2, 3
        old = h.record(b)
        assert h.paths.list_seqs(str(b)) == [1]
        new_head = Clone(h).push_commit(f"mifal/issue-{a}", "extra-a.txt", "a fix\n")
        await h.rt.stack.tick()
        rb = h.record(b)
        assert rb.stack_base_sha == rb.base_sha == new_head != old.stack_base_sha
        assert remote(h, "rev-parse", f"mifal/issue-{b}") == rb.verified_sha != old.verified_sha
        assert branch_files(h, f"mifal/issue-{b}", f"mifal/issue-{a}") == [f"f-{b}.txt"]
        assert remote(h, "merge-base", "--is-ancestor", new_head, f"mifal/issue-{b}") == ""
        assert h.paths.list_seqs(str(b)) == [1]  # no new run: the reviews are not run again
        events = stack_events(h, b, "stack.restacked")
        assert [e["message"] for e in events] == [f"Restacked on {new_head[:7]}"]
        await h.rt.stack.tick()  # idempotent
        assert len(stack_events(h, b, "stack.restacked")) == 1
        await h.rt.stop()

    asyncio.run(main())


@pytest.mark.parametrize(("env", "want"), [(None, 900.0), ("0", 0.0), ("2.5", 2.5), ("-4", 0.0), ("soon", 900.0)])
def test_the_stack_wait_can_be_set_for_the_e2e_server(monkeypatch, env, want):
    """The browser test of a stack sets `MIFAL_STACK_WAIT_S=0`; a bad value keeps the 15 minutes."""
    from mifal.runtime.stack import STACK_WAIT_ENV, stack_wait_s

    if env is None:
        monkeypatch.delenv(STACK_WAIT_ENV, raising=False)
    else:
        monkeypatch.setenv(STACK_WAIT_ENV, env)
    assert stack_wait_s() == want


def test_a_sub_ticket_waits_for_its_blocker_to_merge_before_it_stacks(tmp_path):
    """Most blockers merge within minutes of passing review, and a ticket that waited has no move onto main and no conflict."""
    async def main():
        h = make(tmp_path)
        h.rt.stack_wait_s = 900.0
        umbrella(h, 2)
        a, b = 2, 3
        await h.rt.start()
        await first_done(h, a)
        await h.rt.tick()
        assert h.record(b).status == "queued" and h.record(b).stack_on is None  # it could stack, and waits
        rec = h.record(a)
        rec.finished_at = (utcnow() - timedelta(seconds=901)).isoformat()  # 15 minutes later it still has not merged
        save_record(h.paths, rec)
        h.rt.index.upsert(rec)
        await h.run_to_idle()
        assert h.record(b).status == "succeeded" and h.record(b).stack_on == a
        await h.rt.stop()

    asyncio.run(main())


def test_a_sub_ticket_whose_blocker_merged_while_it_waited_starts_from_main(tmp_path):
    async def main():
        h = make(tmp_path)
        h.rt.stack_wait_s = 900.0
        umbrella(h, 2)
        a, b = 2, 3
        await h.rt.start()
        await first_done(h, a)
        Clone(h).squash_merge(h, f"mifal/issue-{a}", pr_of(h, a).number)
        h.gh.close_issue(a)
        await h.run_to_idle()
        rb = h.record(b)
        assert rb.status == "succeeded" and rb.stack_on is None and rb.base_branch == "main"
        assert not stack_events(h, b, "stack.retargeted") and branch_files(h, f"mifal/issue-{b}", "main") == [f"f-{b}.txt"]
        await h.rt.stop()

    asyncio.run(main())


def test_a_blocker_that_was_only_rebased_moves_nothing_and_the_ticket_moves_once_when_it_merged(tmp_path):
    """The merge stage rebases the blocker each time main moves: #1041 was restacked four times for nothing."""
    async def main():
        h = await stacked_pair(tmp_path)
        a, b = 2, 3
        before = h.record(b)
        clone = Clone(h)
        for n in (1, 2):
            clone.push_commit("main", f"other-{n}.txt", "someone else\n")
            git(clone.dir, "fetch", "-q", "origin")
            git(clone.dir, "checkout", "-q", "-B", f"mifal/issue-{a}", f"origin/mifal/issue-{a}")
            git(clone.dir, "rebase", "-q", "origin/main")
            git(clone.dir, "push", "-q", "--force", "origin", f"mifal/issue-{a}")
            git(h.root, "fetch", "-q", "origin", "main")  # what the merge stage does before its rebase
            await h.rt.stack.tick()
            await h.rt.stack.tick()
        rb = h.record(b)
        assert not stack_events(h, b, "stack.restacked") and h.paths.list_seqs(str(b)) == [1]
        assert rb.stack_base_sha == before.stack_base_sha and remote(h, "rev-parse", f"mifal/issue-{b}") == before.verified_sha
        clone.squash_merge(h, f"mifal/issue-{a}", pr_of(h, a).number)
        await h.rt.stack.tick()
        assert len(stack_events(h, b, "stack.retargeted")) == 1 and h.record(b).stack_on is None
        assert branch_files(h, f"mifal/issue-{b}", "main") == [f"f-{b}.txt"] and pr_of(h, b).base == "main"
        await h.rt.stop()

    asyncio.run(main())


def test_a_scratch_retry_of_a_stacked_ticket_starts_at_the_blockers_current_head_and_its_diff_is_only_its_own(tmp_path):
    async def main():
        h = await stacked_pair(tmp_path)
        a, b = 2, 3
        old = h.record(b)
        new_head = Clone(h).push_commit(f"mifal/issue-{a}", "extra-a.txt", "a fix\n")  # the blocker moved; no restack yet
        assert new_head != old.stack_base_sha
        rec = h.record(b)
        rec.status = "failed"  # type: ignore[assignment]
        save_record(h.paths, rec)
        h.rt.index.upsert(rec)
        await h.rt.retry_issue(b, "scratch", confirm_replace=True)
        await h.run_to_idle()
        rb = h.record(b, 2)
        assert rb.status == "succeeded", rb.error
        assert rb.discarded is True
        assert rb.stack_base_sha == rb.base_sha == new_head  # not the head the first run was stacked on
        assert branch_files(h, f"mifal/issue-{b}", f"mifal/issue-{a}") == [f"f-{b}.txt"]
        await h.rt.stop()

    asyncio.run(main())


def test_a_restack_conflict_goes_to_the_coder_and_back_through_review(tmp_path):
    async def main():
        h = make(tmp_path, responses=[coder(2, "shared.txt", "A\n"), coder(3, "shared.txt", "B\n")])
        umbrella(h, 2)
        await h.rt.start()
        await settle(h)
        a, b = 2, 3
        assert h.record(b).stack_on == a and h.paths.list_seqs(str(b)) == [1]
        new_head = Clone(h).push_commit(f"mifal/issue-{a}", "shared.txt", "A2\n")
        await h.rt.stack.tick()
        seqs = h.paths.list_seqs(str(b))
        assert seqs == [1, 2]  # a conflict run for the Coder; nothing was pushed
        conflict = h.record(b, 2)
        assert conflict.kind == "feedback" and conflict.feedback is not None and conflict.feedback.kind == "conflict"
        assert conflict.stack_on == a
        await h.rt.run_until_idle(60)
        conflict = h.record(b, 2)
        assert conflict.status == "succeeded"
        assert [s.node_name for s in conflict.steps if s.node_type == "agent" and s.role == "reviewer"]  # reviewed again
        assert conflict.stack_base_sha == conflict.base_sha == new_head
        assert git(h.bare, "show", f"mifal/issue-{b}:shared.txt") == "B"
        assert remote(h, "merge-base", "--is-ancestor", new_head, f"mifal/issue-{b}") == ""
        assert [s[0] for s in h.git.diff_stat(h.paths.worktree(str(b)), conflict.base_sha)] == ["shared.txt"]
        await h.rt.stack.tick()  # nothing left to restack
        assert h.paths.list_seqs(str(b)) == [1, 2]
        await h.rt.stop()

    asyncio.run(main())


def test_the_restack_waits_while_the_stacked_runs_own_step_is_running_then_happens(tmp_path):
    async def main():
        h = make(tmp_path, responses=[coder(3, "f-3.txt", "ticket 3\n", delay_s=1.5)])
        a, b = umbrella(h, 2)
        await h.rt.start()
        await h.rt.sync_now()
        await wait_for(lambda: h.rt.index.latest_for_issue(b) is not None and h.record(b).status == "running")
        await wait_for(lambda: h.record(b).stack_base_sha)
        old = h.record(b).stack_base_sha
        new_head = Clone(h).push_commit(f"mifal/issue-{a}", "extra-a.txt", "fix\n")
        await h.rt.stack.tick()
        assert h.record(b).stack_base_sha == old and h.record(b).status == "running"  # its agent may be writing
        await h.rt.run_until_idle(60)  # the run ends; the kick from its end restacks it
        await wait_for(lambda: h.record(b).stack_base_sha == new_head)
        assert len(stack_events(h, b, "stack.restacked")) == 1
        await h.rt.stop()

    asyncio.run(main())


# -- bottom-up merge ----------------------------------------------------------------------------


def test_the_stacked_pr_waits_for_its_base_then_is_retargeted_to_main_after_a_squash(tmp_path):
    async def main():
        h = await stacked_pair(tmp_path)
        a, b = 2, 3
        clone = Clone(h)
        pr_a, pr_b = pr_of(h, a), pr_of(h, b)
        await h.rt.stack.tick()
        assert pr_of(h, b).base == f"mifal/issue-{a}" and h.record(b).stack_on == a  # base not merged yet
        clone.squash_merge(h, f"mifal/issue-{a}", pr_a.number)
        # a person's other commit on main: the rebase has something to move onto
        clone.push_commit("main", "other.txt", "x\n")
        branch_before = remote(h, "rev-parse", f"mifal/issue-{b}")
        await h.rt.stack.tick()
        rb = h.record(b)
        assert pr_of(h, b).base == "main" and pr_of(h, b).body.startswith(f"Closes #{b}\n")
        assert rb.stack_on is None and rb.stack_base_sha is None and rb.base_branch == "main"
        main_sha = remote(h, "rev-parse", "main")
        assert rb.base_sha == main_sha
        assert remote(h, "rev-parse", f"mifal/issue-{b}") != branch_before
        assert remote(h, "merge-base", "--is-ancestor", main_sha, f"mifal/issue-{b}") == ""
        assert branch_files(h, f"mifal/issue-{b}", "main") == [f"f-{b}.txt"]  # only its own change on top of main
        assert remote(h, "rev-list", "--count", f"main..mifal/issue-{b}") == "1"
        assert [e["message"] for e in stack_events(h, b, "stack.retargeted")] == [f"Retargeted onto main (was stacked on #{a})"]
        assert f"mifal/issue-{a}" in remote(h, "branch", "--list", f"mifal/issue-{a}")  # the blocker's branch is kept
        assert pr_b.number == pr_of(h, b).number  # the same PR
        await h.rt.stack.tick()  # idempotent
        assert len(stack_events(h, b, "stack.retargeted")) == 1
        await h.rt.stop()

    asyncio.run(main())


def test_a_merged_blockers_worktree_is_kept_until_the_stack_is_retargeted(tmp_path):
    async def main():
        h = await stacked_pair(tmp_path)
        a, b = 2, 3
        wt = h.paths.worktree(str(a))
        assert wt.exists()
        Clone(h).squash_merge(h, f"mifal/issue-{a}", pr_of(h, a).number)
        h.rt._syncer._cleanup_due = True
        await h.rt.sync_now()
        assert wt.exists()  # the PR stacked on it still names its branch as the base
        await h.rt.stack.tick()
        assert h.record(b).stack_on is None
        h.rt._syncer._cleanup_due = True
        await h.rt.sync_now()
        assert not wt.exists()  # nothing is based on it any more: the usual cleanup
        await h.rt.stop()

    asyncio.run(main())


def test_a_restart_in_the_middle_of_a_retarget_finishes_it(tmp_path):
    async def main():
        h = await stacked_pair(tmp_path)
        a, b = 2, 3
        clone = Clone(h)
        clone.squash_merge(h, f"mifal/issue-{a}", pr_of(h, a).number)
        calls: list[str] = []
        real = h.gh.update_pr_base

        def crash(number: int, base: str) -> None:  # the process dies after the push, before the PR is retargeted
            calls.append(base)
            raise RuntimeError("killed")

        h.gh.update_pr_base = crash  # type: ignore[method-assign]
        await h.rt.stack.tick()
        assert calls == ["main"] and pr_of(h, b).base == f"mifal/issue-{a}" and h.record(b).stack_on == a
        pushed = remote(h, "rev-parse", f"mifal/issue-{b}")
        assert remote(h, "merge-base", "--is-ancestor", remote(h, "rev-parse", "main"), f"mifal/issue-{b}") == ""
        h.gh.update_pr_base = real  # type: ignore[method-assign]
        await h.rt.stop()
        h.rt = h.make_runtime()  # a new server
        await h.rt.start()
        await h.rt.stack.tick()
        rb = h.record(b)
        assert pr_of(h, b).base == "main" and rb.stack_on is None and rb.base_branch == "main"
        assert remote(h, "rev-parse", f"mifal/issue-{b}") == pushed  # not rebased or pushed a second time
        assert len(stack_events(h, b, "stack.retargeted")) == 1
        await h.rt.stop()

    asyncio.run(main())


def test_the_merge_manager_holds_a_stacked_pr_until_its_base_merged(tmp_path):
    async def main():
        from mifal import merge_manager

        h = await stacked_pair(tmp_path)
        home = open_home()
        save_global_settings(home, load_global_settings(home).model_copy(update={"merge_manager": True}))
        result = await asyncio.to_thread(merge_manager.run, h.project, h.engine, h.rt, "default")
        by = {o.number: o for o in result.outcomes}
        assert by[3].outcome == "train" and "after #2, stacked" in by[3].detail
        await h.rt.stop()

    asyncio.run(main())


def test_a_three_level_stack_merges_in_order(tmp_path):
    async def main():
        h = make(tmp_path)
        a, b, c = umbrella(h, 3)
        await h.rt.start()
        await settle(h)
        assert [h.record(n).stack_on for n in (a, b, c)] == [None, a, b]
        assert pr_of(h, c).base == f"mifal/issue-{b}"
        clone = Clone(h)
        clone.squash_merge(h, f"mifal/issue-{a}", pr_of(h, a).number)
        await h.rt.stack.tick()  # B moves onto main, and C follows B's new head
        assert pr_of(h, b).base == "main" and h.record(b).stack_on is None
        assert pr_of(h, c).base == f"mifal/issue-{b}" and h.record(c).stack_on == b  # not before B merged
        assert h.record(c).stack_base_sha == remote(h, "rev-parse", f"mifal/issue-{b}")
        assert branch_files(h, f"mifal/issue-{c}", f"mifal/issue-{b}") == [f"f-{c}.txt"]
        clone.squash_merge(h, f"mifal/issue-{b}", pr_of(h, b).number)
        await h.rt.stack.tick()
        assert pr_of(h, c).base == "main" and h.record(c).stack_on is None
        assert branch_files(h, f"mifal/issue-{c}", "main") == [f"f-{c}.txt"]
        clone.squash_merge(h, f"mifal/issue-{c}", pr_of(h, c).number)
        assert {p.state for p in h.gh.list_prs()} == {"merged"}
        await h.rt.stop()

    asyncio.run(main())


# -- a blocker fails ----------------------------------------------------------------------------


def fail_run(h: Harness, number: int) -> None:
    rec = h.record(number)
    rec.status, rec.finished_at = "failed", now_iso()
    rec.error = RunError(reason="step_error", message="boom")
    save_record(h.paths, rec)
    h.rt.index.upsert(rec)


async def failed_stack(tmp_path: Path, **kw: Any) -> tuple[Harness, int, int, int]:
    h = make(tmp_path, **kw)
    a, b, c = umbrella(h, 3)
    await h.rt.start()
    await settle(h)
    assert [h.record(n).stack_on for n in (b, c)] == [a, b]
    fail_run(h, a)
    await h.rt.stack.tick()
    return h, a, b, c


def test_a_failed_blocker_pauses_every_run_stacked_on_it(tmp_path):
    async def main():
        h, a, b, c = await failed_stack(tmp_path)
        for n in (b, c):
            rec = h.record(n)
            assert rec.stack_hold is not None and rec.stack_hold.blocker == a
            assert rec.stack_hold.reason == f"Blocker #{a} failed"
            assert [e["message"] for e in stack_events(h, n, "stack.paused")] == [f"Blocker #{a} failed"]
        # the board shows it, and the merge manager does not touch it
        summary = h.rt.index.list(str(b))[0]
        assert summary.stack_on == a and summary.stack_hold is not None
        await h.rt.stop()

    asyncio.run(main())


def test_a_run_in_the_middle_of_a_step_pauses_as_waiting_and_a_closed_blocker_pr_pauses_too(tmp_path):
    async def main():
        h = make(tmp_path, responses=[coder(3, "f-3.txt", "ticket 3\n", delay_s=3)])
        a, b = umbrella(h, 2)
        await h.rt.start()
        await h.rt.sync_now()
        await wait_for(lambda: h.rt.index.latest_for_issue(b) is not None and h.record(b).status == "running")
        h.gh.close_pr(pr_of(h, a).number)  # closed without merging
        await h.rt.stack.tick()
        rb = h.record(b)
        assert rb.status == "waiting" and rb.stack_hold is not None and rb.stack_hold.reason == f"Blocker #{a} failed"
        assert rb.waiting_step is None and not h.rt._run_tasks and "mifal:failed" not in h.gh.labels_of(b)
        await h.rt.stop()

    asyncio.run(main())


def test_retry_blocker_resumes_the_stack_when_the_blocker_passes_review_again(tmp_path):
    async def main():
        h, a, b, c = await failed_stack(tmp_path)
        queued = await h.rt.stack_retry_blocker(c)  # asked on any paused run of the stack
        assert queued.ticket == str(a) and queued.status == "queued"
        await h.rt.run_until_idle(60)
        assert h.record(a).status == "succeeded"
        await h.rt.stack.tick()
        for n in (b, c):
            assert h.record(n).stack_hold is None
            assert len(stack_events(h, n, "stack.resumed")) == 1
        # the blocker was rebuilt from scratch, so its head moved: the stack is rebased onto it
        await h.rt.stack.tick()
        assert h.record(b).stack_base_sha == remote(h, "rev-parse", f"mifal/issue-{a}")
        await h.rt.stop()

    asyncio.run(main())


def test_unstack_rebases_the_run_onto_main_and_it_continues_as_a_normal_run(tmp_path):
    async def main():
        h, a, b, c = await failed_stack(tmp_path)
        await h.rt.stack_unstack(b)
        rb = h.record(b)
        assert rb.stack_on is None and rb.stack_hold is None and rb.base_branch == "main"
        assert pr_of(h, b).base == "main"
        assert branch_files(h, f"mifal/issue-{b}", "main") == [f"f-{b}.txt"]  # without the failed blocker's work
        assert remote(h, "rev-list", "--count", f"main..mifal/issue-{b}") == "1"
        # the run above it now waits for this one, not for the failed blocker
        rc = h.record(c)
        assert rc.stack_on == b and rc.stack_hold is not None and rc.stack_hold.blocker == b
        await h.rt.stack.tick()  # B is healthy (succeeded): C resumes and is restacked onto B's new head
        assert h.record(c).stack_hold is None
        await h.rt.stack.tick()
        assert h.record(c).stack_base_sha == remote(h, "rev-parse", f"mifal/issue-{b}")
        await h.rt.stop()

    asyncio.run(main())


def test_cancel_stack_cancels_every_run_stacked_on_the_blocker(tmp_path):
    async def main():
        h, a, b, c = await failed_stack(tmp_path)
        out = await h.rt.stack_cancel(b)
        assert sorted(r.ticket for r in out) == [str(b), str(c)]
        for n in (b, c):
            assert h.record(n).status == "cancelled" and h.record(n).stack_hold is None
        assert h.record(a).status == "failed"  # the blocker itself is untouched
        await h.rt.stack.tick()
        assert h.record(b).status == "cancelled"
        await h.rt.stop()

    asyncio.run(main())


def test_a_stack_action_on_a_run_that_is_not_paused_is_refused(tmp_path):
    async def main():
        h = await stacked_pair(tmp_path)
        for call in (h.rt.stack_retry_blocker, h.rt.stack_unstack, h.rt.stack_cancel):
            try:
                await call(3)
            except ValueError as exc:
                assert "not paused" in str(exc)
            else:
                raise AssertionError("expected a refusal")
        await h.rt.stop()

    asyncio.run(main())


# -- check slots (#272) -------------------------------------------------------------------------


def _hold_all_slots(h: Harness):
    from mifal.runtime import check_slots
    from mifal.settings import load_settings

    directory, limit = check_slots.slots_dir(h.rt.project.home), load_settings(h.rt.project).max_concurrent_checks
    directory.mkdir(parents=True, exist_ok=True)
    held = [check_slots._try_slot(directory, limit) for _ in range(limit)]
    assert None not in held
    return directory, limit, held


def _release(held: list[int]) -> None:
    import os

    for fd in held:
        os.close(fd)


def _with_test_command(h: Harness) -> None:
    from mifal.profile import save_profile
    from mifal.schemas import RepoProfile, VerifiedCommand

    save_profile(h.rt.project, RepoProfile(status="verified", commands={"test": VerifiedCommand(kind="test", command="true", status="pass")}))


def _select_a_test(monkeypatch) -> None:
    """The slot is only taken when a test is selected for the changed files (#780)."""
    from mifal.runtime import targeted_tests

    monkeypatch.setattr(targeted_tests, "select_tests", lambda wt, changed: ["tests/test_x.py"])


def test_a_restack_with_no_selected_test_takes_no_slot_even_when_all_are_held(tmp_path, monkeypatch):
    from mifal.runtime import targeted_tests

    async def main():
        monkeypatch.setattr(targeted_tests, "select_tests", lambda wt, changed: [])
        h = await stacked_pair(tmp_path)
        a, b = 2, 3
        _with_test_command(h)
        new_head = Clone(h).push_commit(f"mifal/issue-{a}", "extra-a.txt", "a fix\n")
        _, _, held = _hold_all_slots(h)
        try:
            assert await asyncio.wait_for(h.rt.stack.restack(h.record(b)), 60)
        finally:
            _release(held)
        assert h.record(b).stack_base_sha == new_head
        await h.rt.stop()

    asyncio.run(main())


def test_a_restack_waits_for_a_check_slot_without_the_git_lock_and_a_cancel_frees_it(tmp_path, monkeypatch):
    from mifal.runtime import check_slots

    async def main():
        monkeypatch.setattr(check_slots, "POLL_S", 0.02)
        _select_a_test(monkeypatch)
        h = await stacked_pair(tmp_path)
        a, b = 2, 3
        _with_test_command(h)
        old = h.record(b).stack_base_sha
        new_head = Clone(h).push_commit(f"mifal/issue-{a}", "extra-a.txt", "a fix\n")
        directory, limit, held = _hold_all_slots(h)
        try:
            task = asyncio.ensure_future(h.rt.stack.restack(h.record(b)))
            await wait_for(lambda: any("Waiting for another check" in e["message"] for e in stack_events(h, b, "info")))
            assert not h.rt.git_lock.locked() and not task.done()  # waiting holds no git lock
            assert h.record(b).stack_base_sha == old
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        finally:
            _release(held)
        free = check_slots._try_slot(directory, limit)  # the cancelled restack took nothing
        assert free is not None
        _release([free])
        assert await h.rt.stack.restack(h.record(b))  # and it restacks once a slot is free
        assert h.record(b).stack_base_sha == new_head
        await h.rt.stop()

    asyncio.run(main())


def test_a_retarget_waits_for_a_check_slot_without_the_git_lock(tmp_path, monkeypatch):
    from mifal.runtime import check_slots

    async def main():
        monkeypatch.setattr(check_slots, "POLL_S", 0.02)
        _select_a_test(monkeypatch)
        h = await stacked_pair(tmp_path)
        a, b = 2, 3
        _with_test_command(h)
        Clone(h).squash_merge(h, f"mifal/issue-{a}", pr_of(h, a).number)
        _, _, held = _hold_all_slots(h)
        try:
            task = asyncio.ensure_future(h.rt.stack.retarget(h.record(b)))
            await wait_for(lambda: any("Waiting for another check" in e["message"] for e in stack_events(h, b, "info")))
            assert not h.rt.git_lock.locked() and not task.done()
            assert h.record(b).stack_on == a
        finally:
            _release(held)
        assert await task
        assert h.record(b).stack_on is None
        await h.rt.stop()

    asyncio.run(main())


def test_a_restack_without_a_test_command_takes_no_slot(tmp_path):
    async def main():
        h = await stacked_pair(tmp_path)
        a, b = 2, 3
        new_head = Clone(h).push_commit(f"mifal/issue-{a}", "extra-a.txt", "a fix\n")
        _, _, held = _hold_all_slots(h)
        try:
            assert await asyncio.wait_for(h.rt.stack.restack(h.record(b)), 30)
        finally:
            _release(held)
        assert h.record(b).stack_base_sha == new_head
        await h.rt.stop()

    asyncio.run(main())


# -- the git lock covers only git (#345) --------------------------------------------------------


def _block_tests(monkeypatch):
    """Stand in for the targeted tests: they block until `release` is set, and `started` says they are running."""
    from mifal.runtime.stack import Stacker

    started, release = asyncio.Event(), asyncio.Event()

    async def slow(self, rec, base_ref):
        started.set()
        await release.wait()
        return None

    monkeypatch.setattr(Stacker, "_targeted_failure", slow)
    return started, release


def test_a_restack_runs_its_tests_without_the_git_lock_and_guards_its_worktree(tmp_path, monkeypatch):
    async def main():
        h = await stacked_pair(tmp_path)
        a, b = 2, 3
        new_head = Clone(h).push_commit(f"mifal/issue-{a}", "extra-a.txt", "a fix\n")
        started, release = _block_tests(monkeypatch)
        task = asyncio.ensure_future(h.rt.stack.restack(h.record(b)))
        await asyncio.wait_for(started.wait(), 30)
        assert not h.rt.git_lock.locked() and h.rt.stack.busy(str(b))
        async with h.rt.git("another git operation"):  # a merge stage's rebase of another task gets the lock at once
            pass
        assert not await h.rt.stack.restack(h.record(b))  # a second restack of the ticket waits
        assert not await h.rt.stack.retarget(h.record(b), force=True)
        assert not task.done()
        release.set()
        assert await task
        assert not h.rt.stack.busy(str(b)) and h.record(b).stack_base_sha == new_head
        await h.rt.stop()

    asyncio.run(main())


def test_a_blocker_that_moves_while_the_restack_tests_run_means_no_push_and_a_new_restack(tmp_path, monkeypatch):
    async def main():
        h = await stacked_pair(tmp_path)
        a, b = 2, 3
        clone = Clone(h)
        clone.push_commit(f"mifal/issue-{a}", "extra-a.txt", "a fix\n")
        before = remote(h, "rev-parse", f"mifal/issue-{b}")
        started, release = _block_tests(monkeypatch)
        task = asyncio.ensure_future(h.rt.stack.restack(h.record(b)))
        await asyncio.wait_for(started.wait(), 30)
        second = clone.push_commit(f"mifal/issue-{a}", "extra-a2.txt", "another fix\n")  # the blocker moves again
        release.set()
        assert not await task
        assert remote(h, "rev-parse", f"mifal/issue-{b}") == before  # nothing was sent to GitHub
        assert not h.rt.stack._failed and not h.rt.stack.busy(str(b))
        assert await h.rt.stack.restack(h.record(b))  # the next poll restacks on the newer head
        assert h.record(b).stack_base_sha == second
        await h.rt.stop()

    asyncio.run(main())


def test_a_base_that_moves_while_the_retarget_tests_run_means_no_push_and_a_new_retarget(tmp_path, monkeypatch):
    async def main():
        h = await stacked_pair(tmp_path)
        a, b = 2, 3
        clone = Clone(h)
        clone.squash_merge(h, f"mifal/issue-{a}", pr_of(h, a).number)
        before = remote(h, "rev-parse", f"mifal/issue-{b}")
        started, release = _block_tests(monkeypatch)
        task = asyncio.ensure_future(h.rt.stack.retarget(h.record(b)))
        await asyncio.wait_for(started.wait(), 30)
        assert not h.rt.git_lock.locked()
        clone.push_commit("main", "other.txt", "main moved\n")
        release.set()
        assert not await task
        assert remote(h, "rev-parse", f"mifal/issue-{b}") == before and h.record(b).stack_on == a
        assert not h.rt.stack._failed
        assert await h.rt.stack.retarget(h.record(b))
        assert h.record(b).stack_on is None
        await h.rt.stop()

    asyncio.run(main())


# -- a merged base is not a base (#358) ---------------------------------------------------------


def test_a_retarget_conflict_clears_the_stack_and_sends_the_pr_to_fix(tmp_path):
    async def main():
        h = make(tmp_path)
        umbrella(h, 2)
        await h.rt.start()
        await settle(h)
        a, b = 2, 3
        clone = Clone(h)
        clone.squash_merge(h, f"mifal/issue-{a}", pr_of(h, a).number)
        main_sha = clone.push_commit("main", f"f-{b}.txt", "from main\n")  # the same file as B's own change
        old = h.record(b).stack_base_sha
        await h.rt.stack.tick()
        rb = h.record(b)
        assert rb.stack_on is None and rb.stack_base_sha is None and rb.stack_pr is None
        seqs = h.paths.list_seqs(str(b))
        assert seqs[:2] == [1, 2]
        fix = h.record(b, 2)
        assert fix.kind == "feedback" and fix.feedback is not None and fix.feedback.kind == "conflict"
        assert fix.stack_on is None
        note = fix.feedback.note or ""
        assert f"f-{b}.txt" in note and "origin/main" in note and old[:7] in note
        await h.rt.stack.tick()  # the same main sha: no second Fix
        assert h.paths.list_seqs(str(b)) == seqs
        assert remote(h, "rev-parse", "main") == main_sha
        await h.rt.stop()

    asyncio.run(main())


def test_a_retarget_conflict_with_no_fix_leaves_the_card_cant_merge_not_stacked(tmp_path):
    async def main():
        h = make(tmp_path)
        umbrella(h, 2)
        await h.rt.start()
        await settle(h)
        a, b = 2, 3
        clone = Clone(h)
        clone.squash_merge(h, f"mifal/issue-{a}", pr_of(h, a).number)
        clone.push_commit("main", f"f-{b}.txt", "from main\n")

        def refuse(*args: Any, **kw: Any) -> Any:
            raise RuntimeError("max runs reached")

        h.rt.create_run = refuse  # type: ignore[method-assign]
        await h.rt.stack.tick()
        rb = h.record(b)
        assert rb.stack_on is None and rb.stack_base_sha is None and rb.stack_pr is None
        assert h.paths.list_seqs(str(b)) == [1]
        from mifal import merge_manager

        found = merge_manager.retarget_conflicts(h.engine)[b]
        assert found["run"] == rb.seq and found["detail"].startswith("Can't merge: moving onto main conflicts in")
        assert f"f-{b}.txt" in found["detail"]
        await h.rt.stop()

    asyncio.run(main())


def test_a_run_started_from_a_record_whose_base_is_gone_starts_on_the_base_branch(tmp_path):
    async def main():
        h = await stacked_pair(tmp_path)
        a, b = 2, 3
        assert h.record(b).stack_on == a
        remote(h, "branch", "-D", f"mifal/issue-{a}")  # the base merged and GitHub deleted its branch
        fetched: list[str] = []
        real = h.git.fetch

        def spy(branch: str, *args: Any, **kw: Any) -> Any:
            fetched.append(branch)
            return real(branch, *args, **kw)

        h.git.fetch = spy  # type: ignore[method-assign]
        await h.rt.send_back(b, "change X <!-- mifal:fake -->")
        await h.rt.run_until_idle(60)
        rb = h.record(b, 2)
        assert rb.kind == "feedback" and rb.status == "succeeded"
        assert rb.stack_on is None and rb.base_branch == "main"
        assert f"mifal/issue-{a}" not in fetched
        await h.rt.stop()

    asyncio.run(main())


def test_a_base_that_goes_away_between_the_look_and_the_fetch_is_no_failure(tmp_path):
    """#1211 run 2: the branch was there when the run looked, then the blocker merged and GitHub deleted it."""
    async def main():
        h = await stacked_pair(tmp_path)
        a, b = 2, 3
        gone = f"mifal/issue-{a}"
        real = h.git.remote_branch_exists

        def look(branch: str) -> bool:
            there = real(branch)
            if there and branch == gone:
                remote(h, "branch", "-D", gone)
            return there

        h.git.remote_branch_exists = look  # type: ignore[method-assign]
        await h.rt.send_back(b, "change X <!-- mifal:fake -->")
        await h.rt.run_until_idle(60)
        rb = h.record(b, 2)
        assert rb.status == "succeeded", rb.error
        assert rb.stack_on is None and rb.base_branch == "main"
        await h.rt.stop()

    asyncio.run(main())


# -- a restart in the middle of a restack or retarget (#354) ------------------------------------


def _die_after_rebase(monkeypatch):
    """The process dies after the rebase, before the push: the tests step is cancelled and nothing cleans up."""
    from mifal.runtime.stack import Stacker

    async def killed(self, rec, base_ref):
        raise asyncio.CancelledError

    monkeypatch.setattr(Stacker, "_targeted_failure", killed)
    return monkeypatch


async def _interrupted(h: Harness, monkeypatch, kind: str, b: int) -> tuple[str, str]:
    """Run `kind` on #b until the kill; returns (local head left in the worktree, remote head)."""
    _die_after_rebase(monkeypatch)
    call = h.rt.stack.retarget if kind == "retarget" else h.rt.stack.restack
    try:
        await call(h.record(b))
    except asyncio.CancelledError:
        pass
    monkeypatch.undo()
    wt = h.paths.worktree(str(b))
    local, pushed = git(wt, "rev-parse", "HEAD"), remote(h, "rev-parse", f"mifal/issue-{b}")
    assert local != pushed and (h.paths.ticket_dir(str(b)) / "stack-step.json").exists()
    return local, pushed


async def _prepare_step(h: Harness, kind: str) -> Clone:
    a = 2
    clone = Clone(h)
    if kind == "retarget":
        clone.squash_merge(h, f"mifal/issue-{a}", pr_of(h, a).number)
    else:
        clone.push_commit(f"mifal/issue-{a}", "extra-a.txt", "a fix\n")
    return clone


def _step_file(h: Harness, b: int):
    return h.paths.ticket_dir(str(b)) / "stack-step.json"


def _done(h: Harness, kind: str, b: int) -> bool:
    return h.record(b).stack_on is None if kind == "retarget" else bool(stack_events(h, b, "stack.restacked"))


def test_an_interrupted_retarget_or_restack_recovers_on_the_next_tick_and_pushes(tmp_path, monkeypatch):
    async def main(kind: str):
        h = await stacked_pair(tmp_path / kind)
        b = 3
        await _prepare_step(h, kind)
        local, pushed = await _interrupted(h, monkeypatch, kind, b)
        await h.rt.stop()
        h.rt = h.make_runtime()  # a new server
        await h.rt.start()
        await h.rt.stack.tick()
        assert _done(h, kind, b)
        assert remote(h, "rev-parse", f"mifal/issue-{b}") != pushed  # the rebase was redone and pushed
        assert not _step_file(h, b).exists()
        word = "retarget" if kind == "retarget" else "restack"
        messages = [e["message"] for seq in h.paths.list_seqs(str(b)) for e in h.events(b, seq)]
        assert f"Restarted {word}: dropped the unfinished local rebase {local[:7]}" in messages
        assert git(h.paths.worktree(str(b)), "rev-parse", f"refs/mifal/replaced/{b}-{local[:7]}") == local
        await h.rt.stop()

    for kind in ("retarget", "restack"):
        asyncio.run(main(kind))


def test_a_branch_that_differs_because_of_a_foreign_push_or_a_coder_commit_is_still_refused(tmp_path, monkeypatch):
    async def main(kind: str, how: str):
        h = await stacked_pair(tmp_path / f"{kind}-{how}")
        b = 3
        clone = await _prepare_step(h, kind)
        local, pushed = await _interrupted(h, monkeypatch, kind, b)
        wt = h.paths.worktree(str(b))
        if how == "push":
            foreign = clone.push_commit(f"mifal/issue-{b}", "theirs.txt", "someone's work\n")
            expected_remote, expected_local = foreign, local
        else:  # a Coder commit on top of the unfinished rebase
            (wt / "mine.txt").write_text("unpushed work\n")
            git(wt, "add", "-A")
            git(wt, "-c", "user.email=c@example.com", "-c", "user.name=Coder", "commit", "-q", "-m", "coder")
            expected_remote, expected_local = pushed, git(wt, "rev-parse", "HEAD")
        await h.rt.stack.tick()
        assert not _done(h, kind, b)
        assert remote(h, "rev-parse", f"mifal/issue-{b}") == expected_remote  # nothing pushed
        assert git(wt, "rev-parse", "HEAD") == expected_local  # nothing dropped
        errors = [e["message"] for seq in h.paths.list_seqs(str(b)) for e in h.events(b, seq) if e["type"] == "error"]
        assert any("differs from the PR on GitHub; resolve by hand" in m for m in errors)
        await h.rt.stop()

    for kind in ("retarget", "restack"):
        for how in ("push", "commit"):
            asyncio.run(main(kind, how))


def test_the_step_record_is_cleared_when_a_step_succeeds_or_fails(tmp_path, monkeypatch):
    from mifal.runtime.stack import Stacker

    async def main(kind: str, fail: bool):
        h = await stacked_pair(tmp_path / f"{kind}-{fail}")
        b = 3
        await _prepare_step(h, kind)
        if fail:
            async def failing(self, rec, base_ref):
                return "boom"

            monkeypatch.setattr(Stacker, "_targeted_failure", failing)
        call = h.rt.stack.retarget if kind == "retarget" else h.rt.stack.restack
        assert await call(h.record(b)) is not fail
        assert not _step_file(h, b).exists()
        monkeypatch.undo()
        await h.rt.stop()

    for kind in ("retarget", "restack"):
        for fail in (False, True):
            asyncio.run(main(kind, fail))


def _refuse_the_wall(monkeypatch):
    """#1472: the repo's wall is `on` and cannot start, so the tests after the rebase raise `WallRefused`."""
    from mifal.runtime import wall_scope
    from mifal.runtime.stack import Stacker

    async def refused(self, rec, base_ref):
        raise wall_scope.WallRefused("error: the step did not run: the wall did not start. next: run `mifal doctor`")

    monkeypatch.setattr(Stacker, "_targeted_failure", refused)


def _wall_events(h: Harness, b: int) -> list[str]:
    return [e["message"] for seq in h.paths.list_seqs(str(b)) for e in h.events(b, seq)
            if e["type"] == "error" and "wall for the tests cannot start" in e["message"]]


def test_a_wall_that_cannot_start_undoes_the_rebase_tells_it_once_and_is_tried_again_later(tmp_path, monkeypatch):
    async def main(kind: str):
        h = await stacked_pair(tmp_path / kind)
        b = 3
        await _prepare_step(h, kind)
        wt = h.paths.worktree(str(b))
        pushed = remote(h, "rev-parse", f"mifal/issue-{b}")
        call = h.rt.stack.retarget if kind == "retarget" else h.rt.stack.restack
        _refuse_the_wall(monkeypatch)
        assert await call(h.record(b)) is False
        assert await call(h.record(b)) is False  # the next poll
        assert git(wt, "rev-parse", "HEAD") == pushed  # not left rebased and unpushed
        assert remote(h, "rev-parse", f"mifal/issue-{b}") == pushed  # nothing pushed
        assert not _step_file(h, b).exists()
        assert not _done(h, kind, b)
        assert len(_wall_events(h, b)) == 1 and "mifal doctor" in _wall_events(h, b)[0]  # told once, not on each poll
        assert not any("differs from the PR" in e["message"] for seq in h.paths.list_seqs(str(b)) for e in h.events(b, seq))
        monkeypatch.undo()  # the wall works again: the same head is tried again (it was no failure)
        assert await call(h.record(b)) is True
        assert _done(h, kind, b)
        await h.rt.stop()

    for kind in ("retarget", "restack"):
        asyncio.run(main(kind))


def test_unstack_and_rebase_onto_base_answer_with_the_text_of_a_wall_that_cannot_start(tmp_path, monkeypatch):
    async def main():
        h = await stacked_pair(tmp_path)
        b = 3
        await _prepare_step(h, "retarget")
        wt = h.paths.worktree(str(b))
        pushed = remote(h, "rev-parse", f"mifal/issue-{b}")
        _refuse_the_wall(monkeypatch)
        with pytest.raises(ValueError, match="the wall did not start"):
            await h.rt.stack.retarget(h.record(b), force=True)
        with pytest.raises(ValueError, match="the wall did not start"):
            await h.rt.stack.rebase_onto_base(h.record(b))
        assert git(wt, "rev-parse", "HEAD") == pushed and remote(h, "rev-parse", f"mifal/issue-{b}") == pushed
        assert not _step_file(h, b).exists()
        await h.rt.stop()

    asyncio.run(main())


def test_the_targeted_tests_after_a_rebase_run_once_more_when_they_fail(tmp_path, monkeypatch):
    """#383: one retry of a failed command, as the merge turn does; a failure after that is reported with both tries."""
    from types import SimpleNamespace

    from mifal import profile as repo_profile
    from mifal.runtime import checks_runner, targeted_tests
    from mifal.runtime.check_slots import check_slot
    from mifal.runtime.stack import Stacker
    from mifal.schemas import RepoProfile, VerifiedCommand

    class Shell:
        def __init__(self, codes):
            self.codes, self.calls = list(codes), 0

        async def __call__(self, command, *, cwd, env, timeout_s):
            self.calls += 1
            code = self.codes.pop(0)
            return SimpleNamespace(timed_out=False, exit_code=code, output="1 failed" if code else "ok")

    async def main(codes, expected_failure):
        h = await stacked_pair(tmp_path / f"t{len(codes)}{codes[0]}{codes[-1]}")
        repo_profile.save_profile(h.project, RepoProfile(
            status="unverified", commands={"test": VerifiedCommand(kind="test", command="pytest -q")}))
        monkeypatch.setattr(targeted_tests, "select_tests", lambda wt, changed: ["tests/test_x.py"])
        monkeypatch.setattr(h.rt.ports.git, "changed_files", lambda wt, ref: ["x.py"], raising=False)
        shell = Shell(codes)
        monkeypatch.setattr(checks_runner, "run_shell", shell)
        monkeypatch.setattr(Stacker, "_slot", lambda self, rec: check_slot(None, 1))  # not the machine-wide slot (#836)
        try:
            failure = await Stacker._targeted_failure(h.rt.stack, h.record(3), "origin/main")
            assert (failure is not None) is expected_failure, failure
            assert shell.calls == len(codes)
            if failure:
                assert "both tries" in failure
        finally:
            monkeypatch.undo()
            await h.rt.stop()

    asyncio.run(main([1, 0], False))  # a flake: the second try passes, the restack goes on
    asyncio.run(main([1, 1], True))  # failed twice: reported


def test_exit_code_five_after_a_rebase_is_no_failure_and_the_repo_command_checks_instead(tmp_path, monkeypatch):
    """#1498: pytest's exit code 5 means no test ran. The restack does not fail on it, never calls it a pass, and runs the
    repo's own test command; a real failure (1, 2) and a failure whose second try ran nothing still fail."""
    from types import SimpleNamespace

    from mifal import profile as repo_profile
    from mifal.runtime import checks_runner, targeted_tests
    from mifal.runtime.check_slots import check_slot
    from mifal.runtime.stack import Stacker
    from mifal.schemas import RepoProfile, VerifiedCommand

    class Shell:
        def __init__(self, codes):
            self.codes, self.commands = list(codes), []

        async def __call__(self, command, *, cwd, env, timeout_s):
            self.commands.append(command)
            code = self.codes.pop(0)
            return SimpleNamespace(timed_out=False, exit_code=code, output={0: "ok", 5: "1 skipped in 0.01s"}.get(
                code, "FAILED tests/test_x.py::test_a - assert 0\n1 failed"))

    async def main(n, selected, codes, failure, calls):
        h = await stacked_pair(tmp_path / f"t{n}")
        repo_profile.save_profile(h.project, RepoProfile(
            status="unverified", commands={"test": VerifiedCommand(kind="test", command="pytest -q")}))
        monkeypatch.setattr(targeted_tests, "select_tests", lambda wt, changed: selected)
        monkeypatch.setattr(h.rt.ports.git, "changed_files", lambda wt, ref: ["x.py"], raising=False)
        shell = Shell(codes)
        monkeypatch.setattr(checks_runner, "run_shell", shell)
        monkeypatch.setattr(Stacker, "_slot", lambda self, rec: check_slot(None, 1))
        try:
            rec = h.record(3)
            got = await Stacker._targeted_failure(h.rt.stack, rec, "origin/main")
            assert len(shell.commands) == calls, shell.commands
            if failure is None:
                assert got is None, got
            else:
                assert got is not None and got.splitlines()[0].startswith("`pytest -q"), got
                assert all(part in got for part in failure), got
            return shell.commands, [e["message"] for e in h.events(3, rec.seq)]
        finally:
            monkeypatch.undo()
            await h.rt.stop()

    only_e2e, events = asyncio.run(main(1, ["tests/e2e/test_ui.py"], [0], None, 1))  # the file is not picked at all
    assert only_e2e == ['pytest -q -m "not perf"']
    assert any(m.startswith("No test ran: `tests/e2e/test_ui.py` is an opt-in test") for m in events), events
    ran, events = asyncio.run(main(2, ["tests/test_ui.py"], [5, 0], None, 2))
    assert ran == ['pytest -q tests/test_ui.py -m "not perf"', 'pytest -q -m "not perf"']
    assert any(m.startswith("No test ran: `tests/test_ui.py` skipped itself") and m.endswith("ran instead and passed.")
               for m in events), events
    asyncio.run(main(3, ["tests/test_ui.py"], [5, 1, 1], ["exited with 1 on both tries", "test_x.py::test_a"], 3))
    asyncio.run(main(4, ["tests/test_ui.py"], [1, 5], ["exited with 1", "ran no test"], 2))  # a rerun of nothing proves nothing
    asyncio.run(main(5, ["tests/test_ui.py"], [2, 2], ["exited with 2 on both tries"], 2))
    asyncio.run(main(6, ["tests/test_ui.py"], [5, 5], None, 2))  # nothing ran twice: the board's rules decide


def test_the_targeted_tests_after_a_rebase_wait_for_free_disk(tmp_path, monkeypatch):
    """The restack and baseline test run waits like the merge stage: an event for the reason, then the tests run."""
    from types import SimpleNamespace

    from mifal import disk, profile as repo_profile
    from mifal.runtime import checks_runner, targeted_tests
    from mifal.runtime.check_slots import check_slot
    from mifal.runtime.stack import Stacker
    from mifal.schemas import RepoProfile, VerifiedCommand

    async def main():
        h = await stacked_pair(tmp_path / "disk")
        repo_profile.save_profile(h.project, RepoProfile(
            status="unverified", commands={"test": VerifiedCommand(kind="test", command="pytest -q")}))
        monkeypatch.setattr(targeted_tests, "select_tests", lambda wt, changed: ["tests/test_x.py"])
        monkeypatch.setattr(h.rt.ports.git, "changed_files", lambda wt, ref: ["x.py"], raising=False)
        monkeypatch.setattr(Stacker, "_slot", lambda self, rec: check_slot(None, 1))
        monkeypatch.setattr(disk, "WAIT_POLL_S", 0)
        reasons = ["Waiting for free disk: 0.1 GB free, 5 GB needed"]
        polls: list[int] = []

        # The runtime's own scheduler also calls disk.low; only the stacker's call (made from this
        # task, after the flag is set) may consume the reason and be counted.
        mine = contextvars.ContextVar("mine", default=False)

        def low(path, need):
            if not mine.get():
                return None
            polls.append(1)
            return reasons.pop(0) if reasons else None

        ran: list[str] = []

        async def shell(command, *, cwd, env, timeout_s):
            ran.append(command)
            assert not reasons  # the tests start only after the disk was free
            return SimpleNamespace(timed_out=False, exit_code=0, output="ok")

        monkeypatch.setattr(disk, "low", low)
        monkeypatch.setattr(checks_runner, "run_shell", shell)
        try:
            rec = h.record(3)  # one lookup: the event lands in this seq's file
            mine.set(True)
            assert await Stacker._targeted_failure(h.rt.stack, rec, "origin/main") is None
            assert len(polls) == 2 and len(ran) == 1
            msgs = [e["message"] for e in h.events(3, rec.seq)]
            assert any("Waiting for free disk" in m for m in msgs), msgs
        finally:
            monkeypatch.undo()
            await h.rt.stop()

    asyncio.run(main())


def test_a_ci_repo_runs_no_local_tests_after_a_restack_or_retarget(tmp_path, monkeypatch):
    """#838: `tests_in: ci` pushes the rebased head with no targeted tests; CI on that head must be green to merge."""
    from mifal import profile as repo_profile
    from mifal.runtime import checks_runner, targeted_tests
    from mifal.runtime.stack import Stacker
    from mifal.schemas import RepoProfile, RepoSettings, VerifiedCommand
    from mifal.settings import save_repo_settings

    async def main():
        h = await stacked_pair(tmp_path / "ci")
        save_repo_settings(h.project, RepoSettings(tests_in="ci"))
        repo_profile.save_profile(h.project, RepoProfile(
            status="unverified", commands={"test": VerifiedCommand(kind="test", command="pytest -q")}))
        monkeypatch.setattr(targeted_tests, "select_tests", lambda wt, changed: ["tests/test_x.py"])

        async def boom(*a, **k):
            raise AssertionError("no local test runs in a ci repo")

        monkeypatch.setattr(checks_runner, "run_shell", boom)
        assert await Stacker._targeted_failure(h.rt.stack, h.record(3), "origin/main") is None
        monkeypatch.undo()
        await h.rt.stop()

    asyncio.run(main())


def test_the_slot_hint_counts_a_queued_send_back_but_not_a_conflict_run():
    from types import SimpleNamespace as NS
    from mifal.runtime.engine import Runtime  # noqa: PLC0415

    def run(ticket: str, kind: str, fb: str | None = None, started_at: str | None = None) -> NS:
        return NS(ticket=ticket, kind=kind, status="queued", started_at=started_at, feedback=NS(kind=fb) if fb else None)

    rows = {n: NS(parent=1) for n in (2, 3, 4, 5)}
    waiting = [run("2", "issue"), run("3", "feedback", "sendback"), run("4", "feedback", "conflict"),
               run("5", "feedback", "sendback", started_at="2026-01-01T00:00:00Z")]
    holder = NS(_fresh_issue_run=Runtime._fresh_issue_run, _slot_wait={})
    Runtime._note_slot_waiters(holder, waiting, rows)  # type: ignore[arg-type]
    assert holder._slot_wait == {1: 2}
