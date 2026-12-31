"""The bar a retro learning clears before it reaches the librarian (docs/brain.md §3).

1. Every learning cites 1-3 evidence items; the runtime checks them mechanically (`check_evidence`): a `path:line` must
   exist in the run's worktree at its final commit, a command must appear in the run's trace, an id must exist in the run.
   At least one item that checks out must also *support* the claim (`supports`): a `path:line` (or `path: symbol`) or a
   command with its result. A step id, `tr:` or `ev:` alone does not. Otherwise the learning is dropped
   ("dropped: evidence not found").
2. `failure` and `repair` qualify at once only when a check step of the run failed or a Repair step ran and an
   evidence item points at that step (`points_at_failure`); otherwise the learning is an `observation` (an error in the
   Coder's own work is not a failed check). `answer` learnings qualify at once. An `observation` of a kind made once
   (`NO_SECOND_RUN_KINDS`: decision, convention, architecture) qualifies at once too, when its evidence checks out;
   the approval of the brain diff is its check. Any other `observation` becomes a *candidate* in `raw/.candidates.json`
   and qualifies when a second run reports it (`same_as`). A candidate expires when both `EXPIRE_DAYS` and the repo's
   next `EXPIRE_RUNS` finished runs have passed since it was first seen (`raw/.run-counts.json` counts the runs), and
   never later than `HARD_CAP_DAYS`. `requalify_open` moves the open candidates of the kinds above once.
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

from .. import brain, brain_index, features
from ..brain import Vault
from ..schemas import NO_SECOND_RUN_KINDS, KindStats, LearningStats, RunRecord
from ..util import atomic_write
from . import learning_match, learning_route
from .paths import TRACE_JSONL, RuntimePaths
from .redact import Redactor, default_redactor
from ..vcs import git_safe

log = logging.getLogger("mifal.learning_gate")

CANDIDATES = ".candidates.json"  # under raw/
EVENTS = ".learning-events.jsonl"  # under raw/
RUN_COUNTS = ".run-counts.json"  # under raw/: {repo: {"n": finished runs seen by the gate, "last": run key}}
BAR_MARKER = ".bar-by-kind.json"  # under raw/: the repos whose open candidates were checked against the bar by kind
EXPIRE_DAYS = 30
EXPIRE_RUNS = 20  # a candidate also waits for the repo's next 20 finished runs
HARD_CAP_DAYS = 180  # ... but never longer than this
STATS_DAYS = 30
MIN_RATE_COUNT = 5  # a confirmation rate needs at least this many candidates
STATS_WINDOWS = (30, 90)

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
    result: str = ""  # the text after `→` of a command item


def parse_evidence(item: str) -> Evidence:
    text = " ".join(item.split())
    if text[:3] in ("tr:", "ev:") and len(text) > 3:
        return Evidence(text[:2], text=text[3:].strip())
    if m := _CMD_RE.match(text):
        res = (m.group("result") or "").strip()
        return Evidence("cmd", text=m.group("cmd").strip(), has_result=bool(res), result=res)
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
        done = git_safe.run(  # noqa: S603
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
    _command_list: list[str] | None = field(default=None, repr=False)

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

    def command_list(self) -> list[str]:
        """Every command of the run on its own, normalised (`norm_cmd`): each Bash command of the traces, its `&&` / `;`
        / pipe segments, and the commands of the check steps."""
        if self._command_list is None:
            raw: list[str] = []
            for d in self._step_dirs():
                for e in _jsonl(d / TRACE_JSONL):
                    inp = e.get("input")
                    if e.get("kind") == "tool_use" and isinstance(inp, dict) and isinstance(inp.get("command"), str):
                        raw.append(inp["command"])
            for s in self.record.steps:
                if s.node_type == "check":
                    try:
                        raw.append((self.run_dir / "steps" / s.id / "command.txt").read_text(encoding="utf-8", errors="replace"))
                    except OSError:
                        continue
            out: list[str] = []
            for c in raw:
                out.append(norm_cmd(c))
                out.extend(norm_cmd(seg) for seg in _SEGMENT_RE.split(c))
            self._command_list = [c for c in dict.fromkeys(out) if c]
        return self._command_list

    def failure_text(self) -> str:
        """What failed in the run: the output of the failed check steps and the results of tool calls that errored."""
        parts: list[str] = []
        for s in self.record.steps:
            if s.node_type == "check" and s.status == "failed":
                d = self.run_dir / "steps" / s.id
                for name in (s.files.stdout or "stdout.log", s.files.stderr or "stderr.log"):
                    try:
                        parts.append((d / name).read_text(encoding="utf-8", errors="replace")[-6000:])
                    except OSError:
                        continue
        for d in self._step_dirs():
            for e in _jsonl(d / TRACE_JSONL):
                if e.get("kind") == "tool_result" and e.get("is_error") and isinstance(e.get("text"), str):
                    parts.append(e["text"][:2000])
        return "\n".join(parts)

    def failed_checks(self) -> list[tuple[str, str]]:
        """(command, output tail) of each failed check step."""
        out: list[tuple[str, str]] = []
        for s in self.record.steps:
            if s.node_type == "check" and s.status == "failed":
                d = self.run_dir / "steps" / s.id
                texts = []
                for name in ("command.txt", s.files.stdout or "stdout.log", s.files.stderr or "stderr.log"):
                    try:
                        texts.append((d / name).read_text(encoding="utf-8", errors="replace"))
                    except OSError:
                        texts.append("")
                out.append((texts[0], (texts[1] + "\n" + texts[2])[-3000:]))
        return out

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


_SEGMENT_RE = re.compile(r"\s*(?:&&|;|\|\|?)\s*")
_CD_RE = re.compile(r"^\(?\s*cd\s+\S+\s*(?:&&|;)\s*")
_PREFIX_RE = re.compile(r"^(?:[A-Za-z_]\w*=\S*|env|-u\s+\w+|-i|uv\s+run|\(|cd\s+\S+\s*&&)\s+")


def norm_cmd(cmd: str) -> str:
    """A command without what does not change what it runs: `cd <dir> &&` prefixes, env assignments (`FOO=bar `,
    `env -u X `), `uv run`, quotes and extra whitespace."""
    text = " ".join(cmd.replace("\\\n", " ").split())
    prev = None
    while prev != text:
        prev = text
        text = _CD_RE.sub("", text)
        text = _PREFIX_RE.sub("", text).lstrip("( ")
    return text.replace('"', "").replace("'", "").replace("`", "").strip()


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


@dataclass(frozen=True)
class EvidenceResult:
    """One evidence item and what the check said: `reason` is a stable code (`REASONS`); "" when the item holds."""

    item: str
    ok: bool
    reason: str = ""

    def describe(self) -> str:
        return f"{self.item} ({REASONS.get(self.reason, self.reason)})" if not self.ok else self.item


#: the codes of `EvidenceResult.reason` and what each says
REASONS = {
    "file_missing": "the file is not in the worktree at the final commit",
    "line_past_end": "the line is past the end of the file",
    "symbol_missing": "the symbol is not in the file",
    "command_not_in_trace": "the command is not in any trace or check of the run",
    "id_unknown": "the id is not in this run",
    "no_evidence": "no evidence given",
    "unparseable": "not a path:line, a command or a run id",
    "no_support": "only run ids, nothing that supports the claim",
    "line_moved": "the line is gone but the file exists: kept as the file",
    **learning_route.REASONS,  # duration, flaky_registry, tool_explains: where the learning goes instead of a note
}


def explain_evidence(item: str, run: RunEvidence) -> EvidenceResult:
    """Does this evidence item hold for the run, and if not, why? A `path:line` whose file exists but whose line is
    gone holds as the path (`line_moved`): the file is still the evidence."""
    ev = parse_evidence(item)
    if ev.kind in ("path", "symbol"):
        text = _code_at_final(run, ev.path)
        if text is None:
            return EvidenceResult(item, False, "file_missing")
        if ev.kind == "symbol":
            return EvidenceResult(item, True) if ev.text in text else EvidenceResult(item, False, "symbol_missing")
        last = text.count("\n") + (0 if text.endswith("\n") else 1)
        return EvidenceResult(item, True) if 1 <= ev.line <= last else EvidenceResult(item, True, "line_moved")
    if ev.kind == "cmd":
        if len(ev.text) >= 3 and (_norm(ev.text) in run.commands_text() or _cmd_in_list(ev.text, run)):
            return EvidenceResult(item, True)
        return EvidenceResult(item, False, "command_not_in_trace")
    if ev.kind == "tr":
        return EvidenceResult(item, ev.text in run.trace_ids(), "" if ev.text in run.trace_ids() else "id_unknown")
    if ev.kind == "ev":
        return EvidenceResult(item, ev.text in run.event_ids(), "" if ev.text in run.event_ids() else "id_unknown")
    if ev.kind == "step":
        known = any(s.id == ev.text for s in run.record.steps)
        return EvidenceResult(item, known, "" if known else "id_unknown")
    return EvidenceResult(item, False, "unparseable")


def _cmd_in_list(command: str, run: RunEvidence) -> bool:
    want = norm_cmd(command)
    return len(want) >= 3 and any(want in c for c in run.command_list())


def check_evidence(item: str, run: RunEvidence) -> bool:
    """Does this evidence item hold for the run?"""
    return explain_evidence(item, run).ok


@dataclass
class Verdict:
    """What the gate makes of one learning's evidence: each item, the ones that hold, and whether one of them supports."""

    results: list[EvidenceResult]
    good: list[str]
    supported: bool

    @property
    def reasons(self) -> list[str]:
        """The distinct codes of why the learning would be dropped; [] when it passes."""
        if self.supported:
            return []
        codes = [r.reason for r in self.results if not r.ok]
        return list(dict.fromkeys(codes)) or ["no_support"]

    def failures(self) -> list[EvidenceResult]:
        return [r for r in self.results if not r.ok] or [EvidenceResult(r.item, False, "no_support") for r in self.results]


def evaluate(learning: Any, run: RunEvidence) -> Verdict:
    """Check every evidence item of a learning (pure: nothing is written)."""
    results = [explain_evidence(e, run) for e in learning.evidence]
    good = [parse_evidence(r.item).path if r.reason == "line_moved" else r.item for r in results if r.ok]
    return Verdict(results, good, any(supports(r.item) for r in results if r.ok))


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


def _save_candidates(vault: Vault, items: list[dict[str, Any]], redactor: Redactor | None = None) -> None:
    """Write the candidates (title, body and evidence redacted: a secret must not sit in plain text in the vault)."""
    items = (redactor or default_redactor()).obj(items)
    path = _raw(vault, CANDIDATES)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, json.dumps({"candidates": items}, indent=1, ensure_ascii=False))


def open_candidates(vault: Vault, repo: str | None = None) -> list[dict[str, Any]]:
    return [c for c in load_candidates(vault) if repo is None or _is_mine(c, repo)]


def _is_mine(cand: dict[str, Any], repo: str) -> bool:
    """A candidate of `repo`, or a machine fact (no repo): a fact about the machine belongs to every repo."""
    return cand.get("repo") in (repo, "", None)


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


def _kind_of(e: dict[str, Any]) -> str:
    return str(e.get("learning_kind") or "unknown")


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    v = sorted(values)
    mid = len(v) // 2
    return v[mid] if len(v) % 2 else (v[mid - 1] + v[mid]) / 2


def kind_stats(vault: Vault, repo: str | None = None, now: datetime | None = None) -> dict[str, dict[str, KindStats]]:
    """Per window (30 and 90 days) and per kind of learning: proposed, candidates, confirmed, expired, the confirmation
    rate (None below `MIN_RATE_COUNT` candidates) and the median days to confirmation."""
    events = [
        e for e in _jsonl(_raw(vault, EVENTS))
        if (repo is None or e.get("repo") in (repo, None)) and e.get("kind") in ("proposed", "candidate", "confirmed", "expired")
    ]
    out: dict[str, dict[str, KindStats]] = {}
    for days in STATS_WINDOWS:
        since = _now(now) - timedelta(days=days)
        rows: dict[str, dict[str, Any]] = {}
        for e in events:
            at = _when(str(e.get("ts") or ""))
            if at is None or at < since:
                continue
            row = rows.setdefault(_kind_of(e), {"proposed": 0, "candidate": 0, "confirmed": 0, "expired": 0, "ages": []})
            row[e["kind"]] += 1
            if e["kind"] == "confirmed" and isinstance(e.get("age_s"), (int, float)):
                row["ages"].append(float(e["age_s"]) / 86400)
        out[str(days)] = {}
        for k, r in sorted(rows.items()):
            decided = r["confirmed"] + r["expired"]
            rate = round(r["confirmed"] / decided, 2) if decided and r["candidate"] >= MIN_RATE_COUNT else None
            med = _median(r["ages"])
            out[str(days)][k] = KindStats(
                proposed=r["proposed"], candidates=r["candidate"], confirmed=r["confirmed"], expired=r["expired"],
                rate=rate, median_days_to_confirm=round(med, 1) if med is not None else None,
            )
    return out


def rates_line(vault: Vault, repo: str | None = None, now: datetime | None = None) -> str:
    """One line for the retro's brief: which kinds of learnings got confirmed over the last 90 days; "" without data."""
    parts = []
    for k, s in kind_stats(vault, repo, now).get("90", {}).items():
        if k == "unknown":
            continue
        parts.append(f"{k} {s.confirmed}/{s.confirmed + s.expired} confirmed" if s.rate is not None
                     else f"{k} {s.candidates} candidates (too few to rate)")
    return "Confirmation by kind of learning, last 90 days: " + "; ".join(parts) + "." if parts else ""


def stats(vault: Vault, repo: str | None = None, days: int = STATS_DAYS, now: datetime | None = None) -> LearningStats:
    """The last `days` days: proposed, dropped (no evidence), candidates waiting now, expired, qualified."""
    since = _now(now) - timedelta(days=days)
    counts = {"proposed": 0, "dropped": 0, "expired": 0, "noted": 0, "restated": 0}
    by_reason: dict[str, int] = {}
    for e in _jsonl(_raw(vault, EVENTS)):
        if repo is not None and e.get("repo") not in (repo, None):
            continue
        at = _when(str(e.get("ts") or ""))
        kind = e.get("kind")
        if at is not None and at >= since and kind in counts:
            counts[kind] += 1
            if kind == "dropped":
                for code in e.get("reasons") or ["unknown"]:
                    by_reason[str(code)] = by_reason.get(str(code), 0) + 1
    return LearningStats(
        proposed=counts["proposed"], dropped=counts["dropped"], candidates=len(open_candidates(vault, repo)),
        expired=counts["expired"], notes=counts["noted"], restated=counts["restated"], dropped_by_reason=dict(sorted(by_reason.items())),
        expiring_this_week=len(expiring(vault, repo, now=now)), by_kind=kind_stats(vault, repo, now),
    )


# ---- the run counter and the expiry --------------------------------------------------------------------


def _run_counts(vault: Vault) -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(_raw(vault, RUN_COUNTS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}


def run_count(vault: Vault, repo: str) -> int:
    """How many finished runs of `repo` the gate has seen."""
    n = _run_counts(vault).get(repo, {}).get("n")
    return n if isinstance(n, int) else 0


def count_run(vault: Vault, repo: str, run_key: str) -> int:
    """Count one finished run of `repo` (the same run twice counts once, so a retro retry does not); returns the count."""
    with vault.lock:
        counts = _run_counts(vault)
        row = counts.get(repo, {})
        n = row.get("n") if isinstance(row.get("n"), int) else 0
        if row.get("last") != run_key:
            n += 1
            counts[repo] = {"n": n, "last": run_key}
            path = _raw(vault, RUN_COUNTS)
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(path, json.dumps(counts, indent=1))
        return n


def _clock_repo(cand: dict[str, Any]) -> str:
    """The repo whose runs a candidate waits for: its own, or for a machine fact the first repo that saw it."""
    repos = [r for r in cand.get("repos") or [] if isinstance(r, str)]
    return str(cand.get("repo") or (repos[0] if repos else ""))


def runs_left(cand: dict[str, Any], vault: Vault) -> int:
    """Finished runs of the repo a candidate still has to wait for (`EXPIRE_RUNS` while its run clock has not started)."""
    base = cand.get("runs_at_first_seen")
    if not isinstance(base, int):
        return EXPIRE_RUNS
    return max(0, EXPIRE_RUNS - (run_count(vault, _clock_repo(cand)) - base))


def expires_at(cand: dict[str, Any]) -> datetime | None:
    """The day a candidate can expire at the earliest (`EXPIRE_DAYS` after first seen); it also needs `runs_left` == 0."""
    seen = _when(str(cand.get("first_seen") or ""))
    return seen + timedelta(days=EXPIRE_DAYS) if seen else None


def _is_expired(cand: dict[str, Any], vault: Vault, now: datetime | None) -> bool:
    seen = _when(str(cand.get("first_seen") or ""))
    if seen is None:
        return False
    age = _now(now) - seen
    if age >= timedelta(days=HARD_CAP_DAYS):
        return True
    return age > timedelta(days=EXPIRE_DAYS) and isinstance(cand.get("runs_at_first_seen"), int) and runs_left(cand, vault) == 0


def _start_run_clocks(vault: Vault, items: list[dict[str, Any]]) -> bool:
    """Candidates from before the run counter get the repo's count as the start of their run clock; True if any changed."""
    changed = False
    for c in items:
        if not isinstance(c.get("runs_at_first_seen"), int):
            c["runs_at_first_seen"] = run_count(vault, _clock_repo(c))
            changed = True
    return changed


def expiring(vault: Vault, repo: str | None = None, days: int = 7, now: datetime | None = None) -> list[dict[str, Any]]:
    """The open candidates of `repo` that can expire within `days` days: the days are nearly through and so are the runs."""
    limit = _now(now) + timedelta(days=days)
    out = []
    for c in open_candidates(vault, repo):
        seen = _when(str(c.get("first_seen") or ""))
        if seen is None:
            continue
        if seen + timedelta(days=HARD_CAP_DAYS) <= limit or ((at := expires_at(c)) is not None and at <= limit and runs_left(c, vault) == 0):
            out.append(c)
    return out


def take_candidate(
    vault: Vault, repo: str, cid: str, now: datetime | None = None, how: str = "dropped_by_person",
) -> dict[str, Any] | None:
    """Remove the open candidate `cid` of `repo` and log why; None when there is none (a second call finds nothing)."""
    with vault.lock:
        items = load_candidates(vault)
        cand = next((c for c in items if c["id"] == cid and _is_mine(c, repo)), None)
        if cand is None:
            return None
        _save_candidates(vault, [c for c in items if c is not cand])
        log_event(vault, how, repo, str(cand.get("title") or ""), now, learning_kind=cand.get("kind"))
        return cand


def _expired_in(vault: Vault, items: list[dict[str, Any]], repo: str | None, now: datetime | None) -> list[dict[str, Any]]:
    return [c for c in items if (repo is None or _is_mine(c, repo)) and _is_expired(c, vault, now)]


def expired_candidates(vault: Vault, repo: str | None = None, now: datetime | None = None) -> list[dict[str, Any]]:
    """The candidates (of `repo`, or of every repo) whose waiting window is over. Changes nothing."""
    with vault.lock:
        return _expired_in(vault, load_candidates(vault), repo, now)


def expire(vault: Vault, now: datetime | None = None, repo: str | None = None) -> list[dict[str, Any]]:
    """Remove the candidates whose window is over (`EXPIRE_DAYS` and `EXPIRE_RUNS` runs passed, or `HARD_CAP_DAYS`);
    returns them. With `repo`, only that repo's candidates are removed and logged."""
    with vault.lock:
        items = load_candidates(vault)
        started = _start_run_clocks(vault, items)
        gone = _expired_in(vault, items, repo, now)
        if not gone and not started:
            return []
        keep = [c for c in items if c not in gone]
        _save_candidates(vault, keep)
        for c in gone:
            log_event(vault, "expired", _clock_repo(c) or None, str(c.get("title") or ""), now, learning_kind=c.get("kind"))
        return gone


# ---- the gate ------------------------------------------------------------------------------------------


@dataclass
class Qualified:
    learning: Any  # RetroLearning
    evidence: list[str]  # the items that check out
    runs: int
    trigger: str
    kind: str = ""
    how: str = ""  # "" | same_as | restated | trace | failure_search (a second run) | kind_bar | new_bar (no second run needed)
    scope: str = ""  # "" (the repo) | "machine": a fact about the machine, seen in `repos`
    repos: list[str] = field(default_factory=list)
    #: the runs (`ticket/seq`) behind it: the earlier runs of a confirmed candidate, then this one (provenance for Auto)
    run_keys: list[str] = field(default_factory=list)


@dataclass
class Gated:
    qualified: list[Qualified] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)  # titles
    waiting: list[str] = field(default_factory=list)  # titles of candidates
    expired: list[dict[str, Any]] = field(default_factory=list)
    dropped_why: dict[str, list[EvidenceResult]] = field(default_factory=dict)  # title -> the items that failed
    matched: list[tuple[str, str]] = field(default_factory=list)  # (new learning's title, what it restated)


SIGNATURE_TOKENS = 8
_MATCH_SHARE = 0.6


def make_signature(title: str, evidence: list[str]) -> list[str]:
    """The words that identify a candidate in a later run's failures: the longest distinctive words of its title and of
    the error text of its command evidence."""
    toks = brain_index._tokens(title)  # noqa: SLF001
    for item in evidence:
        ev = parse_evidence(item)
        if ev.kind == "cmd" and ev.result:
            toks |= brain_index._tokens(ev.result)  # noqa: SLF001
    return sorted(toks, key=lambda t: (-len(t), t))[:SIGNATURE_TOKENS]


def matches_trace(signature: list[str], failure_text: str) -> bool:
    """Do at least two words of the signature, and 60% of them, show up in the failing text of a run?"""
    if len(signature) < 2:
        return False
    seen = brain_index._tokens(failure_text)  # noqa: SLF001
    hit = sum(1 for t in signature if t in seen)
    return hit >= 2 and hit >= _MATCH_SHARE * len(signature)


def matches_failure(cand: dict[str, Any], command: str, tail: str) -> bool:
    """Would the failure search (`brain_index.failure_notes`) have matched this candidate had it been a note? It builds
    its query from the failed command's words and the most frequent words of the last output lines; three of them in
    the candidate's title and body is a match."""
    lines = [ln for ln in tail.splitlines() if ln.strip()][-20:]
    text = " ".join(lines).lower()
    counts = {tok: text.count(tok) for tok in brain_index._tokens(text)}  # noqa: SLF001
    err = sorted(counts, key=lambda t: (-counts[t], t))[: brain_index._FAILURE_TOKENS]  # noqa: SLF001
    words = set(sorted(brain_index._tokens(command))[: brain_index._FAILURE_TOKENS]) | set(err)  # noqa: SLF001
    mine = brain_index._tokens(f"{cand.get('title', '')} {cand.get('body_md', '')}")  # noqa: SLF001
    return len(words & mine) >= 3


def confirm_by_trace(items: list[dict[str, Any]], repo: str, run: RunEvidence) -> list[tuple[dict[str, Any], str]]:
    """The open candidates of `repo` that this run confirms without a retro restating them: (candidate, how). `trace`:
    the candidate's signature shows up in the run's failures; `failure_search`: a failed check's command and output
    would have matched it. A candidate first seen in this very run is not a second run."""
    failing = run.failure_text()
    checks = run.failed_checks()
    out: list[tuple[dict[str, Any], str]] = []
    for c in items:
        if not _is_mine(c, repo) or run.run_key in (c.get("runs") or []):
            continue
        sig = c.get("signature") or make_signature(str(c.get("title") or ""), list(c.get("evidence") or []))
        if failing and matches_trace(list(sig), failing):
            out.append((c, "trace"))
        elif any(matches_failure(c, cmd, tail) for cmd, tail in checks):
            out.append((c, "failure_search"))
    return out


def _age_s(cand: dict[str, Any], now: datetime | None) -> float:
    seen = _when(str(cand.get("first_seen") or ""))
    return max(0.0, (_now(now) - seen).total_seconds()) if seen else 0.0


def _machine_scope(cand: dict[str, Any], repo: str) -> tuple[str, list[str]]:
    """("machine", every repo that saw it) for a candidate that is a fact about the machine, else ("", [])."""
    if cand.get("scope") != "machine":
        return "", []
    return "machine", list(dict.fromkeys([*(str(r) for r in cand.get("repos") or []), repo]))


RECENT_DAYS = 90


def _note_docs(vault: Vault, repo: str) -> list[learning_match.Doc]:
    """The merged notes of `repo` and of `topics/`, with their evidence, ready to compare."""
    docs: list[learning_match.Doc] = []
    try:
        notes = brain_index.list_notes(vault)
    except Exception:  # noqa: BLE001 - matching is a help: a broken index must not stop the gate
        log.exception("learning gate: cannot list the notes")
        return docs
    for n in notes:
        if not (n.path.startswith(f"repos/{repo}/") or n.path.startswith("topics/")):
            continue
        meta, body = brain.split_frontmatter(vault.read_note(n.path))
        docs.append(learning_match.Doc("note", n.id, n.title, body, tuple(brain_index.evidence_of(meta, body))))
    return docs


def _recent_titles(vault: Vault, repo: str, now: datetime | None) -> list[learning_match.Doc]:
    """The titles noted in the last `RECENT_DAYS` days (a note still pending approval, or retired since)."""
    since = _now(now) - timedelta(days=RECENT_DAYS)
    out: dict[str, learning_match.Doc] = {}
    for e in _jsonl(_raw(vault, EVENTS)):
        at = _when(str(e.get("ts") or ""))
        if e.get("kind") == "noted" and at is not None and at >= since and e.get("repo") in (repo, None, ""):
            title = str(e.get("title") or "")
            out.setdefault(title, learning_match.Doc("recent", title, title))
    return list(out.values())


def _match_docs(
    vault: Vault, repo: str, items: list[dict[str, Any]], now: datetime | None,
) -> list[learning_match.Doc]:
    """What a learning is compared with, in order: the open candidates of the repo and the machine facts (one this very
    run opened matches too, and the gate does not count it as a second run), the notes, the recent titles."""
    cands = [
        learning_match.Doc("candidate", c["id"], str(c.get("title") or ""), str(c.get("body_md") or ""), tuple(c.get("evidence") or []))
        for c in items if _is_mine(c, repo)
    ]
    return cands + _note_docs(vault, repo) + _recent_titles(vault, repo, now)


def record_restated(
    vault: Vault, doc: learning_match.Doc, run_key: str, repo: str, machine: bool, now: datetime | None = None,
) -> None:
    """A learning restated a note (or a title noted lately): the note gets the sighting (`runs` + 1 and
    `last_confirmed`; a machine fact in `topics/` also lists the repo) and the event `restated` is logged. Once per run.
    A note with a change waiting for approval is not touched (the sighting is only logged): writing the merged branch
    would conflict with it."""
    if doc.kind == "note":
        rel = f"{doc.ref}.md"
        text = vault.read_note(rel)
        meta, body = brain.split_frontmatter(text)
        seen = [r for r in meta.get("restated_runs") or [] if isinstance(r, str)]
        if run_key in seen:
            return
        pending = vault.git("diff", "--name-only", f"{brain.MAIN}...{brain.PENDING}", "--", rel, check=False).strip()
        if text and not pending:
            try:
                runs = int(meta.get("runs") or 1)
            except (TypeError, ValueError):
                runs = 1
            meta.update({"runs": runs + 1, "last_confirmed": _iso(_now(now))[:10], "restated_runs": [*seen, run_key][-20:]})
            if machine and rel.startswith("topics/"):
                meta["repos"] = list(dict.fromkeys([*(meta.get("repos") or []), repo]))
            vault.write_main(rel, brain.make_note(meta, body), f"Restated {rel}: seen again in {run_key}")
        log_event(vault, "restated", repo, doc.title, now, note=doc.ref, run=run_key)
        return
    log_event(vault, "restated", repo, doc.title, now, run=run_key)


def _candidate_learning(c: dict[str, Any]) -> Any | None:
    from ..schemas import RetroLearning

    try:
        return RetroLearning.model_validate({
            "title": c.get("title") or "", "body_md": c.get("body_md") or "",
            "destination": c.get("destination") or "claude_md", "trigger": "observation",
            "kind": c.get("kind") or "convention", "evidence": list(c.get("evidence") or [])[:3],
        })
    except ValueError:
        return None


def requalify_open(vault: Vault, repo: str, now: datetime | None = None) -> list[Qualified]:
    """The one-time pass of the bar by kind: the open candidates of `repo` of a kind that no longer waits
    (`NO_SECOND_RUN_KINDS`) qualify now. Candidates without a `kind` stay. Runs once per repo (`raw/.bar-by-kind.json`)."""
    with vault.lock:
        marker = _raw(vault, BAR_MARKER)
        try:
            done = json.loads(marker.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            done = []
        if not isinstance(done, list):
            done = []
        if repo in done:
            return []
        items = load_candidates(vault)
        moved = [c for c in items if _is_mine(c, repo) and c.get("kind") in NO_SECOND_RUN_KINDS]
        out: list[Qualified] = []
        keep = list(items)
        for c in moved:
            lr = _candidate_learning(c)
            if lr is None:
                continue
            keep.remove(c)
            runs = [r for r in c.get("runs") or [] if isinstance(r, str)]
            out.append(Qualified(
                lr, list(c.get("evidence") or []), max(1, len(runs)), "observation", lr.kind, "new_bar", run_keys=runs))
            seen = _when(str(c.get("first_seen") or ""))
            age_s = max(0.0, (_now(now) - seen).total_seconds()) if seen else 0.0
            log_event(vault, "noted", repo, lr.title, now, learning_kind=lr.kind)
            log_event(vault, "confirmed", repo, lr.title, now, how="new_bar", learning_kind=lr.kind, age_s=age_s)
        if len(keep) != len(items):
            _save_candidates(vault, keep)
        marker.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(marker, json.dumps([*done, repo]))
        return out


def gate(
    vault: Vault, repo: str, learnings: list[Any], run: RunEvidence, now: datetime | None = None,
    redactor: Redactor | None = None, engine: Any = None,
) -> Gated:
    """Check the evidence, apply the bar. Candidates and the event log are updated (under the vault lock). `engine` is
    the repo's database: the flaky-test registry lives there (without it that routing is skipped)."""
    out = Gated()
    with vault.lock:
        n_runs = count_run(vault, repo, run.run_key)
        out.qualified.extend(requalify_open(vault, repo, now))
        out.expired = expire(vault, now, repo=repo)
        items = load_candidates(vault)
        stamp = _iso(_now(now))
        confirmed_ids: set[str] = set()
        for cand, how in confirm_by_trace(items, repo, run):  # a later run's failures confirm it: no restating needed
            lr = _candidate_learning(cand)
            if lr is None:
                continue
            runs = [r for r in cand.get("runs") or [] if isinstance(r, str)] + [run.run_key]
            items.remove(cand)
            confirmed_ids.add(cand["id"])
            out.qualified.append(Qualified(
                lr, list(cand.get("evidence") or []), len(runs), "observation", lr.kind, how,
                *_machine_scope(cand, repo), run_keys=runs))
            log_event(vault, "noted", repo, lr.title, now, learning_kind=lr.kind)
            log_event(vault, "confirmed", repo, lr.title, now, how=how, learning_kind=lr.kind, age_s=_age_s(cand, now))
        for lr in learnings:
            log_event(vault, "proposed", repo, lr.title, now, learning_kind=lr.kind)
            verdict = evaluate(lr, run)
            good = verdict.good
            if not verdict.supported:  # a step id or a trace reference alone proves nothing
                out.dropped.append(lr.title)
                out.dropped_why[lr.title] = verdict.failures()
                log_event(vault, "dropped", repo, lr.title, now, reasons=verdict.reasons)
                continue
            routed = learning_route.route(lr, run, engine, _now(now))  # a duration, a known flaky test, an error the tool explains
            if routed is not None:
                out.dropped.append(lr.title)
                out.dropped_why[lr.title] = [EvidenceResult(lr.title, False, routed.reason)]
                log_event(vault, "dropped", repo, lr.title, now, reasons=[routed.reason])
                continue
            lr = learning_route.link_flaky(lr)
            machine = learning_match.is_machine_fact(lr.kind, good)
            if lr.same_as in confirmed_ids or candidate_id("" if machine else repo, lr.title) in confirmed_ids:
                continue  # restates a candidate this run already confirmed
            if lr.trigger in ("failure", "repair") and not any(run.points_at_failure(e) for e in good):
                # no failed check or Repair step behind it (an error in the Coder's own work): an observation
                lr = lr.model_copy(update={"trigger": "observation"})
            if lr.trigger != "observation":
                out.qualified.append(Qualified(lr, good, 1, lr.trigger, lr.kind))
                log_event(vault, "noted", repo, lr.title, now, learning_kind=lr.kind)
                continue
            cand = next((c for c in items if c["id"] == lr.same_as and _is_mine(c, repo)), None) if lr.same_as else None
            how = "same_as"
            if cand is None:
                # a restated candidate of this repo by title is the same fact even when the retro forgot `same_as`
                cid = candidate_id("" if machine else repo, lr.title)
                cand = next((c for c in items if c["id"] == cid), None)
            if cand is None:
                # the same fact in other words: an open candidate (second run), a note or a recent title (a sighting)
                hit = learning_match.find_match(lr, good, _match_docs(vault, repo, items, now))
                if hit is not None and hit.doc.kind == "candidate":
                    cand = next((c for c in items if c["id"] == hit.doc.ref), None)
                    how = "restated"
                elif hit is not None:
                    try:
                        record_restated(vault, hit.doc, run.run_key, repo, machine, now)
                    except Exception:  # the sighting is best-effort: it must not cost the run its digest
                        log.exception("could not record a sighting of %s", hit.doc.ref)
                    out.matched.append((lr.title, hit.doc.ref if hit.doc.kind == "note" else hit.doc.title))
                    continue
            if cand is None and lr.kind in NO_SECOND_RUN_KINDS:
                # made once, never seen twice: the checked evidence is the bar, a person's approval of the diff the check
                out.qualified.append(Qualified(lr, good, 1, "observation", lr.kind, "kind_bar"))
                log_event(vault, "noted", repo, lr.title, now, learning_kind=lr.kind)
                log_event(vault, "confirmed", repo, lr.title, now, how="kind_bar", learning_kind=lr.kind, age_s=0.0)
                continue
            if cand is None:
                items.append({
                    "id": candidate_id("" if machine else repo, lr.title), "repo": "" if machine else repo,
                    "title": lr.title, "body_md": lr.body_md,
                    "destination": lr.destination, "evidence": good, "runs": [run.run_key], "first_seen": stamp,
                    "last_seen": stamp, "trigger": lr.trigger, "kind": lr.kind, "runs_at_first_seen": n_runs,
                    "signature": make_signature(lr.title, lr.evidence),
                    **({"scope": "machine", "repos": [repo]} if machine else {}),
                })
                out.waiting.append(lr.title)
                log_event(vault, "candidate", repo, lr.title, now, learning_kind=lr.kind)
                continue
            runs = [r for r in cand.get("runs") or [] if isinstance(r, str)]
            if run.run_key in runs:  # the same run again is not a second run
                if lr.title not in out.waiting:
                    out.waiting.append(str(cand.get("title") or lr.title))
                continue
            runs.append(run.run_key)
            merged = list(dict.fromkeys([*(cand.get("evidence") or []), *good]))[:3]
            items.remove(cand)
            if how == "restated":
                out.matched.append((lr.title, str(cand.get("title") or "")))
            scope, repos = _machine_scope(cand, repo)
            out.qualified.append(Qualified(lr, merged, len(runs), lr.trigger, lr.kind, how, scope, repos, run_keys=runs))
            log_event(vault, "noted", repo, lr.title, now, learning_kind=lr.kind)
            log_event(vault, "confirmed", repo, lr.title, now, how=how, learning_kind=lr.kind, age_s=_age_s(cand, now))
        _save_candidates(vault, items, redactor)
    return out
