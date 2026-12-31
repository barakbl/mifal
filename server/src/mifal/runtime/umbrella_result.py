"""The result of an autonomous umbrella's gate and the owner's three routes (docs/autonomous-umbrella.md, "The result", #1532).

`result` reads what the gate stored (`umbrella_gate`, row `umbrella_gate:<n>`), the contract, the log, the set-aside tickets and
the money. The owner then does one of:

- `fix`: chosen rows and own words become fix tickets, and the gate goes on (a chosen change of the contract brings the old
  promise back first). No rows and no words: check again.
- `drop`: an open promise and its test are removed (`dropped: true` in the contract file, a `contract` row in the log).
- `approve`: possible when no promise is open except those for a person. It is stored first; mifal sets today's merge mark on the
  final PR once a finished review run holds the approved head (`on_merging`), and the normal merge line does the rest.

Each route takes the key of `integration.advance`, so a pass in flight can't overwrite the phase (`busy`)."""

from __future__ import annotations

import ast
import asyncio
import contextlib
import logging
from collections.abc import Iterator
from typing import Any

from sqlmodel import Session

from .. import merge_manager, merge_store
from ..db import IssueRow
from ..schemas.umbrella_contract import ContractRequest
from . import (
    integration,
    lane_stats,
    lane_units,
    lane_waits,
    never_ask,
    umbrella_contract,
    umbrella_gate,
    umbrella_money,
    umbrella_progress,
    umbrella_remarks,
)
from .states import is_active

log = logging.getLogger("mifal.runtime")

YOURS = "yours to decide"
GIVEN_BACK = "approve:review"  # the row that says why Approve was not carried out


class GateError(Exception):
    """A refusal with its HTTP status and reason, in the one-line `error: ... next: ...` form."""

    def __init__(self, status: int, reason: str, detail: str) -> None:
        super().__init__(detail)
        self.status, self.reason, self.detail = status, reason, detail


def _refuse(status: int, reason: str, what: str, nxt: str) -> GateError:
    return GateError(status, reason, f"error: {what}. next: {nxt}")


class _NoContract:
    promises: list[Any] = []


def _require(rt: Any, number: int) -> dict[str, Any]:
    st = integration.state(rt.engine, number)
    if st.get("mode") != integration.INTEGRATED or st.get("autonomous") is not True:
        raise _refuse(404, "not_autonomous", f"#{number} is not an autonomous umbrella", "give the number of one")
    return st


def _require_turn(rt: Any, number: int) -> dict[str, Any]:
    st = _require(rt, number)
    if st.get("phase") != "your_turn":
        raise _refuse(409, "not_your_turn", "it is not your turn yet", "wait for the Inbox message")
    return st


@contextlib.contextmanager
def _exclusive(rt: Any, number: int) -> Iterator[None]:
    key = (id(rt.engine), number)
    if key in integration._RUNNING:  # noqa: SLF001
        raise _refuse(409, "busy", "mifal is working on this umbrella just now", "try again in a moment")
    integration._RUNNING.add(key)  # noqa: SLF001
    try:
        yield
    finally:
        integration._RUNNING.discard(key)  # noqa: SLF001


# ------------------------------------------------------------------ the result


def promise_states(rt: Any, number: int, end: dict[str, Any]) -> dict[str, Any]:
    """What is known of every promise at the commit the gate ended on: only a stored result of exactly that commit makes a promise
    `met`; a promise without one (a conflict round, the limit before any check, a result that is gone) is `unchecked`, and one that
    was red before the umbrella began is listed apart (`red_at_start`)."""
    contract = umbrella_contract.contract_of(umbrella_contract.read(rt.engine, number))
    if contract is None:
        return {"total": 0, "met": 0, "open": 0, "person": 0, "unchecked": [], "red_at_start": 0}
    results = umbrella_contract.results_of(rt.engine, number, str(end.get("commit") or "")) or {}
    opened = {p["promises"][0] for p in end.get("problems", []) if p.get("kind") == "promise" and p.get("promises")}
    red_start = {k.removeprefix("promise:") for k in end.get("base_red", []) if k.startswith("promise:")}
    met, unchecked, person = 0, [], 0
    for p in contract.promises:
        if p.check.startswith("person:"):
            person += 1
        elif p.id in opened or p.id in red_start:
            continue
        elif (r := results.get(p.id)) is not None and r.state == "met":
            met += 1
        else:
            unchecked.append(p.id)
    return {"total": len(contract.promises), "met": met, "open": len(opened), "person": person, "unchecked": unchecked,
            "red_at_start": len(red_start & {p.id for p in contract.promises})}


def summary_of(rt: Any, number: int, end: dict[str, Any]) -> str:
    c = promise_states(rt, number, end)
    if not c["total"]:
        return "no promises were checked"
    text = f"{c['met']} of {c['total']} promise{'s' if c['total'] != 1 else ''} met, {c['open']} open, {c['person']} for you"
    if c["unchecked"]:
        text += f", {len(c['unchecked'])} not checked"
    if c["red_at_start"]:
        text += f", {c['red_at_start']} red at the start"
    return text


def _open_promises(end: dict[str, Any]) -> list[dict[str, Any]]:
    return [p for p in end.get("problems", []) if p.get("kind") == "promise"]


def _tickets(rt: Any, number: int, branch: str) -> list[dict[str, Any]]:
    lvl = umbrella_money.level(rt.engine, number)
    est = umbrella_money.estimates_of(rt.engine, number)
    aside = never_ask.set_aside_of(rt.engine, number)
    out: list[dict[str, Any]] = []
    steps = lane_units.held_steps(umbrella_contract.read(rt.engine, number))
    for n in integration.sub_numbers(rt.engine, number):
        with Session(rt.engine) as s:
            row = s.get(IssueRow, n)
        state = ("merged" if integration.merged_into_branch(rt.index, n, branch) else "set_aside" if n in aside
                 else "closed" if row is not None and row.state == "closed" else "open")
        merged = state == "merged"
        what, seq = umbrella_progress.doing(rt, n, merged or state != "open")
        if n in steps and state == "open":
            what = "in_lane"  # #1582: the lane's ticket builds it
        out.append({"number": n, "title": row.title if row is not None else "", "state": state, "doing": what, "run_seq": seq,
                    "estimate_usd": umbrella_money.estimate_total(est.get(n, [])), "spent_usd": lvl.costs.get(n, 0.0)})
    return out


def _decided(rt: Any, number: int) -> list[dict[str, Any]]:
    from .. import autonomous  # late: it imports the runtime

    out = []
    for i, e in enumerate(autonomous.read_log(rt, number)):
        if e.kind != "decided" or e.text.startswith("Opened #"):
            continue
        out.append({"id": f"decision:{e.id or i}", "ticket": e.ticket, "text": e.text, "yours": YOURS in e.text.lower()})
    return sorted(out, key=lambda d: not d["yours"])  # "yours to decide" first


def blocked_text(rt: Any, number: int, st: dict[str, Any], end: dict[str, Any]) -> str:
    """Why Approve is not possible now, or ''."""
    if st.get("phase") != "your_turn":
        return "it is not your turn"
    n = len(_open_promises(end))
    if n:
        return f"{n} promise{' is' if n == 1 else 's are'} open"
    if unchecked := promise_states(rt, number, end)["unchecked"]:
        return f"{len(unchecked)} promise{' was' if len(unchecked) == 1 else 's were'} not checked"
    if not st.get("pr"):
        return "there is no final PR"
    if not merge_manager.enabled(rt.project):
        return "the merge manager is off"
    if umbrella_money.level(rt.engine, number).name == "all" and not _reviewed(rt, number, int(st["pr"])):
        return "the limit is reached and the final PR has no finished review: raise the limit"
    return ""


def result(rt: Any, number: int) -> dict[str, Any]:
    """What the owner reads (`GET .../umbrella/<n>/result`)."""
    st = _require(rt, number)
    gate = umbrella_gate.read(rt.engine, number)
    end = gate.get("end") if isinstance(gate.get("end"), dict) else {}
    data = umbrella_contract.read(rt.engine, number)
    contract = umbrella_contract.contract_of(data)
    fixes = data.get("fix_tickets") if isinstance(data.get("fix_tickets"), dict) else {}
    branch = str(st.get("branch") or integration.branch_name(number))
    lvl = umbrella_money.level(rt.engine, number)
    texts = {p.id: p.text for p in contract.promises} if contract is not None else {}
    not_met = [
        {"id": p["key"], "text": texts.get(p["promises"][0], p["title"]), "state": p["state"], "why": p["detail"],
         "tried": sorted(int(t) for t, pids in fixes.items() if p["promises"][0] in pids)}
        for p in _open_promises(end) if p.get("promises")
    ]
    person = [
        {"id": p.id, "text": p.text, "check": p.check.removeprefix("person:").strip()}
        for p in (contract.promises if contract is not None else []) if p.check.startswith("person:")
    ]
    dropped = {p["id"] for p in (data.get("lock") or {}).get("contract", {}).get("promises", []) if p.get("dropped")}
    changes = [
        {"id": f"change:{r.id}", "promise": r.promise, "old_text": r.old_text, "new_text": r.new_text, "why": r.why,
         "dropped": r.promise in dropped}
        for r in umbrella_contract.requests_of(rt.engine, number, "accepted") if r.written and not r.restored
    ]
    why = blocked_text(rt, number, st, end)
    tickets = _tickets(rt, number, branch)
    remarks, nice, review_seq = umbrella_remarks.read(rt, number, st.get("pr")) if st.get("phase") == "your_turn" else ([], 0, None)
    return {
        "phase": str(st.get("phase") or ""), "now": umbrella_progress.now_text(rt, number, st, gate, branch),
        "on_hold": umbrella_progress.on_hold_text(rt.engine, number, str(st.get("phase") or "")) is not None,
        "promises": umbrella_progress.promises(rt, number, st, gate, branch),
        "expected_usd": umbrella_progress.expected(rt, number, tickets, lvl.costs.get(number, 0.0)),
        **umbrella_progress.stamps(rt, number), "ended_at": end.get("at"), "failure": str(st.get("failure") or "")[-600:],
        "pr": st.get("pr"), "pr_url": st.get("pr_url"),
        "reason": end.get("reason"), "summary": end.get("summary") or "",
        "round": int(gate.get("round") or 0), "commit": end.get("commit"), "can_approve": not why, "approve_blocked": why,
        "spent_usd": lvl.spent, "limit_usd": lvl.limit, "not_met": not_met, "person": person,
        "problems": [{"id": p["key"], "kind": p["kind"], "title": p["title"], "detail": p["detail"], "state": p.get("state", "not_met")}
                     for p in end.get("problems", []) if p.get("kind") != "promise"],
        "contract_changes": changes, "decided": _decided(rt, number),
        "set_aside": [{"ticket": t, "reason": str(v.get("reason") or "")} for t, v in sorted(never_ask.set_aside_of(rt.engine, number).items())],
        "not_built": [{"ticket": t, "reason": f"Waits for lane #{lane}, which was not built"} for t, lane in lane_waits.not_built(rt.engine, rt.index, number)],
        "base_red": list(end.get("base_red") or []), "tickets": tickets,
        "remarks": remarks, "remarks_nice": nice, "review_seq": review_seq,
        "last_check": umbrella_remarks.last_check(rt, number, gate, st.get("pr")) if remarks else None,
        "lanes": lane_stats.of(rt, number),
    }


# ------------------------------------------------------------------ fix


async def fix(rt: Any, number: int, rows: list[str], words: str) -> None:
    """Chosen rows and own words become fix tickets, and the gate goes on. Nothing is chosen and nothing said: check again."""
    with _exclusive(rt, number):
        st = _require_turn(rt, number)
        gate = umbrella_gate.read(rt.engine, number)
        end = gate.get("end") or {}
        words = words.strip()
        fresh = {"round": 0, "best": None, "flat": 0, "cflat": 0}
        seen = {"problems": end.get("problems", []), "commit": str(end.get("commit") or ""), "base_red": end.get("base_red", [])}
        if rows or words:
            if umbrella_money.level(rt.engine, number).name == "all":
                raise _refuse(409, "limit_reached", "the limit is reached, so nothing new starts", "raise the limit first")
            by_key = {p["key"]: p for p in end.get("problems", [])}
            decisions = {d["id"]: d for d in _decided(rt, number)}
            requests = {f"change:{r.id}": r for r in umbrella_contract.requests_of(rt.engine, number, "accepted")}
            aside = never_ask.set_aside_of(rt.engine, number)
            texts = {p.id: p for p in (umbrella_contract.contract_of(umbrella_contract.read(rt.engine, number)) or _NoContract).promises}
            remarks = {r["id"]: r for r in umbrella_remarks.read(rt, number, st.get("pr"))[0]}
            for row in rows:
                if row.startswith("person:") and row.removeprefix("person:") in texts and texts[row.removeprefix("person:")].check.startswith("person:"):
                    continue
                if row.startswith("aside:") and row.removeprefix("aside:").isdigit() and int(row.removeprefix("aside:")) in aside:
                    continue
                if row.startswith("decision:") and row in decisions and not decisions[row]["yours"]:
                    raise _refuse(409, "nothing_to_decide", "mifal already did this on its own, so there is nothing to decide",
                                  "write what should be different in your own words")
                if row.startswith("remark:") and row in remarks:
                    continue
                if row not in by_key and row not in decisions and row not in requests:
                    raise _refuse(409, "unknown_row", f"there is no row {row}", "choose rows from the result")
            items: list[dict[str, Any]] = []
            retry: dict[int, int] = {}
            chosen = [remarks[r] for r in dict.fromkeys(rows) if r in remarks]
            restores: list[ContractRequest] = []
            for row in rows:
                if row in remarks:
                    continue
                if row.startswith("aside:"):
                    retry[int(row.removeprefix("aside:"))] = int(aside[int(row.removeprefix("aside:"))].get("seq", 0))
                elif row.startswith("person:"):
                    pid = row.removeprefix("person:")
                    items.append(umbrella_gate._problem(  # noqa: SLF001
                        f"promise:{pid}", "promise", f"{pid} is not right: {texts[pid].text}",
                        f"The owner looked at it and it is not right: {texts[pid].text} (check: {texts[pid].check.removeprefix('person:').strip()})",
                        promises=[pid]))
                elif row in requests:
                    r = requests[row]
                    restores.append(r)
                    items.append(by_key.get(f"promise:{r.promise}") or umbrella_gate._problem(  # noqa: SLF001
                        f"promise:{r.promise}", "promise", f"{r.promise} is back as it was: {r.old_text}",
                        f"The change of the promise was taken back: it must be true as: {r.old_text}", promises=[r.promise]))
                elif row in decisions:
                    items.append(umbrella_gate._problem(row, "decision", f"Decide: {decisions[row]['text'][:100]}", decisions[row]["text"]))  # noqa: SLF001
                else:
                    items.append(by_key[row])
            await _restore(rt, number, st, restores)  # all in one commit: a refused push leaves none of them half done (#1571)
            groups = await umbrella_gate.make_groups(
                rt, number, items, [], limit=umbrella_gate.MAX_TICKETS - (1 if words else 0) - (1 if chosen else 0))
            if chosen:
                groups.append(umbrella_remarks.group_of(chosen, len(groups)))
            if words:
                groups.append({"i": len(groups), "title": f"Gate: {words[:100]}", "body": words, "keys": [], "promises": []})
            umbrella_gate.save_plan(rt, number, groups, retry, 0, fresh, seen)  # a fresh budget of rounds, in the same write
            phase = "fixing"
        else:
            phase = "checks" if st.get("pr") else "subs"  # no final PR yet (the limit came first): the work goes on in front of it
            umbrella_gate.update(rt.engine, number, lambda d: (d.update(fresh), d.pop("current", None), d.pop("approved", None)))
        integration._set_phase(rt, number, st, phase)  # noqa: SLF001


async def _restore(rt: Any, number: int, st: dict[str, Any], chosen: list[ContractRequest]) -> None:
    """The old text of the promises and their old tests come back (one commit for all); each request stays as it was, marked
    `restored`."""
    from .. import autonomous  # late: it imports the runtime

    todo = [r for r in chosen if not r.restored]
    if not todo:
        return
    branch = str(st.get("branch") or integration.branch_name(number))
    await integration.refresh_worktree(rt, number, branch)
    worktree = rt.paths.worktree(str(number))
    text = umbrella_contract._disk(worktree, umbrella_contract.contract_path(number))  # noqa: SLF001
    if text is None:
        raise _refuse(409, "unknown_row", "the contract file is not in the worktree", "try again in a moment")
    files: dict[str, str | None] = {}
    for r in todo:
        try:
            text = umbrella_contract.replace_text(text, r.promise, r.old_text)
        except umbrella_contract.ContractError as exc:
            raise _refuse(409, "unknown_row", f"the old promise could not be put back ({exc.errors[0]})", "write the words of the old promise in your own words") from exc
        files.update(r.old_files)
    ids = {r.id for r in todo}

    def mark(d: dict[str, Any]) -> None:
        for q in d.get("requests", []):
            if q["id"] in ids:
                q["restored"] = True

    message = f"Contract of #{number}: " + "; ".join(f"{r.promise} as it was before #{r.ticket}" for r in todo)
    await umbrella_contract.commit_contract(rt, number, branch, text, files, message, mark)
    for r in todo:  # the push is done: a log row that cannot be written must not fail the action
        with contextlib.suppress(LookupError):
            autonomous.log_event(rt, number, "contract", f"Change of {r.promise} taken back by the owner: the old text is {r.old_text!r}", ticket=r.ticket)


# ------------------------------------------------------------------ drop


def drop_in_text(yaml_text: str, promise_id: str) -> str:
    """The contract text with `dropped: true` added to one promise (the rest stays). Raises `ContractError`."""
    before = umbrella_contract.parse(yaml_text)
    promise = next((p for p in before.promises if p.id == promise_id), None)
    if promise is None:
        raise umbrella_contract.ContractError([f"{promise_id} is not a promise of the contract"])
    lines = yaml_text.splitlines(keepends=True)
    i = promise.line - 1
    first = lines[i]
    indent = len(first) - len(first.lstrip())
    pad = indent + 2 if first.lstrip().startswith("- ") else indent
    nl = "\r\n" if first.endswith("\r\n") else "\n"
    if not first.endswith("\n"):
        lines[i] = first + nl
    lines.insert(i + 1, " " * pad + "dropped: true" + nl)
    out = "".join(lines)
    after = umbrella_contract.parse(out)
    if [p.id for p in after.promises if p.dropped] != [p.id for p in before.promises if p.dropped] + [promise_id]:
        raise umbrella_contract.ContractError([f"{promise_id}: the file would change more than that promise"])
    return out


def cut_test(source: str, name: str) -> str | None:
    """`source` without the test function `name` (`test_x` or `Class::test_x`), or None when it is not found."""
    tree = ast.parse(source)
    scope: list[ast.stmt] = tree.body
    parts = name.split("::")
    node: ast.stmt | None = None
    for part in parts:
        node = next((n for n in scope if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.name == part), None)
        if node is None:
            return None
        scope = node.body if isinstance(node, ast.ClassDef) else []
    assert node is not None
    start = min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])]) - 1
    lines = source.splitlines(keepends=True)
    end = node.end_lineno or node.lineno
    while end < len(lines) and not lines[end].strip():
        end += 1
    return "".join(lines[:start] + lines[end:])


async def drop(rt: Any, number: int, promise_id: str) -> None:
    """An open promise and its test are removed: `dropped: true` in the contract file, the test file deleted (or its function cut
    out when another promise shares the file), one commit, a new lock, a row in the log."""
    from .. import autonomous  # late: it imports the runtime

    with _exclusive(rt, number):
        st = _require_turn(rt, number)
        gate = umbrella_gate.read(rt.engine, number)
        end = gate.get("end") or {}
        if f"promise:{promise_id}" not in {p["key"] for p in _open_promises(end)}:
            raise _refuse(409, "not_open", f"{promise_id} is not an open promise", "choose one that is listed as not met")
        branch = str(st.get("branch") or integration.branch_name(number))
        await integration.refresh_worktree(rt, number, branch)
        worktree = rt.paths.worktree(str(number))
        text = umbrella_contract._disk(worktree, umbrella_contract.contract_path(number))  # noqa: SLF001
        if text is None:
            raise _refuse(409, "busy", "the contract file is not in the worktree yet", "try again in a moment")
        try:
            new_text = drop_in_text(text, promise_id)
        except umbrella_contract.ContractError as exc:
            raise _refuse(409, "not_open", f"the promise cannot be dropped ({exc.errors[0]})", "check the contract file") from exc
        contract = umbrella_contract.parse(new_text)
        promise = next(p for p in contract.promises if p.id == promise_id)
        path, name = umbrella_contract.split_check(promise.check)
        others = [q for q in contract.promises if not q.dropped and q.id != promise_id and not q.check.startswith("person:")]
        sharing = [q for q in others if umbrella_contract.split_check(q.check)[0] == path]
        files: dict[str, str | None] = {}
        if not sharing:
            files[path] = None
        else:
            body = umbrella_contract._disk(worktree, path)  # noqa: SLF001
            cut = None
            if name and path.endswith(".py") and body is not None and all(umbrella_contract.split_check(q.check)[1] for q in sharing):
                try:
                    cut = cut_test(body, name)
                except SyntaxError:
                    cut = None
            if cut is None:
                raise _refuse(409, "test_shared", f"the test of {promise_id} is shared with {', '.join(q.id for q in sharing)}",
                              "edit the test file by hand, or drop the others first")
            files[path] = cut
        sha = await umbrella_contract.commit_contract(rt, number, branch, new_text, files, f"Contract of #{number}: {promise_id} dropped by the owner")
        with contextlib.suppress(LookupError):  # the push is done: a log row that cannot be written must not fail the action
            autonomous.log_event(rt, number, "contract", f"{promise_id} dropped by the owner: {promise.text!r}. Its test {promise.check} was removed")
        left = [p for p in end.get("problems", []) if p["key"] != f"promise:{promise_id}"]
        old = umbrella_contract.results_of(rt.engine, number, str(end.get("commit")))
        if old is not None:
            umbrella_contract.store_results(rt.engine, number, sha, {k: v for k, v in old.items() if k != promise_id})

        def go(d: dict[str, Any]) -> None:
            d["end"]["problems"], d["end"]["commit"] = left, sha
            d.pop("approved", None)

        umbrella_gate.update(rt.engine, number, go)
        data = umbrella_gate.read(rt.engine, number)["end"]
        data["summary"] = summary_of(rt, number, data)
        umbrella_gate.update(rt.engine, number, lambda d: d.__setitem__("end", data))
        rt.bus.board()


# ------------------------------------------------------------------ approve


async def approve(rt: Any, number: int) -> None:
    """Store the approval; the merge mark follows in `on_merging`."""
    with _exclusive(rt, number):
        st = _require_turn(rt, number)
        gate = umbrella_gate.read(rt.engine, number)
        end = gate.get("end") or {}
        if _open_promises(end):
            raise _refuse(409, "open_promises", "a promise is still open", "drop it or fix it first")
        if unchecked := promise_states(rt, number, end)["unchecked"]:
            raise _refuse(409, "open_promises", f"{', '.join(unchecked)} {'was' if len(unchecked) == 1 else 'were'} not checked", "choose Fix to check again")
        if not st.get("pr"):
            raise _refuse(409, "no_pr", "the final PR does not exist yet", "choose Fix to check again")
        if not merge_manager.enabled(rt.project):
            raise _refuse(409, "merge_off", "the merge manager is off", "turn it on in Settings")
        if umbrella_money.level(rt.engine, number).name == "all" and not _reviewed(rt, number, int(st["pr"])):
            raise _refuse(409, "limit_reached", "the limit is reached and the final PR has no finished review", "raise the limit first")
        branch = str(st.get("branch") or integration.branch_name(number))
        try:
            await asyncio.to_thread(rt.ports.git.fetch, branch)
            head = await asyncio.to_thread(rt.ports.git.rev_parse, f"origin/{branch}")
        except Exception as exc:  # noqa: BLE001 - mapped to a refusal the owner can read
            raise _refuse(409, "busy", f"the shared branch could not be read ({exc})", "try again in a moment") from exc
        if head != end.get("commit"):
            umbrella_gate.update(rt.engine, number, lambda d: (d.update(round=0, best=None, flat=0, cflat=0), d.pop("current", None)))
            integration._set_phase(rt, number, st, "checks")  # noqa: SLF001
            raise _refuse(409, "branch_moved", "the shared branch changed after the result", "wait for the new result")

        def go(d: dict[str, Any]) -> None:
            d["approved"] = {"sha": head, "at": umbrella_gate.now_iso()}
            d["end"]["problems"] = [p for p in d["end"].get("problems", []) if p.get("key") != GIVEN_BACK]

        umbrella_gate.update(rt.engine, number, go)
        integration._set_phase(rt, number, st, "merging")  # noqa: SLF001


def _reviewed(rt: Any, number: int, pr: int) -> bool:
    """A `review` run of the final PR ended well."""
    return any(r.kind == "review" and r.pr is not None and r.pr.number == pr and r.status == "succeeded"
               for r in rt.index.list(ticket=str(number), limit=50))


def _give_back(rt: Any, number: int, st: dict[str, Any], why: str) -> str:
    """The approval cannot go on (the reviewers did not finish): back to the owner with the reason, as a row of the result."""
    from .. import autonomous  # late: it imports the runtime

    def go(d: dict[str, Any]) -> None:
        d.pop("approved", None)
        end = d.setdefault("end", {})
        end["problems"] = [p for p in end.get("problems", []) if p.get("key") != GIVEN_BACK] + [
            umbrella_gate._problem(GIVEN_BACK, "review", "The approval was not carried out", why, state="not_checked")]  # noqa: SLF001

    umbrella_gate.update(rt.engine, number, go)
    with contextlib.suppress(LookupError):
        autonomous.log_event(rt, number, "gate", f"Approve was not carried out: {why}")
    return integration._set_phase(rt, number, st, "your_turn")  # noqa: SLF001


async def on_merging(rt: Any, number: int, st: dict[str, Any], pr: Any) -> str | None:
    """Phase `merging` of an autonomous umbrella (the owner approved): when a review run holds the approved head, set today's
    merge mark on the final PR, and the normal merge line does the rest. Returns a phase to go to, else None."""
    gate = umbrella_gate.read(rt.engine, number)
    approved = gate.get("approved")
    if not isinstance(approved, dict):
        return None
    if rt.merge_stage_active(number):  # the stage pushes a rebased head before it moves the mark: look again when it is done
        return None
    mark = merge_store.review_marks(rt.engine).get(number)
    on_head = mark is not None and mark["pr"] == pr.number and mark["sha"] == pr.head_sha
    if pr.head_sha != approved.get("sha"):
        if not on_head:  # the branch moved after the approval (not by the merge line): look again
            umbrella_gate.update(rt.engine, number, lambda d: (d.pop("approved", None), d.update(round=0, best=None, flat=0, cflat=0)))
            return integration._set_phase(rt, number, st, "checks")  # noqa: SLF001
        umbrella_gate.update(rt.engine, number, lambda d: d["approved"].__setitem__("sha", pr.head_sha))  # the merge line rebased it and moved the mark
        return None
    if on_head:
        return None
    workflow = integration._workflow_of(rt, number)  # noqa: SLF001
    if workflow is None:  # nothing can review: the owner's approval is the mark
        merge_store.write_mark(rt.engine, number, pr.number, 0, pr.head_sha)
        return None
    run = merge_manager.latest_run(rt.engine, number, workflow)
    if run is None or run.pr_number != pr.number or (not is_active(run.status) and run.status != "succeeded"):
        if umbrella_money.level(rt.engine, number).name == "all":  # the limit: a new review run would only wait in the queue
            return _give_back(rt, number, st, "the limit is reached and the reviewers of the final PR did not finish")
        if not approved.get("reviews"):  # no finished review run holds the final PR: start the reviewers once
            umbrella_gate.update(rt.engine, number, lambda d: d["approved"].__setitem__("reviews", True))
            await integration._start_reviews(rt, number, st, str(st.get("branch") or integration.branch_name(number)))  # noqa: SLF001
            return None
        if run is not None and run.pr_number == pr.number:  # the reviewers ran once more and did not finish either
            return _give_back(rt, number, st, f"the review run of the final PR ended {run.status} twice")
        return None
    if is_active(run.status):
        return None
    try:
        await asyncio.to_thread(merge_manager.mark_reviewed, rt.engine, rt.ports.github, number, workflow, True)
    except (merge_manager.NothingToReview, merge_manager.MergeUnavailable) as exc:
        log.info("umbrella %s: the approval could not be marked yet: %s", number, exc)
    return None
