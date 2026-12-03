"""The bar a retro learning clears before it reaches the librarian (docs/brain.md §3).

1. Every learning cites 1-3 evidence items; the runtime checks them mechanically (`check_evidence`): a `path:line` must
   exist in the run's worktree at its final commit, a command must appear in the run's trace, an id must exist in the run.
   At least one item that checks out must also *support* the claim (`supports`): a `path:line` (or `path: symbol`) or a
   command with its result. A step id, `tr:` or `ev:` alone does not. Otherwise the learning is dropped
   ("dropped: evidence not found").
2. `failure` and `repair` qualify at once only when a check step of the run failed or a Repair step ran and an
   evidence item points at that step (`points_at_failure`); otherwise the learning is an `observation` (an error in the
   Coder's own work is not a failed check). `answer` learnings qualify at once. An `observation` becomes a *candidate* in
   `raw/.candidates.json` and qualifies when a second run reports it (`same_as`); a candidate not confirmed within
   `EXPIRE_DAYS` expires.
3. Every step is counted in `raw/.learning-events.jsonl`: the counter on the Knowledge page.

Everything here is vault-local state under the git-ignored `raw/`; nothing migrates.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..brain import Vault
from .. import features
from ..schemas import LearningStats, RunRecord
from ..util import atomic_write
from .paths import TRACE_JSONL, RuntimePaths

log = logging.getLogger("mifal.learning_gate")

CANDIDATES = ".candidates.json"  # under raw/
EVENTS = ".learning-events.jsonl"  # under raw/
EXPIRE_DAYS = 30
STATS_DAYS = 30

_PATH_LINE_RE = re.compile(r"^(?P<path>[\w@+./-]+?):(?P<line>\d+)(?:-\d+)?$")
_PATH_SYMBOL_RE = re.compile(r"^(?P<path>[\w@+./-]+\.\w+):\s+(?P<name>[A-Za-z_][\w.]*)$")
_STEP_ID_RE = re.compile(r"^\d{2,3}-[a-z0-9][a-z0-9-]*$")
_CMD_RE = re.compile(r"^`+(?P<cmd>.+?)`+(?:\s*(?:→|->)(?P<result>.*))?$", re.DOTALL)
_GIT_TIMEOUT_S = 20


def enabled(home: Any) -> bool:
    """The `mifal-153-brain-evidence` toggle. Off (default): the old pipeline."""
    try:
        return features.is_on("mifal-153-brain-evidence", home)
    except Exception:  # noqa: BLE001 - a broken settings store must not break the retro
        return False


# ---- evidence ------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Evidence:
    kind: str  # path | symbol | cmd | tr | ev | step | unknown
    path: str = ""
    line: int = 0
    text: str = ""  # symbol name, command, or id
    has_result: bool = False  # a command item with a non-empty `→ result`


def parse_evidence(item: str) -> Evidence:
    text = " ".join(item.split())
    if text[:3] in ("tr:", "ev:") and len(text) > 3:
        return Evidence(text[:2], text=text[3:].strip())
    if m := _CMD_RE.match(text):
        return Evidence("cmd", text=m.group("cmd").strip(), has_result=bool((m.group("result") or "").strip()))
    if m := _PATH_SYMBOL_RE.match(text):
        return Evidence("symbol", path=m.group("path"), text=m.group("name"))
    if m := _PATH_LINE_RE.match(text):
        return Evidence("path", path=m.group("path"), line=int(m.group("line")))
    if _STEP_ID_RE.match(text):
        return Evidence("step", text=text)
    return Evidence("unknown", text=text)


def supports(item: str) -> bool:
    """Does this kind of item back a claim? A `path:line`, a `path: symbol` or a command with its result do. A step id,
    a trace id or an event id only says that something happened in the run."""
    ev = parse_evidence(item)
    return ev.kind in ("path", "symbol") or (ev.kind == "cmd" and ev.has_result)


def _git(cwd: Path, *args: str) -> str | None:
    """stdout of a git command, None when it fails (missing repo, path or commit)."""
    try:
        done = subprocess.run(  # noqa: S603
            ["git", *args], cwd=cwd, capture_output=True, text=True, timeout=_GIT_TIMEOUT_S, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def file_at(cwd: Path, rev: str, path: str) -> str | None:
    """The text of `path` at `rev` in the git repo at `cwd`, None when it is not there."""
    if not path or path.startswith("/") or ".." in Path(path).parts:
        return None
    return _git(cwd, "show", f"{rev}:{path}")


@dataclass
class RunEvidence:
    """What evidence of one run can be checked against."""

    record: RunRecord
    run_dir: Path
    events_file: Path
    worktree: Path | None
    project_root: Path | None
    _trace_ids: set[str] | None = field(default=None, repr=False)
    _event_ids: set[str] | None = field(default=None, repr=False)
    _commands: str | None = field(default=None, repr=False)

    @property
    def run_key(self) -> str:
        return f"{self.record.ticket}/{self.record.seq}"

    @property
    def final_commit(self) -> str | None:
        for s in sorted(self.record.steps, key=lambda s: s.index, reverse=True):
            if s.commit:
                return s.commit
        return None

    def _step_dirs(self) -> list[Path]:
        root = self.run_dir / "steps"
        dirs = sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []
        retro = self.run_dir / "retro"
        return dirs + ([retro] if retro.is_dir() else [])

    def trace_ids(self) -> set[str]:
        if self._trace_ids is None:
            ids: set[str] = set()
            for d in self._step_dirs():
                for e in _jsonl(d / TRACE_JSONL):
                    if isinstance(e.get("id"), str):
                        ids.add(e["id"])
            self._trace_ids = ids
        return self._trace_ids

    def event_ids(self) -> set[str]:
        if self._event_ids is None:
            self._event_ids = {e["id"] for e in _jsonl(self.events_file) if isinstance(e.get("id"), str)}
        return self._event_ids

    def commands_text(self) -> str:
        """Every command the run ran: tool calls in the traces, and the commands of check steps and their logs."""
        if self._commands is None:
            parts: list[str] = []
            for d in self._step_dirs():
                for e in _jsonl(d / TRACE_JSONL):
                    if e.get("kind") == "tool_use" and isinstance(e.get("input"), dict):
                        parts.append(json.dumps(e["input"], ensure_ascii=False))
            for s in self.record.steps:
                if s.node_type == "check":
                    d = self.run_dir / "steps" / s.id
                    for name in ("command.txt", s.files.stdout or "stdout.log", s.files.stderr or "stderr.log"):
                        try:
                            parts.append((d / name).read_text(encoding="utf-8", errors="replace"))
                        except OSError:
                            continue
            self._commands = _norm(" ".join(parts))
        return self._commands


    def failure_step_ids(self) -> list[str]:
        """Ids of the steps a `failure` or `repair` learning may point at: failed check steps and Repair steps."""
        return [
            s.id for s in self.record.steps
            if (s.node_type == "check" and s.status == "failed") or s.node_type == "repair"
        ]

    def _step_text(self, step_id: str) -> str:
        """What one step ran and printed: its check command and logs, or its trace's tool calls."""
        d = self.run_dir / "steps" / step_id
        parts: list[str] = []
        step = next((s for s in self.record.steps if s.id == step_id), None)
        names = ["command.txt", (step.files.stdout if step else "") or "stdout.log", (step.files.stderr if step else "") or "stderr.log"]
        for name in names:
            try:
                parts.append((d / name).read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
        for e in _jsonl(d / TRACE_JSONL):
            if e.get("kind") == "tool_use" and isinstance(e.get("input"), dict):
                parts.append(json.dumps(e["input"], ensure_ascii=False))
        return _norm(" ".join(parts))

    def points_at_failure(self, item: str) -> bool:
        """Does this evidence item point at a failed check step or a Repair step of the run?"""
        ids = self.failure_step_ids()
        if not ids:
            return False
        ev = parse_evidence(item)
        if ev.kind == "step":
            return ev.text in ids
        if ev.kind == "tr":
            return any(
                e.get("id") == ev.text for sid in ids for e in _jsonl(self.run_dir / "steps" / sid / TRACE_JSONL)
            )
        if ev.kind == "cmd" and len(ev.text) >= 3:
            return any(_norm(ev.text) in self._step_text(sid) for sid in ids)
        return False


def _norm(text: str) -> str:
    return " ".join(text.replace('\\"', '"').replace("\\n", " ").split())


def _jsonl(path: Path) -> list[dict[str, Any]]:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict):
            out.append(e)
    return out


def run_evidence(paths: RuntimePaths, record: RunRecord) -> RunEvidence:
    wt = paths.worktree(record.ticket)
    return RunEvidence(
        record=record, run_dir=paths.run_dir(record.ticket, record.seq), events_file=paths.events(record.ticket, record.seq),
        worktree=wt if wt.is_dir() else None, project_root=paths.project.root,
    )


def _code_at_final(run: RunEvidence, path: str) -> str | None:
    """`path` in the run's worktree at the run's final commit (worktree HEAD without a commit; the project repo as a
    last resort when the worktree is gone)."""
    sha = run.final_commit
    if run.worktree is not None:
        text = file_at(run.worktree, sha or "HEAD", path)
        if text is not None or sha is None:
            return text
    if run.project_root is not None and sha is not None:
        return file_at(run.project_root, sha, path)
    return None


def check_evidence(item: str, run: RunEvidence) -> bool:
    """Does this evidence item hold for the run?"""
    ev = parse_evidence(item)
    if ev.kind in ("path", "symbol"):
        text = _code_at_final(run, ev.path)
        if text is None:
            return False
        if ev.kind == "symbol":
            return ev.text in text
        return ev.line >= 1 and ev.line <= text.count("\n") + (0 if text.endswith("\n") else 1)
    if ev.kind == "cmd":
        return len(ev.text) >= 3 and _norm(ev.text) in run.commands_text()
    if ev.kind == "tr":
        return ev.text in run.trace_ids()
    if ev.kind == "ev":
        return ev.text in run.event_ids()
    if ev.kind == "step":
        return any(s.id == ev.text for s in run.record.steps)
    return False


# ---- candidates and events -----------------------------------------------------------------------------


def _raw(vault: Vault, name: str) -> Path:
    return vault.path / "raw" / name


def _now(now: datetime | None) -> datetime:
    return now or datetime.now(timezone.utc)


def _iso(now: datetime) -> str:
    return now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _when(text: str) -> datetime | None:
    try:
        d = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def candidate_id(repo: str, title: str) -> str:
    return "c-" + hashlib.sha1(f"{repo}\n{title.strip().lower()}".encode()).hexdigest()[:8]  # noqa: S324


def load_candidates(vault: Vault) -> list[dict[str, Any]]:
    try:
        data = json.loads(_raw(vault, CANDIDATES).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = data.get("candidates") if isinstance(data, dict) else None
    return [c for c in items if isinstance(c, dict) and c.get("id")] if isinstance(items, list) else []


def _save_candidates(vault: Vault, items: list[dict[str, Any]]) -> None:
    path = _raw(vault, CANDIDATES)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, json.dumps({"candidates": items}, indent=1, ensure_ascii=False))


def open_candidates(vault: Vault, repo: str | None = None) -> list[dict[str, Any]]:
    return [c for c in load_candidates(vault) if repo is None or c.get("repo") == repo]


def log_event(vault: Vault, kind: str, repo: str | None, title: str, now: datetime | None = None, **extra: Any) -> None:
    """Append one count to `raw/.learning-events.jsonl` (best effort: the counter is never worth failing a retro)."""
    row = {"ts": _iso(_now(now)), "kind": kind, "repo": repo, "title": title[:120], **extra}
    try:
        path = _raw(vault, EVENTS)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError as exc:
        log.info("learning gate: cannot write the event log: %s", exc)


def stats(vault: Vault, repo: str | None = None, days: int = STATS_DAYS, now: datetime | None = None) -> LearningStats:
    """The last `days` days: proposed, dropped (no evidence), candidates waiting now, expired, qualified."""
    since = _now(now) - timedelta(days=days)
    counts = {"proposed": 0, "dropped": 0, "expired": 0, "noted": 0}
    for e in _jsonl(_raw(vault, EVENTS)):
        if repo is not None and e.get("repo") not in (repo, None):
            continue
        at = _when(str(e.get("ts") or ""))
        kind = e.get("kind")
        if at is not None and at >= since and kind in counts:
            counts[kind] += 1
    return LearningStats(
        proposed=counts["proposed"], dropped=counts["dropped"], candidates=len(open_candidates(vault, repo)),
        expired=counts["expired"], notes=counts["noted"],
    )


def expire(vault: Vault, now: datetime | None = None, days: int = EXPIRE_DAYS) -> list[dict[str, Any]]:
    """Remove candidates first seen more than `days` days ago and not confirmed since; returns them."""
    with vault.lock:
        items = load_candidates(vault)
        cutoff = _now(now) - timedelta(days=days)
        gone = [c for c in items if (_when(str(c.get("first_seen") or "")) or cutoff) < cutoff]
        if not gone:
            return []
        keep = [c for c in items if c not in gone]
        _save_candidates(vault, keep)
        for c in gone:
            log_event(vault, "expired", c.get("repo"), str(c.get("title") or ""), now)
        return gone


# ---- the gate ------------------------------------------------------------------------------------------


@dataclass
class Qualified:
    learning: Any  # RetroLearning
    evidence: list[str]  # the items that check out
    runs: int
    trigger: str
    kind: str = ""


@dataclass
class Gated:
    qualified: list[Qualified] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)  # titles
    waiting: list[str] = field(default_factory=list)  # titles of candidates
    expired: list[dict[str, Any]] = field(default_factory=list)


def gate(
    vault: Vault, repo: str, learnings: list[Any], run: RunEvidence, now: datetime | None = None,
) -> Gated:
    """Check the evidence, apply the bar. Candidates and the event log are updated (under the vault lock)."""
    out = Gated()
    with vault.lock:
        out.expired = expire(vault, now)
        items = load_candidates(vault)
        stamp = _iso(_now(now))
        for lr in learnings:
            log_event(vault, "proposed", repo, lr.title, now)
            good = [e for e in lr.evidence if check_evidence(e, run)]
            if not any(supports(e) for e in good):  # a step id or a trace reference alone proves nothing
                out.dropped.append(lr.title)
                log_event(vault, "dropped", repo, lr.title, now)
                continue
            if lr.trigger in ("failure", "repair") and not any(run.points_at_failure(e) for e in good):
                # no failed check or Repair step behind it (an error in the Coder's own work): an observation
                lr = lr.model_copy(update={"trigger": "observation"})
            if lr.trigger != "observation":
                out.qualified.append(Qualified(lr, good, 1, lr.trigger, lr.kind))
                log_event(vault, "noted", repo, lr.title, now)
                continue
            cand = next((c for c in items if c["id"] == lr.same_as and c.get("repo") == repo), None) if lr.same_as else None
            if cand is None:
                # a restated candidate of this repo by title is the same fact even when the retro forgot `same_as`
                cid = candidate_id(repo, lr.title)
                cand = next((c for c in items if c["id"] == cid), None)
            if cand is None:
                items.append({
                    "id": candidate_id(repo, lr.title), "repo": repo, "title": lr.title, "body_md": lr.body_md,
                    "destination": lr.destination, "evidence": good, "runs": [run.run_key], "first_seen": stamp,
                    "last_seen": stamp, "trigger": lr.trigger, "kind": lr.kind,
                })
                out.waiting.append(lr.title)
                log_event(vault, "candidate", repo, lr.title, now)
                continue
            runs = [r for r in cand.get("runs") or [] if isinstance(r, str)]
            if run.run_key in runs:  # the same run again is not a second run
                if lr.title not in out.waiting:
                    out.waiting.append(str(cand.get("title") or lr.title))
                continue
            runs.append(run.run_key)
            merged = list(dict.fromkeys([*(cand.get("evidence") or []), *good]))[:3]
            items.remove(cand)
            out.qualified.append(Qualified(lr, merged, len(runs), lr.trigger, lr.kind))
            log_event(vault, "noted", repo, lr.title, now)
        _save_candidates(vault, items)
    return out
