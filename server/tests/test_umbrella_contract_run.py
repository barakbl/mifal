"""Issue #1527: the lock, the put-back, the requests for a change and the start comparison of an autonomous umbrella, on a
real git repo with a bare origin (the harness of test_autonomous_umbrella.py). No model, no clock."""

from __future__ import annotations

import asyncio
import sys
from types import SimpleNamespace
from typing import Any

import pytest

from test_autonomous_umbrella import GOAL, ctx_of, profile, ready, req
from test_stacked_runs import Clone, git, make

from mifal import autonomous
from mifal.runtime import integration
from mifal.runtime import umbrella_contract as uc
from mifal.schemas import ContractChange, ContractDecision

TEST = "def test_move():\n    assert 1 == 1\n"
RED = "def test_move():\n    assert 1 == 2\n"


def contract_text(umbrella: int, tickets: tuple[int, int], kind: str = "new") -> str:
    return (
        "promises:\n"
        f"  - id: C1\n    text: A note can be moved\n    kind: {kind}\n    check: tests/test_move.py\n    tickets: [{tickets[0]}]\n"
        f"  - id: C2\n    text: Notes still list\n    kind: stays\n    check: tests/test_list.py\n    tickets: [{tickets[1]}]\n"
        f'tests:\n  - {{paths: ["tests/**"], run: "{sys.executable} -m pytest -p no:cacheprovider -q"}}\n'
    )


async def started(tmp_path, monkeypatch, move: str = RED, kind: str = "new"):
    """An autonomous umbrella whose contract ticket is "merged": the contract and its two tests are on the shared branch."""
    h, (a, b) = await ready(tmp_path, 2)
    out = await autonomous.start(ctx_of(h), req([a, b]))
    clone = Clone(h)
    git(clone.dir, "fetch", "origin")
    git(clone.dir, "checkout", "-q", "-B", out.branch, f"origin/{out.branch}")
    (clone.dir / "tests").mkdir()
    (clone.dir / "tests" / "test_move.py").write_text(move)
    (clone.dir / "tests" / "test_list.py").write_text("def test_list():\n    assert True\n")
    (clone.dir / "docs" / "contract" / str(out.umbrella)).mkdir(parents=True)
    (clone.dir / uc.contract_path(out.umbrella)).write_text(contract_text(out.umbrella, (a, b), kind))
    git(clone.dir, "add", "-A")
    git(clone.dir, "commit", "-q", "-m", "contract")
    git(clone.dir, "push", "-q", "origin", out.branch)
    monkeypatch.setattr(integration, "merged_into_branch", lambda index, ticket, branch: ticket == out.contract_ticket)
    worktree = h.rt.paths.worktree(str(out.umbrella))
    git(worktree, "fetch", "origin")
    git(worktree, "merge", "-q", "--ff-only", f"origin/{out.branch}")
    return h, out, (a, b), worktree


def take_lock(h, out, worktree) -> bool:
    return uc.ensure_lock(h.engine, h.rt.index, h.rt.ports.git, out.umbrella, worktree)


def test_there_is_no_lock_before_the_contract_ticket_is_in_the_branch(tmp_path, monkeypatch):
    async def main():
        h, out, _, worktree = await started(tmp_path, monkeypatch)
        monkeypatch.setattr(integration, "merged_into_branch", lambda *a: False)
        assert not take_lock(h, out, worktree) and uc.read(h.engine, out.umbrella) == {}
        await h.rt.stop()

    asyncio.run(main())


def test_a_changed_deleted_or_renamed_contract_test_gets_its_original_back(tmp_path, monkeypatch):
    async def main():
        h, out, (a, b), worktree = await started(tmp_path, monkeypatch)
        assert take_lock(h, out, worktree)
        git_ = h.rt.ports.git
        move, listing, contract = worktree / "tests/test_move.py", worktree / "tests/test_list.py", worktree / uc.contract_path(out.umbrella)
        move.write_text(TEST)  # edited so that it passes
        listing.rename(worktree / "tests/test_list_renamed.py")  # renamed
        contract.unlink()  # deleted
        back = uc.put_back(h.engine, h.rt.index, git_, a, worktree)
        assert sorted(back) == sorted(["tests/test_move.py", "tests/test_list.py", uc.contract_path(out.umbrella)])
        assert move.read_text() == RED and listing.is_file() and contract.is_file()
        assert (worktree / "tests/test_list_renamed.py").is_file()  # the renamed copy stays as the Coder's own file
        assert uc.put_back(h.engine, h.rt.index, git_, a, worktree) == []  # nothing left to put back
        await h.rt.stop()

    asyncio.run(main())


def test_a_ticket_of_an_umbrella_without_the_flag_is_left_alone(tmp_path, monkeypatch):
    async def main():
        h, out, (a, _), worktree = await started(tmp_path, monkeypatch)
        assert take_lock(h, out, worktree)
        st = integration.state(h.engine, out.umbrella)
        integration.save_state(h.engine, out.umbrella, {**st, "autonomous": False})
        (worktree / "tests/test_move.py").write_text(TEST)
        assert uc.umbrella_for(h.engine, a) is None
        assert uc.put_back(h.engine, h.rt.index, h.rt.ports.git, a, worktree) == []
        assert (worktree / "tests/test_move.py").read_text() == TEST
        await h.rt.stop()

    asyncio.run(main())


def test_the_start_comparison_finds_a_green_new_and_a_red_stays_promise_and_logs_them(tmp_path, monkeypatch):
    async def main():
        h, out, _, worktree = await started(tmp_path, monkeypatch, move=TEST)  # C1 is new, and already green
        git_ = h.rt.ports.git
        # C2 stays, and is red at the start
        (worktree / "tests/test_list.py").write_text("def test_list():\n    assert False\n")
        git(worktree, "add", "-A")
        git(worktree, "commit", "-q", "-m", "break the list")
        git(worktree, "push", "-q", "origin", f"HEAD:{out.branch}")
        await uc.on_pass(h.rt, out.umbrella, out.branch)
        start = uc.read(h.engine, out.umbrella)["start"]
        assert start["new_but_met"] == ["C1"] and start["stays_but_red"] == ["C2"]
        texts = [e.text for e in autonomous.read_log(h.rt, out.umbrella) if e.kind == "contract"]
        assert any("C1 is new but its check is already green" in t for t in texts)
        assert any("C2 should stay true but its check is red" in t for t in texts)
        await uc.on_pass(h.rt, out.umbrella, out.branch)  # once: the second pass runs and logs nothing more
        assert [e.text for e in autonomous.read_log(h.rt, out.umbrella) if e.kind == "contract"] == texts
        commit = uc.read(h.engine, out.umbrella)["lock"]["commit"]
        assert uc.results_of(h.engine, out.umbrella, commit)["C1"].state == "met"
        assert uc.results_of(h.engine, out.umbrella, "0" * 40) is None  # a result belongs to its commit only
        assert git_ is not None
        await h.rt.stop()

    asyncio.run(main())


def ask(h, out, ticket: int, text: str, why: str, proposed: str) -> None:
    worktree = h.rt.paths.worktree(str(out.umbrella))
    (worktree / "tests/test_move.py").write_text(proposed)  # what the Coder's worktree holds when it asks
    asks = uc.proposals(h.engine, ticket, [ContractChange(promise="C1", new_text=text, why=why)], worktree)
    assert uc.add_requests(h.engine, ticket, asks) == []
    uc.put_back(h.engine, h.rt.index, h.rt.ports.git, ticket, worktree)


def test_an_accepted_change_is_written_logged_and_not_undone_by_the_lock(tmp_path, monkeypatch):
    async def main():
        h, out, (a, b), worktree = await started(tmp_path, monkeypatch)
        assert take_lock(h, out, worktree)
        ask(h, out, a, "A note can be moved to a folder", "the old wording says nothing about folders", TEST)
        assert (worktree / "tests/test_move.py").read_text() == RED  # the ask did not change the contract
        [req_] = uc.requests_of(h.engine, out.umbrella, "waiting")
        assert uc.waiting_for(h.engine, a) == {"C1"}
        assert "Old text: A note can be moved" in uc.request_section(h.engine, out.umbrella)
        done = uc.settle(h.engine, out.umbrella, [ContractDecision(request=req_.id, accept=True, why="the new text is clearer")])
        assert [d.state for d in done] == ["accepted"]
        await uc.write_accepted(h.rt, out.umbrella, out.branch)
        assert h.rt.ports.git.show_file(f"origin/{out.branch}", uc.contract_path(out.umbrella), worktree).count("A note can be moved to a folder") == 1
        assert h.rt.ports.git.show_file(f"origin/{out.branch}", "tests/test_move.py", worktree) == TEST
        text = " ".join(e.text for e in autonomous.read_log(h.rt, out.umbrella) if e.kind == "contract")
        assert "'A note can be moved'" in text and "'A note can be moved to a folder'" in text and "the new text is clearer" in text
        # the next ticket starts from an older tree: the lock puts the accepted version in, not the old one
        git(worktree, "reset", "-q", "--hard", f"origin/{out.branch}~1")
        assert "tests/test_move.py" in uc.put_back(h.engine, h.rt.index, h.rt.ports.git, b, worktree)
        assert (worktree / "tests/test_move.py").read_text() == TEST
        assert uc.requests_of(h.engine, out.umbrella, "accepted")[0].written
        await h.rt.stop()

    asyncio.run(main())


def test_a_refused_change_and_a_request_with_no_answer_leave_the_contract(tmp_path, monkeypatch):
    async def main():
        h, out, (a, _), worktree = await started(tmp_path, monkeypatch)
        assert take_lock(h, out, worktree)
        ask(h, out, a, "Nothing", "it is hard", TEST)
        [first] = uc.requests_of(h.engine, out.umbrella, "waiting")
        done = uc.settle(h.engine, out.umbrella, [ContractDecision(request=first.id, accept=False, why="it only makes the test pass")])
        assert [(d.state, d.reason) for d in done] == [("refused", "it only makes the test pass")]
        # the same ask word for word stays refused; another is taken, and with no answer it is refused too
        asks = uc.proposals(h.engine, a, [ContractChange(promise="C1", new_text="Nothing", why="it is hard")], worktree)
        assert "refused already" in uc.add_requests(h.engine, a, asks)[0]
        unknown = uc.add_requests(h.engine, a, [(ContractChange(promise="C9", new_text="x", why="y"), {})])
        assert "not a promise" in unknown[0]
        ask(h, out, a, "Something else", "still hard", TEST)
        assert [d.reason for d in uc.settle(h.engine, out.umbrella, [])] == ["the flight inspector gave no answer"]
        assert uc.read(h.engine, out.umbrella)["lock"]["contract"]["promises"][0]["text"] == "A note can be moved"
        await h.rt.stop()

    asyncio.run(main())


def test_a_change_is_refused_when_the_test_changed_since_the_request(tmp_path, monkeypatch):
    async def main():
        h, out, (a, _), worktree = await started(tmp_path, monkeypatch)
        assert take_lock(h, out, worktree)
        ask(h, out, a, "Moved to a folder", "clearer", TEST)
        [r] = uc.requests_of(h.engine, out.umbrella, "waiting")
        uc.update(h.engine, out.umbrella, lambda d: d["lock"]["files"]["tests/test_move.py"].update(hash="changed"))
        done = uc.settle(h.engine, out.umbrella, [ContractDecision(request=r.id, accept=True, why="ok")])
        assert done[0].state == "refused" and "changed in the contract" in done[0].reason
        await h.rt.stop()

    asyncio.run(main())


def test_a_push_that_fails_is_finished_by_the_next_pass(tmp_path, monkeypatch):
    async def main():
        h, out, (a, _), worktree = await started(tmp_path, monkeypatch, kind="stays")
        assert take_lock(h, out, worktree)
        ask(h, out, a, "Moved to a folder", "clearer", TEST)
        [r] = uc.requests_of(h.engine, out.umbrella, "waiting")
        uc.settle(h.engine, out.umbrella, [ContractDecision(request=r.id, accept=True, why="ok")])
        real = h.rt.ports.git.push
        monkeypatch.setattr(h.rt.ports.git, "push", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no network")), raising=False)
        try:
            await uc.write_accepted(h.rt, out.umbrella, out.branch)
        except RuntimeError:
            pass
        assert not uc.requests_of(h.engine, out.umbrella, "accepted")[0].written
        monkeypatch.setattr(h.rt.ports.git, "push", real, raising=False)
        await uc.on_pass(h.rt, out.umbrella, out.branch)
        assert uc.requests_of(h.engine, out.umbrella, "accepted")[0].written
        assert h.rt.ports.git.show_file(f"origin/{out.branch}", uc.contract_path(out.umbrella), worktree).count("Moved to a folder") == 1
        await h.rt.stop()

    asyncio.run(main())


def test_a_ticket_keeps_its_own_promises_apart_from_the_left_out_ones(tmp_path, monkeypatch):
    async def main():
        h, out, (a, b), worktree = await started(tmp_path, monkeypatch)
        assert take_lock(h, out, worktree)
        own, left = uc.split(h.engine, a, lambda n: True)
        assert [p.id for p in own] == ["C1"] and left == []  # C2 stays and was not red at the start
        uc.update(h.engine, out.umbrella, lambda d: d.__setitem__("start", {"stays_but_red": ["C2"]}))
        own, left = uc.split(h.engine, a, lambda n: True)
        assert [p.id for p in left] == ["C2"]  # a stays promise that was red at the start is left out
        own_b, left_b = uc.split(h.engine, b, lambda n: True)
        assert [p.id for p in own_b] == ["C2"] and [p.id for p in left_b] == ["C1"]  # a new promise of a's is left out of b
        assert uc.split(h.engine, 99999, lambda n: True) is None
        await h.rt.stop()

    asyncio.run(main())


# ---- a work ticket's run --------------------------------------------------------------------------------------------------

NEEDS_CODE = "from movelib import moved\n\n\ndef test_move():\n    assert moved()\n"
HANDOFF = (
    "Done.\n\n```mifal-handoff\n"
    '{"contract_changes": [{"promise": "C1", "new_text": "A note moves to a folder", "why": "the old text is vague"}]}\n```\n'
)


@pytest.mark.parametrize("asks", [False, True])
def test_a_coder_that_edits_a_contract_test_gets_the_original_back_and_its_own_promise_is_checked(tmp_path, monkeypatch, asks):
    async def main():
        h = make(tmp_path, stack=False)
        a, b = h.issue("Work 1", labels=()), h.issue("Work 2", labels=())
        code = f"{sys.executable} -m pytest -p no:cacheprovider -q"
        profile(h, command=code)
        h.agents._rules.insert(0, {"match": {"role": "coder", "ticket": str(a)}, "text": HANDOFF if asks else "Done.", "edits": [  # noqa: SLF001
            {"path": "tests/test_move.py", "content": "def test_move():\n    assert True\n"},  # the edit that must not stay
            {"path": "movelib.py", "content": "def moved():\n    return True\n"},
        ]})
        await h.rt.pause()
        await h.rt.start()
        await h.rt.sync_now()
        out = await autonomous.start(ctx_of(h), req([a, b]))
        clone = Clone(h)
        git(clone.dir, "fetch", "origin")
        git(clone.dir, "checkout", "-q", "-B", out.branch, f"origin/{out.branch}")
        (clone.dir / "tests").mkdir()
        (clone.dir / "tests" / "test_move.py").write_text(NEEDS_CODE)
        (clone.dir / "tests" / "test_list.py").write_text("def test_list():\n    assert True\n")
        (clone.dir / "docs" / "contract" / str(out.umbrella)).mkdir(parents=True)
        (clone.dir / uc.contract_path(out.umbrella)).write_text(contract_text(out.umbrella, (a, b)))
        git(clone.dir, "add", "-A")
        git(clone.dir, "commit", "-q", "-m", "contract")
        git(clone.dir, "push", "-q", "origin", out.branch)
        monkeypatch.setattr(integration, "merged_into_branch", lambda index, ticket, branch: ticket == out.contract_ticket)
        h.gh.close_issue(out.contract_ticket, None, "completed")
        await h.rt.sync_now()
        await h.rt.resume()
        await h.run_to_idle()
        rec = h.record(a)
        coder = next(s for s in rec.steps if s.role == "coder")
        assert "Contract files put back: tests/test_move.py" in (coder.summary or "")
        assert git(h.bare, "show", f"mifal/issue-{a}:tests/test_move.py") == NEEDS_CODE.strip()  # the original is in the branch
        assert git(h.bare, "show", f"mifal/issue-{a}:movelib.py")  # the Coder's real work is too
        tests = next(s for s in rec.steps if s.check_kind == "test")
        assert tests.status == "succeeded"
        if asks:  # the ask waits for the inspector: the promise is not run meanwhile
            assert "C1: not run, a change of it is waiting" in (tests.summary or "")
            [asked] = uc.requests_of(h.engine, out.umbrella)  # the scripted inspector gives no answer: the contract stays
            assert (asked.promise, asked.ticket, asked.state) == ("C1", a, "refused")
            assert "no answer" in asked.reason
            assert any("refused" in e.text and "C1" in e.text for e in autonomous.read_log(h.rt, out.umbrella) if e.kind == "contract")
        else:
            assert "C1 met" in (tests.summary or "") and uc.requests_of(h.engine, out.umbrella) == []
        await h.rt.stop()

    asyncio.run(main())


def test_a_symlink_in_place_of_a_locked_test_is_never_written_through(tmp_path, monkeypatch):
    async def main():
        h, out, (a, _), worktree = await started(tmp_path, monkeypatch)
        assert take_lock(h, out, worktree)
        secret = tmp_path / "outside.txt"
        secret.write_text("keep me")
        move = worktree / "tests/test_move.py"
        move.unlink()
        move.symlink_to(secret)
        assert uc.put_back(h.engine, h.rt.index, h.rt.ports.git, a, worktree) == ["tests/test_move.py"]
        assert secret.read_text() == "keep me" and not move.is_symlink() and move.read_text() == RED
        await h.rt.stop()

    asyncio.run(main())


def test_other_tickets_new_tests_are_ignored_not_imported_and_the_contract_ticket_leaves_all_new_ones_out(tmp_path, monkeypatch):
    async def main():
        h, out, (a, b), worktree = await started(tmp_path, monkeypatch)
        # before the lock: the contract ticket reads the contract from its worktree and leaves out every `new` promise
        assert uc.runner_flags(h.engine, out.contract_ticket, worktree) == (["tests/test_move.py"], [])
        assert take_lock(h, out, worktree)
        assert uc.runner_flags(h.engine, b, worktree) == (["tests/test_move.py"], [])  # b does not own C1: never imported
        assert uc.runner_flags(h.engine, a, worktree) == ([], [])  # a owns it; C2 stays green
        await h.rt.stop()

    asyncio.run(main())


def test_a_request_that_came_in_after_the_prompt_keeps_waiting_and_unchanged_tests_are_not_sent(tmp_path, monkeypatch):
    async def main():
        h, out, (a, b), worktree = await started(tmp_path, monkeypatch)
        assert take_lock(h, out, worktree)
        ask(h, out, a, "A note can be moved to a folder", "wording", TEST)
        asked = {q.id for q in uc.requests_of(h.engine, out.umbrella, "waiting")}
        ask(h, out, b, "Notes still list, newest first", "wording", "def test_list():\n    assert 2 == 2\n")
        done = uc.settle(h.engine, out.umbrella, [], asked)
        assert [d.ticket for d in done] == [a]
        assert [q.ticket for q in uc.requests_of(h.engine, out.umbrella, "waiting")] == [b]
        # a ticket that left the locked tests as they are sends the text only
        got = uc.proposals(h.engine, a, [ContractChange(promise="C1", new_text="x", why="y")], worktree)
        (worktree / "tests/test_move.py").write_text(RED)
        assert uc.proposals(h.engine, a, [ContractChange(promise="C1", new_text="x", why="y")], worktree)[0][1] == {}
        assert got[0][1] == {}  # the worktree still held the locked text then, too
        await h.rt.stop()

    asyncio.run(main())


def test_the_brief_of_a_work_ticket_names_its_promises_and_how_to_ask(tmp_path, monkeypatch):
    async def main():
        h, out, (a, _), worktree = await started(tmp_path, monkeypatch)
        assert take_lock(h, out, worktree)
        text = uc.brief_section(h.engine, a)
        assert "C1" in text and "contract_changes" in text and "tests/test_move.py" in text
        assert uc.brief_section(h.engine, 999_999) == ""
        await h.rt.stop()

    asyncio.run(main())
