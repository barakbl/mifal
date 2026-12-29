"""Issue #1529: the contract file lists the missing tickets and estimates; mifal opens them once the contract is in the shared
branch (docs/autonomous-umbrella.md). Real git with a bare origin, FakeGitHub, scripted agents. No model, no clock."""

from __future__ import annotations

import asyncio
import sys
from typing import Any

import pytest

from test_autonomous_umbrella import GOAL, ctx_of, ready, req
from test_stacked_runs import Clone, git, make

from mifal import autonomous
from mifal.runtime import integration, umbrella_contract as uc, umbrella_money as money, umbrella_tickets as ut

RED = "def test_move():\n    assert 1 == 2\n"
GREEN = "def test_move():\n    assert 1 == 1\n"
RUN = f'tests:\n  - {{paths: ["tests/**"], run: "{sys.executable} -m pytest -p no:cacheprovider -q"}}\n'


def promise(pid: str, tickets: list[int], check: str = "tests/test_move.py", kind: str = "new") -> str:
    return f'  - id: {pid}\n    text: {pid} holds\n    kind: {kind}\n    check: "{check}"\n    tickets: {tickets}\n'


def contract(promises: str, new_tickets: str = "", estimates: str = "") -> str:
    return "promises:\n" + promises + RUN + new_tickets + estimates


def row(key: str, blocked: str = "[]", promises: str = "[C1]", extra: str = "") -> str:
    return (
        f"  - key: {key}\n    title: Ticket {key}\n    text: Do the work of {key}\n    blocked_by: {blocked}\n"
        f"    promises: {promises}\n{extra}"
    )


# -- reading the file --------------------------------------------------------------------------------


def errors_of(text: str) -> str:
    with pytest.raises(uc.ContractError) as exc:
        uc.parse(text)
    return "\n".join(exc.value.errors)


def test_new_tickets_and_estimates_are_read_with_their_fields():
    got = uc.parse(contract(
        promise("C1", []), "new_tickets:\n" + row("T1", extra="    estimate_usd: 8\n    why: touches the store\n") + row("T2", "[T1, 72]", "[]"),
        "estimates:\n  - {ticket: 72, usd: 9, why: it is a big one}\n",
    ))
    t1, t2 = got.new_tickets
    assert (t1.key, t1.title, t1.promises, t1.estimate_usd, t1.why) == ("T1", "Ticket T1", ["C1"], 8.0, "touches the store")
    assert t2.blocked_by == ["T1", 72] and t2.estimate_usd is None
    assert [(e.ticket, e.usd, e.why) for e in got.estimates] == [(72, 9.0, "it is a big one")]


def test_a_file_without_new_tickets_reads_as_before():
    got = uc.parse(contract(promise("C1", [5])))
    assert got.new_tickets == [] and got.estimates == []


def test_more_than_twenty_rows_a_cycle_and_an_unknown_promise_are_errors_with_a_line():
    many = "new_tickets:\n" + "".join(row(f"T{i}") for i in range(21))
    assert "21 new tickets, at most 20" in errors_of(contract(promise("C1", []), many))
    cycle = "new_tickets:\n" + row("A", "[B]") + row("B", "[A]")
    assert "form a cycle" in errors_of(contract(promise("C1", []), cycle))
    assert "names the promise C9" in errors_of(contract(promise("C1", []), "new_tickets:\n" + row("A", promises="[C9]")))
    dup = errors_of(contract(promise("C1", []), "new_tickets:\n" + row("A") + row("A")))
    assert "key A is used twice" in dup and "contract.yaml line" in dup


def test_a_blocker_that_is_no_row_a_self_block_and_a_bad_estimate_are_errors():
    assert "blocked by Z, which is not a new ticket" in errors_of(contract(promise("C1", []), "new_tickets:\n" + row("A", "[Z]")))
    assert "cannot block itself" in errors_of(contract(promise("C1", []), "new_tickets:\n" + row("A", "[A]")))
    assert "estimate_usd must be a number above 0" in errors_of(contract(promise("C1", []), "new_tickets:\n" + row("A", extra="    estimate_usd: 5\n")))
    assert "an estimate needs" in errors_of(contract(promise("C1", [3]), "", "estimates:\n  - {ticket: 3, usd: 0, why: x}\n"))


def test_a_promise_is_covered_by_a_ticket_or_by_a_new_ticket_row():
    c = uc.parse(contract(promise("C1", [5]) + promise("C2", []) + promise("C3", []), "new_tickets:\n" + row("A", promises="[C2]")))
    errors = uc.check_rules(c, [5])
    assert len(errors) == 1 and "C3 has no ticket" in errors[0] and "new_tickets" in errors[0]
    bad = uc.parse(contract(promise("C1", [5]), "new_tickets:\n" + row("A", "[77]", "[C1]"), "estimates:\n  - {ticket: 88, usd: 3, why: x}\n"))
    texts = "\n".join(uc.check_rules(bad, [5]))
    assert "blocked by #77" in texts and "names #88" in texts


def test_the_opened_numbers_are_added_to_the_promises_and_the_file_is_not_changed():
    c = uc.parse(contract(promise("C1", [5]) + promise("C2", []), "new_tickets:\n" + row("A", promises="[C1, C2]")))
    data = {"lock": {"contract": c.model_dump(mode="json")}, "opened": {"A": 41}}
    got = uc.contract_of(data)
    assert got is not None and [p.tickets for p in got.promises] == [[5, 41], [41]]
    assert [p.tickets for p in uc.contract_of({"lock": data["lock"]}).promises] == [[5], []]  # type: ignore[union-attr]
    assert ut.order(c.new_tickets)[0].key == "A"


# -- opening the tickets -----------------------------------------------------------------------------


async def put_contract(h: Any, out: Any, text: str, tests: dict[str, str], monkeypatch) -> Any:
    """The contract ticket is "merged": the contract and its tests are on the shared branch, and the lock can be taken."""
    clone = Clone(h)
    git(clone.dir, "fetch", "origin")
    git(clone.dir, "checkout", "-q", "-B", out.branch, f"origin/{out.branch}")
    (clone.dir / "tests").mkdir(exist_ok=True)
    for name, body in tests.items():
        (clone.dir / "tests" / name).write_text(body)
    (clone.dir / "docs" / "contract" / str(out.umbrella)).mkdir(parents=True)
    (clone.dir / uc.contract_path(out.umbrella)).write_text(text)
    git(clone.dir, "add", "-A")
    git(clone.dir, "commit", "-q", "-m", "contract")
    git(clone.dir, "push", "-q", "origin", out.branch)
    monkeypatch.setattr(integration, "merged_into_branch", lambda index, ticket, branch: ticket == out.contract_ticket)
    worktree = h.rt.paths.worktree(str(out.umbrella))
    git(worktree, "fetch", "origin")
    git(worktree, "merge", "-q", "--ff-only", f"origin/{out.branch}")
    return worktree


def marker_issues(h: Any, umbrella: int) -> list[Any]:
    return [i for i in h.gh.list_open_issues() if f"mifal:autonomous ticket {umbrella} " in (i.body or "")]


def test_a_goal_without_tickets_opens_the_listed_tickets_linked_with_estimates_and_queued(tmp_path, monkeypatch):
    async def main():
        h, _ = await ready(tmp_path)
        out = await autonomous.start(ctx_of(h), req())
        new = "new_tickets:\n" + row("T1", promises="[C1]", extra="    estimate_usd: 8\n    why: touches the store and the UI\n") + row("T2", "[T1]", "[C2]")
        text = contract(promise("C1", []) + promise("C2", [], "tests/test_list.py"), new)
        await put_contract(h, out, text, {"test_move.py": RED, "test_list.py": RED}, monkeypatch)
        await uc.on_pass(h.rt, out.umbrella, out.branch)
        opened = uc.read(h.engine, out.umbrella)["opened"]
        assert sorted(opened) == ["T1", "T2"] and uc.read(h.engine, out.umbrella)["opened_done"] is True
        t1, t2 = opened["T1"], opened["T2"]
        assert {s.number for s in h.gh.list_sub_issues(out.umbrella)} == {out.contract_ticket, t1, t2}  # linked to the umbrella
        assert [b.number for b in h.gh.list_blocked_by(t2)] == [t1] and h.gh.list_blocked_by(t1) == []
        assert h.gh.get_issue(t1).title == "Ticket T1" and "Do the work of T1" in h.gh.get_issue(t1).body
        assert h.rt.index.latest_for_issue(t1) is not None and h.rt.index.latest_for_issue(t2) is not None  # queued
        got = uc.contract_of(uc.read(h.engine, out.umbrella))
        assert got is not None and [p.tickets for p in got.promises] == [[t1], [t2]]  # the promises name their tickets now
        assert integration.parent_of(h.engine, t1) == out.umbrella
        assert {t1, t2} <= set(integration.state(h.engine, out.umbrella)["tickets"])  # #1563: kept for a row without a parent
        # the money pass: an estimate each, the contract's number with its reason for T1, and the start message once
        money.pass_(h.rt, out.umbrella)
        money.pass_(h.rt, out.umbrella)
        est = money.estimates_of(h.engine, out.umbrella)
        assert est[t1][0]["usd"] == 8 and est[t1][0]["why"] == "touches the store and the UI" and est[t2][0]["usd"] == 5  # no typical cost yet
        lines = [e for e in autonomous.read_log(h.rt, out.umbrella) if e.kind == "estimate"]
        assert [(e.ticket, e.usd) for e in lines] == [(t1, 8), (t2, 5)] and lines[0].text.startswith("+$8, touches")
        assert [n["text"] for n in money.read(h.engine, out.umbrella)["notes"]] == ["2 tickets, about $13, limit $150, 2 promises"]
        await h.rt.stop()

    asyncio.run(main())


def test_two_given_tickets_and_a_promise_neither_covers_open_a_third_and_leave_the_given_ones_alone(tmp_path, monkeypatch):
    async def main():
        h, (a, b) = await ready(tmp_path, 2)
        out = await autonomous.start(ctx_of(h), req([a, b]))
        before = {n: (h.gh.get_issue(n).title, h.gh.get_issue(n).body) for n in (a, b)}
        text = contract(
            promise("C1", [a]) + promise("C2", [b], "tests/test_list.py") + promise("C3", [], "tests/test_extra.py"),
            "new_tickets:\n" + row("T1", f"[{a}]", "[C3]"),
        )
        await put_contract(h, out, text, {"test_move.py": RED, "test_list.py": RED, "test_extra.py": RED}, monkeypatch)
        await uc.on_pass(h.rt, out.umbrella, out.branch)
        [issue] = marker_issues(h, out.umbrella)
        assert {s.number for s in h.gh.list_sub_issues(out.umbrella)} == {out.contract_ticket, a, b, issue.number}
        assert sorted(x.number for x in h.gh.list_blocked_by(issue.number)) == [a]  # a given ticket is a blocker too
        assert {n: (h.gh.get_issue(n).title, h.gh.get_issue(n).body) for n in (a, b)} == before
        got = uc.contract_of(uc.read(h.engine, out.umbrella))
        assert got is not None and got.promises[2].tickets == [issue.number]
        await h.rt.stop()

    asyncio.run(main())


def test_a_crash_after_the_first_of_two_creations_opens_only_the_rest(tmp_path, monkeypatch):
    async def main():
        h, _ = await ready(tmp_path)
        out = await autonomous.start(ctx_of(h), req())
        text = contract(promise("C1", []) + promise("C2", [], "tests/test_list.py"),
                        "new_tickets:\n" + row("T1", promises="[C1]") + row("T2", promises="[C2]"))
        wt = await put_contract(h, out, text, {"test_move.py": RED, "test_list.py": RED}, monkeypatch)
        assert uc.ensure_lock(h.engine, h.rt.index, h.rt.ports.git, out.umbrella, wt)
        real = h.gh.create_issue
        calls: list[str] = []

        def flaky(title: str, body: str, labels: list[str]):
            if len(calls) == 1:
                raise ConnectionError("the machine went down")
            calls.append(title)
            return real(title, body, labels)

        monkeypatch.setattr(h.gh, "create_issue", flaky)
        with pytest.raises(ConnectionError):
            await ut.open_missing(h.rt, out.umbrella)
        assert len(marker_issues(h, out.umbrella)) == 1 and "opened_done" not in uc.read(h.engine, out.umbrella)
        monkeypatch.setattr(h.gh, "create_issue", real)
        assert await ut.open_missing(h.rt, out.umbrella)
        assert sorted(i.title for i in marker_issues(h, out.umbrella)) == ["Ticket T1", "Ticket T2"]  # T1 once
        assert await ut.open_missing(h.rt, out.umbrella)
        assert len(marker_issues(h, out.umbrella)) == 2
        await h.rt.stop()

    asyncio.run(main())


def test_a_crash_after_the_issue_exists_but_before_its_number_was_saved_finds_it_by_its_marker(tmp_path, monkeypatch):
    async def main():
        h, _ = await ready(tmp_path)
        out = await autonomous.start(ctx_of(h), req())
        text = contract(promise("C1", []), "new_tickets:\n" + row("T1"))
        await put_contract(h, out, text, {"test_move.py": RED}, monkeypatch)
        uc.ensure_lock(h.engine, h.rt.index, h.rt.ports.git, out.umbrella, h.rt.paths.worktree(str(out.umbrella)))
        nt = uc.contract_of(uc.read(h.engine, out.umbrella)).new_tickets[0]  # type: ignore[union-attr]
        orphan = h.gh.create_issue(nt.title, ut._body(out.umbrella, nt), [])  # noqa: SLF001 - the issue a crash left
        assert await ut.open_missing(h.rt, out.umbrella)
        assert uc.read(h.engine, out.umbrella)["opened"]["T1"] == orphan.number and len(marker_issues(h, out.umbrella)) == 1
        await h.rt.stop()

    asyncio.run(main())


def test_a_contract_that_breaks_a_rule_opens_nothing_and_says_so_once(tmp_path, monkeypatch):
    async def main():
        h, _ = await ready(tmp_path)
        out = await autonomous.start(ctx_of(h), req())
        text = contract(promise("C1", []) + promise("C2", [], "tests/test_list.py"), "new_tickets:\n" + row("T1", promises="[C1]"))
        await put_contract(h, out, text, {"test_move.py": RED, "test_list.py": RED}, monkeypatch)  # C2 has no ticket
        await uc.on_pass(h.rt, out.umbrella, out.branch)
        await uc.on_pass(h.rt, out.umbrella, out.branch)
        assert marker_issues(h, out.umbrella) == [] and "opened_done" not in uc.read(h.engine, out.umbrella)
        assert "C2 has no ticket" in uc.read(h.engine, out.umbrella)["blocked"]
        assert len([e for e in autonomous.read_log(h.rt, out.umbrella) if "could not be opened" in e.text]) == 1
        await h.rt.stop()

    asyncio.run(main())


def test_the_umbrella_does_not_go_to_the_final_pr_before_the_listed_tickets_are_open(tmp_path, monkeypatch):
    async def main():
        h, _ = await ready(tmp_path)
        out = await autonomous.start(ctx_of(h), req())
        await put_contract(h, out, contract(promise("C1", []), "new_tickets:\n" + row("T1")), {"test_move.py": RED}, monkeypatch)
        real = h.gh.create_issue
        monkeypatch.setattr(h.gh, "create_issue", lambda *a: (_ for _ in ()).throw(ConnectionError("down")))
        assert await integration.advance(h.rt, out.umbrella) == "subs"  # the contract ticket is merged, nothing else is open
        monkeypatch.setattr(h.gh, "create_issue", real)
        assert await integration.advance(h.rt, out.umbrella) == "subs"  # T1 is open now and not merged yet
        assert len(marker_issues(h, out.umbrella)) == 1
        await h.rt.stop()

    asyncio.run(main())


def test_with_no_listed_tickets_the_umbrella_goes_on_as_before(tmp_path, monkeypatch):
    async def main():
        h, (a,) = await ready(tmp_path, 1)
        out = await autonomous.start(ctx_of(h), req([a]))
        await put_contract(h, out, contract(promise("C1", [a])), {"test_move.py": RED}, monkeypatch)
        await uc.on_pass(h.rt, out.umbrella, out.branch)
        assert uc.read(h.engine, out.umbrella)["opened_done"] is True and marker_issues(h, out.umbrella) == []
        await h.rt.stop()

    asyncio.run(main())


# -- the contract ticket's own step and its reviewers ----------------------------------------------------


def test_the_comparison_runs_before_the_contract_ticket_is_done(tmp_path, monkeypatch):
    from mifal.runtime.executor import RunExecutor

    async def main():
        h, _ = await ready(tmp_path)
        out = await autonomous.start(ctx_of(h), req())
        worktree = await put_contract(
            h, out, contract(promise("C1", [out.contract_ticket]) + promise("C2", [out.contract_ticket], "tests/test_list.py", "stays")
                             + promise("C3", [out.contract_ticket], "tests/test_gone.py") + promise("C4", [out.contract_ticket], "person: look")),
            {"test_move.py": GREEN, "test_list.py": RED}, monkeypatch,
        )
        me = type("Me", (), {"worktree": worktree, "env": h.rt})()
        notes: list[str] = []
        errors = await RunExecutor._contract_start_errors(me, out.umbrella, notes)  # noqa: SLF001
        assert errors == ["C3: the test file tests/test_gone.py is not in the branch. Write it"]  # a missing file first
        (worktree / "tests" / "test_gone.py").write_text(RED)
        errors = await RunExecutor._contract_start_errors(me, out.umbrella, notes)  # noqa: SLF001
        assert len(errors) == 2 and errors[0].startswith("C1 is new but its check is already green")
        assert errors[1].startswith("C2 should stay true but its check is red") and notes == ["C4 is for a person"]
        assert uc.read(h.engine, out.umbrella).get("results") is None  # nothing is stored: there is no lock yet
        await h.rt.stop()

    asyncio.run(main())


def test_the_reviewers_of_the_contract_ticket_get_the_three_questions_and_other_tickets_do_not(tmp_path):
    async def main():
        h, (a,) = await ready(tmp_path, 1)
        out = await autonomous.start(ctx_of(h), req([a]))
        text = uc.reviewer_section(h.engine, out.contract_ticket)
        assert "What is missing?" in text and "can't really be checked" in text and "without doing the work" in text
        assert uc.reviewer_section(h.engine, a) == "" and uc.reviewer_section(h.engine, 999) == ""
        await h.rt.stop()

    asyncio.run(main())


def test_the_contract_ticket_text_says_what_to_write_and_the_coder_brief_lists_the_test_rules(tmp_path, monkeypatch):
    async def main():
        h, (a,) = await ready(tmp_path, 1)
        out = await autonomous.start(ctx_of(h), req([a]))
        body = h.gh.get_issue(out.contract_ticket).body
        for words in ("new_tickets", "estimate_usd", "inside the test function", "typical", f"docs/contract/{out.umbrella}/contract.yaml"):
            assert words in body
        await put_contract(h, out, contract(promise("C1", [a])), {"test_move.py": RED}, monkeypatch)
        uc.ensure_lock(h.engine, h.rt.index, h.rt.ports.git, out.umbrella, h.rt.paths.worktree(str(out.umbrella)))
        assert "Which tests a change needs" in uc.brief_section(h.engine, a) and "pytest" in uc.brief_section(h.engine, a)
        await h.rt.stop()

    asyncio.run(main())


def test_an_estimate_of_the_contract_for_a_given_ticket_is_the_first_row(tmp_path, monkeypatch):
    async def main():
        h, (a, b) = await ready(tmp_path, 2)
        out = await autonomous.start(ctx_of(h), req([a, b]))
        text = contract(promise("C1", [a]) + promise("C2", [b], "tests/test_list.py"), "", f"estimates:\n  - {{ticket: {a}, usd: 11, why: it rewrites the store}}\n")
        await put_contract(h, out, text, {"test_move.py": RED, "test_list.py": RED}, monkeypatch)
        await uc.on_pass(h.rt, out.umbrella, out.branch)
        money.pass_(h.rt, out.umbrella)
        est = money.estimates_of(h.engine, out.umbrella)
        assert est[a][0] == {**est[a][0], "usd": 11, "why": "it rewrites the store"} and est[b][0]["usd"] == 5
        await h.rt.stop()

    asyncio.run(main())


# -- the whole way, with the fake agent -----------------------------------------------------------------------


@pytest.mark.parametrize("green", [False, True])
def test_a_goal_without_tickets_gives_a_contract_then_linked_tickets_with_estimates_and_the_work_starts(tmp_path, monkeypatch, green):
    async def main():
        h = make(tmp_path, stack=False)
        from test_autonomous_umbrella import profile

        profile(h, command=f"{sys.executable} -m pytest -p no:cacheprovider -q")
        await h.rt.pause()
        await h.rt.start()
        await h.rt.sync_now()
        out = await autonomous.start(ctx_of(h), req())
        text = contract(
            promise("C1", []), "new_tickets:\n" + row("T1", extra="    estimate_usd: 8\n    why: touches the store and the UI\n"),
        )
        h.agents._rules.insert(0, {"match": {"role": "coder", "ticket": str(out.contract_ticket)}, "text": "Done.", "edits": [  # noqa: SLF001
            {"path": uc.contract_path(out.umbrella), "content": text},
            {"path": "tests/test_move.py", "content": GREEN if green else RED},
        ]})
        await h.rt.resume()
        await h.run_to_idle()
        rec = h.record(out.contract_ticket)
        tests = next(s for s in rec.steps if s.check_kind == "test")
        if green:  # a `new` promise that is already green goes back to the Coder like a failed check
            assert tests.status == "failed" and "C1 is new but its check is already green" in (tests.summary or "")
            assert marker_issues(h, out.umbrella) == []
            await h.rt.stop()
            return
        assert tests.status == "succeeded" and "Contract:" not in (tests.summary or "").replace("Contract: C1", "")
        # the contract ticket is merged into the shared branch: its branch goes into the umbrella branch
        clone = Clone(h)
        git(clone.dir, "fetch", "origin")
        git(clone.dir, "checkout", "-q", "-B", out.branch, f"origin/{out.branch}")
        git(clone.dir, "merge", "-q", "--no-edit", f"origin/mifal/issue-{out.contract_ticket}")
        git(clone.dir, "push", "-q", "origin", out.branch)
        monkeypatch.setattr(integration, "merged_into_branch", lambda index, ticket, branch: ticket == out.contract_ticket)
        assert await integration.advance(h.rt, out.umbrella) == "subs"
        [issue] = marker_issues(h, out.umbrella)
        assert issue.number in {s.number for s in h.gh.list_sub_issues(out.umbrella)}
        await integration.advance(h.rt, out.umbrella)  # the next pass: the estimate and the start message
        assert money.estimates_of(h.engine, out.umbrella)[issue.number][0]["usd"] == 8
        [note] = money.read(h.engine, out.umbrella)["notes"]  # the fake runs of the contract ticket cost a few cents
        assert note["text"].startswith("1 ticket, about $8") and note["text"].endswith(", limit $150, 1 promise")
        await h.run_to_idle()
        assert h.rt.index.latest_for_issue(issue.number).started_at  # the work starts
        await h.rt.stop()

    asyncio.run(main())


def test_a_failure_between_saving_a_number_and_linking_it_is_mended_at_the_next_pass(tmp_path, monkeypatch):
    from mifal.runtime.ports import GitHubError

    async def main():
        h, _ = await ready(tmp_path)
        out = await autonomous.start(ctx_of(h), req())
        text = contract(promise("C1", []), "new_tickets:\n" + row("T1", promises="[C1]"))
        wt = await put_contract(h, out, text, {"test_move.py": RED}, monkeypatch)
        assert uc.ensure_lock(h.engine, h.rt.index, h.rt.ports.git, out.umbrella, wt)
        real = h.gh.add_sub_issue
        calls: list[int] = []

        def flaky(parent: int, child: int):
            if not calls:
                calls.append(child)
                raise GitHubError("down")
            return real(parent, child)

        monkeypatch.setattr(h.gh, "add_sub_issue", flaky)
        assert not await ut.open_missing(h.rt, out.umbrella)
        assert "opened_done" not in uc.read(h.engine, out.umbrella) and "blocked" not in uc.read(h.engine, out.umbrella)
        assert await ut.open_missing(h.rt, out.umbrella)
        [issue] = marker_issues(h, out.umbrella)
        assert issue.number in {s.number for s in h.gh.list_sub_issues(out.umbrella)}
        await h.rt.stop()

    asyncio.run(main())


def test_a_merged_contract_ticket_with_no_contract_file_says_so_once(tmp_path, monkeypatch):
    async def main():
        h, _ = await ready(tmp_path)
        out = await autonomous.start(ctx_of(h), req())
        monkeypatch.setattr(integration, "merged_into_branch", lambda index, ticket, branch: ticket == out.contract_ticket)
        await uc.on_pass(h.rt, out.umbrella, out.branch)
        await uc.on_pass(h.rt, out.umbrella, out.branch)
        assert "has no" in uc.read(h.engine, out.umbrella)["blocked"]
        assert len([e for e in autonomous.read_log(h.rt, out.umbrella) if "could not be opened" in e.text]) == 1
        await h.rt.stop()

    asyncio.run(main())


def test_the_contract_ticket_text_names_the_two_rules_about_checks():
    body = autonomous._contract_body("a goal", [5], 9)  # noqa: SLF001
    assert "tests:" in body and "go test ./..." in body and "no command" in body
    assert "`file::test name`" in body and "same check" in body


def test_a_locked_contract_with_a_check_nobody_can_run_still_opens_its_tickets(tmp_path, monkeypatch):
    """#1563: the two new errors are for the contract ticket only (`check_checks`); `open_missing` must not stop on them."""
    async def main():
        h, _ = await ready(tmp_path)
        out = await autonomous.start(ctx_of(h), req())
        new = "new_tickets:\n" + row("T1", promises="[C1, C2]")
        text = contract(promise("C1", []) + promise("C2", [], "tests/test_move.py"), new)  # the same check twice
        await put_contract(h, out, text, {"test_move.py": RED}, monkeypatch)
        await uc.on_pass(h.rt, out.umbrella, out.branch)
        assert uc.read(h.engine, out.umbrella).get("opened_done") is True
        await h.rt.stop()

    asyncio.run(main())
