"""Replay dropped learnings through the evidence gate on copies (docs/brain.md §3, "Replay").

A spec describes a small world (files of a repo at the run's final commit, the commands the run ran, its step ids) and
the evidence of each learning that was dropped. `replay` builds the world in a scratch directory, runs
`learning_gate.evaluate` on each learning and reports which now pass and why the rest still fail. It never touches a
real vault or worktree: `scripts/replay_learning_gate.py` and `tests/test_learning_gate_replay.py` call it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..schemas import RetroLearning, RunRecord, StepRecord
from ..util import utc_now_iso
from . import learning_gate
from .paths import TRACE_JSONL
from ..vcs import git_safe


@dataclass
class Replayed:
    title: str
    passed: bool
    reasons: list[str] = field(default_factory=list)  # why it still fails (codes)


def _git(cwd: Path, *args: str) -> str:
    done = git_safe.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)  # noqa: S603, S607
    return done.stdout.strip()


def build_world(world: dict[str, Any], base: Path) -> learning_gate.RunEvidence:
    """The run of `world` in `base`: a git repo with its files committed, a trace with its commands, a failed check."""
    repo = base / "repo"
    repo.mkdir(parents=True)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "replay@example.com")
    _git(repo, "config", "user.name", "replay")
    for rel, text in (world.get("files") or {}).items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "world")
    sha = _git(repo, "rev-parse", "HEAD")
    steps = [
        StepRecord(id="01-tests", index=1, node_id="n1", node_type="check", node_name="Tests", status="failed", commit=sha),
        StepRecord(id="02-coder", index=2, node_id="n2", node_type="agent", node_name="Coder", status="succeeded"),
    ]
    record = RunRecord(ticket="1", seq=1, kind="issue", status="succeeded", created_at=utc_now_iso(), steps=steps)
    run_dir = base / "run"
    for sid in ("01-tests", "02-coder"):
        (run_dir / "steps" / sid).mkdir(parents=True)
    (run_dir / "steps" / "01-tests" / "command.txt").write_text(world.get("check_command", "pytest -q"))
    with (run_dir / "steps" / "02-coder" / TRACE_JSONL).open("w") as f:
        for i, cmd in enumerate(world.get("commands") or []):
            f.write(json.dumps({"id": f"t{i}", "kind": "tool_use", "input": {"command": cmd}}) + "\n")
    return learning_gate.RunEvidence(
        record=record, run_dir=run_dir, events_file=run_dir / "events.jsonl", worktree=repo, project_root=None,
    )


def replay(spec: dict[str, Any], base: Path) -> list[Replayed]:
    """Run every dropped learning of `spec` through the gate: [Replayed], in order."""
    run = build_world(spec["world"], base)
    out: list[Replayed] = []
    for item in spec["learnings"]:
        learning = RetroLearning.model_validate({
            "title": item["title"], "body_md": item.get("body_md", "A fact."), "destination": "claude_md",
            "trigger": "observation", "kind": item.get("kind", "convention"), "evidence": item["evidence"],
        })
        verdict = learning_gate.evaluate(learning, run)
        out.append(Replayed(item["title"], verdict.supported, verdict.reasons))
    return out


def summary(results: list[Replayed]) -> str:
    """"N of M now pass" and the reasons of the rest, most common first."""
    reasons: dict[str, int] = {}
    for r in results:
        for code in r.reasons:
            reasons[code] = reasons.get(code, 0) + 1
    passed = sum(1 for r in results if r.passed)
    lines = [f"{passed} of {len(results)} dropped learnings now pass the gate"]
    lines += [f"  still failing: {code} x{n} ({learning_gate.REASONS.get(code, code)})" for code, n in sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0]))]
    return "\n".join(lines)
