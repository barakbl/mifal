"""What a studio job is doing, from its `trace.jsonl` (#663): tool names and file names only.

Never prompt text, thinking, tool input beyond a file's base name, or tool output: the page that shows this is not
where the agent's words belong. The self-check's trace (`selfcheck/trace.jsonl`) follows the main one."""

from __future__ import annotations

import statistics
from datetime import datetime, timezone
from pathlib import Path

from .runtime import design_state as ds
from .runtime.paths import TRACE_JSONL
from .runtime.trace import read_trace
from .schemas import JobStep, JobTraceCounts, JobTracePage, StudioJob

SELFCHECK_DIR = "selfcheck"
_EDIT = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
_READ = {"Read", "Glob", "Grep", "LS"}
_MAX_TARGET = 80
_ALL = 10**9
#: fewer finished jobs of a kind than this: no "usually" hint
MIN_SAMPLES = 2


def _target(tool: str, inp: dict[str, object] | None) -> str | None:
    if tool == "Bash" or not inp:
        return None
    for key in ("file_path", "notebook_path", "path", "pattern"):
        value = inp.get(key)
        if isinstance(value, str) and value:
            name = Path(value).name if key != "pattern" else value
            return (name or value)[:_MAX_TARGET]
    return None


def summarise(tool: str, inp: dict[str, object] | None, ts: str, seq: int, selfcheck: bool) -> JobStep:
    target = _target(tool, inp)
    if tool in _EDIT:
        kind, label = "edit", f"Editing {target}" if target else "Editing a file"
    elif tool in _READ:
        kind, label = "read", f"Reading {target}" if target else "Reading files"
    elif tool == "Bash":
        kind, label = "command", "Running a check"
    else:
        kind, label = "other", tool[:40]
    return JobStep(seq=seq, ts=ts, tool=tool[:40], kind=kind, target=target, label=label, selfcheck=selfcheck)  # type: ignore[arg-type]


def steps_of(jdir: Path) -> list[JobStep]:
    """Every tool call of the job, main trace first, then the self-check's."""
    out: list[JobStep] = []
    for sub, selfcheck in ((jdir, False), (jdir / SELFCHECK_DIR, True)):
        entries, _ = read_trace(sub / TRACE_JSONL, 0, _ALL)
        for e in entries:
            if e.kind == "tool_use" and e.tool:
                out.append(summarise(e.tool, e.input, e.ts, len(out), selfcheck))
    return out


def page(jdir: Path, offset: int, limit: int, finished: bool, tail: int | None = None) -> JobTracePage:
    """Steps `[offset, offset + limit)`; with `tail`, the last `tail` steps instead (what a live page shows)."""
    steps = steps_of(jdir)
    if tail is not None:
        offset, limit = max(0, len(steps) - tail), tail
    counts = JobTraceCounts()
    for s in steps:
        field = {"edit": "edits", "read": "reads", "command": "commands"}.get(s.kind, "other")
        setattr(counts, field, getattr(counts, field) + 1)
    chunk = steps[offset:offset + limit]
    next_offset = offset + len(chunk)
    return JobTracePage(
        steps=chunk, next_offset=next_offset, done=finished and next_offset >= len(steps), counts=counts,
        latest=steps[-1] if steps else None,
    )


def activity_at(jdir: Path) -> str | None:
    """When the job's trace last grew (the newest trace file's mtime); None before the first line."""
    newest = 0.0
    for sub in (jdir, jdir / SELFCHECK_DIR):
        try:
            newest = max(newest, (sub / TRACE_JSONL).stat().st_mtime)
        except OSError:
            continue
    return datetime.fromtimestamp(newest, timezone.utc).isoformat() if newest else None


def typical_s(jobs: list[StudioJob], kind: str) -> list[int] | None:
    """`[low, high]` seconds: the quartiles of the finished jobs of this kind; None with fewer than `MIN_SAMPLES`."""
    secs = sorted(j.duration_ms / 1000 for j in jobs if j.kind == kind and j.status == "succeeded" and j.duration_ms)
    if len(secs) < MIN_SAMPLES:
        return None
    q = statistics.quantiles(secs, n=4, method="inclusive")
    return [int(q[0]), int(q[2])]


def with_progress(jobs: list[StudioJob], design: Path) -> list[StudioJob]:
    """Copies of the running jobs with `last_activity_at` and `typical_s` filled in (read time: nothing is stored)."""
    out: list[StudioJob] = []
    for j in jobs:
        if j.status != "running" and j.phase not in ("selfcheck", "screenshots"):
            out.append(j)
            continue
        try:
            jdir = ds.job_dir(design, j.id)
        except ValueError:
            out.append(j)
            continue
        out.append(j.model_copy(update={"last_activity_at": activity_at(jdir), "typical_s": typical_s(jobs, j.kind)}))
    return out
