"""A ceiling on the `git` processes of a fake run (issue #257), so the count cannot creep back."""

from __future__ import annotations

import asyncio

from engine_stubs import Harness

# Measured with the default workflow (planner, coder, lint, tests, seven reviewers, deliver) on 3 Dec 2026, plus margin.
MAX_GIT_PROCESSES = 59  # +2: the not-done gate lists the changed files of a "Fix ..." ticket (#710); +1: a new worktree is two calls (#1601)
# +10: the Planner and the Coder step each read the real worktree (rev-parse, add, write-tree, two diffs: #1392)
# +4: the End step commits leftovers, reads HEAD and looks for a merged blocker's carried commits before the PR opens (#1489)


def test_a_fake_run_stays_under_the_git_ceiling(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert h.git.count <= MAX_GIT_PROCESSES, dict(h.git.counts)
        # the record keeps the number per step and the total
        assert all(s.git_calls is not None for s in rec.steps)
        assert 0 < rec.git_calls <= h.git.count
        await h.rt.stop()

    asyncio.run(main())


def test_seven_reviewers_share_one_stat_and_one_patch(tmp_path):
    async def main():
        h = Harness(tmp_path)
        calls: dict[str, int] = {"diff_stat": 0, "diff_patch": 0}
        for name in calls:
            orig = getattr(h.git, name)

            def counted(*a, _orig=orig, _name=name, **k):
                calls[_name] += 1
                return _orig(*a, **k)

            setattr(h.git, name, counted)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert len([s for s in rec.steps if s.role == "reviewer"]) == 7
        commits = len({s.commit for s in rec.steps if s.commit})
        assert calls["diff_patch"] <= commits and calls["diff_stat"] <= commits + 1, calls
        await h.rt.stop()

    asyncio.run(main())


def test_a_commit_made_between_steps_drops_the_diff_snapshot():
    from types import SimpleNamespace

    from mifal.runtime.executor import RunExecutor, _DiffSnap

    head = {"sha": "aaa"}
    reads = {"stat": 0}

    def diff_stat(_wt, _base):
        reads["stat"] += 1
        return [(f"f-{head['sha']}.txt", 1, 0)]

    git = SimpleNamespace(rev_parse=lambda ref, cwd=None: head["sha"], diff_stat=diff_stat)
    ex = object.__new__(RunExecutor)
    ex.env = SimpleNamespace(ports=SimpleNamespace(git=git))
    ex.record = SimpleNamespace(base_sha="base", ticket="1")
    ex.paths = SimpleNamespace(worktree=lambda _ticket: "wt")
    ex._diff_snap = None
    ex._diff_lock = asyncio.Lock()

    async def main():
        assert await ex._diff_stat() == [("f-aaa.txt", 1, 0)]
        assert await ex._diff_stat() == [("f-aaa.txt", 1, 0)] and reads["stat"] == 1  # shared inside a step
        ex._diff_snap.checked = False  # the next step starts: HEAD is the same, so the snapshot is kept
        assert await ex._diff_stat() == [("f-aaa.txt", 1, 0)] and reads["stat"] == 1
        ex._diff_snap.checked = False
        head["sha"] = "bbb"  # a person committed in the worktree in between
        assert await ex._diff_stat() == [("f-bbb.txt", 1, 0)] and reads["stat"] == 2
        assert isinstance(ex._diff_snap, _DiffSnap) and ex._diff_snap.head == "bbb"

    asyncio.run(main())
