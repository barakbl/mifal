"""What the page of an autonomous umbrella says besides the result: the one line, the promises, the expected cost and the
state of each ticket (docs/autonomous-umbrella.md, "The page", #1535). Reading only: nothing here writes or starts anything."""

from __future__ import annotations

from typing import Any

from . import integration, never_ask, umbrella_contract, umbrella_gate, umbrella_money
from .states import is_active


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def doing(rt: Any, ticket: int, merged: bool) -> tuple[str, int | None]:
    """What a ticket is doing now (`running`, `merging`, `waiting` or '') and the run its row links to."""
    latest = rt.index.latest_for_issue(ticket)
    seq = latest.seq if latest is not None else None
    if merged:
        return "", seq
    if latest is not None and is_active(latest.status):
        return "running", seq
    if rt.merge_stage_active(ticket) or (latest is not None and latest.status == "succeeded"):
        return "merging", seq
    return "waiting", seq


def fix_tickets_running(rt: Any, number: int, branch: str) -> int:
    fixes = umbrella_contract.read(rt.engine, number).get("fix_tickets")
    if not isinstance(fixes, dict):
        return 0
    return sum(1 for t in fixes if not integration.merged_into_branch(rt.index, int(t), branch))


def now_text(rt: Any, number: int, st: dict[str, Any], gate: dict[str, Any], branch: str) -> str:
    """The one line: the phase and what is happening."""
    phase = str(st.get("phase") or "subs")
    rnd = int(gate.get("round") or 0)
    level = umbrella_money.level(rt.engine, number).name
    if phase == "stuck":
        return "Stopped: " + (str(st.get("failure") or "").strip().splitlines() or ["it cannot go on"])[-1][:200]
    if phase == "your_turn":
        return "Your turn: the result is below"
    if phase == "merging":
        return "Approved: the final PR is in the merge line"
    if phase in ("closing", "done"):
        return "Merged" if phase == "done" else "Merged: closing the umbrella"
    if level == "all":
        return "The limit is reached: nothing new starts"
    if phase == "fixing":
        n = fix_tickets_running(rt, number, branch)
        return f"Gate, round {rnd}: {_plural(n, 'fix ticket is', 'fix tickets are')} running" if n else f"Gate, round {rnd}: opening fix tickets"
    if phase in ("pr", "checks"):
        cur = gate.get("current") if isinstance(gate.get("current"), dict) else {}
        if any(p.get("kind") == "conflict" for p in cur.get("problems", [])):
            return f"Gate, round {rnd}: fixing a conflict with the base branch"
        return f"Gate, round {rnd or 1}: checking everything" if phase == "checks" else "Opening the final PR"
    contract = st.get("contract_ticket")
    subs = integration.sub_numbers(rt.engine, number)
    if contract and umbrella_contract.contract_of(umbrella_contract.read(rt.engine, number)) is None:
        return "Contract: writing what must be true at the end"
    running = sum(1 for n in subs if doing(rt, n, integration.merged_into_branch(rt.index, n, branch))[0] == "running")
    waiting = sum(1 for n in subs if not integration.merged_into_branch(rt.index, n, branch) and n not in never_ask.set_aside_of(rt.engine, number))
    return f"Work: {running} running, {waiting} not merged yet" + (" (the limit is near: no new work starts)" if level == "work" else "")


def promises(rt: Any, number: int, st: dict[str, Any], gate: dict[str, Any], branch: str) -> dict[str, Any] | None:
    """`{total, met, built, person, unchecked, checked_at}`, or None before the contract is locked. At the owner's turn and later
    it is what the end of the gate measured; before that, the last stored results (the start check, or the newest round)."""
    from . import umbrella_result

    data = umbrella_contract.read(rt.engine, number)
    contract = umbrella_contract.contract_of(data)
    if contract is None:
        return None
    live = [p for p in contract.promises if not p.dropped]
    end = gate.get("end") if isinstance(gate.get("end"), dict) else {}
    if st.get("phase") in ("your_turn", "merging", "closing", "done", "stuck") and end:
        c = umbrella_result.promise_states(rt, number, end)
        met_ids = {p.id for p in live if (r := (umbrella_contract.results_of(rt.engine, number, str(end.get("commit") or "")) or {}).get(p.id)) is not None and r.state == "met"}
        checked = f"round {int(gate.get('round') or 0)}"
        met, person, unchecked = c["met"], c["person"], len(c["unchecked"])
    else:
        cur = gate.get("current") if isinstance(gate.get("current"), dict) else {}
        results = (umbrella_contract.results_of(rt.engine, number, str(cur.get("commit") or "")) if cur.get("commit") else None)
        checked = f"round {int(cur.get('round') or 0)}" if results is not None else "the start"
        if results is None:
            allr = gate.get("results") if isinstance(gate.get("results"), dict) else {}
            if allr:
                results = umbrella_contract.results_of(rt.engine, number, list(allr)[-1])
        results = results or {}
        met_ids = {p.id for p in live if (r := results.get(p.id)) is not None and r.state == "met"}
        met = len(met_ids)
        person = sum(1 for p in live if p.check.startswith("person:"))
        unchecked = sum(1 for p in live if not p.check.startswith("person:") and p.id not in results)
    merged = {n for n in integration.sub_numbers(rt.engine, number) if integration.merged_into_branch(rt.index, n, branch)}
    built = sum(
        1 for p in live
        if p.id not in met_ids and not p.check.startswith("person:") and p.tickets and all(int(t) in merged for t in p.tickets)
    )
    return {"total": len(live), "met": met, "built": built, "person": person, "unchecked": unchecked, "checked_at": checked}


def card_counts(engine: Any, number: int, st: dict[str, Any]) -> tuple[int, int] | None:
    """`(met, total)` for the board card, from stored results only (one read, no git): the end of the gate when it has ended,
    else the newest stored results. None before the contract is locked."""
    contract = umbrella_contract.contract_of(umbrella_contract.read(engine, number))
    if contract is None:
        return None
    live = [p for p in contract.promises if not p.dropped]
    gate = umbrella_gate.read(engine, number)
    end = gate.get("end") if isinstance(gate.get("end"), dict) else {}
    cur = gate.get("current") if isinstance(gate.get("current"), dict) else {}
    commit = str(end.get("commit") or "") if st.get("phase") in ("your_turn", "merging", "closing", "done", "stuck") and end else str(cur.get("commit") or "")
    results = umbrella_contract.results_of(engine, number, commit) if commit else None
    if results is None:
        allr = gate.get("results") if isinstance(gate.get("results"), dict) else {}
        results = umbrella_contract.results_of(engine, number, list(allr)[-1]) if allr else {}
    results = results or {}
    return sum(1 for p in live if (r := results.get(p.id)) is not None and r.state == "met"), len(live)


def expected(rt: Any, number: int, tickets: list[dict[str, Any]], spent_own: float) -> float | None:
    """The umbrella's own cost, the real cost of ended tickets and the larger of estimate and cost for the others. None while no
    ticket has an estimate."""
    if not any(t["estimate_usd"] for t in tickets):
        return None
    total = spent_own
    for t in tickets:
        done = t["state"] in ("merged", "closed", "set_aside")
        total += t["spent_usd"] if done else max(t["estimate_usd"], t["spent_usd"])
    return round(total, 2)


def stamps(rt: Any, number: int) -> dict[str, Any]:
    """`started_at` (the first `start` row of the log)."""
    from .. import autonomous

    start = next((e.at for e in autonomous.read_log(rt, number) if e.kind == "start"), None)
    return {"started_at": start}


def reviewed_for_limit(rt: Any, number: int, pr: int) -> bool:
    from . import umbrella_result

    return umbrella_result._reviewed(rt, number, pr)  # noqa: SLF001


__all__ = ["doing", "expected", "now_text", "promises", "stamps", "umbrella_gate"]
