"""Multi-node task claiming (docs/multi-node.md): atomic claims, capacity and the auto-take allow list."""

from __future__ import annotations

import asyncio
import threading

import pytest
from engine_stubs import Harness

from mifal.github.fake import FakeGitHub
from mifal.runtime import node_claim
from mifal.runtime.engine import IssueClaimedByNode
from mifal.schemas import GlobalSettings, MoveIssueRequest


def run(coro):
    return asyncio.run(coro)


def _ready(github: FakeGitHub, **kw) -> int:
    return github.add_issue("Task", labels=["mifal:ready"], **kw).number


def _allow(h: Harness, authors: list[str], name: str = "test-node") -> None:
    h.rt.node_settings = lambda: GlobalSettings(node_name=name, auto_take_authors=authors)


# ---- the claim itself -------------------------------------------------------------------------------


def test_a_claim_tags_the_issue_with_the_node():
    fake = FakeGitHub()
    n = _ready(fake)
    assert node_claim.try_claim(fake, n, "laptop") is True
    assert "mifal:node:laptop" in fake.labels_of(n)
    assert node_claim.try_claim(fake, n, "laptop") is True  # already ours
    assert node_claim.try_claim(fake, n, "server") is False


def test_two_nodes_checking_at_the_same_moment_never_both_win():
    for _ in range(20):
        fake = FakeGitHub()
        n = _ready(fake)
        results: dict[str, bool] = {}
        barrier = threading.Barrier(2)

        def take(node: str) -> None:
            barrier.wait()
            results[node] = node_claim.try_claim(fake, n, node)

        threads = [threading.Thread(target=take, args=(x,)) for x in ("a", "b")]
        [t.start() for t in threads]
        [t.join() for t in threads]
        assert sorted(results.values()) == [False, True]
        winner = next(k for k, v in results.items() if v)
        assert node_claim.node_of(fake.labels_of(n)) == winner


def test_a_lower_numbered_claim_comment_wins():
    fake = FakeGitHub()
    n = _ready(fake)
    # b already posted its comment (and has not labelled yet): a's claim must lose
    fake.add_comment(n, node_claim.claim_body("b"))
    assert node_claim.try_claim(fake, n, "a") is False
    assert node_claim.node_of(fake.labels_of(n)) is None


def test_a_loser_that_posted_after_the_pre_check_releases_its_comment():
    fake = FakeGitHub()
    n = _ready(fake)
    real = fake.create_comment

    def create_after_rival(number: int, body: str) -> int:
        fake.add_comment(number, node_claim.claim_body("b"))  # b gets in between a's check and a's post
        return real(number, body)

    fake.create_comment = create_after_rival  # type: ignore[method-assign]
    assert node_claim.try_claim(fake, n, "a") is False
    bodies = [c.body for c in fake.get_issue(n).comments]
    assert any("mifal:claim-released node=a" in b for b in bodies)
    assert node_claim.node_of(fake.labels_of(n)) is None


def test_release_frees_the_task_for_another_node():
    fake = FakeGitHub()
    n = _ready(fake)
    assert node_claim.try_claim(fake, n, "a")
    node_claim.release(fake, n)
    assert node_claim.node_of(fake.labels_of(n)) is None
    assert node_claim.try_claim(fake, n, "b") is True


def test_allow_list_matches_login_or_public_email():
    emails = {"barakbl": "Barak.Bloch@gmail.com"}

    def ok(author, allowed):
        return node_claim.author_allowed(author, allowed, emails.get)

    assert ok("barakbl", ["barak.bloch@gmail.com"])
    assert ok("BarakBL", ["barakbl"])
    assert not ok("someone", ["barak.bloch@gmail.com"])  # no public email
    assert not ok(None, ["barakbl"])
    assert not ok("barakbl", [])


def test_settings_defaults_and_node_name_validation():
    s = GlobalSettings()
    assert s.auto_take_authors == ["barak.bloch@gmail.com"]
    assert s.node_name == ""
    assert GlobalSettings(node_name="barakbl-laptop").node_name == "barakbl-laptop"
    with pytest.raises(ValueError):
        GlobalSettings(node_name="bad name!")


# ---- the sync pass ----------------------------------------------------------------------------------


def test_auto_take_only_takes_allow_listed_authors(tmp_path):
    async def main():
        h = Harness(tmp_path)
        _allow(h, ["alice"])
        await h.rt.start()
        mine = _ready(h.gh, author="alice")
        other = _ready(h.gh, author="mallory")
        await h.rt.sync_now()
        assert "mifal:node:test-node" in h.gh.labels_of(mine)
        assert h.rt.index.latest_for_issue(mine) is not None
        assert node_claim.node_of(h.gh.labels_of(other)) is None
        assert h.rt.index.latest_for_issue(other) is None
        await h.rt.stop()

    run(main())


def test_a_manually_moved_task_of_another_author_still_runs(tmp_path):
    async def main():
        h = Harness(tmp_path)
        _allow(h, ["alice"])
        await h.rt.start()
        n = _ready(h.gh, author="mallory")
        await h.rt.move_issue(n, MoveIssueRequest(to="ready", workflow="default"))
        assert "mifal:node:test-node" in h.gh.labels_of(n)
        assert h.rt.index.latest_for_issue(n) is not None
        await h.rt.stop()

    run(main())


def test_auto_take_respects_the_per_node_maximum(tmp_path):
    async def main():
        h = Harness(tmp_path, runtime_settings={"max_concurrent": 2})
        await h.rt.start()
        numbers = [_ready(h.gh) for _ in range(4)]
        await h.rt.sync_now()
        taken = [n for n in numbers if node_claim.node_of(h.gh.labels_of(n))]
        assert len(taken) == 2
        await h.rt.stop()

    run(main())


def test_auto_take_skips_tasks_of_other_nodes_and_blocked_ones(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        theirs = _ready(h.gh)
        assert node_claim.try_claim(h.gh, theirs, "other-node")
        blocker = h.gh.add_issue("Blocker").number
        blocked = _ready(h.gh)
        h.gh.set_blockers(blocked, [blocker])
        await h.rt.sync_now()
        assert node_claim.node_of(h.gh.labels_of(theirs)) == "other-node"
        assert h.rt.index.latest_for_issue(theirs) is None  # not queued here either
        assert node_claim.node_of(h.gh.labels_of(blocked)) is None
        await h.rt.stop()

    run(main())


def test_moving_a_task_another_node_holds_is_refused(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = _ready(h.gh)
        assert node_claim.try_claim(h.gh, n, "other-node")
        with pytest.raises(IssueClaimedByNode):
            await h.rt.move_issue(n, MoveIssueRequest(to="ready", workflow="default"))
        # returning it to Backlog frees it (the stale-claim procedure)
        await h.rt.move_issue(n, MoveIssueRequest(to="backlog"))
        assert node_claim.node_of(h.gh.labels_of(n)) is None
        await h.rt.stop()

    run(main())
