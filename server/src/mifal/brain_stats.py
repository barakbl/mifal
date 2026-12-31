"""The Brain section of the dashboard (#1357, docs/dashboard.md "Brain"): what got into the brain, what was refused, what
left, what waits, whether the notes help and whether the judge is right. Code only, no model run.

Every number is built as a list and counted with `len`, so the list a number opens is the number: nothing is counted twice.

Notes in and out come from the vault's git history on `main` (permanent and dated). A note is one `.md` under
`repos/<owner>/<name>/{gotchas,conventions,decisions}/` or `topics/`; a rename keeps its identity, a move into `retired/`
is a leave, a move out of it an enter. Who let a note in is the `Mifal-By` trailer of its merge commit (`brain.approve`);
older merges are matched with the judge's verdicts and the auto-merge records, else they are `not_recorded`.

A window is read by the net rule: a note absent at the start and present at the end entered; present then absent left;
absent at both ends but with events inside entered and left; present at both ends counts as neither. Each note is
attributed by its last enter or leave event, so `start + entered - left = end` for the window and for each week."""

from __future__ import annotations

import logging
import re
import threading
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, get_args

from . import brain, brain_judged
from .brain import NOTE_FOLDERS, Vault
from .challenger_numbers import _bounds, _bucket_start
from .dashboard import DashQuery
from .hub import Hub, RepoContext
from .runtime import brain_impact, brain_usage, learning_gate
from .runtime.paths import RuntimePaths
from .schemas import BrainItem, BrainNumber, BrainReason, BrainStatKey, BrainStats, BrainTotals, BrainWeek
from .settings import load_settings
from .vcs import git_safe

__all__ = ["KEYS", "MIN_FAILURES", "build"]

log = logging.getLogger("mifal.brain_stats")

KEYS: tuple[str, ...] = get_args(BrainStatKey)
MIN_FAILURES = 20  # under this many failures a note warns about, "Do the notes help?" says "too few to tell"
UNUSED_DAYS = 30
WRONG_DAYS = 60  # a note the judge let in that is removed or retired as wrong within this long counts as wrong
TOP_REASONS = 3
_BY = ("owner", "judge", "evidence")
_RETIRED_BY = ("recheck", "use", "challenger")
_NOT_RECORDED = "not_recorded"
_VERDICT_MATCH = timedelta(days=2)  # a merge this soon after a `let_in` verdict is the judge's
_UTC = timezone.utc


# ---- the history of the vault ---------------------------------------------------------------------------------------


@dataclass
class Event:
    at: datetime
    kind: str  # enter | leave
    source: str  # who: owner | judge | evidence | recheck | use | challenger | not_recorded
    path: str  # the note's path (no .md) when the event happened
    spec: str  # `<commit>:<file>` of a text to read the title from


@dataclass
class History:
    events: dict[str, list[Event]] = field(default_factory=dict)  # per note identity, oldest first
    last_path: dict[str, str] = field(default_factory=dict)  # identity -> its newest path (no .md)
    first_commit: datetime | None = None
    era: datetime | None = None  # the first commit with a `Mifal-By` trailer: sources are recorded from here on
    first_retire: datetime | None = None  # the first retire that says who retired it


_CACHE: dict[str, tuple[tuple[object, ...], History]] = {}
_CACHE_LOCK = threading.Lock()
_TRAILER_RE = re.compile(rf"^{brain.BY_TRAILER}:\s*(\w+)\s*$", re.MULTILINE)
_REFUSED_RE = re.compile(r"refused the note `([^`]+)`")
_LOG_FORMAT = "%x01%H%x00%P%x00%cI%x00%s%x00%b%x02"


def _utc(value: Any) -> datetime | None:
    at = brain_impact.parse_ts(str(value)) if value else None
    return at.astimezone(_UTC) if at is not None else None


def _iso(at: datetime | None) -> str | None:
    return at.astimezone(_UTC).strftime("%Y-%m-%dT%H:%M:%SZ") if at is not None else None


def _kind_of(rel: str) -> str | None:
    """`live` for a note, `retired` for a retired note, None for everything else (hubs, logs, generated files)."""
    if not rel.endswith(".md") or brain.is_special(rel):
        return None
    parts = rel.split("/")
    if parts[0] == "topics":
        return "live" if len(parts) >= 2 else None
    if parts[0] == "repos" and len(parts) >= 5:
        if parts[3] in NOTE_FOLDERS:
            return "live"
        if parts[3] == brain.RETIRED_DIR:
            return "retired"
    return None


def _repo_of(path: str) -> str | None:
    parts = path.split("/")
    return f"{parts[1]}/{parts[2]}" if parts[0] == "repos" and len(parts) >= 3 else None


def _blobs(vault: Vault, specs: list[str]) -> dict[str, str | None]:
    """The text of `<commit>:<file>` for each spec, in one `git cat-file --batch` (None when it is not there)."""
    out: dict[str, str | None] = {}
    wanted = sorted(set(specs))
    if not wanted:
        return out
    proc = git_safe.run(
        ["git", "cat-file", "--batch"], cwd=vault.path, input=("\n".join(wanted) + "\n").encode(), capture_output=True,
        check=False, timeout=120,
    )
    data, pos = proc.stdout, 0
    for spec in wanted:
        end = data.find(b"\n", pos)
        if end < 0:
            out[spec] = None
            continue
        header = data[pos:end].split()
        pos = end + 1
        if len(header) < 3 or header[1] == b"missing" or not header[2].isdigit():
            out[spec] = None
            continue
        size = int(header[2])
        out[spec] = data[pos:pos + size].decode("utf-8", errors="replace")
        pos += size + 1
    return out


def _stat_key(path: Path) -> tuple[int, int] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


def history(vault: Vault) -> History:
    """Every note that entered or left `main`, with when and by whom. Cached by the tip of `main` and the two bookkeeping
    files the source is matched with."""
    tip = vault._ref_sha(brain.MAIN)  # noqa: SLF001
    if tip is None or not (vault.path / ".git").exists():
        return History()
    verdicts = brain_judged.load(vault)
    auto = vault._auto_records()  # noqa: SLF001
    key = (tip, _stat_key(vault.path / "raw" / brain_judged.VERDICTS_FILE), _stat_key(vault._auto_path()))  # noqa: SLF001
    with _CACHE_LOCK:
        hit = _CACHE.get(str(vault.path))
        if hit is not None and hit[0] == key:
            return hit[1]
    out = vault.git(
        "-c", "core.quotepath=false", "log", brain.MAIN, "--first-parent", "--diff-merges=first-parent", "--name-status",
        "-M", "--reverse", f"--format={_LOG_FORMAT}", check=False,
    )
    result = _read_log(vault, out, verdicts, auto)
    with _CACHE_LOCK:
        if len(_CACHE) > 16:
            _CACHE.clear()
        _CACHE[str(vault.path)] = (key, result)
    return result


def _read_log(vault: Vault, out: str, verdicts: list[dict[str, Any]], auto: list[dict[str, Any]]) -> History:
    let_in: dict[str, list[datetime]] = {}
    for r in verdicts:
        if r.get("verdict") == "let_in" and (at := _utc(r.get("at"))) is not None:
            let_in.setdefault(str(r.get("path")), []).append(at)
    auto_before: dict[str, set[str]] = {}
    for r in auto:
        auto_before.setdefault(str(r.get("path")), set()).add(str(r.get("before_sha")))

    h = History()
    ident_of: dict[str, str] = {}  # current path -> identity
    present: set[str] = set()  # identities present now
    pending_retire: list[tuple[Event, str]] = []  # (the leave, the spec of the retired file to read `retired_by` from)
    for chunk in out.split("\x01")[1:]:
        head, _, rest = chunk.partition("\x02")
        fields = head.split("\x00")
        if len(fields) < 5:
            continue
        sha, parents, stamp, subject, body = fields[0], fields[1].split(), fields[2], fields[3], fields[4]
        at = _utc(stamp)
        if at is None:
            continue
        h.first_commit = h.first_commit or at
        trailer = _TRAILER_RE.search(body)
        by = trailer.group(1) if trailer else ""
        if trailer and h.era is None:
            h.era = at
        live_add: list[str] = []
        live_del: list[str] = []
        ret_add: list[str] = []
        ret_del: list[str] = []
        renames: list[tuple[str, str]] = []
        retire_pairs: list[tuple[str, str]] = []  # git's own (live, retired) pair: the name may differ (`-2`)
        restored_new: set[str] = set()
        for line in rest.splitlines():
            cols = line.split("\t")
            if len(cols) < 2:
                continue
            status, paths = cols[0][:1], cols[1:]
            if status in ("R", "C") and len(paths) == 2:
                old, new = paths
                ko, kn = _kind_of(old), _kind_of(new)
                if ko == "live" and kn == "live" and status == "R":
                    renames.append((old, new))
                    continue
                if ko == "live" and kn == "retired" and status == "R":
                    retire_pairs.append((old, new))
                    continue
                if ko == "retired" and kn == "live" and status == "R":
                    restored_new.add(new)
                if ko == "live" and status == "R":
                    live_del.append(old)
                elif ko == "retired" and status == "R":
                    ret_del.append(old)
                if kn == "live":
                    live_add.append(new)
                elif kn == "retired":
                    ret_add.append(new)
            elif status == "A" and _kind_of(paths[0]) == "live":
                live_add.append(paths[0])
            elif status == "A" and _kind_of(paths[0]) == "retired":
                ret_add.append(paths[0])
            elif status == "D" and _kind_of(paths[0]) == "live":
                live_del.append(paths[0])
            elif status == "D" and _kind_of(paths[0]) == "retired":
                ret_del.append(paths[0])

        for old, new in renames:  # the same note under a new name
            ident = ident_of.pop(old[:-3], None)
            if ident is not None:
                ident_of[new[:-3]] = ident
                h.last_path[ident] = new[:-3]

        def leave(path: str, source: str, spec: str) -> Event | None:
            ident = ident_of.pop(path[:-3], None)
            if ident is None or ident not in present:
                return None
            present.discard(ident)
            ev = Event(at, "leave", source, path[:-3], spec)
            h.events[ident].append(ev)
            return ev

        removed_by_owner = subject.startswith("Remove ") or by == "owner"
        for old, retired in retire_pairs:
            ev = leave(old, _NOT_RECORDED, f"{sha}:{retired}")
            if ev is not None:
                pending_retire.append((ev, f"{sha}:{retired}"))
        for retired in ret_add:  # a retire: the live note's delete and the retired/ note's add are one leave
            twin = next((d for d in live_del if _same_note(d, retired)), None)
            if twin is None:
                continue
            live_del.remove(twin)
            ev = leave(twin, _NOT_RECORDED, f"{sha}:{retired}")
            if ev is not None:
                pending_retire.append((ev, f"{sha}:{retired}"))
        for gone in live_del:
            leave(gone, "owner" if removed_by_owner else _NOT_RECORDED, f"{sha}^:{gone}")
        for added in live_add:
            restored = added in restored_new or any(_same_note(added, r) for r in ret_del)
            source = by if by in _BY else "owner" if restored else _enter_source(added[:-3], by, subject, at, parents, let_in, auto_before)
            ident = ident_of.get(added[:-3])
            if ident is None:
                ident = _first_ident(h, added[:-3])
            if ident in present:
                continue
            ident_of[added[:-3]] = ident
            present.add(ident)
            h.last_path[ident] = added[:-3]
            h.events.setdefault(ident, []).append(Event(at, "enter", source, added[:-3], f"{sha}:{added}"))

    specs = [spec for _ev, spec in pending_retire]
    texts = _blobs(vault, specs)
    for ev, spec in pending_retire:
        text = texts.get(spec)
        who = str(brain.split_frontmatter(text)[0].get("retired_by") or "") if text else ""
        if who in _RETIRED_BY:
            ev.source = who
            h.first_retire = min(h.first_retire or ev.at, ev.at)
    return h


def _first_ident(h: History, path: str) -> str:
    """A path that was a note before has the same identity again (let in, removed and let in again is one note)."""
    for ident, last in h.last_path.items():
        if last == path:
            return ident
    return path


def _same_note(a: str, b: str) -> bool:
    return _repo_of(a) == _repo_of(b) and Path(a).name == Path(b).name


def _enter_source(
    path: str, by: str, subject: str, at: datetime, parents: list[str], let_in: dict[str, list[datetime]],
    auto_before: dict[str, set[str]],
) -> str:
    if by in _BY:
        return by
    if subject.startswith(("Restore ", "Let in ")):
        return "owner"
    rel = f"{path}.md"
    if any(timedelta(0) <= at - v <= _VERDICT_MATCH for v in let_in.get(rel, [])):
        return "judge"
    if any(p in auto_before.get(rel, ()) for p in parents):
        return "evidence"
    return _NOT_RECORDED


# ---- windows ---------------------------------------------------------------------------------------------------------


def _present(events: list[Event], at: datetime) -> bool:
    """Was the note in the vault just before `at`?"""
    state = False
    for e in events:
        if e.at >= at:
            break
        state = e.kind == "enter"
    return state


@dataclass
class Window:
    start: set[str]
    end: set[str]
    entered: dict[str, Event]
    left: dict[str, Event]


def window(events: dict[str, list[Event]], lo: datetime, hi: datetime) -> Window:
    w = Window(set(), set(), {}, {})
    for ident, evs in events.items():
        before, after = _present(evs, lo), _present(evs, hi)
        if before:
            w.start.add(ident)
        if after:
            w.end.add(ident)
        inside = [e for e in evs if lo <= e.at < hi]
        enters = [e for e in inside if e.kind == "enter"]
        leaves = [e for e in inside if e.kind == "leave"]
        if after and not before and enters:
            w.entered[ident] = enters[-1]
        elif before and not after and leaves:
            w.left[ident] = leaves[-1]
        elif not before and not after and enters and leaves:
            w.entered[ident], w.left[ident] = enters[-1], leaves[-1]
    return w


# ---- the numbers -----------------------------------------------------------------------------------------------------


@dataclass
class Row:
    repo: str | None  # `<owner>/<name>` or None
    id: str
    title: str
    at: datetime | None = None
    reason: str | None = None
    exists: bool = False
    spec: str = ""  # where to read the title from when it is empty


@dataclass
class Numbers:
    lists: dict[str, list[Row]] = field(default_factory=dict)
    since: dict[str, datetime | None] = field(default_factory=dict)  # when each source began to be recorded
    needs_record: set[str] = field(default_factory=set)
    reasons: dict[str, Counter[str]] = field(default_factory=dict)
    broken: set[str] = field(default_factory=set)
    weeks: dict[str, list[int]] = field(default_factory=dict)  # week -> [entered, left, notes]
    start: int = 0
    end: int = 0
    judge_shown: bool = False
    failures: int = 0

    def add(self, key: str, rows: list[Row]) -> None:
        self.lists.setdefault(key, []).extend(rows)

    def record(self, key: str, since: datetime | None) -> None:
        """The source of `key` is recorded from `since` on (None: never). Several vaults: the earliest."""
        self.needs_record.add(key)
        old = self.since.get(key)
        self.since[key] = since if old is None else (old if since is None else min(old, since))


@dataclass
class Group:
    """The contexts that share one vault."""

    vault: Vault
    contexts: list[RepoContext] = field(default_factory=list)  # the selected ones
    names: dict[str, str] = field(default_factory=dict)  # repo name -> context id (selected ones)
    auto_on: bool = False


def _row(ident: str, ev: Event, h: History, end: set[str], names: dict[str, str], reason: str | None = None) -> Row:
    path = h.last_path.get(ident, ev.path)
    repo = _repo_of(path)
    return Row(
        repo=names.get(repo or "", repo), id=path, title="", at=ev.at, reason=reason, exists=ident in end, spec=ev.spec,
    )


def _repo_ok(path: str | None, only: set[str] | None) -> bool:
    return only is None or (path is not None and path in only)


def _history_numbers(n: Numbers, g: Group, q: DashQuery, only: set[str] | None, h: History, hi: datetime) -> Window:
    events = {i: evs for i, evs in h.events.items() if _repo_ok(_repo_of(h.last_path.get(i, i)), only)}
    whole = window(events, q.from_, hi)
    n.start += len(whole.start)
    n.end += len(whole.end)
    n.add("notes.start", [_note_row(i, h, g, only, whole.end) for i in sorted(whole.start)])
    n.add("notes.end", [_note_row(i, h, g, only, whole.end) for i in sorted(whole.end)])
    for ident, ev in whole.entered.items():
        row = _row(ident, ev, h, whole.end, g.names, ev.source if ev.source != _NOT_RECORDED else None)
        n.add("entered.total", [row])
        n.add(f"entered.{ev.source}", [row])
    for ident, ev in whole.left.items():
        row = _row(ident, ev, h, whole.end, g.names, ev.source if ev.source != _NOT_RECORDED else None)
        n.add("left.total", [row])
        n.add(f"left.{ev.source}", [row])
    for key in ("entered.owner", "entered.judge", "entered.evidence"):
        n.record(key, h.era)
    for key in ("left.recheck", "left.use", "left.challenger"):
        n.record(key, min([t for t in (h.first_retire, h.era) if t is not None], default=None))
    n.record("left.owner", h.first_commit)
    for lo, top in _bounds(q, "week"):
        w = window(events, lo, top)
        label = _bucket_start(lo, q, "week").astimezone(q.tz).date().isoformat()
        cur = n.weeks.setdefault(label, [0, 0, 0])
        cur[0] += len(w.entered)
        cur[1] += len(w.left)
        cur[2] += len(w.end)
    return whole


def _note_row(ident: str, h: History, g: Group, only: set[str] | None, end: set[str]) -> Row:
    path = h.last_path.get(ident, ident)
    repo = _repo_of(path)
    evs = h.events.get(ident) or []
    spec = next((e.spec for e in reversed(evs) if e.kind == "enter"), "")
    return Row(repo=g.names.get(repo or "", repo), id=path, title="", at=None, exists=ident in end, spec=spec)


def _read_feedback(vault: Vault) -> list[dict[str, Any]]:
    """The refusals in `raw/feedback/` (not the "kept" notes): note path, title, who, when, reason code, entry id."""
    folder = vault.path / "raw" / brain.RAW_KINDS["feedback"]
    overruled = vault.overruled()
    out: list[dict[str, Any]] = []
    for p in sorted(folder.glob("*.md")) if folder.is_dir() else []:
        try:
            meta, body = brain.split_frontmatter(p.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        if meta.get("refused") is not True:
            continue
        found = _REFUSED_RE.search(body)
        note = str(meta.get("note_path") or (found.group(1) if found else ""))
        out.append({
            "id": f"{brain.RAW_KINDS['feedback']}/{p.stem}", "path": note, "title": str(meta.get("note_title") or meta.get("title") or p.stem),
            "at": _utc(meta.get("created")), "judge": meta.get("author") == "judge", "code": str(meta.get("code") or "other"),
            "repo": str(meta.get("repo") or "") or None, "overruled": f"{brain.RAW_KINDS['feedback']}/{p.stem}" in overruled,
        })
    return out


def _newest(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per note, the newest: a note refused twice, or let in after it was refused, counts once."""
    best: dict[str, dict[str, Any]] = {}
    for r in sorted(rows, key=lambda r: r["at"] or datetime.min.replace(tzinfo=_UTC)):
        best[r["path"] or r["id"]] = r
    return list(best.values())


def _refusal_numbers(
    n: Numbers, g: Group, q: DashQuery, only: set[str] | None, h: History, whole: Window, hi: datetime,
) -> None:
    feedback = _read_feedback(g.vault)
    end_paths = {h.last_path.get(i, i) + ".md" for i in whole.end}
    left_paths = {h.last_path.get(i, i) + ".md" for i in whole.left}  # let in and removed: its last state is "left"
    in_window = [r for r in feedback if r["at"] is not None and q.from_ <= r["at"] < hi and _repo_ok(r["repo"], only) and not r["overruled"]]
    verdict_drops = [r for r in brain_judged.load(g.vault) if r.get("verdict") == "drop"]
    for judge in (False, True):
        rows = [r for r in _newest([r for r in in_window if r["judge"] == judge]) if r["path"] not in end_paths and (judge or r["path"] not in left_paths)]
        key = "not_let_in.judge" if judge else "not_let_in.owner"
        n.add(key, [
            Row(repo=g.names.get(r["repo"] or "", r["repo"]), id=r["path"][:-3] if r["path"].endswith(".md") else r["id"],
                title=r["title"], at=r["at"], reason=r["code"], exists=False)
            for r in rows
        ])
        n.reasons.setdefault(key, Counter()).update(r["code"] for r in rows)
    n.record("not_let_in.owner", min([r["at"] for r in feedback if not r["judge"] and r["at"]] + ([h.first_commit] if h.first_commit else []), default=None))
    firsts = [r["at"] for r in feedback if r["judge"] and r["at"]] + [t for r in verdict_drops if (t := _utc(r.get("at")))]
    n.record("not_let_in.judge", min(firsts, default=None))


def _gate_numbers(n: Numbers, g: Group, q: DashQuery, only: set[str] | None, whole: Window, h: History, hi: datetime) -> None:
    """Notes the evidence check dropped and candidates that expired: the learning gate's event log."""
    events = learning_gate._jsonl(learning_gate._raw(g.vault, learning_gate.EVENTS))  # noqa: SLF001
    first = min((t for e in events if (t := _utc(e.get("ts"))) is not None), default=None)
    for kind, key in (("dropped", "not_let_in.evidence"), ("expired", "not_let_in.expired")):
        best: dict[str, tuple[datetime, dict[str, Any]]] = {}
        for e in events:
            at = _utc(e.get("ts"))
            repo = e.get("repo")
            if e.get("kind") != kind or at is None or not (q.from_ <= at < hi):
                continue
            if only is not None and repo not in only:
                continue
            title = str(e.get("title") or "")
            if title.lower() not in best or at >= best[title.lower()][0]:
                best[title.lower()] = (at, e)
        rows = [(at, e) for at, e in best.values()]
        n.add(key, [
            Row(repo=g.names.get(str(e.get("repo") or ""), e.get("repo") or None), id=f"learning/{e.get('title')}", title=str(e.get("title") or ""),
                at=at, reason=", ".join(str(c) for c in e.get("reasons") or []) or None, exists=False)
            for at, e in rows
        ])
        if kind == "dropped":
            n.reasons.setdefault(key, Counter()).update(str(c) for _at, e in rows for c in (e.get("reasons") or ["unknown"]))
        n.record(key, first)


def _waiting_numbers(n: Numbers, g: Group, only: set[str] | None) -> None:
    seen: set[str] = set()
    cands: set[str] = set()
    scopes: list[str | None] = sorted(only) if only is not None else [None]
    for repo in scopes:
        pend = g.vault.pending(repo).notes
        halves = {o.id for o, _ in Vault._retire_pairs(pend)} | {o.id for o, _ in Vault._restore_pairs(pend)}  # noqa: SLF001
        for note in pend:
            if note.id in halves or note.id in seen:
                continue
            seen.add(note.id)
            n.add("waiting.owner", [Row(repo=g.names.get(_repo_of(note.path) or "", _repo_of(note.path)), id=note.id, title=note.title, reason=note.change, exists=note.change != "added")])
        for c in learning_gate.open_candidates(g.vault, repo):
            cid = str(c.get("id"))
            if cid in cands:
                continue
            cands.add(cid)
            n.add("waiting.second_run", [Row(repo=g.names.get(str(c.get("repo") or ""), c.get("repo") or None), id=f"candidate/{cid}", title=str(c.get("title") or cid), at=_utc(c.get("first_seen")), reason=None, exists=False)])


def _help_numbers(n: Numbers, ctx: RepoContext, name: str, g: Group, q: DashQuery, hi: datetime, h: History, whole: Window) -> None:
    root = RuntimePaths(ctx.project).root
    seen = {r.id for r in n.lists.get("help.reached", [])}
    for nid in sorted(brain_impact.window_reached(root, q.from_, hi)):
        if nid not in seen and _repo_of(nid) == name:
            n.add("help.reached", [Row(repo=ctx.id, id=nid, title="", exists=True, spec=f"{brain.MAIN}:{nid}.md")])
    counters = brain_usage.counters(ctx.engine)
    cutoff = q.to - timedelta(days=UNUSED_DAYS)
    for ident in sorted(whole.end):
        path = h.last_path.get(ident, ident)
        if _repo_of(path) != name:
            continue
        enters = [e.at for e in h.events[ident] if e.kind == "enter"]
        if not enters or enters[0] > cutoff:
            continue
        used = counters.get(path)
        if used is None or used.last_used is None or _aware(used.last_used) < cutoff:
            n.add("help.unused", [Row(repo=ctx.id, id=path, title="", exists=True, spec=h.events[ident][-1].spec)])
    vault_path = g.vault
    events = [e for e in brain_impact.scan(root, vault_path, name) if brain_impact._in_window(e, q.from_, q.to) and e.warned]  # noqa: SLF001
    for key, pick in (
        ("help.failures", lambda e: True), ("help.with_note", lambda e: bool(e.with_note)), ("help.missed", lambda e: bool(e.missed)),
    ):
        n.add(key, [
            Row(repo=ctx.id, id=f"{e.ticket}/{e.run}/{e.check_step}", title=f"#{e.ticket} run {e.run}: {e.check_step}", at=e.when(), exists=False)
            for e in events if pick(e)
        ])
    n.failures += len(events)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=_UTC)


def _judge_numbers(n: Numbers, g: Group, q: DashQuery, only: set[str] | None, h: History, whole: Window, hi: datetime) -> None:
    events = {i: evs for i, evs in h.events.items() if _repo_ok(_repo_of(h.last_path.get(i, i)), only)}
    rows = brain_judged.load(g.vault)
    judged_refusals = [r for r in _read_feedback(g.vault) if r["judge"]]
    ever = g.auto_on or bool(rows) or bool(judged_refusals) or any(e.source == "judge" for evs in events.values() for e in evs)
    n.judge_shown = n.judge_shown or ever
    if not ever:
        return
    wrong_by = {"owner", "recheck", "challenger"}
    for ident, evs in events.items():
        ins = [e for e in evs if e.kind == "enter" and e.source == "judge" and q.from_ <= e.at < hi]
        if not ins:
            continue
        first = ins[-1]
        row = Row(repo=g.names.get(_repo_of(h.last_path.get(ident, ident)) or "", _repo_of(h.last_path.get(ident, ident))), id=h.last_path.get(ident, ident), title="", at=first.at, exists=ident in whole.end, spec=first.spec)
        n.add("judge.let_in", [row])
        if any(e.kind == "leave" and e.source in wrong_by and timedelta(0) <= e.at - first.at <= timedelta(days=WRONG_DAYS) for e in evs):
            n.add("judge.let_in_wrong", [row])
    dropped = _newest([r for r in judged_refusals if r["at"] is not None and q.from_ <= r["at"] < hi and _repo_ok(r["repo"], only)])
    owner_in: dict[str, list[datetime]] = {}
    for i, evs in events.items():
        for e in evs:
            if e.kind == "enter" and e.source == "owner":
                owner_in.setdefault(e.path + ".md", []).append(e.at)
    for r in dropped:
        row = Row(repo=g.names.get(r["repo"] or "", r["repo"]), id=r["path"][:-3] if r["path"].endswith(".md") else r["id"], title=r["title"], at=r["at"], reason=r["code"], exists=False)
        n.add("judge.dropped", [row])
        if r["overruled"] or any(t > r["at"] for t in owner_in.get(r["path"], [])):
            n.add("judge.dropped_overruled", [row])


def _group(hub: Hub, q: DashQuery) -> list[Group]:
    from .api.brain_routes import repo_name  # late: the routes import this module's package

    groups: dict[str, Group] = {}
    for ctx in hub.contexts():
        try:
            settings = load_settings(ctx.project)
            vault = Vault(brain.brain_dir(settings.brain_dir))
        except Exception:  # noqa: BLE001 - one repo with broken settings must not hide the rest
            log.exception("no brain vault for %s", ctx.id)
            continue
        g = groups.setdefault(str(vault.path), Group(vault))
        g.auto_on = g.auto_on or settings.brain_approval == "auto"
        if q.repos and ctx.id not in q.repos:
            continue
        g.contexts.append(ctx)
        try:
            name = repo_name(ctx)
        except Exception:  # noqa: BLE001
            log.exception("no repo name for %s", ctx.id)
            name = None
        if name:
            g.names[name] = ctx.id
    return [g for g in groups.values() if g.contexts and (g.vault.path / ".git").exists()]


def _top(counter: Counter[str] | None) -> list[BrainReason]:
    return [BrainReason(code=c, count=k) for c, k in sorted((counter or Counter()).items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_REASONS]]


def build(hub: Hub, q: DashQuery, list_key: str | None = None, now: datetime | None = None) -> BrainStats:
    hi = q.to + timedelta(microseconds=1)
    n = Numbers()
    for g in _group(hub, q):
        only = set(g.names) if q.repos else None
        if only is not None and not only:
            continue
        try:
            h = history(g.vault)
            whole = _history_numbers(n, g, q, only, h, hi)
        except Exception:  # noqa: BLE001 - a broken vault shows as "not recorded", not as an error page
            log.exception("brain history of %s", g.vault.path)
            n.broken.update(k for k in KEYS if k.startswith(("notes.", "entered.", "left.")))
            continue
        for label, step in (
            ("refusals", lambda: _refusal_numbers(n, g, q, only, h, whole, hi)),
            ("gate", lambda: _gate_numbers(n, g, q, only, whole, h, hi)),
            ("waiting", lambda: _waiting_numbers(n, g, only)),
            ("judge", lambda: _judge_numbers(n, g, q, only, h, whole, hi)),
        ):
            try:
                step()
            except Exception:  # noqa: BLE001
                log.exception("brain numbers (%s) of %s", label, g.vault.path)
                n.broken.update({
                    "refusals": {"not_let_in.owner", "not_let_in.judge"}, "gate": {"not_let_in.evidence", "not_let_in.expired"},
                    "waiting": {"waiting.owner", "waiting.second_run"}, "judge": {k for k in KEYS if k.startswith("judge.")},
                }[label])
        for name, ctx_id in sorted(g.names.items()):
            ctx = next(c for c in g.contexts if c.id == ctx_id)
            try:
                _help_numbers(n, ctx, name, g, q, hi, h, whole)
            except Exception:  # noqa: BLE001
                log.exception("brain help numbers of %s", ctx_id)
                n.broken.update(k for k in KEYS if k.startswith("help."))
    return _result(n, q, hi, list_key, hub)


def _result(n: Numbers, q: DashQuery, hi: datetime, list_key: str | None, hub: Hub) -> BrainStats:
    numbers: list[BrainNumber] = []
    for key in KEYS:
        rows = n.lists.get(key, [])
        since = n.since.get(key)
        count: int | None = len(rows)
        if key in n.broken or (not rows and key in n.needs_record and (since is None or since >= hi)):
            count = None
        stamps = [r.at for r in rows if r.at is not None]
        if key in n.needs_record and stamps:
            since = min(stamps + ([since] if since is not None else []))
        numbers.append(BrainNumber(
            key=key, count=count, recorded_since=_iso(since) if key in n.needs_record else None, reasons=_top(n.reasons.get(key)),  # type: ignore[arg-type]
        ))
    by_key = {x.key: x for x in numbers}
    if list_key is not None and by_key[list_key].count is None:
        rows: list[Row] = []
    else:
        rows = n.lists.get(list_key, []) if list_key else []
    entered, left = len(n.lists.get("entered.total", [])), len(n.lists.get("left.total", []))
    quiet = ("help.", "judge.", "notes.")
    empty = not any((x.count or 0) for x in numbers if not x.key.startswith(quiet)) and n.end == 0 and n.start == 0
    items = _items(rows, hub) if list_key else None
    return BrainStats(
        **{"from": q.from_.isoformat()}, to=q.to.isoformat(), empty=empty,  # type: ignore[arg-type]
        totals=BrainTotals(start=n.start, entered=entered, left=left, end=n.end), numbers=numbers,
        weeks=[BrainWeek(week=w, entered=v[0], left=v[1], notes=v[2]) for w, v in sorted(n.weeks.items())],
        too_few_failures=n.failures < MIN_FAILURES, judge_shown=n.judge_shown, items=items,
    )


def _items(rows: list[Row], hub: Hub) -> list[BrainItem]:
    """The rows of one list, newest first, with the titles of the notes read from git in one go."""
    _fill_titles(rows, hub)
    rows = sorted(rows, key=lambda r: (r.at is None, -(r.at.timestamp() if r.at else 0), r.id))
    return [
        BrainItem(repo=r.repo, id=r.id, title=r.title or Path(r.id).stem, at=_iso(r.at), reason=r.reason, exists=r.exists)
        for r in rows
    ]


def _fill_titles(rows: list[Row], hub: Hub) -> None:
    need = [r for r in rows if not r.title and r.spec]
    if not need:
        return
    vaults = {str(Vault(brain.brain_dir(load_settings(c.project).brain_dir)).path) for c in hub.contexts()}
    for path in sorted(vaults):
        vault = Vault(Path(path))
        if not (vault.path / ".git").exists():
            continue
        texts = _blobs(vault, [r.spec for r in need])
        for r in need:
            text = texts.get(r.spec)
            if text and not r.title:
                r.title = brain._title_of(brain.split_frontmatter(text)[1], r.id)  # noqa: SLF001
