"""The step before, when a run goes on after a stopped one (#1392).

A step that hit its time limit (or was interrupted by a restart) has committed nothing: its work sits in the worktree.
The next Coder or Planner is told which step that was, why it stopped, what it wrote last and which commands took
longest, so it continues from the work instead of starting over. Everything here is read-only and never raises: a
missing or broken record or `trace.jsonl` gives less text, not a failed brief."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ..schemas import RunRecord, StepRecord
from .paths import RuntimePaths
from .states import is_cancelled_or_interrupted

log = logging.getLogger(__name__)

TRACE_NAME = "trace.jsonl"
MAX_COMMANDS = 5
LINE_CHARS = 200
#: a step that ran at least this much of its limit "used it up"
USED_UP = 0.95

Redact = Callable[[str], str]


@dataclass(frozen=True)
class Stopped:
    """What the brief says about the stopped step."""

    node_id: str
    name: str
    role: str
    reason: str
    #: it was stopped at the agent time limit
    timed_out: bool
    duration_s: int | None = None
    #: the last line it wrote about its progress ("" = none found)
    last_line: str = ""
    #: up to 5 of its longest commands, one ready line each
    commands: tuple[str, ...] = ()

    @property
    def who(self) -> str:
        """"Coder, stopped after 2 h 0 min: time limit"."""
        after = f" after {duration_text(self.duration_s)}" if self.duration_s is not None else ""
        return f"{self.name}, stopped{after}: {self.reason}"


def duration_text(seconds: float) -> str:
    """`7200` -> "2 h 0 min", `5400` -> "1 h 30 min", `90` -> "2 min" (rounded), under 30 s -> "<1 min"."""
    minutes = round(seconds / 60)
    if minutes <= 0:
        return "<1 min"
    return f"{minutes // 60} h {minutes % 60} min" if minutes >= 60 else f"{minutes} min"


def minutes_text(seconds: float) -> str:
    """`5640` -> "94 min" (a command that ran 94 minutes), under 30 s -> "<1 min"."""
    minutes = round(seconds / 60)
    return f"{minutes} min" if minutes > 0 else "<1 min"


def reason_text(step: StepRecord) -> str:
    """Why a step stopped, in words: "time limit", "turns limit", "interrupted", "cancelled" or "failed"."""
    code = step.error.reason if step.error is not None else ""
    if code == "limit:agent_timeout":
        return "time limit"
    if code.startswith("limit:"):
        return f"{code.removeprefix('limit:').replace('agent_', '').replace('_', ' ')} limit"
    if code == "killed_outside":
        return "stopped from outside"
    if is_cancelled_or_interrupted(step.status):
        return step.status
    return "failed"


def _stopped(step: StepRecord) -> bool:
    """An agent step that did not finish: interrupted, cancelled, or failed with an error (not a verdict)."""
    if is_cancelled_or_interrupted(step.status):
        return True
    return step.status == "failed" and step.error is not None


def _relevant(s: StepRecord, step: StepRecord) -> bool:
    return s.node_type == "agent" and (s.role == "coder" or s.node_id == step.node_id)


def _load(paths: RuntimePaths, ref: object) -> RunRecord | None:
    try:
        return RunRecord.model_validate_json(
            paths.run_json(ref.ticket, ref.seq).read_text(encoding="utf-8"))  # type: ignore[attr-defined]
    except (OSError, ValueError) as exc:
        log.info("could not read the run %s of the step before: %s", ref, exc)
        return None


def find(run: RunRecord, step: StepRecord, paths: RuntimePaths) -> tuple[StepRecord, Path] | None:
    """The stopped step before `step` and the folder of its trace; None when the step before finished (or there is none).

    The newest earlier Coder step, or step of the same node, decides: stopped means it counts, a finished one means
    there is nothing to tell. A resumed run does not hold the step it was resumed at (that one is run again), so when
    the resumed run has made no such step of its own yet, the step it was resumed from decides."""
    if run.discarded:
        return None
    older = _load(paths, run.resume_of) if run.resume_of is not None else None
    inherited = {s.id: s.started_at for s in older.steps} if older is not None else {}
    own = [
        s for s in run.steps
        if s.index < step.index and _relevant(s, step) and not (s.id in inherited and inherited[s.id] == s.started_at)
    ]
    if own:
        last = max(own, key=lambda s: s.index)
        return (last, paths.step_dir(run.ticket, run.seq, last.id)) if _stopped(last) else None
    if run.resume_of is None or older is None or run.resume_of.from_step is None:
        return None
    failed = next((s for s in older.steps if s.id == run.resume_of.from_step), None)
    if failed is None or not _relevant(failed, step) or not _stopped(failed):
        return None
    return failed, paths.step_dir(older.ticket, older.seq, failed.id)


def _seconds(start: str | None, end: str | None) -> float | None:
    try:
        return (datetime.fromisoformat(end or "") - datetime.fromisoformat(start or "")).total_seconds()
    except ValueError:
        return None


def _one_line(text: str, redact: Redact) -> str:
    """Redacted, on one line, without backticks (they would break the brief's own), cut to `LINE_CHARS`."""
    text = " ".join(redact(text).replace("`", "'").split())
    return text if len(text) <= LINE_CHARS else text[: LINE_CHARS - 1].rstrip() + "…"


def activity(trace: Path, redact: Redact) -> tuple[str, tuple[str, ...]]:
    """(the last progress line the agent wrote, up to 5 of its longest Bash commands as ready lines) from a trace.
    Lines that do not parse are skipped; a file that cannot be read gives nothing."""
    last_text = ""
    last_ts = ""
    started: dict[str, tuple[str, str]] = {}  # tool_use_id -> (command, ts)
    done: list[tuple[float, str, str]] = []  # (seconds, command, result)
    try:
        with trace.open("r", encoding="utf-8", errors="replace") as fh:
            for raw in fh:
                try:
                    e = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(e, dict):
                    continue
                kind, ts = e.get("kind"), e.get("ts") or ""
                last_ts = ts if isinstance(ts, str) and ts else last_ts
                if kind == "text" and isinstance(e.get("text"), str):
                    lines = [ln.strip() for ln in e["text"].splitlines() if ln.strip()]
                    last_text = lines[-1] if lines else last_text
                elif kind == "tool_use" and e.get("tool") == "Bash" and isinstance(e.get("tool_use_id"), str):
                    command = (e.get("input") or {}).get("command") if isinstance(e.get("input"), dict) else None
                    if isinstance(command, str):
                        started[e["tool_use_id"]] = (command, ts)
                elif kind == "tool_result" and e.get("tool_use_id") in started:
                    command, began = started.pop(e["tool_use_id"])
                    secs = _seconds(began, ts)
                    if secs is not None:
                        done.append((secs, command, "failed" if e.get("is_error") else "ok"))
    except OSError as exc:
        log.info("could not read %s: %s", trace, exc)
        return "", ()
    for command, began in started.values():  # no result: the command was still running when the step stopped
        secs = _seconds(began, last_ts)
        if secs is not None:
            done.append((secs, command, "did not finish"))
    longest = sorted(done, key=lambda d: d[0], reverse=True)[:MAX_COMMANDS]
    lines = tuple(f"{minutes_text(secs)}: `{_one_line(cmd, redact)}` → {result}" for secs, cmd, result in longest)
    return (_one_line(last_text, redact) if last_text else ""), lines


def facts(run: RunRecord, step: StepRecord, paths: RuntimePaths, redact: Redact) -> Stopped | None:
    """Everything the brief says about the stopped step before `step`; None when there is none. Never raises."""
    try:
        found = find(run, step, paths)
        if found is None:
            return None
        before, folder = found
        duration = round(before.duration_ms / 1000) if before.duration_ms is not None else None
        if duration is None and before.started_at and before.finished_at:
            secs = _seconds(before.started_at, before.finished_at)
            duration = round(secs) if secs is not None and secs >= 0 else None
        last, commands = activity(folder / TRACE_NAME, redact)
        return Stopped(
            node_id=before.node_id, name=before.node_name, role=before.role or "", reason=reason_text(before),
            timed_out=before.error is not None and before.error.reason == "limit:agent_timeout",
            duration_s=duration, last_line=last, commands=commands,
        )
    except Exception as exc:  # noqa: BLE001 - a brief without this part rather than a failed step
        log.warning("could not read the step before: %s", exc)
        return None
