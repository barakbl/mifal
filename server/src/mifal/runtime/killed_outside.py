"""An agent stopped from outside (#1490): remember it, find the command, and group deaths that belong together.

On 25 Dec 2026 one agent ran `pkill -f "playwright test"` and four other agents ended with exit code 143 within 6 seconds.
When an agent's process ends by a signal that mifal did not send, the reason is `killed_outside`, not `step_error`: the step
continues once by itself, with its session and its uncommitted work (`continue_once`, called by the executor and by the merge stage). Every death is kept here:

* per repo, the last `KEEP` deaths in `<runtime>/killed_outside.json` (time, ticket, run, step, agent, signal, whether the
  step continued, the command);
* process-wide, the shell commands the agents ran in the last minute (`CommandLog`, fed from the trace), so a death can name
  the command that probably did it: the newest one that mentions a kill, preferably of another step;
* `incidents()` groups the deaths of at least two agents within `WINDOW_S` seconds across the open repos: one card for all.

Never raises into a step: a broken file is logged and skipped."""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from collections import deque
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

log = logging.getLogger("mifal.killed_outside")

FILE = "killed_outside.json"
KEEP = 100
#: deaths this close to the first one of a group belong to it (the Dec 2026 incident took 6 seconds)
WINDOW_S = 10.0
#: a command counts as the cause when it ran this long before the death
COMMAND_WINDOW_S = 60.0
#: how long the card stays for deaths that continued by themselves
CARD_HOURS = 6
CUT_COMMAND = 200
SIGNAL_NAMES = {1: "SIGHUP", 2: "SIGINT", 9: "SIGKILL", 15: "SIGTERM"}
#: words that make a shell command a suspect
_KILL_RE = re.compile(r"(?<![\w-])(kill|pkill|killall|killall5|killpg|fuser|kill-port|fkill|skill)(?![\w-])|os\.kill")

#: what an agent is told when its process was stopped from outside and the step continues in its session
RESUME_PROMPT = (
    "Your process was stopped from outside: not by mifal, and not by you. Your files are as you left them, including "
    "work you did not commit. Run `git status` to see where you were, carry on from there, and finish with the answer "
    "the task asks for. Stop your own programs only with `mifal agent stop`, never by searching for a name (`pkill`, `killall`)."
)

_lock = threading.Lock()


@dataclass
class Death:
    at: float  # seconds since the epoch
    repo: str
    ticket: str
    seq: int
    step: str
    agent: int | None  # the research sub-agent's index, None for the step's own agent
    signal: int
    continued: bool  # True: the step goes on by itself; False: this was the second time, the run failed
    role: str = ""
    command: str = ""  # the command probably behind it ("" when none was found)
    by: str = ""  # who ran it: "Coder of #1471"

    def key(self) -> tuple[str, int, str, int | None]:
        return (self.ticket, self.seq, self.step, self.agent)

    def label(self) -> str:
        return f"#{self.ticket}" if self.ticket.isdigit() else self.ticket


# ---- the shell commands of the last minute ----------------------------------------------------------------


@dataclass
class _Command:
    at: float
    ticket: str
    seq: int
    step: str
    role: str
    command: str
    refused: bool = False


class CommandLog:
    """The Bash commands the agents of this server ran lately. Fed with every trace entry; `suspect` names the command that
    probably stopped an agent."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._by_call: dict[str, _Command] = {}
        self._order: deque[_Command] = deque(maxlen=500)
        self._lock = threading.Lock()

    def note(self, ticket: str, seq: int, step: str, role: str, entry: Any) -> None:
        kind = getattr(entry, "kind", "")
        if kind == "tool_use" and getattr(entry, "tool", None) in ("Bash", "Monitor"):
            command = str((getattr(entry, "input", None) or {}).get("command", "") or "")
            call = getattr(entry, "tool_use_id", None)
            if not command or not call:
                return
            item = _Command(self._clock(), ticket, seq, step, role, command)
            with self._lock:
                self._by_call[str(call)] = item
                self._order.append(item)
        elif kind == "tool_result":
            from .stop_guard import STOP_DENIAL

            with self._lock:
                item = self._by_call.pop(str(getattr(entry, "tool_use_id", "") or ""), None)
                if item is not None and STOP_DENIAL in (getattr(entry, "text", "") or ""):
                    item.refused = True  # the guard refused it: it stopped nothing

    def suspect(self, ticket: str, seq: int, step: str, redact: Callable[[str], str] = str) -> tuple[str, str]:
        """(command, who) of the newest command of the last minute that mentions a kill and was not refused, preferring a
        command of another step; ("", "") when there is none."""
        now = self._clock()
        with self._lock:
            recent = [c for c in self._order if now - c.at <= COMMAND_WINDOW_S and not c.refused and _KILL_RE.search(c.command)]
        if not recent:
            return "", ""
        others = [c for c in recent if (c.ticket, c.seq, c.step) != (ticket, seq, step)]
        pick = max(others or recent, key=lambda c: c.at)
        text = " ".join(redact(pick.command).split())
        who = f"{pick.role.capitalize() + ' of ' if pick.role else ''}{'#' + pick.ticket if pick.ticket.isdigit() else pick.ticket}"
        return (text if len(text) <= CUT_COMMAND else text[: CUT_COMMAND - 1] + "…"), who


#: the one log of this server process (the executors of every repo feed it)
commands = CommandLog()


# ---- the deaths of a repo ---------------------------------------------------------------------------------


def _path(runtime_root: Path) -> Path:
    return runtime_root / FILE


def load(runtime_root: Path) -> list[Death]:
    try:
        raw = json.loads(_path(runtime_root).read_text(encoding="utf-8"))
        return [Death(**d) for d in raw if isinstance(d, dict)]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, TypeError) as exc:
        log.warning("could not read %s: %s", _path(runtime_root), exc)
        return []


def record(runtime_root: Path, death: Death) -> None:
    """Add a death to the repo's file (the last `KEEP` stay). Never raises."""
    with _lock:
        try:
            deaths = [*load(runtime_root), death][-KEEP:]
            runtime_root.mkdir(parents=True, exist_ok=True)
            tmp = _path(runtime_root).with_suffix(f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps([asdict(d) for d in deaths]), encoding="utf-8")
            os.replace(tmp, _path(runtime_root))
        except OSError as exc:
            log.warning("could not write %s: %s", _path(runtime_root), exc)


# ---- one card for deaths that belong together -------------------------------------------------------------


@dataclass
class Incident:
    deaths: list[Death] = field(default_factory=list)

    @property
    def at(self) -> float:
        return self.deaths[0].at

    def agents(self) -> set[tuple[str, int, str, int | None]]:
        return {d.key() for d in self.deaths}

    def tickets(self) -> list[str]:
        out: list[str] = []
        for d in self.deaths:
            if d.label() not in out:
                out.append(d.label())
        return out

    def failed(self) -> list[Death]:
        return [d for d in self.deaths if not d.continued]

    def command(self) -> tuple[str, str]:
        for d in self.deaths:
            if d.command:
                return d.command, d.by
        return "", ""

    def id(self) -> str:
        return f"{self.deaths[0].repo}:{int(self.at)}"

    def since(self) -> str:
        return datetime.fromtimestamp(self.at, timezone.utc).isoformat(timespec="seconds")


def incidents(deaths: Iterable[Death], now: float | None = None) -> list[Incident]:
    """Groups of the deaths of at least two different agents within `WINDOW_S` seconds of the first one, newest last. An
    incident older than `CARD_HOURS` hours is left out, and so is one whose agents all died again in a newer incident."""
    now = time.time() if now is None else now
    ordered = sorted(deaths, key=lambda d: d.at)
    groups: list[Incident] = []
    for d in ordered:
        if groups and d.at - groups[-1].at <= WINDOW_S:
            groups[-1].deaths.append(d)
        else:
            groups.append(Incident([d]))
    found = [g for g in groups if len(g.agents()) >= 2 and now - g.at <= CARD_HOURS * 3600]
    return [g for i, g in enumerate(found) if not any(g.agents() <= later.agents() for later in found[i + 1:])]


def grouped_runs(deaths: Iterable[Death], now: float | None = None) -> set[tuple[str, str, int]]:
    """(repo, ticket, seq) of the runs that failed twice inside an incident: their own "run failed" card is left out."""
    return {(d.repo, d.ticket, d.seq) for inc in incidents(deaths, now) for d in inc.failed()}


def _when(at: float) -> str:
    return datetime.fromtimestamp(at).strftime("%H:%M")


def summary(inc: Incident) -> str:
    """The card's text: how many agents and when, which tickets, the command and who ran it, and what happens next."""
    seconds = max(1, round(inc.deaths[-1].at - inc.at))
    tickets = inc.tickets()
    listed = ", ".join(tickets[:-1]) + f" and {tickets[-1]}" if len(tickets) > 1 else (tickets[0] if tickets else "")
    command, by = inc.command()
    cause = (
        f", probably by `{command}`" + (f" ({by})" if by else "") if command else ", and mifal found no command that did it"
    )
    text = f"The agents of {listed} were stopped within {seconds} seconds at {_when(inc.at)}{cause}."
    failed = inc.failed()
    if failed:
        runs = ", ".join(sorted({f"{d.label()} (run {d.seq})" for d in failed}))
        return f"{text} {runs} {'was' if len(failed) == 1 else 'were'} stopped twice: retry {'it' if len(failed) == 1 else 'them'}."
    return f"{text} They continue by themselves."


def title(inc: Incident) -> str:
    n = len(inc.agents())
    return f"{n} agents were stopped from outside"


def failure_text(deaths: Iterable[Death], ticket: str, seq: int) -> str:
    """The reason of a run that failed with `killed_outside`, in words: "an agent was stopped from outside twice, probably by
    `pkill ...` (Coder of #1471)"."""
    mine = [d for d in deaths if d.ticket == ticket and d.seq == seq]
    found = next(((d.command, d.by) for d in reversed(mine) if d.command), None)
    text = "an agent was stopped from outside twice"
    if found is None:
        return text
    return f"{text}, probably by `{found[0]}`" + (f" ({found[1]})" if found[1] else "")


# ---- the step goes on ---------------------------------------------------------------------------------------


async def continue_once(
    result: Any, rerun: Callable[..., Awaitable[Any]], *, stopped_by_mifal: Callable[[], bool],
    seen: set[tuple[str, int | None]], data_root: Path, repo: str, ticket: str, seq: int, step: str, agent: int | None,
    role: str, node_name: str, redact: Callable[[str], str], event: Callable[[str, str], None],
) -> tuple[Any, bool]:
    """(result, died_twice) for an agent whose process ended by a signal (`result.killed_by`, an `AgentResult`).

    When mifal did not send the signal (`stopped_by_mifal()`: a cancel, a time limit, a stop of the step's programs, the
    service stopping) the step was stopped from outside. It continues once with its session and its uncommitted work (the
    worktree is untouched): `rerun(note, session_id, prompt)` asks again, in the session when there is one, else from the
    start. The second death of the same agent (`seen` holds the first) is `died_twice`: the caller fails the run as
    `killed_outside`. Every death is kept for the attention card. Cost, tokens and turns of the calls are summed."""
    from ..schemas import TokenUsage

    if stopped_by_mifal():
        return result, False
    key = (step, agent)
    first = key not in seen
    seen.add(key)
    command, by = commands.suspect(ticket, seq, step, redact)
    record(data_root, Death(
        at=time.time(), repo=repo, ticket=ticket, seq=seq, step=step, agent=agent, signal=result.killed_by or 0,
        continued=first, role=role, command=command, by=by,
    ))
    sig = SIGNAL_NAMES.get(result.killed_by or 0, f"signal {result.killed_by}")
    if not first:
        event("warning", f"{node_name} was stopped from outside again ({sig}); the step fails")
        result.error = f"The agent was stopped from outside twice ({sig}). {result.error or ''}".strip()
        return result, True
    event("warning", f"{node_name} was stopped from outside ({sig}); the step continues with its session")
    again = await rerun("", result.session_id, RESUME_PROMPT if result.session_id else None)
    if result.session_id and again.status == "error" and not again.num_turns and again.killed_by is None:
        event("info", f"{node_name} could not resume its session; the step runs again")
        again = await rerun("", None)
    merged = replace(
        again, cost_usd=result.cost_usd + again.cost_usd, num_turns=(result.num_turns or 0) + (again.num_turns or 0) or None,
        duration_ms=result.duration_ms + again.duration_ms, session_id=again.session_id or result.session_id,
        tokens=TokenUsage(
            input=result.tokens.input + again.tokens.input, output=result.tokens.output + again.tokens.output,
            cache_read=result.tokens.cache_read + again.tokens.cache_read,
            cache_write=result.tokens.cache_write + again.tokens.cache_write,
        ),
    )
    if again.status == "error" and again.killed_by is not None:
        return await continue_once(
            merged, rerun, stopped_by_mifal=stopped_by_mifal, seen=seen, data_root=data_root, repo=repo, ticket=ticket,
            seq=seq, step=step, agent=agent, role=role, node_name=node_name, redact=redact, event=event,
        )
    return merged, False
