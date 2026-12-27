"""Issue #1532: the gate of an autonomous umbrella checks everything, opens fix tickets and ends with a result for the owner
(docs/autonomous-umbrella.md, "The gate"). Real git with a bare origin, FakeGitHub, scripted agents and checks. The reviewers
and the CI read are replaced where a test is about the loop; the rehearsal runs the real ones. No model, no clock, no sleep."""

from __future__ import annotations

import asyncio
import sys
from types import SimpleNamespace
from typing import Any

import pytest
from sqlmodel import Session
from timing import limit
from test_autonomous_never_ask import advance_to, asks, build, fails, merge_into, rows, started, status_of, until, waited
from test_autonomous_umbrella import ctx_of, profile, req
from test_stacked_runs import Clone, git, remote
from test_umbrella_money import fake_request
from test_umbrella_tickets import GREEN, RED, contract, marker_issues, promise, put_contract, row

from mifal import autonomous, merge_manager, merge_store
from mifal.api import autonomous_routes
from mifal.api.deps import ApiError
from mifal.attention import _umbrella_items
from mifal.runtime import integration, never_ask, umbrella_contract as uc, umbrella_gate as gate, umbrella_money as money, umbrella_result as result
from mifal.runtime.runindex import save_record
from mifal.runtime.umbrella_tickets import open_missing
from mifal.schemas import UmbrellaDropRequest, UmbrellaFixRequest

PASS = f"{sys.executable} -c pass"


async def no_problems(*_a: Any, **_k: Any) -> list[dict[str, Any]]:
    return []


async def gate_ready(tmp_path, monkeypatch, *, command: str = PASS, test: str = RED, promises: str | None = None, tests: dict[str, str] | None = None, cover: str = "[C1]"):
    """An autonomous umbrella in phase `checks`: its contract is locked (C1: `tests/test_move.py`, covered by the opened ticket T1),
    every ticket is in the shared branch and the final PR is open. The reviewers and the CI read answer "nothing"."""
    from test_autonomous_umbrella import ready

    h, _ = await ready(tmp_path)
    out = await autonomous.start(ctx_of(h), req())  # the start needs a verified test command: `ready` has one
    profile(h, command=command)
    text = contract(promises or promise("C1", []), "new_tickets:\n" + row("T1", promises=cover))
    await put_contract(h, out, text, tests or {"test_move.py": test}, monkeypatch)
    uc.ensure_lock(h.engine, h.rt.index, h.rt.ports.git, out.umbrella, h.rt.paths.worktree(str(out.umbrella)))
    assert await open_missing(h.rt, out.umbrella)
    [t] = [i.number for i in marker_issues(h, out.umbrella)]
    merged = {out.contract_ticket, t}
    monkeypatch.setattr(integration, "merged_into_branch", lambda index, ticket, branch: ticket in merged)
    pr = h.gh.create_pr(out.branch, h.gh.default_branch(), "Umbrella", "body")
    st = integration.state(h.engine, out.umbrella)
    integration.save_state(h.engine, out.umbrella, {**st, "phase": "checks", "pr": pr.number, "pr_url": pr.url})
    monkeypatch.setattr(gate, "_review", no_problems)
    monkeypatch.setattr(gate, "_ci", no_problems)
    return h, out, t, merged


def clone_of(h: Any) -> Any:
    """The one second clone of origin of this test (a `Clone` is made once per test home)."""
    return SimpleNamespace(dir=h.tmp / "clone") if (h.tmp / "clone").exists() else Clone(h)


def push_file(h: Any, out: Any, rel: str, body: str) -> str:
    """A commit on the shared branch (what a merged fix ticket does). Returns the new head."""
    clone = clone_of(h)
    git(clone.dir, "fetch", "origin")
    git(clone.dir, "checkout", "-q", "-B", out.branch, f"origin/{out.branch}")
    (clone.dir / rel).parent.mkdir(parents=True, exist_ok=True)
    (clone.dir / rel).write_text(body)
    git(clone.dir, "add", "-A")
    git(clone.dir, "commit", "-q", "-m", f"change {rel}")
    git(clone.dir, "push", "-q", "origin", out.branch)
    return remote(h, "rev-parse", out.branch)


def end_of(h: Any, umbrella: int) -> dict[str, Any]:
    return gate.read(h.engine, umbrella).get("end") or {}


def fix_issues(h: Any, umbrella: int) -> list[Any]:
    return [i for i in h.gh.list_open_issues() if f"mifal:autonomous fix {umbrella} " in (i.body or "")]


def take_in(h: Any, umbrella: int, merged: set[int]) -> None:
    """The fix tickets of the plan are in the shared branch now."""
    plan = gate.read(h.engine, umbrella).get("plan") or {}
    merged.update(int(n) for n in plan.get("opened", {}).values())


async def rounds(h: Any, out: Any, merged: set[int], limit: int = 12) -> str:
    """Pass after pass, with every fix ticket merged at once, until the gate ends."""
    phase = ""
    for _ in range(limit):
        phase = await integration.advance(h.rt, out.umbrella)
        if phase != "your_turn":
            take_in(h, out.umbrella, merged)
    return phase


# -- the gate ends -----------------------------------------------------------------------------------


def test_everything_green_ends_at_once_in_your_turn_with_one_inbox_message(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        assert await integration.advance(h.rt, out.umbrella) == "your_turn"
        end = end_of(h, out.umbrella)
        assert (end["reason"], end["problems"], end["round"]) == ("green", [], 1)
        assert end["summary"] == "1 of 1 promise met, 0 open, 0 for you"
        assert [e.text.split(":")[0] for e in rows(h, out.umbrella, "gate")] == ["Your turn (green)"]
        [item] = _umbrella_items(ctx_of(h), "test")
        assert item.kind == "umbrella_turn" and "ready for you" in item.summary
        assert await integration.advance(h.rt, out.umbrella) == "your_turn"  # nothing moves until the owner acts
        assert len(rows(h, out.umbrella, "gate")) == 1 and [i.id for i in _umbrella_items(ctx_of(h), "test")] == [item.id]
        await h.rt.stop()

    asyncio.run(main())


def test_a_red_promise_opens_one_fix_ticket_and_the_next_round_is_green(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch)
        assert await integration.advance(h.rt, out.umbrella) == "fixing"
        [issue] = fix_issues(h, out.umbrella)
        assert issue.title.startswith("Gate: C1 is not met") and "assert 1 == 2" in issue.body
        assert issue.number in {s.number for s in h.gh.list_sub_issues(out.umbrella)}
        assert issue.number in money.read(h.engine, out.umbrella)["fix"]  # still starts at 85%
        got = uc.contract_of(uc.read(h.engine, out.umbrella))
        assert got is not None and issue.number in got.promises[0].tickets  # the promise names it
        assert await integration.advance(h.rt, out.umbrella) == "fixing"  # waits for the ticket; nothing opens twice
        assert len(fix_issues(h, out.umbrella)) == 1
        push_file(h, out, "tests/test_move.py", GREEN)  # what the merged fix ticket did
        merged.add(issue.number)
        assert await integration.advance(h.rt, out.umbrella) == "checks"
        assert await integration.advance(h.rt, out.umbrella) == "your_turn"
        assert (end_of(h, out.umbrella)["reason"], gate.read(h.engine, out.umbrella)["round"]) == ("green", 2)
        assert len(fix_issues(h, out.umbrella)) == 1
        await h.rt.stop()

    asyncio.run(main())


def test_two_rounds_without_fewer_problems_end_the_gate_in_the_third_round(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch)
        assert await rounds(h, out, merged) == "your_turn"
        end = end_of(h, out.umbrella)
        assert (end["reason"], end["round"]) == ("no_progress", 3)
        assert [p["key"] for p in end["problems"]] == ["promise:C1"]
        assert len(fix_issues(h, out.umbrella)) == 2  # rounds 1 and 2 opened one ticket each
        await h.rt.stop()

    asyncio.run(main())


def test_six_rounds_end_the_gate_even_when_each_round_has_fewer_problems(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch)
        calls: list[int] = []

        async def measure(rt: Any, number: int, branch: str, head: str, row: dict[str, Any]):
            calls.append(1)
            return [gate._problem(f"test:t{i}", "test", f"Red test {i}", "boom") for i in range(9 - len(calls))], []  # noqa: SLF001

        monkeypatch.setattr(gate, "_measure", measure)
        assert await rounds(h, out, merged, 20) == "your_turn"
        end = end_of(h, out.umbrella)
        assert (end["reason"], end["round"], len(calls)) == ("rounds", 6, 6)
        await h.rt.stop()

    asyncio.run(main())


def test_the_limit_ends_the_gate_and_at_85_percent_a_held_work_ticket_does_not_block_it(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch)
        merged.discard(t)  # the work ticket T1 never started: the limit holds it
        branch = out.branch
        monkeypatch.setattr(money, "level", lambda engine, n: money.Level(spent=130, limit=150, costs={}))
        assert money.left(h.rt, out.umbrella, branch) == "held" and money.stalled(h.rt, out.umbrella, branch)
        money.mark_fix_ticket(h.engine, out.umbrella, t)  # a fix ticket is never held at 85%
        assert money.left(h.rt, out.umbrella, branch) == "busy"
        monkeypatch.setattr(money, "level", lambda engine, n: money.Level(spent=151, limit=150, costs={}))
        assert await integration.advance(h.rt, out.umbrella) == "your_turn"
        end = end_of(h, out.umbrella)
        assert end["reason"] == "limit" and [p["key"] for p in end["problems"]] == ["promise:C1"]
        await h.rt.stop()

    asyncio.run(main())


def test_the_limit_in_the_middle_of_fixing_ends_the_gate_with_what_the_round_found(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch)
        assert await integration.advance(h.rt, out.umbrella) == "fixing" and len(fix_issues(h, out.umbrella)) == 1
        monkeypatch.setattr(money, "level", lambda engine, n: money.Level(spent=151, limit=150, costs={}))
        assert await integration.advance(h.rt, out.umbrella) == "your_turn"  # the fix ticket never started: nothing new starts
        end = end_of(h, out.umbrella)
        assert end["reason"] == "limit" and [p["key"] for p in end["problems"]] == ["promise:C1"] and end["commit"]
        assert [i.kind for i in _umbrella_items(ctx_of(h), "test")] == ["umbrella_turn"]  # one message, no limit item beside it
        await h.rt.stop()

    asyncio.run(main())


def test_a_check_that_cannot_run_keeps_the_result_from_being_green(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, command="", test=GREEN)  # no test command is known
        assert await integration.advance(h.rt, out.umbrella) == "your_turn"
        end = end_of(h, out.umbrella)
        assert end["reason"] == "no_progress" and [(p["key"], p["state"]) for p in end["problems"]] == [("test:none", "not_checked")]
        assert not fix_issues(h, out.umbrella)  # nothing a ticket could fix
        await h.rt.stop()

    asyncio.run(main())


def test_a_missing_test_file_of_a_promise_is_not_checked_and_not_green(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(
            tmp_path, monkeypatch, promises=promise("C1", [], "tests/test_move.py") + promise("C2", [], "tests/test_gone.py"),
            tests={"test_move.py": GREEN}, cover="[C1, C2]",
        )
        assert await integration.advance(h.rt, out.umbrella) == "your_turn"
        end = end_of(h, out.umbrella)
        assert end["reason"] != "green" and ("promise:C2", "not_checked") in [(p["key"], p["state"]) for p in end["problems"]]
        await h.rt.stop()

    asyncio.run(main())


def test_a_test_that_was_red_at_the_start_is_listed_and_does_not_count(tmp_path, monkeypatch):
    async def main():
        cmd = 'echo "FAILED tests/test_old.py::test_x - boom"; exit 1'
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, command=cmd, test=GREEN)

        async def on_base(rt: Any, number: int, command: str, cache: dict[str, Any], env: dict[str, str]) -> dict[str, Any]:
            return {"known": True, "ok": False, "ids": ["tests/test_old.py::test_x"]}

        monkeypatch.setattr(gate, "_on_base", on_base)
        assert await integration.advance(h.rt, out.umbrella) == "your_turn"
        end = end_of(h, out.umbrella)
        assert (end["reason"], end["problems"], end["base_red"]) == ("green", [], ["tests/test_old.py::test_x"])
        await h.rt.stop()

    asyncio.run(main())


def test_a_new_red_test_counts_and_is_named_by_its_id(tmp_path, monkeypatch):
    async def main():
        cmd = 'echo "FAILED tests/test_old.py::test_x - boom"; echo "FAILED tests/test_new.py::test_y - bang"; exit 1'
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, command=cmd, test=GREEN)

        async def on_base(rt: Any, number: int, command: str, cache: dict[str, Any], env: dict[str, str]) -> dict[str, Any]:
            return {"known": True, "ok": False, "ids": ["tests/test_old.py::test_x"]}

        monkeypatch.setattr(gate, "_on_base", on_base)
        assert await integration.advance(h.rt, out.umbrella) == "fixing"
        plan = gate.read(h.engine, out.umbrella)["plan"]
        assert [g["keys"] for g in plan["groups"]] == [["test:tests/test_new.py::test_y"]]
        await h.rt.stop()

    asyncio.run(main())


def test_a_test_that_is_red_once_and_green_once_is_not_a_problem(tmp_path, monkeypatch):
    async def main():
        flag = tmp_path / "flag"
        cmd = f'if [ -f {flag} ]; then exit 0; fi; touch {flag}; echo "FAILED tests/test_flaky.py::test_z - boom"; exit 1'
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, command=cmd, test=GREEN)
        assert await integration.advance(h.rt, out.umbrella) == "your_turn"
        assert end_of(h, out.umbrella)["reason"] == "green"
        await h.rt.stop()

    asyncio.run(main())


@pytest.mark.parametrize("tid,check,covered", [
    ("tests/test_a.py::test_a", ("tests/test_a.py", "test_a"), True),
    ("tests/test_a.py::test_a[1-x]", ("tests/test_a.py", "test_a"), True),
    ("tests/test_a.py::test_b", ("tests/test_a.py", "test_a"), False),  # another function of the same file
    ("tests/test_a.py::test_ab", ("tests/test_a.py", "test_a"), False),
    ("tests/test_a.py::TestC::test_x", ("tests/test_a.py", "TestC"), True),
    ("tests/test_a.py::test_b", ("tests/test_a.py", None), True),  # the promise names the whole file
    ("tests/test_a.py::test_a", ("server/tests/test_a.py", "test_a"), True),  # the ids are relative to a `cd` directory
    ("other/tests/test_a.py::test_a", ("tests/test_a.py", "test_a"), False),  # another directory's file
    ("tests/test_a.py::test_a", ("mytests/test_a.py", "test_a"), False),  # not a whole path segment
])
def test_only_the_own_check_of_a_promise_is_left_out_of_the_red_tests(tid, check, covered):
    assert gate._is_promise_test(tid, [check]) is covered  # noqa: SLF001


def test_a_second_red_function_in_the_file_of_a_promise_is_a_problem(tmp_path, monkeypatch):
    async def main():
        cmd = 'echo "FAILED tests/test_move.py::test_move - boom"; echo "FAILED tests/test_move.py::test_other - bang"; exit 1'
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, command=cmd, test=GREEN, promises=promise("C1", [], "tests/test_move.py::test_move"))

        async def on_base(rt: Any, number: int, command: str, cache: dict[str, Any], env: dict[str, str]) -> dict[str, Any]:
            return {"known": True, "ok": True, "ids": []}

        monkeypatch.setattr(gate, "_on_base", on_base)
        assert await integration.advance(h.rt, out.umbrella) == "fixing"  # never "green" with a red test in the repo
        plan = gate.read(h.engine, out.umbrella)["plan"]
        assert [g["keys"] for g in plan["groups"]] == [["test:tests/test_move.py::test_other"]]
        await h.rt.stop()

    asyncio.run(main())


def test_a_chained_command_that_stopped_at_its_red_first_part_is_not_green(tmp_path, monkeypatch):
    async def main():
        cmd = 'echo "FAILED tests/test_old.py::test_x - boom"; exit 1 && echo the-web-tests'
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, command=cmd, test=GREEN)

        async def on_base(rt: Any, number: int, command: str, cache: dict[str, Any], env: dict[str, str]) -> dict[str, Any]:
            return {"known": True, "ok": False, "ids": ["tests/test_old.py::test_x"]}

        monkeypatch.setattr(gate, "_on_base", on_base)
        assert await integration.advance(h.rt, out.umbrella) == "your_turn"
        end = end_of(h, out.umbrella)
        assert end["reason"] == "no_progress" and end["base_red"] == ["tests/test_old.py::test_x"]
        assert [(p["kind"], p["state"]) for p in end["problems"]] == [("not_checked", "not_checked")] and "did not run" in end["problems"][0]["title"]
        await h.rt.stop()

    asyncio.run(main())


@pytest.mark.parametrize("command,chained", [
    ("cd server && uv run pytest -q", False),
    ("source .venv/bin/activate && pytest", False),
    ("export A=1 && cd x && pytest", False),
    ("pytest", False),
    ("(cd server && pytest) && (cd web && npm test)", True),
    ("pytest && npm test", True),
])
def test_only_a_command_that_chains_real_commands_is_flagged(command, chained):
    assert gate._chained(command) is chained  # noqa: SLF001


def test_a_cd_before_the_one_command_with_an_old_red_test_can_end_green(tmp_path, monkeypatch):
    async def main():
        cmd = 'cd . && echo "FAILED tests/test_old.py::test_x - boom"; exit 1'
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, command=cmd, test=GREEN)

        async def on_base(rt: Any, number: int, command: str, cache: dict[str, Any], env: dict[str, str]) -> dict[str, Any]:
            return {"known": True, "ok": False, "ids": ["tests/test_old.py::test_x"]}

        monkeypatch.setattr(gate, "_on_base", on_base)
        assert await integration.advance(h.rt, out.umbrella) == "your_turn"
        end = end_of(h, out.umbrella)
        assert end["reason"] == "green" and end["base_red"] == ["tests/test_old.py::test_x"] and end["problems"] == []
        await h.rt.stop()

    asyncio.run(main())


def kept(monkeypatch: Any, nodes: list[Any], why: str | None = None) -> None:
    monkeypatch.setattr(gate, "_kept_nodes", lambda rt, number: (nodes, why))


def check_node(**kw: Any) -> Any:
    from mifal.schemas import CheckNode, Position

    return CheckNode(id="k1", name="Kept", position=Position(x=0, y=0), type="check", **kw)


@pytest.mark.parametrize("node,why,key", [
    (check_node(check_kind="net"), None, "step:net"),
    (check_node(check_kind="net_first"), None, "step:net_first"),
    (None, "the file is broken", "step:workflow"),
])
def test_a_kept_step_the_gate_cannot_run_keeps_the_result_from_being_green(tmp_path, monkeypatch, node, why, key):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        kept(monkeypatch, [node] if node is not None else [], why)
        assert await integration.advance(h.rt, out.umbrella) == "your_turn"
        end = end_of(h, out.umbrella)
        assert end["reason"] == "no_progress" and [(p["key"], p["state"]) for p in end["problems"]] == [(key, "not_checked")]
        assert not fix_issues(h, out.umbrella)  # nothing a ticket could fix
        await h.rt.stop()

    asyncio.run(main())


@pytest.mark.parametrize("status,reason", [("pass", "green"), ("fail", None)])
def test_a_kept_custom_check_script_is_run_at_the_gate(tmp_path, monkeypatch, status, reason):
    async def main():
        from mifal.db import Check

        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        script = h.project.checks_dir / "mine.sh"
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text("#!/bin/sh\nexit 0\n")
        with Session(h.engine) as s:
            row = Check(path="mine.sh")
            s.add(row)
            s.commit()
            s.refresh(row)
        kept(monkeypatch, [check_node(check_id=row.id)])
        h.checks.results["mine.sh"] = [status]
        phase = await integration.advance(h.rt, out.umbrella)
        assert [c.script.name for c in h.checks.calls] == ["mine.sh"] and h.checks.calls[0].cwd.name == str(out.umbrella)
        if reason:
            assert phase == "your_turn" and end_of(h, out.umbrella)["reason"] == reason
        else:
            assert phase == "fixing"  # a red custom check is something a ticket can fix
            [g] = gate.read(h.engine, out.umbrella)["plan"]["groups"]
            assert g["keys"] == [f"step:check{row.id}"]
        await h.rt.stop()

    asyncio.run(main())


def test_the_steps_the_real_workflow_keeps_reach_the_gate(tmp_path, monkeypatch):
    """No `kept(...)` stand-in: the gate reads the umbrella's real workflow, and the contract step it keeps is run (#1547)."""
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        nodes, why = gate._kept_nodes(h.rt, out.umbrella)  # noqa: SLF001
        assert why is None
        assert [n.name for n in nodes] == ["Contract tests", "UI review", "UX review", "Docs review", "Spec review"]

        async def api_check(rt: Any, number: int, root: Any) -> list[dict[str, Any]]:
            return [gate._problem("api:contract", "api", "The contract tests fail")]  # noqa: SLF001

        monkeypatch.setattr(gate, "_api_check", api_check)
        assert await integration.advance(h.rt, out.umbrella) == "fixing"
        [g] = gate.read(h.engine, out.umbrella)["plan"]["groups"]
        assert g["keys"] == ["api:contract"]
        await h.rt.stop()

    asyncio.run(main())


def test_a_conflict_round_is_not_one_open_problem_to_beat(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        seen: dict[str, Any] = {}

        async def fake(rt: Any, number: int, st: dict[str, Any], problem: dict[str, Any], cur: dict[str, Any], counters: dict[str, Any]) -> str:
            seen.update(counters)
            gate.update(h.engine, number, lambda d: d.update(counters))
            return "fixing"

        monkeypatch.setattr(gate, "_conflict", fake)
        gate.update(h.engine, out.umbrella, lambda d: d.update(best=5, flat=0, round=1))
        cur = {"round": 2, "commit": "abc", "base_red": []}
        problems = [gate._problem("conflict", "conflict", "conflicts", "a.py")]  # noqa: SLF001
        st = integration.state(h.engine, out.umbrella)
        assert await gate.decide(h.rt, out.umbrella, st, out.branch, cur, problems) == "fixing"
        assert "best" not in seen and seen["cflat"] == 1 and gate.read(h.engine, out.umbrella)["best"] == 5
        # the next round has 3 problems: that beats the 5 of before the conflict
        cur = {"round": 3, "commit": "abc", "base_red": []}
        three = [gate._problem(f"k{i}", "test", f"t{i}") for i in range(3)]  # noqa: SLF001
        assert await gate.decide(h.rt, out.umbrella, st, out.branch, cur, three) == "fixing"
        assert (gate.read(h.engine, out.umbrella)["best"], gate.read(h.engine, out.umbrella)["flat"]) == (3, 0)
        # a conflict that never ends stops the gate
        gate.update(h.engine, out.umbrella, lambda d: d.update(cflat=1, plan=None))
        cur = {"round": 4, "commit": "abc", "base_red": []}
        assert await gate.decide(h.rt, out.umbrella, st, out.branch, cur, problems) == "your_turn"
        assert end_of(h, out.umbrella)["reason"] == "no_progress"
        await h.rt.stop()

    asyncio.run(main())


def test_the_limit_before_any_ticket_merged_keeps_unchecked_promises_open_and_fix_goes_back_to_the_work(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        merge_on(h)
        st = integration.state(h.engine, out.umbrella)
        st.pop("pr")
        integration.save_state(h.engine, out.umbrella, {**st, "phase": "pr"})
        back = set(merged)
        merged.clear()  # no ticket is in the shared branch
        with monkeypatch.context() as m:
            m.setattr(money, "level", lambda engine, n: money.Level(spent=151, limit=150, costs={}))
            assert await integration.advance(h.rt, out.umbrella) == "your_turn"
        end = end_of(h, out.umbrella)
        assert end["reason"] == "limit" and not integration.state(h.engine, out.umbrella).get("pr")
        r = result.result(h.rt, out.umbrella)
        assert "1 not checked" in r["summary"] and "met, 0 open" in r["summary"] and not r["summary"].startswith("1 of 1")
        assert r["can_approve"] is False and "not checked" in r["approve_blocked"]
        with pytest.raises(result.GateError) as exc:
            await result.approve(h.rt, out.umbrella)
        assert exc.value.reason == "open_promises"
        # the owner raised the limit: Fix goes back to the work in front of the PR, never to a check that has no PR
        await result.fix(h.rt, out.umbrella, [], "")
        assert integration.phase_of(h.engine, out.umbrella) == "subs"
        merged.update(back)
        phase = ""
        for _ in range(6):
            phase = await integration.advance(h.rt, out.umbrella)
            if phase == "your_turn":
                break
        assert phase == "your_turn" and integration.state(h.engine, out.umbrella).get("pr")
        assert end_of(h, out.umbrella)["reason"] == "green" and result.result(h.rt, out.umbrella)["summary"] == "1 of 1 promise met, 0 open, 0 for you"
        await h.rt.stop()

    asyncio.run(main())


def test_fix_after_the_limit_ended_the_gate_keeps_the_rows_the_owner_sent_back(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch)
        await your_turn(h, out, merged)
        await result.fix(h.rt, out.umbrella, ["promise:C1"], "")
        assert await integration.advance(h.rt, out.umbrella) == "fixing"
        monkeypatch.setattr(money, "level", lambda engine, n: money.Level(spent=151, limit=150, costs={}))
        # the limit is reached while fixing: the result is still the red one, not "everything is met"
        for _ in range(3):
            if await integration.advance(h.rt, out.umbrella) == "your_turn":
                break
        r = result.result(h.rt, out.umbrella)
        assert r["reason"] == "limit" and [x["id"] for x in r["not_met"]] == ["promise:C1"] and r["can_approve"] is False
        await h.rt.stop()

    asyncio.run(main())


def test_a_conflict_with_the_base_is_fixed_by_one_conflict_run_and_nothing_else_runs_that_round(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch)
        conflicts = ["src/a.py"]
        real = integration.sync_with_main

        async def sync(rt: Any, number: int) -> str:
            return ", ".join(conflicts) if conflicts else await real(rt, number)

        monkeypatch.setattr(integration, "sync_with_main", sync)
        assert await integration.advance(h.rt, out.umbrella) == "fixing"
        [run] = [r for r in h.rt.index.list(ticket=str(out.umbrella)) if r.kind == "feedback"]
        assert not fix_issues(h, out.umbrella) and gate.read(h.engine, out.umbrella)["conflict_run"] == run.seq
        assert await integration.advance(h.rt, out.umbrella) == "fixing"  # waits for the run
        assert len([r for r in h.rt.index.list(ticket=str(out.umbrella)) if r.kind == "feedback"]) == 1
        done = h.record(out.umbrella, run.seq).model_copy(update={"status": "succeeded"})
        save_record(h.rt.paths, done)
        h.rt.index.upsert(done)
        conflicts.clear()  # resolved
        push_file(h, out, "tests/test_move.py", GREEN)
        assert await integration.advance(h.rt, out.umbrella) == "checks"
        assert await integration.advance(h.rt, out.umbrella) == "your_turn" and end_of(h, out.umbrella)["reason"] == "green"
        await h.rt.stop()

    asyncio.run(main())


def test_what_waits_only_for_the_money_does_not_hold_the_umbrella_in_its_first_stage(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        merged.discard(t)  # the ticket was never started: at 85% it is held
        integration.save_state(h.engine, out.umbrella, {**integration.state(h.engine, out.umbrella), "phase": "subs"})
        monkeypatch.setattr(money, "level", lambda engine, n: money.Level(spent=130, limit=150, costs={}))
        assert await integration.advance(h.rt, out.umbrella) == "your_turn"  # the gate checked what there is
        assert end_of(h, out.umbrella)["reason"] == "green"
        await h.rt.stop()

    asyncio.run(main())


# -- a restart ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("fail_on", [0, 1])
def test_a_restart_between_saving_the_plan_and_opening_or_between_two_tickets_opens_no_duplicate(tmp_path, monkeypatch, fail_on):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, test=GREEN)

        async def measure(rt: Any, number: int, branch: str, head: str, row: dict[str, Any]):
            return [gate._problem("test:a", "test", "Red test a", "x"), gate._problem("cmd:b", "command", "Command b failed", "y")], []  # noqa: SLF001

        monkeypatch.setattr(gate, "_measure", measure)
        from mifal.runtime import umbrella_tickets

        real, calls = umbrella_tickets.open_plain, []

        async def flaky(rt: Any, umbrella: int, marker: str, title: str, body: str) -> int:
            if len(calls) == fail_on:
                calls.append("boom")
                raise ConnectionError("the machine went down")
            calls.append(marker)
            return await real(rt, umbrella, marker, title, body)

        monkeypatch.setattr(umbrella_tickets, "open_plain", flaky)
        with pytest.raises(ConnectionError):
            await integration.advance(h.rt, out.umbrella)
        assert integration.phase_of(h.engine, out.umbrella) == "fixing" and len(gate.read(h.engine, out.umbrella)["plan"]["groups"]) == 2
        assert len(fix_issues(h, out.umbrella)) == fail_on
        h.rt = h.make_runtime()  # the restarted server: everything is in the database
        await h.rt.start()
        assert await integration.advance(h.rt, out.umbrella) == "fixing"
        assert sorted(i.body.split("-->")[0] for i in fix_issues(h, out.umbrella)) == sorted(
            f"<!-- mifal:autonomous fix {out.umbrella} r1 g{i} " for i in (0, 1))
        await integration.advance(h.rt, out.umbrella)
        assert len(fix_issues(h, out.umbrella)) == 2
        await h.rt.stop()

    asyncio.run(main())


# -- the set-aside tickets ---------------------------------------------------------------------------


def test_a_set_aside_ticket_is_tried_once_more_in_the_first_round_only(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch)
        merged.discard(t)
        old = h.rt.index.latest_for_issue(t)
        assert old is not None
        save_record(h.rt.paths, h.record(t).model_copy(update={"status": "cancelled"}))
        h.rt.index.upsert(h.record(t))
        aside = {t: {"seq": old.seq, "reason": "failed twice"}}
        monkeypatch.setattr(never_ask, "set_aside_of", lambda engine, n: dict(aside))
        tried: list[int] = []

        async def retry(number: int, mode: str, **kw: Any) -> None:
            tried.append(number)

        monkeypatch.setattr(h.rt, "retry_issue", retry)
        assert await integration.advance(h.rt, out.umbrella) == "checks"  # round 1: tried again, and the ticket is still set aside
        assert tried == [t] and not fix_issues(h, out.umbrella)  # the promise only that ticket covers waits for the retry
        assert await integration.advance(h.rt, out.umbrella) == "fixing"  # round 2: no third try; now a fix ticket
        assert tried == [t] and len(fix_issues(h, out.umbrella)) == 1
        await h.rt.stop()

    asyncio.run(main())


# -- the result and the owner's three routes -----------------------------------------------------------


async def your_turn(h: Any, out: Any, merged: set[int], limit: int = 12) -> None:
    assert await rounds(h, out, merged, limit) == "your_turn"


def test_the_result_has_the_rows_and_decisions_that_are_yours_come_first(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(
            tmp_path, monkeypatch, promises=promise("C1", []) + promise("C9", [], "person: open a note and read it"), tests={"test_move.py": RED},
            cover="[C1, C9]")
        autonomous.log_event(h.rt, out.umbrella, "decided", "#3: asked which transport; the pick is SSE", ticket=3)
        autonomous.log_event(h.rt, out.umbrella, "decided", "#4: asked about the name. Yours to decide: the name", ticket=4)
        await your_turn(h, out, merged)
        r = result.result(h.rt, out.umbrella)
        assert (r["phase"], r["reason"], r["round"], r["can_approve"]) == ("your_turn", "no_progress", 3, False)
        assert r["approve_blocked"] == "1 promise is open" and r["summary"] == "0 of 2 promises met, 1 open, 1 for you"
        [c1] = r["not_met"]
        assert (c1["id"], c1["state"], len(c1["tried"])) == ("promise:C1", "not_met", 2)  # two rounds opened one ticket each
        assert [p["id"] for p in r["person"]] == ["C9"] and r["person"][0]["check"] == "open a note and read it"
        assert [d["yours"] for d in r["decided"]] == [True, False]
        assert {x["number"] for x in r["tickets"]} >= {t}
        with pytest.raises(result.GateError) as exc:
            result.result(h.rt, 999)
        assert (exc.value.status, exc.value.reason) == (404, "not_autonomous")
        await h.rt.stop()

    asyncio.run(main())


def test_approve_is_refused_with_an_open_promise_and_before_the_gate_ended(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch)
        with pytest.raises(result.GateError) as exc:
            await result.approve(h.rt, out.umbrella)
        assert exc.value.reason == "not_your_turn" and "next:" in exc.value.detail
        await your_turn(h, out, merged)
        with pytest.raises(result.GateError) as exc:
            await result.approve(h.rt, out.umbrella)
        assert exc.value.reason == "open_promises"
        assert merge_store.review_marks(h.engine) == {} and integration.phase_of(h.engine, out.umbrella) == "your_turn"
        await h.rt.stop()

    asyncio.run(main())


def test_drop_removes_the_promise_and_its_test_and_then_approve_is_possible(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch)
        await your_turn(h, out, merged)
        before = remote(h, "rev-parse", out.branch)
        with pytest.raises(result.GateError) as exc:
            await result.drop(h.rt, out.umbrella, "C7")
        assert exc.value.reason == "not_open"
        await result.drop(h.rt, out.umbrella, "C1")
        assert remote(h, "rev-parse", out.branch) != before
        assert "dropped: true" in git_show(h, out, uc.contract_path(out.umbrella))
        assert git_show(h, out, "tests/test_move.py") is None  # its own test file is gone
        assert uc.contract_of(uc.read(h.engine, out.umbrella)).promises == []  # type: ignore[union-attr]
        assert any("C1 dropped by the owner" in e.text for e in rows(h, out.umbrella, "contract"))
        r = result.result(h.rt, out.umbrella)
        assert r["not_met"] == [] and r["commit"] == remote(h, "rev-parse", out.branch) and r["can_approve"] is False  # no merge manager here
        await h.rt.stop()

    asyncio.run(main())


def git_show(h: Any, out: Any, rel: str) -> str | None:
    return h.rt.ports.git.show_file(f"origin/{out.branch}", rel, h.rt.paths.worktree(str(out.umbrella)))


def test_drop_cuts_one_function_out_of_a_shared_test_file_and_refuses_a_shared_whole_file():
    src = "import os\n\n\n@mark\ndef test_a():\n    assert 1\n\n\ndef test_b():\n    assert 2\n"
    got = result.cut_test(src, "test_a")
    assert got == "import os\n\n\ndef test_b():\n    assert 2\n"
    assert result.cut_test(src, "test_missing") is None
    assert result.cut_test("class TestX:\n    def test_a(self):\n        pass\n\n    def test_b(self):\n        pass\n", "TestX::test_a") == (
        "class TestX:\n    def test_b(self):\n        pass\n")


def test_drop_of_a_promise_that_shares_its_file_cuts_only_its_function(tmp_path, monkeypatch):
    async def main():
        two = "def test_move():\n    assert 1 == 2\n\n\ndef test_other():\n    assert 1 == 1\n"
        h, out, t, merged = await gate_ready(
            tmp_path, monkeypatch, promises=promise("C1", [], "tests/test_move.py::test_move") + promise("C2", [], "tests/test_move.py::test_other"),
            tests={"test_move.py": two}, cover="[C1, C2]",
        )
        await your_turn(h, out, merged)
        await result.drop(h.rt, out.umbrella, "C1")
        left = git_show(h, out, "tests/test_move.py")
        assert left is not None and "test_other" in left and "test_move" not in left
        await h.rt.stop()

    asyncio.run(main())


def test_drop_of_a_whole_file_another_promise_uses_is_refused(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(
            tmp_path, monkeypatch, promises=promise("C1", [], "tests/test_move.py") + promise("C2", [], "tests/test_move.py::test_move"),
            tests={"test_move.py": RED}, cover="[C1, C2]",
        )
        await your_turn(h, out, merged)
        with pytest.raises(result.GateError) as exc:
            await result.drop(h.rt, out.umbrella, "C1")
        assert exc.value.reason == "test_shared"
        await h.rt.stop()

    asyncio.run(main())


def test_fix_turns_chosen_rows_and_words_into_tickets_and_the_loop_goes_on(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch)
        await your_turn(h, out, merged)
        n = len(fix_issues(h, out.umbrella))
        with pytest.raises(result.GateError) as exc:
            await result.fix(h.rt, out.umbrella, ["promise:C9"], "")
        assert exc.value.reason == "unknown_row"
        await result.fix(h.rt, out.umbrella, ["promise:C1"], "The move button must also work on a phone")
        assert integration.phase_of(h.engine, out.umbrella) == "fixing"
        assert (gate.read(h.engine, out.umbrella)["round"], gate.read(h.engine, out.umbrella)["flat"]) == (0, 0)  # a fresh budget
        assert await integration.advance(h.rt, out.umbrella) == "fixing"
        opened = {int(x) for x in gate.read(h.engine, out.umbrella)["plan"]["opened"].values()}
        new = [i for i in fix_issues(h, out.umbrella) if i.number in opened]
        assert len(fix_issues(h, out.umbrella)) == n + 2
        assert len(new) == 2 and any("phone" in i.body for i in new) and any("C1" in i.title for i in new)
        # nothing chosen and nothing said: check again
        push_file(h, out, "tests/test_move.py", GREEN)
        merged.update(i.number for i in new)
        assert await integration.advance(h.rt, out.umbrella) == "checks"
        assert await integration.advance(h.rt, out.umbrella) == "your_turn" and end_of(h, out.umbrella)["reason"] == "green"
        await result.fix(h.rt, out.umbrella, [], "  ")
        assert integration.phase_of(h.engine, out.umbrella) == "checks"
        await h.rt.stop()

    asyncio.run(main())


def test_the_result_says_what_is_happening_the_promises_and_the_expected_cost(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(
            tmp_path, monkeypatch, promises=promise("C1", []) + promise("C9", [], "person: open a note and read it"), tests={"test_move.py": RED},
            cover="[C1, C9]")
        before = result.result(h.rt, out.umbrella)
        assert before["phase"] == "checks" and before["now"].startswith("Gate, round") and before["ended_at"] is None
        assert before["started_at"] and before["promises"]["total"] == 2
        await your_turn(h, out, merged)
        r = result.result(h.rt, out.umbrella)
        assert r["now"].startswith("Your turn") and r["ended_at"] and r["pr"] and r["pr_url"]
        assert r["promises"] == {"total": 2, "met": 0, "built": 1, "person": 1, "unchecked": 0, "checked_at": "round 3"}
        assert all(x["state"] == "not_met" for x in r["problems"]) and all("doing" in x and "run_seq" in x for x in r["tickets"])
        assert r["expected_usd"] is None or r["expected_usd"] >= r["spent_usd"]
        await h.rt.stop()

    asyncio.run(main())


def test_the_owner_can_send_back_a_promise_for_a_person_and_an_unknown_row_is_refused(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(
            tmp_path, monkeypatch, promises=promise("C1", []) + promise("C9", [], "person: open a note and read it"), tests={"test_move.py": RED},
            cover="[C1, C9]")
        await your_turn(h, out, merged)
        for bad in ("person:C1", "person:C77", "aside:7", "aside:x"):  # C1 has a test of its own: not a promise for a person
            with pytest.raises(result.GateError) as exc:
                await result.fix(h.rt, out.umbrella, [bad], "")
            assert exc.value.reason == "unknown_row"
        await result.fix(h.rt, out.umbrella, ["person:C9"], "")
        assert integration.phase_of(h.engine, out.umbrella) == "fixing"
        groups = gate.read(h.engine, out.umbrella)["plan"]["groups"]
        assert any("C9" in g["title"] for g in groups)
        await h.rt.stop()

    asyncio.run(main())


def test_a_set_aside_ticket_the_owner_chose_is_tried_again(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch)
        await your_turn(h, out, merged)
        monkeypatch.setattr(never_ask, "set_aside_of", lambda engine, n: {t: {"seq": 4, "reason": "it failed twice"}})
        await result.fix(h.rt, out.umbrella, [f"aside:{t}"], "")
        plan = gate.read(h.engine, out.umbrella)["plan"]
        assert plan["retry"] == {str(t): 4}
        await h.rt.stop()

    asyncio.run(main())


def test_fix_at_the_limit_is_refused(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch)
        await your_turn(h, out, merged)
        monkeypatch.setattr(money, "level", lambda engine, n: money.Level(spent=151, limit=150, costs={}))
        with pytest.raises(result.GateError) as exc:
            await result.fix(h.rt, out.umbrella, ["promise:C1"], "")
        assert exc.value.reason == "limit_reached"
        await h.rt.stop()

    asyncio.run(main())


def test_a_change_of_the_contract_chosen_in_fix_brings_the_old_promise_back(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch)
        text = uc.replace_text(git_show(h, out, uc.contract_path(out.umbrella)) or "", "C1", "C1 holds, softer")
        await uc.commit_contract(h.rt, out.umbrella, out.branch, text, {}, "softer C1")  # the accepted change, written
        uc.update(h.engine, out.umbrella, lambda d: d.setdefault("requests", []).append({
            "id": "r1", "ticket": t, "promise": "C1", "new_text": "C1 holds, softer", "why": "x", "old_text": "C1 holds",
            "state": "accepted", "reason": "ok", "written": True, "files": {}, "seen": {}, "old_files": {}, "restored": False}))
        await your_turn(h, out, merged)
        r = result.result(h.rt, out.umbrella)
        assert [c["id"] for c in r["contract_changes"]] == ["change:r1"]
        await result.fix(h.rt, out.umbrella, ["change:r1"], "")
        text = git_show(h, out, uc.contract_path(out.umbrella)) or ""
        assert "C1 holds" in text and "softer" not in text
        assert result.result(h.rt, out.umbrella)["contract_changes"] == []
        await h.rt.stop()

    asyncio.run(main())


def test_the_mark_waits_for_a_finished_review_run_and_nothing_reaches_the_base_branch_before(tmp_path, monkeypatch):
    async def main():
        from mifal import merge_manager
        from mifal.home import load_global_settings, save_global_settings

        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        s = load_global_settings(h.project.home)
        s.merge_manager = True
        save_global_settings(h.project.home, s)
        main_before = remote(h, "rev-parse", h.gh.default_branch())
        await your_turn(h, out, merged)
        head = remote(h, "rev-parse", out.branch)
        pr = h.gh.find_pr(out.branch)
        h.gh.set_head_sha(pr.number, head)
        assert result.result(h.rt, out.umbrella)["can_approve"] is True
        # "reviewed" on the card does not work before Approve
        assert merge_manager.latest_run(h.engine, out.umbrella, "default") is None
        # the branch moved after the result: refused, and the gate looks again
        moved = push_file(h, out, "src/other.py", "x = 1\n")
        with pytest.raises(result.GateError) as exc:
            await result.approve(h.rt, out.umbrella)
        assert exc.value.reason == "branch_moved" and integration.phase_of(h.engine, out.umbrella) == "checks"
        await integration.advance(h.rt, out.umbrella)
        assert integration.phase_of(h.engine, out.umbrella) == "your_turn"
        h.gh.set_head_sha(pr.number, moved)
        await result.approve(h.rt, out.umbrella)
        assert integration.phase_of(h.engine, out.umbrella) == "merging" and merge_store.review_marks(h.engine) == {}
        await integration.advance(h.rt, out.umbrella)  # starts the reviewers once; no mark before they finished
        assert merge_store.review_marks(h.engine) == {}
        [review] = [r for r in h.rt.index.list(ticket=str(out.umbrella)) if r.kind == "review"]
        record = h.record(out.umbrella, review.seq).model_copy(update={"status": "succeeded"})
        save_record(h.rt.paths, record)
        h.rt.index.upsert(record)
        await integration.advance(h.rt, out.umbrella)
        mark = merge_store.review_marks(h.engine)[out.umbrella]
        assert (mark["pr"], mark["sha"]) == (pr.number, moved)
        assert remote(h, "rev-parse", h.gh.default_branch()) == main_before
        await h.rt.stop()

    asyncio.run(main())


def merging_with_mark(h: Any, out: Any, pr: Any) -> Any:
    """Approve was done: the reviewers' run finished and the mark is set. Returns the mark."""
    review = [r for r in h.rt.index.list(ticket=str(out.umbrella)) if r.kind == "review"][-1]
    record = h.record(out.umbrella, review.seq).model_copy(update={"status": "succeeded"})
    save_record(h.rt.paths, record)
    h.rt.index.upsert(record)
    return review


def merge_on(h: Any) -> None:
    from mifal.home import load_global_settings, save_global_settings

    s = load_global_settings(h.project.home)
    s.merge_manager = True
    save_global_settings(h.project.home, s)


def test_the_merge_line_moving_the_head_after_approve_keeps_the_approval(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        merge_on(h)
        await your_turn(h, out, merged)
        pr = h.gh.find_pr(out.branch)
        head = remote(h, "rev-parse", out.branch)
        h.gh.set_head_sha(pr.number, head)
        await result.approve(h.rt, out.umbrella)
        await integration.advance(h.rt, out.umbrella)  # the reviewers
        merging_with_mark(h, out, pr)
        await integration.advance(h.rt, out.umbrella)
        assert merge_store.review_marks(h.engine)[out.umbrella]["sha"] == head
        # the merge stage is rebasing: it pushed the new head and has not moved the mark yet
        h.gh.set_head_sha(pr.number, "feed" * 10)
        monkeypatch.setattr(h.rt, "merge_stage_active", lambda n: n == out.umbrella)
        assert await integration.advance(h.rt, out.umbrella) == "merging"
        assert gate.read(h.engine, out.umbrella)["approved"]["sha"] == head
        # it moved the mark: the approval follows the head
        monkeypatch.setattr(h.rt, "merge_stage_active", lambda n: False)
        merge_store.move_mark(h.engine, out.umbrella, pr.number, 0, "feed" * 10)
        assert await integration.advance(h.rt, out.umbrella) == "merging"
        assert gate.read(h.engine, out.umbrella)["approved"]["sha"] == "feed" * 10
        # a head nobody moved the mark to (the branch changed under us): the gate looks again
        h.gh.set_head_sha(pr.number, "beef" * 10)
        assert await integration.advance(h.rt, out.umbrella) in ("checks", "your_turn")
        assert "approved" not in gate.read(h.engine, out.umbrella)
        await h.rt.stop()

    asyncio.run(main())


def test_reviewers_that_do_not_finish_give_the_umbrella_back_to_the_owner_and_the_limit_refuses_approve(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        merge_on(h)
        await your_turn(h, out, merged)
        pr = h.gh.find_pr(out.branch)
        h.gh.set_head_sha(pr.number, remote(h, "rev-parse", out.branch))
        # at the limit with no finished review of the final PR: refused
        with monkeypatch.context() as m:
            m.setattr(money, "level", lambda engine, n: money.Level(spent=151, limit=150, costs={}))
            with pytest.raises(result.GateError) as exc:
                await result.approve(h.rt, out.umbrella)
        assert exc.value.reason == "limit_reached"
        await result.approve(h.rt, out.umbrella)
        await integration.advance(h.rt, out.umbrella)  # the reviewers start
        [review] = [r for r in h.rt.index.list(ticket=str(out.umbrella)) if r.kind == "review"]
        record = h.record(out.umbrella, review.seq).model_copy(update={"status": "failed"})
        save_record(h.rt.paths, record)
        h.rt.index.upsert(record)
        assert await integration.advance(h.rt, out.umbrella) == "your_turn"  # not stuck in `merging`
        assert "approved" not in gate.read(h.engine, out.umbrella) and merge_store.review_marks(h.engine) == {}
        r = result.result(h.rt, out.umbrella)
        assert [p["id"] for p in r["problems"]] == ["approve:review"] and r["can_approve"] is True
        await h.rt.stop()

    asyncio.run(main())


# -- the routes --------------------------------------------------------------------------------------


@pytest.mark.parametrize("call", ["fix", "drop", "approve"])
def test_an_agent_session_gets_403_on_all_three_routes(tmp_path, monkeypatch, call):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch)
        await your_turn(h, out, merged)
        calls = {
            "fix": lambda: autonomous_routes.umbrella_fix(out.umbrella, UmbrellaFixRequest(rows=["promise:C1"]), fake_request(h, agent=True)),
            "drop": lambda: autonomous_routes.umbrella_drop(out.umbrella, UmbrellaDropRequest(promise="C1"), fake_request(h, agent=True)),
            "approve": lambda: autonomous_routes.umbrella_approve(out.umbrella, fake_request(h, agent=True)),
        }
        with pytest.raises(ApiError) as exc:
            await calls[call]()
        assert (exc.value.status, exc.value.body["reason"]) == (403, "agent_refused")
        assert integration.phase_of(h.engine, out.umbrella) == "your_turn" and "approved" not in gate.read(h.engine, out.umbrella)
        await h.rt.stop()

    asyncio.run(main())


@pytest.mark.parametrize("path,body", [("fix", {"rows": []}), ("drop", {"promise": "C1"}), ("approve", None)])
def test_the_three_routes_are_refused_over_http_for_an_agent_and_are_on_the_owner_list(client, path, body):
    r = client.post(f"/api/repos/test/umbrella/5/{path}", json=body, headers={"x-mifal-agent": "1"})
    assert (r.status_code, r.json()["reason"]) == (403, "agent_refused")


def test_the_routes_answer_the_result_and_work_with_the_toggle_off(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch)  # the toggle `mifal-1522-autonomous-umbrella` is off here
        await your_turn(h, out, merged)
        view = autonomous_routes.umbrella_result_view(out.umbrella, fake_request(h))
        assert view.phase == "your_turn" and view.reason == "no_progress" and [p.id for p in view.not_met] == ["promise:C1"]
        again = await autonomous_routes.umbrella_fix(out.umbrella, UmbrellaFixRequest(rows=[]), fake_request(h))
        assert again.phase == "checks"
        with pytest.raises(ApiError) as exc:
            await autonomous_routes.umbrella_approve(out.umbrella, fake_request(h))
        assert exc.value.body["reason"] == "not_your_turn"
        with pytest.raises(ApiError) as exc:
            await autonomous_routes.umbrella_approve(999, fake_request(h))
        assert (exc.value.status, exc.value.body["reason"]) == (404, "not_autonomous")
        await h.rt.stop()

    asyncio.run(main())


def test_a_pass_in_flight_makes_the_owner_routes_answer_busy(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch)
        await your_turn(h, out, merged)
        key = (id(h.rt.engine), out.umbrella)
        integration._RUNNING.add(key)  # noqa: SLF001
        try:
            with pytest.raises(result.GateError) as exc:
                await result.fix(h.rt, out.umbrella, [], "")
            assert exc.value.reason == "busy"
        finally:
            integration._RUNNING.discard(key)  # noqa: SLF001
        await h.rt.stop()

    asyncio.run(main())


def test_a_final_pr_merged_by_hand_during_your_turn_closes_the_umbrella(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        await your_turn(h, out, merged)
        h.gh.merge_pr(integration.state(h.engine, out.umbrella)["pr"])
        assert await integration.advance(h.rt, out.umbrella) == "done"
        await h.rt.stop()

    asyncio.run(main())


def test_an_umbrella_without_the_flag_keeps_the_old_final_stage(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        st = integration.state(h.engine, out.umbrella)
        integration.save_state(h.engine, out.umbrella, {**st, "autonomous": False})
        assert await integration.advance(h.rt, out.umbrella) == "merging"  # checks -> reviews -> the merge line, no gate
        assert gate.read(h.engine, out.umbrella) == {}
        await h.rt.stop()

    asyncio.run(main())


async def advance_until(h: Any, umbrella: int, pred: Any, timeout: float = 60.0) -> None:
    """Advance the umbrella until `pred()`; a pass that finds another one running returns at once, so ask again after a yield."""
    async def go() -> None:
        while not pred():
            await integration.advance(h.rt, umbrella)
            await asyncio.sleep(0)  # a yield, not a wait

    await asyncio.wait_for(go(), limit(timeout))


def seqs_of(h: Any, n: int) -> list[int]:
    return h.paths.list_seqs(str(n))


# -- the rehearsal -----------------------------------------------------------------------------------

GREEN_MOVE = "def test_move():\n    import moved\n\n    assert moved.ok()\n"
RED_MOVE = GREEN_MOVE  # red until `moved.py` exists


def test_a_rehearsal_from_the_goal_to_merged_with_a_question_a_set_aside_ticket_a_red_gate_and_a_restart(tmp_path, monkeypatch):
    async def main():
        fixer = {"match": {"role": "coder", "prompt_has": "Gate: C1"}, "edits": [{"path": "moved.py", "content": "def ok():\n    return True\n"}]}
        h = build(tmp_path, [*asks(1), fails(2), fixer], autonomy=2)
        out, (a, b, c) = await started(h, 3)
        assert (a, b, c, out.umbrella, out.contract_ticket) == (1, 2, 3, 4, 5)
        # the contract: C1 is covered by the ticket that is set aside, so it is red at the gate until a fix ticket writes `moved.py`
        text = contract(promise("C1", [b], "tests/test_move.py") + promise("C2", [c], "person: open a note and move it"))
        clone = Clone(h)
        git(clone.dir, "fetch", "origin")
        git(clone.dir, "checkout", "-q", "-B", out.branch, f"origin/{out.branch}")
        (clone.dir / "tests").mkdir(exist_ok=True)
        (clone.dir / "tests" / "test_move.py").write_text(RED_MOVE)
        (clone.dir / "docs" / "contract" / str(out.umbrella)).mkdir(parents=True)
        (clone.dir / uc.contract_path(out.umbrella)).write_text(text)
        git(clone.dir, "add", "-A")
        git(clone.dir, "commit", "-q", "-m", "contract")
        git(clone.dir, "push", "-q", "origin", out.branch)
        original = integration.merged_into_branch
        monkeypatch.setattr(integration, "merged_into_branch", lambda index, t, br: t == out.contract_ticket or original(index, t, br))
        worktree = h.rt.paths.worktree(str(out.umbrella))
        git(worktree, "fetch", "origin")
        git(worktree, "merge", "-q", "--ff-only", f"origin/{out.branch}")
        assert uc.ensure_lock(h.engine, h.rt.index, h.rt.ports.git, out.umbrella, worktree)
        await until(h, lambda: status_of(h, a) == "succeeded" and status_of(h, c) == "succeeded" and status_of(h, b) == "cancelled")
        assert not any(waited(h, n) for n in (a, b, c))  # the question was answered by mifal; the failure was set aside
        assert [e.ticket for e in rows(h, out.umbrella, "set_aside")] == [b]
        main_head = remote(h, "rev-parse", h.gh.default_branch())
        for n in (a, c):
            merge_into(h, clone, out.branch, n)
        profile(h, command=f"{sys.executable} -c pass")  # the real tests of the repo, now that the work tickets ran
        await advance_to(h, out.umbrella, "fixing")  # round 1: C1 is red, and the only ticket that covers it is tried again
        assert fix_issues(h, out.umbrella) == [] and remote(h, "rev-parse", h.gh.default_branch()) == main_head
        await advance_until(h, out.umbrella, lambda: len(fix_issues(h, out.umbrella)) == 1)  # round 2: it failed again: a fix ticket
        [fix] = fix_issues(h, out.umbrella)
        assert seqs_of(h, b)[-1] > 2 and status_of(h, b) == "cancelled"
        # mifal restarts in the middle of the round
        await h.rt.stop()
        h.rt = h.make_runtime()
        await h.rt.start()
        await until(h, lambda: status_of(h, fix.number) == "succeeded")
        merge_into(h, clone, out.branch, fix.number)
        await advance_to(h, out.umbrella, "your_turn")
        end = end_of(h, out.umbrella)
        assert end["reason"] == "green" and len(fix_issues(h, out.umbrella)) == 1
        r = result.result(h.rt, out.umbrella)
        assert r["can_approve"] is False and [p["id"] for p in r["person"]] == ["C2"]  # merging is off in this repo
        assert b in {x["ticket"] for x in r["set_aside"]} and [d for d in r["decided"] if "SSE" in d["text"]]
        assert remote(h, "rev-parse", h.gh.default_branch()) == main_head  # nothing reached the base branch before Approve
        # no run ever waited for a person
        assert not any(waited(h, n) for n in (a, b, c, out.umbrella, fix.number))
        # Approve: the mark follows the review run, then the normal merge line merges
        from mifal.home import load_global_settings, save_global_settings

        s = load_global_settings(h.project.home)
        s.merge_manager = True
        save_global_settings(h.project.home, s)
        pr = h.gh.find_pr(out.branch)
        h.gh.set_head_sha(pr.number, remote(h, "rev-parse", out.branch))
        await result.approve(h.rt, out.umbrella)
        await until(h, lambda: out.umbrella in merge_store.review_marks(h.engine))
        assert remote(h, "rev-parse", h.gh.default_branch()) == main_head and h.gh.get_pr(pr.number).state == "open"  # the mark alone merges nothing
        # the normal merge line merges the final PR (its rule is `auto` at every level, the mark is the owner's Approve)
        merge_manager.set_rules(h.engine, "default", merge_manager.MergeRules(
            auto_authors=["octocat", "mifal-bot"], levels={"low": "auto", "medium": "auto", "high": "auto"}))
        line = await asyncio.to_thread(merge_manager.run, h.project, h.engine, h.rt, "default")
        assert [o.outcome for o in line.outcomes if o.number == out.umbrella] == ["merging"]
        await until(h, lambda: h.gh.get_pr(pr.number).state == "merged" and not h.rt._stages)  # noqa: SLF001
        await advance_to(h, out.umbrella, "done")  # the fake GitHub merges only the PR, not the git branch: the PR state is the proof
        await h.rt.stop()

    asyncio.run(main())


# -- the page (#1535): promises before the first round, the card, the inbox link, the merge state of a ticket ----


def test_the_promises_come_from_the_newest_stored_results_before_a_round_and_while_fixing(tmp_path, monkeypatch):
    from mifal.runtime import umbrella_progress

    async def main():
        h, out, t, merged = await gate_ready(
            tmp_path, monkeypatch, promises=promise("C1", []) + promise("C2", []), tests={"test_move.py": RED}, cover="[C1, C2]")
        gate.update(h.engine, out.umbrella, lambda d: d.pop("current", None))  # `fixing`: the plan was saved, `current` is gone
        uc.store_results(h.engine, out.umbrella, "c0ffee", {"C1": uc.PromiseResult(state="met"), "C2": uc.PromiseResult(state="not_met")})
        for phase in ("subs", "fixing"):
            p = umbrella_progress.promises(h.rt, out.umbrella, {"phase": phase}, gate.read(h.engine, out.umbrella), out.branch)
            assert (p["total"], p["met"], p["unchecked"]) == (2, 1, 0) and p["checked_at"] == "the last check"
            assert umbrella_progress.card_counts(h.engine, out.umbrella, {"phase": phase}) == (1, 2)
        await h.rt.stop()

    asyncio.run(main())


def test_a_ticket_whose_merge_failed_says_so_and_the_status_line_counts_only_running_fix_tickets(tmp_path, monkeypatch):
    from mifal.runtime import umbrella_progress

    latest = SimpleNamespace(seq=3, status="succeeded")
    rt = SimpleNamespace(index=SimpleNamespace(latest_for_issue=lambda n: latest), merge_stage_active=lambda n: False, engine=None)
    monkeypatch.setattr(merge_manager, "merge_states", lambda engine: {7: "merge_failed", 8: "merging"})
    assert umbrella_progress.doing(rt, 7, False) == ("merge_failed", 3)
    assert umbrella_progress.doing(rt, 8, False) == ("merging", 3)
    assert umbrella_progress.doing(rt, 7, True) == ("", 3)
    rt.merge_stage_active = lambda n: True
    assert umbrella_progress.doing(rt, 7, False) == ("merging", 3)


def test_the_status_line_tells_running_waiting_and_not_yet_opened_fix_tickets_apart():
    from mifal.runtime import umbrella_progress as up

    assert up.fixing_text(2, 3, 3) == "Gate, round 2: 3 fix tickets are running"
    assert up.fixing_text(2, 1, 0) == "Gate, round 2: 1 fix ticket is waiting or merging"
    assert up.fixing_text(2, 0, 0) == "Gate, round 2: opening fix tickets"


def test_the_board_card_and_the_inbox_link_point_at_the_umbrellas_own_page(tmp_path, monkeypatch):
    from mifal.board import _flag_autonomous
    from mifal.schemas import BoardCard

    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        assert await integration.advance(h.rt, out.umbrella) == "your_turn"
        card = BoardCard(
            number=out.umbrella, title="u", url="", state="open", labels=[], author=None, assignees=[], created_at="", updated_at="",
            column="ready", umbrella=True)
        _flag_autonomous([card], {out.umbrella: integration.state(h.engine, out.umbrella)}, h.engine)
        assert card.autonomous is not None and card.autonomous.your_turn is True
        assert (card.autonomous.promises_met, card.autonomous.promises_total) == (1, 1)
        [item] = _umbrella_items(ctx_of(h), "test")
        assert item.kind == "umbrella_turn"
        if card.autonomous.run_seq is not None:  # the umbrella's own run is its page, never a gate review run
            assert item.link.endswith(f"/runs/{out.umbrella}/{card.autonomous.run_seq}") and item.run_seq == card.autonomous.run_seq
        await h.rt.stop()

    asyncio.run(main())
