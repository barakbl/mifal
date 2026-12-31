"""The numbers for each lane of an autonomous umbrella (#1585, docs/autonomous-umbrella.md, "Lanes").

Read-only: counted from the runs and the verdicts mifal already saved. For each lane that has a ticket: its steps, time, cost
and Coder rounds; how many findings its own review had; and how many findings the final review had in files of the lane (the
last number is what the lane's own review missed). No table, no extra review."""

from __future__ import annotations

import hashlib
from typing import Any

from sqlmodel import Session

from ..db import IssueRow
from . import umbrella_contract, umbrella_gate, umbrella_money
from .where_to_look import covers

#: severity words that count as blocking; every other finding is a smaller one
_BLOCKING = "blocking"


def _counts(found: list[tuple[str, str, bool]]) -> dict[str, int]:
    """(summary, file, blocking) -> blocking and smaller, once for each (summary, file) over all rounds; blocking when any is."""
    seen: dict[str, bool] = {}
    for summary, file, blocking in found:
        key = hashlib.sha1(f"{summary}|{file}".encode()).hexdigest()
        seen[key] = seen.get(key, False) or blocking
    blocking = sum(1 for b in seen.values() if b)
    return {"blocking": blocking, "smaller": len(seen) - blocking}


def _findings(rt: Any, ticket: int, seq: int) -> tuple[bool, list[tuple[str, str, bool]]]:
    """(a reviewer's verdict was read, the findings of the reviewer steps of run `seq`)."""
    try:
        record = rt.index.load(str(ticket), seq)
    except (FileNotFoundError, ValueError):
        return False, []
    reviewers = {s.id for s in record.steps if s.role == "reviewer"}
    read = False
    out: list[tuple[str, str, bool]] = []
    for step, f in umbrella_gate.review_findings(rt, ticket, seq):
        if step.id not in reviewers:
            continue
        read = True
        out.append((str(f.get("summary") or "").strip(), str(f.get("file") or "").strip().removeprefix("./"), f.get("severity") == _BLOCKING))
    if not read:  # a verdict with no finding is a review too
        read = any((rt.paths.step_dir(str(ticket), seq, sid) / "verdict.json").exists() for sid in reviewers)
    return read, out


def _own(rt: Any, ticket: int) -> tuple[dict[str, Any], int | None]:
    """Time, Coder rounds and the review findings of a lane's ticket, over all its runs; and the latest run."""
    seqs = rt.paths.list_seqs(str(ticket))
    duration, rounds = 0, 0
    reviewed, found = False, []
    for seq in seqs:
        try:
            record = rt.index.load(str(ticket), seq)
        except (FileNotFoundError, ValueError):
            continue
        duration += int(record.duration_ms or 0)
        rounds += sum(1 for s in record.steps if s.role == "coder" and s.status != "skipped")
        read, rows = _findings(rt, ticket, seq)
        reviewed, found = reviewed or read, found + rows
    return {"duration_ms": duration, "coder_rounds": rounds, "review": _counts(found) if reviewed else None}, (max(seqs) if seqs else None)


def _final(rt: Any, number: int, pr: Any) -> list[tuple[str, str, bool]] | None:
    """The findings of the finished `review` runs of the umbrella ticket for the final PR; None when none finished."""
    if not pr:
        return None
    out: list[tuple[str, str, bool]] | None = None
    for r in rt.index.list(ticket=str(number), limit=50):
        if r.kind != "review" or r.status != "succeeded" or r.pr is None or r.pr.number != int(pr):
            continue
        read, rows = _findings(rt, number, r.seq)
        if read:
            out = (out or []) + rows
    return out


def of(rt: Any, number: int) -> list[dict[str, Any]]:
    """One row for each lane of the locked contract that has a ticket, in the contract's order. [] without lanes."""
    data = umbrella_contract.read(rt.engine, number)
    contract = umbrella_contract.contract_of(data)
    if contract is None or not contract.lanes:
        return []
    opened = data.get("opened") if isinstance(data.get("opened"), dict) else {}
    costs = umbrella_money.level(rt.engine, number).costs
    from . import integration  # late: the same module graph as the other readers

    st = integration.state(rt.engine, number)
    final = _final(rt, number, st.get("pr"))
    out: list[dict[str, Any]] = []
    for lane in contract.lanes:
        ticket = opened.get(lane.key)
        if not isinstance(ticket, int):
            continue
        own, seq = _own(rt, ticket)
        with Session(rt.engine) as s:
            row = s.get(IssueRow, ticket)
        mine = None if final is None else _counts([f for f in final if f[1] and covers(lane.owns, f[1])])
        out.append({"key": lane.key, "number": ticket, "title": row.title if row is not None and row.title else lane.title,
                    "run_seq": seq, "steps": len(lane.steps), "duration_ms": own["duration_ms"], "cost_usd": float(costs.get(ticket, 0.0)),
                    "coder_rounds": own["coder_rounds"], "review": own["review"], "final": mine})
    return out
