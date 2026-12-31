"""Lanes of an autonomous umbrella as tickets (docs/autonomous-umbrella.md, #1582).

A lane is one ticket: its steps are new rows of `new_tickets:` (no ticket of their own) and tickets the umbrella already has
(they never run: the lane's ticket builds them, and they close when it merges). This module is the pure part, the lookups of
which ticket is a step of which lane, and the settled question. The opening of the tickets is `umbrella_tickets`.

The state is one key of the `umbrella_contract:<n>` row: `lanes: {"L1": ["T1", 72]}`, the steps really taken, saved once
before the first ticket is opened. Which lane ticket was opened is in the `opened` map next to the keys of the other rows."""

from __future__ import annotations

from typing import Any, NamedTuple

from ..schemas.umbrella_contract import NewTicket, UmbrellaContract


#: the second line of the body of a lane's ticket: the brief reads such a ticket whole, and the board knows it
LANE_MARK = "<!-- mifal:lane -->"


def part_mark(n: int) -> str:
    """#1583: the line before the heading of step `n` in a lane's ticket; the Coder's loop reads the steps by it."""
    return f"<!-- mifal:lane-part {n} -->"


class Step(NamedTuple):
    lane: str  # the lane's key
    ticket: int | None  # the lane's ticket, None while it is not opened (or the steps are not decided yet)
    n: int  # the place in the lane, from 1; 0 when the steps are not decided yet
    of: int  # how many steps the lane has; 0 when not decided yet


def _dedupe(items: list[Any]) -> list[Any]:
    out: list[Any] = []
    for x in items:
        if x not in out:
            out.append(x)
    return out


def lane_units(contract: UmbrellaContract, taken: dict[str, list[str | int]] | None = None) -> list[NewTicket]:
    """The tickets to open: the rows outside the lanes, and one row for each lane that has a step taken. `taken` is the saved
    `lanes` (lane key -> its steps); None means every step is taken. A blocker that is a step becomes the key of its lane, and
    the key of a lane that has no step taken becomes the numbers of its steps. A lane row has an empty `text` (the opener
    writes it). With no lanes the rows are returned as they are."""
    if not contract.lanes:
        return list(contract.new_tickets)
    rows = {r.key: r for r in contract.new_tickets}
    mine: dict[str, list[str | int]] = {}
    for ln in contract.lanes:
        steps = list(ln.steps) if taken is None else [s for s in (taken.get(ln.key) or []) if s in ln.steps]
        mine[ln.key] = steps
    owner = {s: k for k, steps in mine.items() if steps for s in steps}
    lane_of = {ln.key: ln for ln in contract.lanes}

    def target(b: str | int) -> list[str | int]:
        if b in owner:
            return [owner[b]]
        if isinstance(b, str) and b in lane_of and not mine[b]:
            return [s for s in lane_of[b].steps if s not in owner]  # a lane with no step taken: its steps (they go on by themselves)
        return [b]

    def blockers(raw: list[str | int], own: str | None) -> list[str | int]:
        out: list[str | int] = []
        for b in raw:
            out += target(b)
        return [b for b in _dedupe(out) if b != own]

    units: list[NewTicket] = []
    in_lane = {s for steps in mine.values() for s in steps}
    for r in contract.new_tickets:
        if r.key in in_lane:
            continue
        units.append(r.model_copy(update={"blocked_by": blockers(list(r.blocked_by), r.key)}))
    for ln in contract.lanes:
        steps = mine[ln.key]
        if not steps:
            continue
        raw: list[str | int] = list(ln.blocked_by)
        promises: list[str] = []
        for s in steps:
            row = rows.get(s) if isinstance(s, str) else None
            if row is not None:
                raw += [b for b in row.blocked_by if b not in steps]
                promises += row.promises
            elif isinstance(s, int):
                promises += [p.id for p in contract.promises if s in p.tickets]
        units.append(NewTicket(key=ln.key, title=ln.title, text="", blocked_by=blockers(raw, ln.key), promises=_dedupe(promises), line=ln.line))
    return units


def cycles(contract: UmbrellaContract) -> list[NewTicket]:
    """The lane rows (of `lane_units`, every step taken) that wait for themselves through the other rows: a lane whose step waits
    for a ticket that waits for another step of the same lane would never start. Empty without lanes."""
    from .umbrella_contract import _reach  # late: it imports this module

    if not contract.lanes:
        return []
    units = lane_units(contract)
    edges = {u.key: {b for b in u.blocked_by if isinstance(b, str)} for u in units}
    keys = {ln.key for ln in contract.lanes}
    return [u for u in units if u.key in keys and u.key in _reach(edges, u.key)]


# ------------------------------------------------------------------ the saved steps


def _numeric(steps: Any) -> list[int]:
    return [s for s in steps if isinstance(s, int) and not isinstance(s, bool)] if isinstance(steps, list) else []


def steps_of(data: dict[str, Any]) -> dict[int, Step]:
    """The tickets of the umbrella that are steps of a lane, by the row of its contract state. While the steps are not decided
    (`lanes` not saved, the opening not finished) every numeric step of the locked contract counts, so nothing starts in the
    gap. After the opening (`opened_done`) without `lanes` there are none."""
    opened = data.get("opened") if isinstance(data.get("opened"), dict) else {}
    saved = data.get("lanes")
    out: dict[int, Step] = {}
    if isinstance(saved, dict):
        for key, steps in saved.items():
            if not isinstance(steps, list):
                continue
            n = opened.get(key)
            for i, s in enumerate(steps, 1):
                if isinstance(s, int) and not isinstance(s, bool):
                    out[s] = Step(str(key), n if isinstance(n, int) else None, i, len(steps))
        return out
    if data.get("opened_done"):
        return out
    lock = data.get("lock")
    contract = lock.get("contract") if isinstance(lock, dict) else None
    lanes = contract.get("lanes") if isinstance(contract, dict) else None
    for ln in lanes if isinstance(lanes, list) else []:
        if isinstance(ln, dict):
            for s in _numeric(ln.get("steps")):
                out[s] = Step(str(ln.get("key")), None, 0, 0)
    return out


def held_steps(data: dict[str, Any]) -> set[int]:
    """The tickets that never start by themselves: the steps of a lane."""
    return set(steps_of(data))


def umbrella_over(engine: Any, umbrella: int) -> bool:
    """The umbrella is done or closed: a left-over step may start by itself then (nothing is waiting for the lane any more)."""
    from ..db import IssueRow
    from sqlmodel import Session

    from . import integration

    if integration.state(engine, umbrella).get("phase") == "done":
        return True
    with Session(engine) as s:
        row = s.get(IssueRow, umbrella)
    return row is not None and row.state == "closed"


def step_in(engine: Any, ticket: int) -> Step | None:
    """The lane `ticket` is a step of, else None. None too when the umbrella is closed or done: a left-over ticket may start."""
    from ..db import IssueRow
    from sqlmodel import Session

    from . import umbrella_contract

    umbrella = umbrella_contract.umbrella_for(engine, ticket)
    if umbrella is None or umbrella_over(engine, umbrella):
        return None
    with Session(engine) as s:
        mine = s.get(IssueRow, ticket)
    if mine is not None and mine.state == "closed":
        return None
    return steps_of(umbrella_contract.read(engine, umbrella)).get(ticket)


def refusal(ticket: int, step: Step) -> str:
    if step.ticket is None:
        return f"#{ticket} is a step of lane {step.lane}, which builds it. It does not run by itself."
    return f"#{ticket} is step {step.n} of lane #{step.ticket}, which builds it. It does not run by itself."


def lane_settled(engine: Any, index: Any, umbrella: int, ticket: int) -> bool:
    """`ticket` is a step whose lane is merged into the shared branch: what waits for it goes on. A lane that was set aside does not
    count (#1584): what waits for it stays on hold, because its base is missing."""
    from . import integration, umbrella_contract

    step = steps_of(umbrella_contract.read(engine, umbrella)).get(ticket)
    if step is None or step.ticket is None:
        return False
    branch = str(integration.state(engine, umbrella).get("branch") or integration.branch_name(umbrella))
    return integration.merged_into_branch(index, step.ticket, branch)
