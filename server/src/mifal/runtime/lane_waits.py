"""Lanes of an autonomous umbrella that touch each other's files, and lanes that fail (docs/autonomous-umbrella.md, #1584).

Lanes run side by side because the contract says they own different files. After each step's commit in a lane, `after_step`
compares the changed files with the lists of the other lanes. A file of a lane that is not merged yet makes this lane pause
(a `StackHold` of kind `lane`: the run ends `waiting`, `runtime/stack.py` resumes it). When that lane has merged, the lane takes
the shared branch in and goes on with its next step (`umbrella_lanes.take_in`). Two lanes never wait for each other.

The state is one row in `settings`, `umbrella_lane_waits:<umbrella>`:
`{"waits": {"<ticket>": {"on": [ticket], "files": [path]}}, "unowned": ["<ticket>:<path>"], "noted": [key]}`. `after_step` reads,
decides and writes with no `await` in between, so two lanes cannot both pause for each other. The row survives a restart.

A lane that fails is set aside (`never_ask`). `stranded` names the tickets that wait for it, directly or through others (a GitHub
blocker, or a pause from a clash): they stay on hold, because their base is missing. Everything else goes on."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from sqlmodel import Session, col, select

from ..db import IssueRow, SettingRow
from ..schemas.stack import StackHold
from . import integration, lane_units, never_ask, umbrella_contract
from .runindex import now_iso
from .where_to_look import covers

KEY = "umbrella_lane_waits:"
MAX_FILES_SHOWN = 1


# ------------------------------------------------------------------ the stored row


def _empty() -> dict[str, Any]:
    return {"waits": {}, "unowned": [], "noted": []}


def read(engine: Any, umbrella: int) -> dict[str, Any]:
    with Session(engine) as s:
        row = s.get(SettingRow, f"{KEY}{umbrella}")
    try:
        data = json.loads(row.value_json) if row is not None else {}
    except ValueError:
        data = {}
    out = _empty()
    if isinstance(data, dict):
        waits = data.get("waits")
        out["waits"] = {
            str(k): {"on": [n for n in v.get("on", []) if isinstance(n, int)], "files": [f for f in v.get("files", []) if isinstance(f, str)]}
            for k, v in (waits.items() if isinstance(waits, dict) else []) if isinstance(v, dict)
        }
        for name in ("unowned", "noted"):
            got = data.get(name)
            out[name] = [x for x in got if isinstance(x, str)] if isinstance(got, list) else []
    return out


def _write(engine: Any, umbrella: int, data: dict[str, Any]) -> None:
    with Session(engine) as s:
        s.merge(SettingRow(key=f"{KEY}{umbrella}", value_json=json.dumps(data)))
        s.commit()


def all_waits(engine: Any) -> dict[int, dict[int, dict[str, Any]]]:
    """Every umbrella that has a pause: umbrella -> ticket -> entry."""
    with Session(engine) as s:
        rows = s.exec(select(SettingRow).where(col(SettingRow.key).startswith(KEY))).all()
    out: dict[int, dict[int, dict[str, Any]]] = {}
    for row in rows:
        try:
            umbrella = int(row.key[len(KEY):])
        except ValueError:
            continue
        waits = {int(t): e for t, e in read(engine, umbrella)["waits"].items() if t.isdigit()}
        if waits:
            out[umbrella] = waits
    return out


# ------------------------------------------------------------------ what the umbrella looks like now


class View:
    """The lanes of one umbrella as they are now: read once, asked many times. Only synchronous reads."""

    def __init__(self, engine: Any, index: Any, umbrella: int) -> None:
        self.engine, self.index, self.umbrella = engine, index, umbrella
        self.data = umbrella_contract.read(engine, umbrella)
        self.branch = str(integration.state(engine, umbrella).get("branch") or integration.branch_name(umbrella))
        opened = self.data.get("opened") if isinstance(self.data.get("opened"), dict) else {}
        saved = self.data.get("lanes") if isinstance(self.data.get("lanes"), dict) else {}
        #: the ticket of each lane (by its key), and the lane of each ticket
        self.ticket_of: dict[str, int] = {k: opened[k] for k in saved if isinstance(opened.get(k), int)}
        self.lane_of: dict[int, str] = {n: k for k, n in self.ticket_of.items()}
        #: a step (a ticket that has no run: its lane builds it) -> its lane's ticket
        self.step_lane: dict[int, int] = {s: st.ticket for s, st in lane_units.steps_of(self.data).items() if st.ticket is not None}
        self.aside = set(never_ask.set_aside_of(engine, umbrella))
        self.waits = read(engine, umbrella)["waits"]
        self._rows: dict[int, IssueRow | None] = {}

    @property
    def has_lanes(self) -> bool:
        return bool(self.ticket_of)

    def _row(self, n: int) -> IssueRow | None:
        if n not in self._rows:
            with Session(self.engine) as s:
                self._rows[n] = s.get(IssueRow, n)
        return self._rows[n]

    def merged(self, n: int) -> bool:
        return integration.merged_into_branch(self.index, n, self.branch)

    def closed(self, n: int) -> bool:
        row = self._row(n)
        return row is not None and row.state == "closed"

    def finished(self, n: int) -> bool:
        """What waits for `n` may go on: its change is in the shared branch, or the ticket is closed."""
        return self.merged(n) or self.closed(n)

    def failed(self, n: int) -> bool:
        return n in self.aside and not self.merged(n)

    def blockers(self, n: int) -> set[int]:
        """The open GitHub blockers of `n`; a step stands for its lane's ticket."""
        row = self._row(n)
        try:
            found = json.loads(row.blocked_by_json or "[]") if row is not None else []
        except (ValueError, TypeError):
            return set()
        out: set[int] = set()
        for b in found if isinstance(found, list) else []:
            if isinstance(b, dict) and b.get("state", "open") == "open" and isinstance(b.get("number"), int):
                out.add(self.step_lane.get(b["number"], b["number"]))
        out.discard(n)
        return out

    def waiting_for(self, n: int) -> set[int]:
        """What `n` waits for and that is not finished: its open blockers and the lanes it paused for."""
        entry = self.waits.get(str(n))
        on = set(entry["on"]) if entry else set()
        return {x for x in self.blockers(n) | on if x != n and not self.finished(x)}

    def reach(self, start: int) -> set[int]:
        """Everything `start` waits for, directly or through others."""
        seen: set[int] = set()
        todo = [start]
        while todo:
            for x in self.waiting_for(todo.pop()):
                if x not in seen:
                    seen.add(x)
                    todo.append(x)
        return seen

    def tickets(self) -> set[int]:
        """The tickets with a run of their own: the sub-tickets of the umbrella and the lanes, without the steps."""
        found = set(integration.sub_numbers(self.engine, self.umbrella)) | set(self.ticket_of.values())
        return found - set(self.step_lane)


def _lane_numbers(engine: Any, umbrella: int, ticket: int) -> bool:
    data = umbrella_contract.read(engine, umbrella)
    opened, saved = data.get("opened"), data.get("lanes")
    if not (isinstance(opened, dict) and isinstance(saved, dict)):
        return False
    return any(opened.get(k) == ticket for k in saved)


# ------------------------------------------------------------------ after a step's commit


@dataclass
class Verdict:
    hold: StackHold | None = None
    lines: list[str] = field(default_factory=list)  # for the log of the umbrella


def applies(engine: Any, ticket: int) -> bool:
    """`ticket` is the ticket of a lane of an autonomous umbrella: its steps are compared with the other lanes."""
    umbrella = umbrella_contract.umbrella_for(engine, ticket)
    return umbrella is not None and _lane_numbers(engine, umbrella, ticket)


def _reason(partners: list[int], files: dict[int, list[str]]) -> str:
    names = sorted({f for p in partners for f in files[p]})
    shown = ", ".join(names[:MAX_FILES_SHOWN]) + (f" and {len(names) - MAX_FILES_SHOWN} more" if len(names) > MAX_FILES_SHOWN else "")
    if len(partners) == 1:
        return f"Waits for lane #{partners[0]}: both change {shown}"
    return f"Waits for lanes {', '.join(f'#{p}' for p in partners)}: they change {shown}"


def after_step(engine: Any, index: Any, ticket: int, files: list[str]) -> Verdict:
    """Compare the files a lane's step changed with the lists of the other lanes. Synchronous: nothing awaits between the read
    of the waits and their write, so two lanes that clash cannot both pause. A hold is returned, the log lines are for the caller."""
    out = Verdict()
    umbrella = umbrella_contract.umbrella_for(engine, ticket)
    if umbrella is None:
        return out
    view = View(engine, index, umbrella)
    contract = umbrella_contract.contract_of(view.data)
    mine = view.lane_of.get(ticket)
    if contract is None or mine is None:
        return out
    owns = {ln.key: ln.owns for ln in contract.lanes}
    state = read(engine, umbrella)
    dirty = False
    clash: dict[int, list[str]] = {}
    for f in sorted(set(files)):
        if covers(contract.built, f) or covers(owns.get(mine, []), f):  # a build writes the first; the second is its own
            continue
        owners = [view.ticket_of[k] for k, patterns in owns.items() if k != mine and k in view.ticket_of and covers(patterns, f)]
        if not owners:
            if not any(covers(patterns, f) for k, patterns in owns.items() if k != mine):
                mark = f"{ticket}:{f}"
                if mark not in state["unowned"]:
                    state["unowned"].append(mark)
                    dirty = True
                    out.lines.append(f"#{ticket} changed {f}, a file that no lane owns. Nothing waits for it.")
            continue
        for n in owners:
            clash.setdefault(n, []).append(f)

    def note(key: str, line: str) -> None:
        nonlocal dirty
        if key not in state["noted"]:
            state["noted"].append(key)
            dirty = True
            out.lines.append(line)

    wait_on: dict[int, list[str]] = {}
    for p, names in sorted(clash.items()):
        if view.finished(p):
            continue  # its change is in the shared branch: the merge line looks at the rest
        if view.failed(p):
            note(f"aside:{ticket}:{p}", f"#{ticket} changes {names[0]}, a file of lane #{p}, which is set aside. #{ticket} does not wait for it.")
        elif ticket in view.reach(p):
            note(
                f"both:{ticket}:{p}",
                f"Lane #{p} already waits for lane #{ticket}, and both change {names[0]}: #{ticket} does not wait; the merge resolves the conflict.",
            )
        else:
            wait_on[p] = names
    if wait_on:
        partners = sorted(wait_on)
        entry = state["waits"].get(str(ticket)) or {"on": [], "files": []}
        entry["on"] = sorted({*entry["on"], *partners})
        entry["files"] = sorted({*entry["files"], *(f for p in partners for f in wait_on[p])})
        state["waits"][str(ticket)] = entry
        dirty = True
        reason = _reason(partners, wait_on)
        out.hold = StackHold(kind="lane", blocker=partners[0], reason=reason, since=now_iso(), umbrella=umbrella)
        out.lines.append(f"#{ticket}: {reason}")
    if dirty:
        _write(engine, umbrella, state)
    return out


# ------------------------------------------------------------------ the pause


def pending(engine: Any, ticket: int) -> dict[str, Any] | None:
    """The pause of this lane's ticket (`{"on", "files"}`), or None."""
    umbrella = umbrella_contract.umbrella_for(engine, ticket)
    if umbrella is None:
        return None
    return read(engine, umbrella)["waits"].get(str(ticket))


def open_partners(engine: Any, index: Any, ticket: int) -> list[int]:
    """The lanes the ticket waits for that are not merged or closed yet (a lane that failed is one of them)."""
    umbrella = umbrella_contract.umbrella_for(engine, ticket)
    if umbrella is None:
        return []
    entry = read(engine, umbrella)["waits"].get(str(ticket))
    if entry is None:
        return []
    view = View(engine, index, umbrella)
    return [p for p in entry["on"] if not view.finished(p)]


def hold_for(engine: Any, index: Any, ticket: int) -> StackHold | None:
    """The hold that says what the ticket still waits for, None when nothing is left."""
    umbrella = umbrella_contract.umbrella_for(engine, ticket)
    entry = pending(engine, ticket)
    if umbrella is None or entry is None:
        return None
    partners = open_partners(engine, index, ticket)
    if not partners:
        return None
    files = {p: list(entry["files"]) for p in partners}
    return StackHold(kind="lane", blocker=partners[0], reason=_reason(partners, files), since=now_iso(), umbrella=umbrella)


def clear(engine: Any, ticket: int) -> None:
    """The lane took the shared branch in, or its branch was reset: it waits for nothing."""
    umbrella = umbrella_contract.umbrella_for(engine, ticket)
    if umbrella is None:
        return
    state = read(engine, umbrella)
    if state["waits"].pop(str(ticket), None) is not None:
        _write(engine, umbrella, state)


def finished_waits(engine: Any, index: Any) -> list[tuple[int, int]]:
    """(umbrella, ticket) of every lane whose partners are all merged or closed."""
    out: list[tuple[int, int]] = []
    for umbrella, waits in all_waits(engine).items():
        view = View(engine, index, umbrella)
        out += [(umbrella, t) for t, e in sorted(waits.items()) if e["on"] and all(view.finished(p) for p in e["on"])]
    return out


# ------------------------------------------------------------------ a lane that failed


def stranded(engine: Any, index: Any, umbrella: int) -> dict[int, int]:
    """The tickets that wait for a lane that was set aside, directly or through others: ticket -> the lane that failed. They do
    not start (or stay paused) because their base is missing. Empty without lanes, and when the lane was tried again."""
    view = View(engine, index, umbrella)
    if not view.has_lanes:
        return {}
    seeds = {n for n in view.ticket_of.values() if view.failed(n)}
    if not seeds:
        return {}
    out: dict[int, int] = {}
    tickets = view.tickets() | {int(t) for t in view.waits if t.isdigit()}
    changed = True
    while changed:
        changed = False
        for t in sorted(tickets):
            if t in out or t in seeds or t in view.aside or view.finished(t):
                continue
            for w in sorted(view.waiting_for(t)):
                root = w if w in seeds else out.get(w)
                if root is not None:
                    out[t] = root
                    changed = True
                    break
    return out


def not_built(engine: Any, index: Any, umbrella: int) -> list[tuple[int, int]]:
    """(ticket, the lane it waits for) of what was not built because a lane failed, by ticket."""
    return sorted(stranded(engine, index, umbrella).items())


def clash_is_waiting(engine: Any, index: Any, umbrella: int, ticket: int) -> bool:
    """The ticket paused for a lane that is not merged yet."""
    entry = read(engine, umbrella)["waits"].get(str(ticket))
    if entry is None:
        return False
    view = View(engine, index, umbrella)
    return any(not view.finished(p) for p in entry["on"])
