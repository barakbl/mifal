"""The money of an autonomous umbrella: estimates and the limit (docs/autonomous-umbrella.md, #1529).

State is one JSON row in `settings`, `umbrella_money:<n>`, apart from `umbrella_mode:<n>` (which `integration` saves whole from
a dict that may be stale): the raised limit, the estimates (append-only rows per ticket), the notes for the owner, the marked
fix tickets and what was already logged. Every write is one synchronous read-change-save.

- Spent = the real `cost_usd` of every run of the umbrella and of its tickets.
- 80%: one message. 85%: no new *work* ticket starts (the gate and its fix tickets go on). 100%: nothing new starts and the
  umbrella goes to the owner. Only the owner raises the limit (`POST /umbrella/{n}/limit`), and it is a row in the log.
- A gate holds only runs that have not started: a run in flight and a merge finish, so the spend can pass the limit a little."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy import func
from sqlmodel import Session, col, select

from .. import challenger_cost
from ..db import RunRow, SettingRow
from . import integration, lane_units, lane_waits, umbrella_contract
from .runindex import now_iso
from .states import is_active

log = logging.getLogger("mifal.runtime")

KEY = "umbrella_money:"
FALLBACK_USD = 5.0  # no typical cost yet (fewer than 10 finished tickets in the last 30 days)
OVERRUN_MIN_USD = 0.5
WARN, HOLD_WORK, HOLD_ALL = 0.80, 0.85, 1.0


def _usd(v: float) -> str:
    return f"${round(v, 2):g}"


# ------------------------------------------------------------------ the stored row


def read(engine: Any, umbrella: int) -> dict[str, Any]:
    with Session(engine) as s:
        row = s.get(SettingRow, f"{KEY}{umbrella}")
    try:
        data = json.loads(row.value_json) if row is not None else {}
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def update(engine: Any, umbrella: int, fn: Callable[[dict[str, Any]], Any]) -> Any:
    """Read, change and save in one go. `fn` is synchronous."""
    with Session(engine) as s:
        row = s.get(SettingRow, f"{KEY}{umbrella}")
        try:
            data = json.loads(row.value_json) if row is not None else {}
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        out = fn(data)
        s.merge(SettingRow(key=f"{KEY}{umbrella}", value_json=json.dumps(data)))
        s.commit()
    return out


def umbrellas_with_notes(engine: Any) -> list[int]:
    with Session(engine) as s:
        rows = s.exec(select(SettingRow).where(col(SettingRow.key).startswith(KEY))).all()
    out: list[int] = []
    for row in rows:
        try:
            if json.loads(row.value_json).get("notes"):
                out.append(int(row.key[len(KEY):]))
        except (ValueError, AttributeError):
            continue
    return sorted(out)


def mark_fix_ticket(engine: Any, umbrella: int, ticket: int) -> None:
    """The gate (#1532) calls this for a ticket it opens to fix what failed: at 85% such a ticket still starts."""
    def go(d: dict[str, Any]) -> None:
        fix = d.setdefault("fix", [])
        if ticket not in fix:
            fix.append(ticket)

    update(engine, umbrella, go)


# ------------------------------------------------------------------ what was spent


@dataclass
class Level:
    spent: float
    limit: float | None
    costs: dict[int, float] = field(default_factory=dict)  # ticket -> spent, the umbrella and its tickets

    @property
    def ratio(self) -> float:
        return self.spent / self.limit if self.limit else 0.0

    @property
    def name(self) -> str:
        """`ok`, `warn` (80%), `work` (85%: no new work ticket) or `all` (100%: nothing new)."""
        if not self.limit:
            return "ok"
        r = self.ratio
        return "all" if r >= HOLD_ALL else "work" if r >= HOLD_WORK else "warn" if r >= WARN else "ok"


def limit_of(engine: Any, umbrella: int) -> float | None:
    """The limit in force: the raised one, else the one the umbrella started with."""
    raised = read(engine, umbrella).get("limit")
    if isinstance(raised, (int, float)) and raised > 0:
        return float(raised)
    start = integration.state(engine, umbrella).get("limit_usd")
    return float(start) if isinstance(start, (int, float)) and start > 0 else None


def costs_of(engine: Any, umbrella: int) -> dict[int, float]:
    """The real cost of every run of the umbrella and of its tickets, per ticket (one query)."""
    numbers = [umbrella, *integration.sub_numbers(engine, umbrella)]
    with Session(engine) as s:
        rows = s.exec(select(RunRow.ticket, func.sum(RunRow.cost_usd)).where(col(RunRow.ticket).in_([str(n) for n in numbers])).group_by(RunRow.ticket)).all()
    return {int(t): float(c or 0.0) for t, c in rows}


def level(engine: Any, umbrella: int) -> Level:
    costs = costs_of(engine, umbrella)
    return Level(spent=sum(costs.values()), limit=limit_of(engine, umbrella), costs=costs)


def is_autonomous(engine: Any, umbrella: int) -> bool:
    st = integration.state(engine, umbrella)
    return st.get("mode") == integration.INTEGRATED and st.get("autonomous") is True


# ------------------------------------------------------------------ estimates


def estimates_of(engine: Any, umbrella: int) -> dict[int, list[dict[str, Any]]]:
    raw = read(engine, umbrella).get("estimates")
    return {int(k): list(v) for k, v in raw.items() if isinstance(v, list)} if isinstance(raw, dict) else {}


def estimate_total(rows: list[dict[str, Any]]) -> float:
    return sum(float(r.get("usd") or 0.0) for r in rows)


def typical(engine: Any) -> tuple[float, str]:
    """The typical cost of a finished ticket in this repo (the median), else $5, with where it comes from."""
    est = challenger_cost.ticket_estimate(engine, datetime.now(timezone.utc))
    if est is not None:
        return float(est["median"]), f"the typical cost of a finished ticket here (median of {est['n']})"
    return FALLBACK_USD, "no typical cost yet, so a default"


def _lane_estimate(engine: Any, contract: Any, steps: list[str | int]) -> tuple[float, str]:
    """#1582: a lane costs what its steps cost: each step's own number (a row's `estimate_usd`, the contract's `estimates` row),
    else the typical cost. The reason names each step."""
    rows = {r.key: r for r in contract.new_tickets}
    given = {e.ticket: e for e in contract.estimates}
    usual: tuple[float, str] | None = None
    total, parts = 0.0, []
    for step in steps:
        row = rows.get(step) if isinstance(step, str) else None
        usd = row.estimate_usd if row is not None and row.estimate_usd else None
        if usd is None and isinstance(step, int) and step in given:
            usd = given[step].usd
        if usd is None:
            usual = usual or typical(engine)
            usd = usual[0]
        total += usd
        parts.append(f"{step if isinstance(step, str) else f'#{step}'} {_usd(usd)}")
    return total, f"{len(steps)} step{'s' if len(steps) != 1 else ''}: " + ", ".join(parts)


def first_estimate(
    engine: Any, contract: Any, opened: dict[str, int], ticket: int, title: str, lanes: dict[str, list[str | int]] | None = None,
) -> tuple[float, str]:
    """The contract's number with its reason, else the typical cost. A lane's ticket (`lanes` is the saved steps) costs the sum."""
    if contract is not None:
        for ln in contract.lanes if lanes else []:
            if opened.get(ln.key) == ticket and lanes.get(ln.key):  # type: ignore[union-attr]
                return _lane_estimate(engine, contract, lanes[ln.key])  # type: ignore[index]
        for e in contract.estimates:
            if e.ticket == ticket:
                return e.usd, e.why
        for nt in contract.new_tickets:
            if nt.estimate_usd and opened.get(nt.key) == ticket:
                return nt.estimate_usd, nt.why
    usd, why = typical(engine)
    return usd, f"{why}: {title}" if title else why


def _add_estimate(rt: Any, umbrella: int, ticket: int, usd: float, why: str) -> bool:
    """Log first, then store: a crash between the two repeats a log row but never loses an estimate. False when there is no
    run to log to yet (nothing is stored; the next pass tries again)."""
    from .. import autonomous  # late: it imports the runtime

    try:
        autonomous.log_event(rt, umbrella, "estimate", f"+{_usd(usd)}, {why}", ticket=ticket, usd=usd)
    except LookupError:
        return False
    row = {"usd": usd, "why": why, "at": now_iso()}
    update(rt.engine, umbrella, lambda d: d.setdefault("estimates", {}).setdefault(str(ticket), []).append(row))
    return True


def _title_of(rt: Any, ticket: int) -> str:
    from ..db import IssueRow

    with Session(rt.engine) as s:
        row = s.get(IssueRow, ticket)
    return row.title if row is not None else ""


def _add_note(engine: Any, umbrella: int, note_id: str, text: str) -> None:
    def go(d: dict[str, Any]) -> None:
        notes = d.setdefault("notes", [])
        if not any(n.get("id") == note_id for n in notes):
            notes.append({"id": note_id, "text": text})

    update(engine, umbrella, go)


def pass_(rt: Any, umbrella: int) -> None:
    """Called at every pass of an autonomous umbrella: the estimates, the overruns, the 80% note and the start message."""
    from .. import autonomous  # late: it imports the runtime

    engine = rt.engine
    st = integration.state(engine, umbrella)
    if st.get("autonomous") is not True:
        return
    contract_ticket = st.get("contract_ticket")
    cdata = umbrella_contract.read(engine, umbrella)
    contract = umbrella_contract.contract_of(cdata)
    lvl = level(engine, umbrella)
    limit = lvl.limit
    if limit and lvl.ratio >= WARN:
        note_id = f"p80:{limit:g}"
        if not any(n.get("id") == note_id for n in read(engine, umbrella).get("notes", [])):
            text = f"{_usd(lvl.spent)} of {_usd(limit)} spent (80% of the limit). At 85% no new work ticket starts"
            try:
                autonomous.log_event(rt, umbrella, "limit", text, usd=lvl.spent)
            except LookupError:
                return
            _add_note(engine, umbrella, note_id, text)
    if contract is None:
        return  # no contract yet: no estimate to read, and no ticket that is not the first
    opened = cdata.get("opened") if isinstance(cdata.get("opened"), dict) else {}
    lanes = cdata.get("lanes") if isinstance(cdata.get("lanes"), dict) else None
    held = lane_units.held_steps(cdata)  # #1582: a step has no run; its lane's ticket carries its estimate
    est = estimates_of(engine, umbrella)
    work = [n for n in integration.sub_numbers(engine, umbrella) if n != contract_ticket and n not in held]
    for n in work:
        if n not in est:
            usd, why = first_estimate(engine, contract, opened, n, _title_of(rt, n), lanes)
            if not _add_estimate(rt, umbrella, n, usd, why):
                return
            est[n] = [{"usd": usd}]
            continue
        latest = rt.index.latest_for_issue(n)
        over = lvl.costs.get(n, 0.0) - estimate_total(est[n])
        if over > OVERRUN_MIN_USD and (latest is None or not is_active(latest.status)):
            spent = lvl.costs.get(n, 0.0)
            if _add_estimate(rt, umbrella, n, round(over, 2), f"cost more than expected: {_usd(spent)} spent against {_usd(estimate_total(est[n]))}"):
                est[n].append({"usd": round(over, 2)})
    if cdata.get("opened_done") and not any(n.get("id") == "start" for n in read(engine, umbrella).get("notes", [])):
        total = lvl.spent + sum(estimate_total(est.get(n, [])) for n in work)
        n_lanes = sum(1 for ln in contract.lanes if opened.get(ln.key) in work)
        n_tickets = len(work) - n_lanes
        what = (f"{n_lanes} lane{'s' if n_lanes != 1 else ''}" + (f" and {n_tickets} ticket{'s' if n_tickets != 1 else ''}" if n_tickets else "")
                if n_lanes else f"{len(work)} ticket{'s' if len(work) != 1 else ''}")
        text = f"{what}, about {_usd(total)}, limit {_usd(limit or 0)}, {len(contract.promises)} promise{'s' if len(contract.promises) != 1 else ''}"
        try:
            autonomous.log_event(rt, umbrella, "start", text, usd=total)
        except LookupError:
            return
        _add_note(engine, umbrella, "start", text)


# ------------------------------------------------------------------ what is left, and why

def left(rt: Any, umbrella: int, branch: str) -> str:
    """What the tickets of the umbrella do now (#1532): `done` (each is merged into the branch, set aside or closed), `held`
    (what is left has not started, and waits only for the limit) or `busy` (a run or a merge is going, or a ticket can start)."""
    from ..db import IssueRow
    from . import never_ask

    lvl = level(rt.engine, umbrella)
    fix = {int(x) for x in read(rt.engine, umbrella).get("fix", []) if isinstance(x, int)}
    contract_ticket = integration.state(rt.engine, umbrella).get("contract_ticket")
    steps = lane_units.held_steps(umbrella_contract.read(rt.engine, umbrella))  # #1582: a step has no run of its own
    held = False
    cut_off = lane_waits.stranded(rt.engine, rt.index, umbrella)  # #1584: they wait for a lane that was set aside
    for n in integration.sub_numbers(rt.engine, umbrella):
        if n in steps or n in cut_off:
            continue
        with Session(rt.engine) as s:
            row = s.get(IssueRow, n)
        if row is not None and row.state == "closed":
            continue
        if integration.merged_into_branch(rt.index, n, branch) or never_ask.is_set_aside(rt.engine, n):
            continue
        if lane_waits.clash_is_waiting(rt.engine, rt.index, umbrella, n):
            continue  # #1584: paused for a lane that is not merged yet; that lane is counted itself
        if rt.merge_stage_active(n):
            return "busy"
        latest = rt.index.latest_for_issue(n)
        if latest is not None and latest.status != "queued" and is_active(latest.status):
            return "busy"
        if lvl.name == "all" and latest is not None and latest.status == "queued" and not latest.started_at:
            held = True  # #1571: a second try that the limit holds waits for the money, though the first try cost some
            continue
        started = lvl.costs.get(n, 0.0) > 0 or (latest is not None and bool(latest.started_at))
        if started or lvl.name not in ("work", "all") or (lvl.name == "work" and (n == contract_ticket or n in fix)):
            return "busy"
        held = True
    return "held" if held else "done"


def stalled(rt: Any, umbrella: int, branch: str) -> bool:
    """What is left only waits for the money: the gate checks what there is (#1532)."""
    return left(rt, umbrella, branch) == "held"


# ------------------------------------------------------------------ the gate in the scheduler


class Gate:
    """Held runs for one pass of the scheduler (`Runtime._candidates`): the level of each umbrella is read once per pass, and
    only for an umbrella that has a candidate."""

    def __init__(self, rt: Any, rows: dict[int, Any]) -> None:
        self.rt, self.rows = rt, rows
        self._levels: dict[int, tuple[Level, set[int], int | None] | None] = {}
        #: per umbrella, once per pass (#1582): the steps of its lanes, and whether the contract ticket merged but nothing is decided yet
        self._lanes: dict[int, tuple[set[int], bool]] = {}

    def _umbrella(self, ticket: int) -> int | None:
        row = self.rows.get(ticket)
        if row is not None and row.parent is not None:
            return row.parent
        if row is not None and row.umbrella:
            return ticket
        return integration.parent_of(self.rt.engine, ticket) if row is not None else None  # #1563: the saved ticket numbers

    def _level(self, umbrella: int) -> tuple[Level, set[int], int | None] | None:
        if umbrella not in self._levels:
            engine = self.rt.engine
            if not is_autonomous(engine, umbrella):
                self._levels[umbrella] = None
            else:
                lvl = level(engine, umbrella)
                fix = {int(x) for x in read(engine, umbrella).get("fix", []) if isinstance(x, int)}
                ct = integration.state(engine, umbrella).get("contract_ticket")
                self._levels[umbrella] = (lvl, fix, ct if isinstance(ct, int) else None)
        return self._levels[umbrella]

    def _steps(self, umbrella: int, contract_ticket: int | None) -> tuple[set[int], bool]:
        """The steps of the lanes, and True in the gap after the contract ticket merged and before the contract is locked: any
        ticket may be a step then, so none starts."""
        if umbrella not in self._lanes:
            engine = self.rt.engine
            if lane_units.umbrella_over(engine, umbrella):  # nothing waits for a lane any more: a left-over step may start
                self._lanes[umbrella] = (set(), False)
                return self._lanes[umbrella]
            data = umbrella_contract.read(engine, umbrella)
            gap = False
            if isinstance(contract_ticket, int) and not data.get("lock") and not data.get("blocked") and not data.get("opened_done"):
                branch = str(integration.state(engine, umbrella).get("branch") or integration.branch_name(umbrella))
                gap = integration.merged_into_branch(self.rt.index, contract_ticket, branch)
            self._lanes[umbrella] = (lane_units.held_steps(data), gap)
        return self._lanes[umbrella]

    def holds(self, record: Any) -> bool:
        """True when this queued run must not start now because of the umbrella's limit, or because its ticket is a step of a lane."""
        if record.kind == "verify" or record.status != "queued" or record.started_at or not record.ticket.isdigit():
            return False
        ticket = int(record.ticket)
        umbrella = self._umbrella(ticket)
        got = self._level(umbrella) if umbrella is not None else None
        if got is None:
            return False
        lvl, fix, contract_ticket = got
        if record.kind == "issue" and umbrella is not None and ticket != umbrella and ticket != contract_ticket:
            steps, gap = self._steps(umbrella, contract_ticket)
            if ticket in steps or gap:  # #1582: no limit row: it is not the money that holds it
                return True
        if lvl.name == "all":
            held = True
        elif lvl.name == "work":
            held = (
                record.kind == "issue" and ticket != umbrella and ticket != contract_ticket and ticket not in fix
                and lvl.costs.get(ticket, 0.0) <= 0
            )
        else:
            held = False
        if held:
            self._log(umbrella, ticket, lvl)  # type: ignore[arg-type]
        return held

    def _log(self, umbrella: int, ticket: int, lvl: Level) -> None:
        """One `limit` row per ticket and limit value."""
        from .. import autonomous  # late: it imports the runtime

        mark = f"{ticket}@{lvl.limit:g}@{lvl.name}"
        if mark in read(self.rt.engine, umbrella).get("held", []):
            return
        pct = round(lvl.ratio * 100)
        what = "nothing new starts" if lvl.name == "all" else "no new work ticket starts"
        try:
            autonomous.log_event(self.rt, umbrella, "limit", f"#{ticket} waits: {_usd(lvl.spent)} of {_usd(lvl.limit or 0)} spent ({pct}%), {what}", ticket=ticket, usd=lvl.spent)
        except LookupError:
            return
        update(self.rt.engine, umbrella, lambda d: d.setdefault("held", []).append(mark))


# ------------------------------------------------------------------ the owner raises the limit


def raise_limit(rt: Any, umbrella: int, new: float) -> tuple[float, float]:
    """Store the higher limit and log it. Returns (old, new). The caller checked that it is higher."""
    from .. import autonomous  # late: it imports the runtime

    old = limit_of(rt.engine, umbrella) or 0.0
    autonomous.log_event(rt, umbrella, "limit", f"Limit raised from {_usd(old)} to {_usd(new)}", usd=new)
    update(rt.engine, umbrella, lambda d: d.__setitem__("limit", float(new)))
    return old, float(new)
