"""`mifal agent stop [NAME]` (#1490): the one safe way for an agent to stop a program it started.

`pkill -f "playwright test"` compares the command line of every process of the user and once stopped four other agents. This
command stops only the programs of the agent's own step, found by mifal's mark (`MIFAL_RUN`, `MIFAL_STEP`, `MIFAL_ROOT` in the
environment, which children inherit) and the process tree: first `SIGTERM`, `SIGKILL` after a grace period. Never the agents
themselves, never the command's own parents, never a program of another step or of the owner.
"""

from __future__ import annotations

import os
import signal
from pathlib import Path
from typing import Annotated, Optional

import typer

from . import cli_json
from .cli_help import EXIT_NOT_FOUND, EXIT_REFUSED, EXIT_USAGE, AgentTyper, doc
from .cli_safe import DryRunOpt, fail
from .runtime import leftovers

agent_app = AgentTyper(help="Commands for a mifal agent's own step (run inside an agent's shell).", no_args_is_help=True)

NEEDS = "to run inside a mifal agent's step (MIFAL_RUN, MIFAL_STEP and MIFAL_ROOT are set in its environment)"
GRACE_S = leftovers.GRACE_S


def _running(seconds: int) -> str:
    minutes, secs = divmod(max(seconds, 0), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h{minutes:02d}m" if hours else (f"{minutes}m{secs:02d}s" if minutes else f"{secs}s")


def _row(p: leftovers.Proc) -> dict[str, object]:
    return {"pid": p.pid, "command": leftovers.short(p.command, 200), "running_s": p.elapsed_s}


def _line(p: leftovers.Proc) -> str:
    return f"{p.pid:>7}  {_running(p.elapsed_s):>7}  {leftovers.short(p.command, 100)}"


def _matches(name: str, procs: list[leftovers.Proc]) -> list[leftovers.Proc]:
    if name.isdigit():
        return [p for p in procs if p.pid == int(name)]
    return [p for p in procs if name in p.command]


@agent_app.command("stop")
@doc(
    changes="stops programs of your own step only (found by mifal's mark and the process tree): SIGTERM, then SIGKILL after 3 seconds. Never an agent, never a program of another step or of the owner. --dry-run stops nothing",
    needs=NEEDS,
    output="without NAME a list (pid, running time, command); with NAME one line per stopped program; --json: {schema, ok, step{run, id}, dry_run, programs[{pid, command, running_s}], stopped[{pid, command, signal}]}",
    example="mifal agent stop playwright",
    exit="0 ok (also a list with nothing in it), 2 not inside an agent step, 4 no program of your step matches NAME, 5 NAME matches a program of another step or one this step did not start (code not_yours)",
)
def stop(
    name: Annotated[Optional[str], typer.Argument(help="A pid, or a word of the program's command (`playwright`, `vite`). Without it the command lists your programs.")] = None,
    dry_run: DryRunOpt = False,
) -> None:
    """Stop a program you started, or list them. Use this instead of `pkill`, `killall` or `kill $(pgrep ...)`: those reach other agents."""
    run, step, root = (os.environ.get(v, "") for v in (leftovers.RUN_VAR, leftovers.STEP_VAR, leftovers.ROOT_VAR))
    if not (run and step and root):
        fail(
            "this is not inside a mifal agent's step: its mark (MIFAL_RUN, MIFAL_STEP, MIFAL_ROOT) is missing",
            "run it from the shell of the agent that started the program; to stop something else, ask the owner",
            EXIT_USAGE, code="usage",
        )
    table = leftovers._table(str(os.getuid()))
    server = leftovers.server_pid_of(run, step, root, table)
    mine = leftovers.lineage(os.getpid(), table)
    programs = leftovers.own_programs(run, step, Path(root), server, mine)
    where = {"run": run, "id": step}
    if name is None:
        _report(where, dry_run, programs, [], [f"{_line(p)}" for p in programs] or ["no program of your step is running"])
        return
    found = _matches(name, programs)
    if not found:
        _refuse_foreign(name, root, run, step, server, mine, table)
        fail(
            f"no program of your step matches `{name}`", "run `mifal agent stop` to list the programs of your step",
            EXIT_NOT_FOUND, code="not_found",
        )
    if dry_run:
        _report(where, True, found, [], [f"dry run: would stop {_line(p).strip()}" for p in found])
        return
    sent: dict[int, int] = {}

    def send(pid: int, sig: int) -> bool:
        ok = leftovers._send(pid, sig)
        if ok:
            sent[pid] = sig
        return ok

    leftovers.stop(found, GRACE_S, send=send)
    stopped = [
        {"pid": p.pid, "command": leftovers.short(p.command, 200), "signal": signal.Signals(sent[p.pid]).name}
        for p in found if p.pid in sent
    ]
    lines = [f"stopped {s['pid']} ({s['signal']}): {leftovers.short(str(s['command']), 100)}" for s in stopped]
    _report(where, False, found, stopped, lines or [f"nothing to stop: `{name}` had already ended"])


def _refuse_foreign(name: str, root: str, run: str, step: str, server: int | None, mine: list[int], table) -> None:
    """Exit 5 when NAME matches something that is not this step's own program."""
    others = [
        p for p in leftovers.scan(root=root)
        if p.pid not in mine and (p.run, p.step) != (run, step) and _matches(name, [p])
    ]
    agents = [
        p for p in leftovers.scan(run, step, root)
        if p.pid not in mine and (p.ppid == server if server is not None else False) and _matches(name, [p])
    ]
    unmarked = name.isdigit() and int(name) in table and int(name) not in {p.pid for p in leftovers.scan(run, step, root)}
    if others:
        fail(
            f"`{name}` is a program of another step ({others[0].run} {others[0].step}), not of yours",
            "stop only what your step started; if it is in your way, tell the owner",
            EXIT_REFUSED, code="not_yours",
        )
    if agents:
        fail(
            f"`{name}` is an agent, not a program your step started", "stop only the programs `mifal agent stop` lists",
            EXIT_REFUSED, code="not_yours",
        )
    if unmarked:
        fail(
            f"pid {name} was not started by this step", "stop only the programs `mifal agent stop` lists",
            EXIT_REFUSED, code="not_yours",
        )


def _report(where: dict[str, str], dry_run: bool, programs: list[leftovers.Proc], stopped: list[dict[str, object]], lines: list[str]) -> None:
    if cli_json.active():
        cli_json.emit({
            "ok": True, "step": where, "dry_run": dry_run, "programs": [_row(p) for p in programs], "stopped": stopped,
        })
        return
    for line in lines:
        typer.echo(line)
