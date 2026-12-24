"""`mifal lab try-box` (#1390, docs/lab.md): the locked-box check, then one agent with a fixed small task whose tools work only
in the box. Code judges the outcome, not the agent: the right result in the box, a failed run followed by a good one, a
read-back. The box is removed at the end, however it ends.

The paid part is for a person only (cli.py); the check alone (`check_only`) never starts a model."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from . import lab_box, lab_tools
from .lab_box import Box
from .models import SONNET
from .runtime.ports import AgentRequest, AgentResult
from .runtime.redact import default_redactor
from .runtime.trace import TraceWriter

TICKET = "lab-try-box"
#: what the agent may spend: the SDK's own limit sits under $1 because it is checked between turns, so the last turn can pass it
BUDGET_USD = 0.9
MAX_USD = 1.0
MAX_TURNS = 30
TIMEOUT_S = 600

#: the data of the task: one line that a plain `int(line)` cannot read, so a first program fails and has to be fixed
DATA = "10\n20\n1,000\n5\n"
EXPECTED = "1035"

SYSTEM = (
    "You are an agent in a small test of a locked box. Your only tools are run, read, write, edit and search, and they work "
    "inside the box (a Linux container with bash, git, python3 and node, and no network). You have no other tools. "
    "Work only in /work. Be brief."
)
PROMPT = (
    "A file /work/data.txt holds numbers, one per line. Your task:\n\n"
    "1. Write a program /work/sum.py that prints the sum of the numbers in /work/data.txt. Write it BEFORE you look at the data file.\n"
    "2. Run it with `python3 /work/sum.py`. If it fails, read the error and fix the program, then run it again.\n"
    "3. When it works, write the sum, as one plain number and nothing else, to /work/result.txt, then read /work/result.txt back "
    "with the read tool to check it.\n"
    "4. Finish with one short sentence that says what the sum is.\n"
)

FAKE_SUMMARY = f"The sum is {EXPECTED}."


def fake_calls() -> list[dict[str, Any]]:
    """The fake agent's run of the task (the same steps a model takes): the first program fails, the fix works."""
    return [
        {"tool": "mcp__box__write", "input": {"path": "/work/sum.py", "content": "total = 0\nfor line in open('/work/data.txt'):\n    total += int(line)\nprint(total)\n"}},
        {"tool": "mcp__box__run", "input": {"command": "python3 /work/sum.py"}},
        {"tool": "mcp__box__edit", "input": {"path": "/work/sum.py", "old": "int(line)", "new": "int(line.strip().replace(',', ''))"}},
        {"tool": "mcp__box__run", "input": {"command": "python3 /work/sum.py > /work/result.txt"}},
        {"tool": "mcp__box__read", "input": {"path": "/work/result.txt"}},
    ]


@dataclass
class Worked:
    name: str
    ok: bool
    detail: str = ""


@dataclass
class TryReport:
    """Everything `try-box` prints. `ok` is true only when the box is locked and (unless `check_only`) the task worked."""

    check_only: bool = False
    locked: list[Worked] = field(default_factory=list)
    worked: list[Worked] = field(default_factory=list)
    refused: list[str] = field(default_factory=list)
    calls: int = 0
    median_call_s: float = 0.0
    longest_call_s: float = 0.0
    cost_usd: float = 0.0
    turns: int | None = None
    model: str | None = None
    status: str = ""
    error: str = ""
    trace: str = ""
    removed: bool = False
    text: str = ""

    @property
    def ok(self) -> bool:
        return self.removed and all(w.ok for w in [*self.locked, *self.worked]) and bool(self.locked) and (self.check_only or bool(self.worked))

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok, "check_only": self.check_only,
            "locked": [{"check": w.name, "ok": w.ok, "found": w.detail} for w in self.locked],
            "worked": [{"check": w.name, "ok": w.ok, "detail": w.detail} for w in self.worked],
            "refused": list(self.refused), "calls": self.calls, "median_call_s": self.median_call_s,
            "longest_call_s": self.longest_call_s, "cost_usd": round(self.cost_usd, 4), "turns": self.turns, "model": self.model,
            "status": self.status, "error": self.error, "trace": self.trace, "box_removed": self.removed,
        }


def dry_run_lines(check_only: bool) -> list[str]:
    """What `--dry-run` says it would do. It runs no `docker` command."""
    lines = [
        f"start one box from {lab_box.IMAGE_NAME} (pinned by digest; pulled once if absent), with the Lab's label, no network, no mounted folder, no variable of the host",
        "run the locked-box check: the host's home folder, the Docker socket, a Claude login, GitHub and another internet address must all be unreachable",
    ]
    if not check_only:
        lines += [
            f"run one agent ({SONNET}) on the host whose only tools (run, read, write, edit, search) work in the box, with at most ${MAX_USD:g}",
            "judge the result in the box (code, not the agent)",
        ]
    lines.append("remove the box, and nothing else: only containers with the Lab's label are touched")
    return lines


def _judge(calls: list[dict[str, Any]], final: str) -> list[Worked]:
    """Did the task work? Judged from the box (`final` is read there by code) and the log of calls, not from what the agent says."""
    runs = [c for c in calls if c["tool"] == "run"]
    failed_then_good = any(
        c["exit_code"] not in (0, None) and any(later["exit_code"] == 0 for later in runs[i + 1:]) for i, c in enumerate(runs)
    )
    read_back = any(c["tool"] == "read" and c["ok"] and str(c.get("what", "")).endswith("result.txt") for c in calls)
    return [
        Worked("right result in the box", final == EXPECTED, f"/work/result.txt holds {final!r}, expected {EXPECTED!r}"),
        Worked("a failed run, then a good one", failed_then_good, f"{len(runs)} runs"),
        Worked("read the result back", read_back, "with the read tool"),
    ]


async def run_try(
    home: Path, agents: Any, *, check_only: bool = False, say: Callable[[str], None] | None = None
) -> TryReport:
    """The locked-box check, then (unless `check_only`) the agent and the judging. Raises `BoxError` (Docker missing or not
    running, a rule broken, the box not locked): then no agent was started. The box is removed on every path."""
    say = say or (lambda _m: None)
    report = TryReport(check_only=check_only)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    experiment = f"try-box-{stamp}"
    try:
        async with Box.open(experiment, say) as box:
            assert box.locked is not None
            report.locked = [Worked(name, locked, found) for name, locked, found in box.locked.lines()]
            if not check_only:
                await _agent(home, agents, box, report, stamp, say)
    finally:
        report.removed = await _gone(experiment)
    return report


async def _gone(experiment: str) -> bool:
    """True when no container with this experiment's label is left."""
    try:
        return not await lab_box.lab_ids(experiment)
    except lab_box.BoxError:
        return False


async def _agent(home: Path, agents: Any, box: Box, report: TryReport, stamp: str, say: Callable[[str], None]) -> None:
    seeded = await box.call("write", {"path": "/work/data.txt", "content": DATA})
    if not seeded.get("ok"):
        raise lab_box.BoxError(f"the task's data could not be written in the box: {seeded.get('error')}")
    box.log.calls.clear()  # the seeding is not the agent's call
    step_dir = home / "lab" / "try-box" / stamp
    cwd = step_dir / "cwd"
    cwd.mkdir(parents=True, exist_ok=True)  # an empty folder: the agent on the host has nothing to read there
    writer = TraceWriter(step_dir, default_redactor())
    report.trace = str(step_dir / "trace.jsonl")
    say("running the agent (at most $%g)..." % MAX_USD)
    started = time.monotonic()
    try:
        result: AgentResult = await agents.run(
            AgentRequest(
                step_dir=step_dir, cwd=cwd, role="explorer", agent_file=None, node_name="try-box", system_prompt=SYSTEM,
                prompt=PROMPT, model=SONNET, tools=list(lab_tools.NAMES), max_turns=MAX_TURNS, timeout_s=TIMEOUT_S,
                max_budget_usd=BUDGET_USD, ticket=TICKET, box=box,
            ),
            writer.sink,
        )
    finally:
        writer.close()
    report.status, report.cost_usd, report.turns, report.model = result.status, result.cost_usd, result.num_turns, result.model
    report.text = result.text
    report.error = result.error or ""
    report.refused = list(box.log.refused)
    report.calls = len(box.log.calls)
    report.median_call_s, report.longest_call_s = box.log.median_s(), box.log.longest_s()
    if result.status != "ok":
        report.worked = [Worked(f"the agent ended: {result.status}", False, report.error or f"after {time.monotonic() - started:.0f} s")]
        return
    calls = list(box.log.calls)  # before the judge's own read below
    try:
        got = await box.call("read", {"path": "/work/result.txt"})
    except lab_box.BoxError as e:  # the box went while the agent ran: the report of a paid run must still come out
        report.worked = [Worked("the box could be read after the run", False, e.what)]
        return
    final = str(got.get("output", "")).strip() if got.get("ok") else ""
    report.worked = _judge(calls, final)
