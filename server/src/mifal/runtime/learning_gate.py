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

from .. import brain_index, features
from ..brain import Vault
from ..schemas import LearningStats, RunRecord
from ..util import atomic_write
from .paths import TRACE_JSONL, RuntimePaths
from .redact import Redactor, default_redactor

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
        expired=counts["expired"], notes=counts["noted"], dropped_by_reason=dict(sorted(by_reason.items())),
        expiring_this_week=len(expiring(vault, repo, now=now)),
    )


def expires_at(cand: dict[str, Any]) -> datetime | None:
    seen = _when(str(cand.get("first_seen") or ""))
    return seen + timedelta(days=EXPIRE_DAYS) if seen else None


def expiring(vault: Vault, repo: str | None = None, days: int = 7, now: datetime | None = None) -> list[dict[str, Any]]:
    """The open candidates of `repo` that expire within `days` days."""
    limit = _now(now) + timedelta(days=days)
    return [c for c in open_candidates(vault, repo) if (at := expires_at(c)) is not None and at <= limit]


def take_candidate(
    vault: Vault, repo: str, cid: str, now: datetime | None = None, how: str = "dropped_by_person",
) -> dict[str, Any] | None:
    """Remove the open candidate `cid` of `repo` and log why; None when there is none (a second call finds nothing)."""
    with vault.lock:
        items = load_candidates(vault)
        cand = next((c for c in items if c["id"] == cid and c.get("repo") == repo), None)
        if cand is None:
            return None
        _save_candidates(vault, [c for c in items if c is not cand])
        log_event(vault, how, repo, str(cand.get("title") or ""), now)
        return cand


def _expired_in(items: list[dict[str, Any]], repo: str | None, now: datetime | None, days: int) -> list[dict[str, Any]]:
    cutoff = _now(now) - timedelta(days=days)
    return [
        c for c in items
        if (repo is None or c.get("repo") == repo) and (_when(str(c.get("first_seen") or "")) or cutoff) < cutoff
    ]


def expired_candidates(
    vault: Vault, repo: str | None = None, now: datetime | None = None, days: int = EXPIRE_DAYS,
) -> list[dict[str, Any]]:
    """The candidates (of `repo`, or of every repo) first seen more than `days` days ago. Changes nothing."""
    with vault.lock:
        return _expired_in(load_candidates(vault), repo, now, days)


def expire(
    vault: Vault, now: datetime | None = None, days: int = EXPIRE_DAYS, repo: str | None = None,
) -> list[dict[str, Any]]:
    """Remove candidates first seen more than `days` days ago and not confirmed since; returns them.
    With `repo`, only that repo's candidates are removed and logged."""
    with vault.lock:
        items = load_candidates(vault)
        gone = _expired_in(items, repo, now, days)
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
    how: str = ""  # "" | same_as | trace | failure_search: what made a candidate a second run


@dataclass
class Gated:
    qualified: list[Qualified] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)  # titles
    waiting: list[str] = field(default_factory=list)  # titles of candidates
    expired: list[dict[str, Any]] = field(default_factory=list)
    dropped_why: dict[str, list[EvidenceResult]] = field(default_factory=dict)  # title -> the items that failed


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
        if c.get("repo") != repo or run.run_key in (c.get("runs") or []):
            continue
        sig = c.get("signature") or make_signature(str(c.get("title") or ""), list(c.get("evidence") or []))
        if failing and matches_trace(list(sig), failing):
            out.append((c, "trace"))
        elif any(matches_failure(c, cmd, tail) for cmd, tail in checks):
            out.append((c, "failure_search"))
    return out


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


def gate(
    vault: Vault, repo: str, learnings: list[Any], run: RunEvidence, now: datetime | None = None,
    redactor: Redactor | None = None,
) -> Gated:
    """Check the evidence, apply the bar. Candidates and the event log are updated (under the vault lock)."""
    out = Gated()
    with vault.lock:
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
            out.qualified.append(Qualified(lr, list(cand.get("evidence") or []), len(runs), "observation", lr.kind, how))
            log_event(vault, "noted", repo, lr.title, now)
            log_event(vault, "confirmed", repo, lr.title, now, how=how)
        for lr in learnings:
            log_event(vault, "proposed", repo, lr.title, now)
            verdict = evaluate(lr, run)
            good = verdict.good
            if not verdict.supported:  # a step id or a trace reference alone proves nothing
                out.dropped.append(lr.title)
                out.dropped_why[lr.title] = verdict.failures()
                log_event(vault, "dropped", repo, lr.title, now, reasons=verdict.reasons)
                continue
            if lr.same_as in confirmed_ids or candidate_id(repo, lr.title) in confirmed_ids:
                continue  # restates a candidate this run already confirmed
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
                    "signature": make_signature(lr.title, lr.evidence),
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
            out.qualified.append(Qualified(lr, merged, len(runs), lr.trigger, lr.kind, "same_as"))
            log_event(vault, "noted", repo, lr.title, now)
        _save_candidates(vault, items, redactor)
    return out
