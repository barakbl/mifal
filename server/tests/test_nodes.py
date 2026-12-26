"""Several mifal nodes on one repo: atomic claiming through GitHub, auto-take limits, manual moves, release."""

from __future__ import annotations

import asyncio
import threading

import pytest
from engine_stubs import Harness, slow, wait_for

from mifal.github.fake import FakeGitHub
from mifal.home import open_home, save_global_settings
from mifal import ticket_ok
from mifal.runtime.engine import IssueClaimedByNode, MoveRefused
from mifal.runtime.nodes import (
    claim_comment,
    claim_issue,
    claim_winner,
    may_auto_take,
    node_claim_state,
    release_comment,
)
from mifal.runtime.ports import GhComment
from mifal.schemas import GlobalSettings, MoveIssueRequest as Move
from mifal.workflows import claimed_node, node_label

ALLOWED = "owner@example.com"


def run(coro):
    return asyncio.run(coro)


def configure(h: Harness, node: str = "node-a", allowed: list[str] | None = None) -> None:
    home = open_home()  # the harness project has no home: give it the test's scratch one
    object.__setattr__(h.project, "home", home)  # Project is frozen
    save_global_settings(home, GlobalSettings(
        node_name=node, auto_take_authors=[ALLOWED] if allowed is None else allowed,
    ))


def started(h: Harness, n: int) -> bool:
    return bool(h.paths.list_seqs(str(n)))


# ---- pure helpers ------------------------------------------------------------------------------


def test_may_auto_take_matches_login_or_email_case_insensitively():
    assert may_auto_take("Owner@Example.com", [ALLOWED])
    assert may_auto_take("octo-owner", ["Octo-Owner"])
    assert not may_auto_take("octocat", [ALLOWED])
    assert not may_auto_take(None, [ALLOWED])
    assert not may_auto_take("octocat", [])
    assert not may_auto_take("", [""])


def test_node_labels_and_state():
    assert node_label("a") == "mifal:node:a"
    assert claimed_node(["x", "mifal:node:a"]) == "a"
    assert claimed_node(["mifal:node:"]) is None
    assert node_claim_state(["mifal:node:a"], "a") == "mine"
    assert node_claim_state(["mifal:node:b"], "a") == "other"
    assert node_claim_state(["mifal:ready"], "a") == "none"


def test_default_settings_name_nobody():
    """No personal default: an empty list means the GitHub account mifal acts as (see the sync test below)."""
    s = GlobalSettings()
    assert s.node_name == "" and s.auto_take_authors == []
    with pytest.raises(ValueError):
        GlobalSettings(node_name="Bad Name")


def test_claim_winner_is_earliest_claim_after_last_release():
    def c(i: int, body: str) -> GhComment:
        return GhComment(id=i, body=body)

    assert claim_winner([]) is None
    assert claim_winner([c(2, claim_comment("b")), c(1, claim_comment("a"))]) == "a"
    assert claim_winner([c(1, claim_comment("a")), c(2, release_comment("a")), c(3, claim_comment("b"))]) == "b"
    assert claim_winner([c(1, "hello"), c(2, release_comment("a"))]) is None


# ---- claiming ----------------------------------------------------------------------------------


def test_claim_labels_the_issue_and_is_idempotent():
    gh = FakeGitHub()
    n = gh.add_issue("t").number
    assert claim_issue(gh, n, "a")
    assert gh.labels_of(n) == ["mifal:node:a"]
    assert claim_issue(gh, n, "a")
    assert len(gh.get_issue(n).comments) == 1


def test_claim_loses_to_another_nodes_label():
    gh = FakeGitHub()
    n = gh.add_issue("t", labels=["mifal:node:b"]).number
    assert not claim_issue(gh, n, "a")
    assert gh.labels_of(n) == ["mifal:node:b"]
    assert gh.get_issue(n).comments == []


def test_interleaved_claims_have_exactly_one_winner():
    """Both nodes post their claim before either reads the comments back: only the earliest comment wins."""
    gh = FakeGitHub()
    n = gh.add_issue("t").number
    gh.create_comment(n, claim_comment("b"))  # b's comment lands first, a's right after
    assert not claim_issue(gh, n, "a")  # a sees b's earlier claim: backs off, no label
    assert gh.labels_of(n) == []
    assert claim_issue(gh, n, "b")  # b finishes: wins
    assert gh.labels_of(n) == ["mifal:node:b"]


def test_concurrent_claims_have_one_winner():
    for _ in range(10):
        gh = FakeGitHub()
        n = gh.add_issue("t").number
        results: dict[str, bool] = {}
        barrier = threading.Barrier(4)

        def attempt(name: str) -> None:
            barrier.wait()
            results[name] = claim_issue(gh, n, name)

        threads = [threading.Thread(target=attempt, args=(name,)) for name in ("a", "b", "c", "d")]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert sum(results.values()) == 1
        owners = [x for x in gh.labels_of(n) if x.startswith("mifal:node:")]
        assert owners == [node_label(next(k for k, v in results.items() if v))]


# ---- the sync pass -----------------------------------------------------------------------------


def test_without_a_node_name_every_ready_issue_is_queued(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.rt.sync_now()
        assert started(h, n)
        assert [x for x in h.gh.labels_of(n) if x.startswith("mifal:node:")] == []
        await h.rt.stop()

    run(main())


def test_allowed_author_ready_issue_is_taken_and_labelled(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 5)])
        configure(h)
        await h.rt.start()
        n = h.issue(author=ALLOWED)
        await h.rt.sync_now()
        assert started(h, n)
        assert "mifal:node:node-a" in h.gh.labels_of(n)
        await h.rt.stop()

    run(main())


def test_other_authors_are_not_auto_taken_but_move_manually(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 5)])
        configure(h)
        await h.rt.start()
        n = h.issue(author="octocat")
        await h.rt.sync_now()
        assert not started(h, n)
        assert [x for x in h.gh.labels_of(n) if x.startswith("mifal:node:")] == []
        with pytest.raises(MoveRefused):  # another author: the person is asked first (#1471)
            await h.rt.move_issue(n, Move(to="ready", workflow="default"))
        ticket_ok.store(h.engine, h.gh.get_issue(n))
        await h.rt.move_issue(n, Move(to="ready", workflow="default"))
        assert started(h, n)
        assert "mifal:node:node-a" in h.gh.labels_of(n)
        await h.rt.stop()

    run(main())


def test_an_empty_author_list_auto_takes_only_the_github_account_mifal_acts_as(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 5)])
        configure(h, allowed=[])
        await h.rt.start()
        viewer = h.gh.repo().viewer_login
        assert viewer
        other = h.issue(author="octocat")
        mine = h.issue(author=viewer)
        await h.rt.sync_now()
        assert started(h, mine) and not started(h, other)
        await h.rt.stop()

    run(main())


def test_an_issue_owned_by_another_node_is_never_queued(tmp_path):
    async def main():
        h = Harness(tmp_path)
        configure(h)
        await h.rt.start()
        n = h.issue(labels=("mifal:ready", "mifal:node:node-b"), author=ALLOWED)
        await h.rt.sync_now()
        await h.rt.sync_now()
        assert not started(h, n)
        ticket_ok.store(h.engine, h.gh.get_issue(n))  # the person said OK to the text (#1471)
        with pytest.raises(IssueClaimedByNode) as e:
            await h.rt.move_issue(n, Move(to="ready", workflow="default"))
        assert e.value.node == "node-b"
        assert not started(h, n)
        await h.rt.stop()

    run(main())


def test_a_node_at_capacity_takes_nothing_more(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 5)], runtime_settings={"max_concurrent": 1})
        configure(h)
        await h.rt.start()
        first = h.issue(author=ALLOWED)
        second = h.issue(author=ALLOWED)
        await h.rt.sync_now()
        taken = [n for n in (first, second) if started(h, n)]
        assert len(taken) == 1
        other = second if taken == [first] else first
        assert [x for x in h.gh.labels_of(other) if x.startswith("mifal:node:")] == []
        await h.rt.sync_now()  # still busy: still not taken
        assert not started(h, other)
        await h.rt.stop()

    run(main())


def test_backlog_releases_the_node_claim(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 5)])
        configure(h)
        await h.rt.start()
        n = h.issue(author=ALLOWED)
        await h.rt.sync_now()
        assert "mifal:node:node-a" in h.gh.labels_of(n)
        await wait_for(lambda: h.rt.index.active() or None)
        await h.rt.move_issue(n, Move(to="backlog"))
        assert [x for x in h.gh.labels_of(n) if x.startswith("mifal:node:")] == []
        # a later claim by another node works: the release comment ends the first node's claim
        assert claim_issue(h.gh, n, "node-b")
        await h.rt.stop()

    run(main())
