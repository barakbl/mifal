"""The Lab's bench (#1387, docs/lab.md "The bench"): which old tickets a Planner Trial can replay, a fair draw of them, and
how often they were used. No model runs and no GitHub call: the run records and the local git history say everything.

The pool is one entry per ticket (its newest usable run). A run is usable when it succeeded, the Planner's `prompt.md` and
`planner.json` (with `files`) are saved, the commit the Planner started from is still in the repo, and the code files of
the merged change are known. Every other run is counted under exactly one reason (`REASONS`).

Two traps in the run records (docs/lab.md):

* `run.json`'s `base_sha` is not always where the Planner started: the executor moves it when it merges main into the branch
  mid-run. The true start commit is the one the Planner's own prompt names in its "The worktree" section.
* A continued branch started with earlier work in the worktree. The same prompt section shows this as a non-empty
  "real diff"; a copy at the start commit would not be what that Planner saw, so the run is left out."""

from __future__ import annotations

import json
import os
import random
import re
import secrets
import subprocess
import threading
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import Engine

from . import lab
from .code_files import SIZES, is_code_file, size_key
from .config import Project
from .dashboard_planner import _coder_rounds, planner_step
from .repo_base import base_branch_of
from .runtime.paths import PLANNER_JSON, RuntimePaths
from .vcs import git_safe

#: why a run is not in the pool, in the order they are checked, with the plain sentence the bench shows
REASONS: dict[str, str] = {
    "not_succeeded": "the run did not succeed",
    "other_kind": "the run is not a first plan of an issue (a feedback, review or verify run)",
    "no_prompt": "the Planner's saved prompt is missing",
    "no_plan_files": "the Planner's plan has no list of files",
    "not_a_fresh_start": "the branch held earlier work when the Planner started",
    "start_commit_missing": "the commit the Planner started from is not in the repo",
    "unknown_merge": "no merged commit was found for the PR of the run",
    "already_in_start": "the merged change is already in the start commit",
    "no_code_files": "the merged change holds no code files (only tests, docs, lock or generated files)",
    "older_run": "a newer run of the same ticket is in the pool",
}
AREAS = ("server", "web", "both")
_WEB_TOP = frozenset({"web", "frontend"})
_WEB_SUFFIXES = frozenset({".ts", ".tsx", ".js", ".jsx", ".css", ".scss", ".html", ".vue", ".svelte"})

_START_RE = re.compile(r"git log --oneline ([0-9a-f]{7,40})\.\.HEAD")
_REAL_DIFF_RE = re.compile(r"real diff against `[^`]*` right now[^\n]*:\n(.*?)(?:\n\n|\Z)", re.S)
_DIRTY_RE = re.compile(r"not committed yet\.")
_PR_RE = re.compile(r"\(#(\d+)\)\s*$|^Merge pull request #(\d+)")
_MARK = "\x01"


@dataclass(frozen=True)
class PoolEntry:
    ticket: int
    run: int
    step_id: str  # the Planner step whose prompt and plan are replayed
    start_commit: str
    merge_commit: str
    planned_files: tuple[str, ...]
    merged_files: tuple[str, ...]  # the code files of the merged change (new paths)
    renames: tuple[tuple[str, str], ...]  # (new path, old path) of a renamed merged file
    size: str  # 1-3 | 4-8 | 9+
    area: str  # server | web | both
    created_at: str

    @property
    def group(self) -> tuple[str, str]:
        return (self.size, self.area)

    def as_dict(self) -> dict[str, Any]:
        """What the experiment stores of the entry, so that a Trial replays the facts it was picked with (#1388)."""
        return {
            "ticket": self.ticket, "run": self.run, "step_id": self.step_id, "start_commit": self.start_commit,
            "merge_commit": self.merge_commit, "planned_files": list(self.planned_files), "merged_files": list(self.merged_files),
            "renames": [list(r) for r in self.renames], "size": self.size, "area": self.area, "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> PoolEntry:
        return cls(
            ticket=int(d["ticket"]), run=int(d["run"]), step_id=str(d["step_id"]), start_commit=str(d["start_commit"]),
            merge_commit=str(d["merge_commit"]), planned_files=tuple(d.get("planned_files") or ()),
            merged_files=tuple(d.get("merged_files") or ()), renames=tuple((str(n), str(o)) for n, o in d.get("renames") or ()),
            size=str(d.get("size") or ""), area=str(d.get("area") or ""), created_at=str(d.get("created_at") or ""),
        )


@dataclass
class Pool:
    entries: list[PoolEntry] = field(default_factory=list)
    left_out: dict[str, int] = field(default_factory=dict)

    @property
    def runs(self) -> int:
        return len(self.entries) + sum(self.left_out.values())


@dataclass(frozen=True)
class _Parsed:
    ticket: int
    seq: int
    status: str
    kind: str
    pr: int | None
    base_sha: str
    created_at: str
    step_id: str | None  # the Planner step; None: no Planner step or no saved prompt
    plan_files: tuple[str, ...] | None  # None: no readable plan with files
    start: str | None  # the sha the prompt names, or base_sha when the prompt has no such section and no main merge
    fresh: bool


def _is_web(path: str) -> bool:
    top = path.split("/", 1)[0] if "/" in path else ""
    return top in _WEB_TOP or os.path.splitext(path)[1].lower() in _WEB_SUFFIXES


def area_of(files: list[str] | tuple[str, ...]) -> str:
    """`web` when every file is a web file, `both` when some are, else `server`."""
    web = {_is_web(f) for f in files}
    if web == {True}:
        return "web"
    return "both" if True in web else "server"


# -- git ---------------------------------------------------------------------------------------------------------


def _env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def _git(root: Path, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    return git_safe.run(  # noqa: S603 - fixed git arguments
        ["git", "-C", str(root), *args], input=stdin, capture_output=True, text=True, check=False, env=_env(),
        encoding="utf-8", errors="replace",
    )


def _tip(root: Path, base: str) -> tuple[str, str] | None:
    """(the ref the history is read from, its sha): `origin/<base>` when it exists, else `<base>`."""
    for ref in (f"origin/{base}", base):
        p = _git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
        if p.returncode == 0 and p.stdout.strip():
            return ref, p.stdout.strip()
    return None


@dataclass(frozen=True)
class _Merged:
    sha: str
    position: int  # 0 = the newest first-parent commit
    files: tuple[str, ...]  # every file, new path
    renames: tuple[tuple[str, str], ...]


_log_cache: dict[tuple[str, str], tuple[dict[int, _Merged], dict[str, int]]] = {}
_lock = threading.Lock()


def _merge_log(root: Path, ref: str, tip: str) -> tuple[dict[int, _Merged], dict[str, int]]:
    """({PR number: its merge commit with the files it changed}, {first-parent sha: position}). One git call."""
    key = (str(root), tip)
    with _lock:
        hit = _log_cache.get(key)
    if hit is not None:
        return hit
    p = _git(root, "log", "--first-parent", "-m", "--name-status", "-M", "-z", f"--format={_MARK}%H %s", tip)
    by_pr: dict[int, _Merged] = {}
    positions: dict[str, int] = {}
    chunks = p.stdout.split(_MARK)[1:] if p.returncode == 0 else []
    for position, chunk in enumerate(chunks):
        head, _, rest = chunk.partition("\0")
        sha, _, subject = head.strip().partition(" ")
        positions[sha] = position
        tokens = [t.strip("\n") for t in rest.split("\0") if t.strip("\n")]
        files: list[str] = []
        renames: list[tuple[str, str]] = []
        i = 0
        while i < len(tokens):
            status = tokens[i][:1]
            if status in ("R", "C") and i + 2 < len(tokens):
                old, new = tokens[i + 1], tokens[i + 2]
                files.append(new)
                if status == "R":
                    renames.append((new, old))
                i += 3
            else:
                if i + 1 < len(tokens):
                    files.append(tokens[i + 1])
                i += 2
        m = _PR_RE.search(subject.strip())
        pr = int(next(g for g in m.groups() if g)) if m else None
        if pr is not None:
            by_pr[pr] = _Merged(sha, position, tuple(files), tuple(renames))  # an older commit overwrites a newer one
    with _lock:
        if len(_log_cache) >= 8:
            _log_cache.clear()
        _log_cache[key] = (by_pr, positions)
    return by_pr, positions


def _commits(root: Path, shas: list[str]) -> dict[str, str | None]:
    """{given sha: the full sha of the commit, or None when it is not in the repo}, by one `cat-file --batch-check`."""
    if not shas:
        return {}
    p = _git(root, "cat-file", "--batch-check", stdin="".join(f"{s}^{{commit}}\n" for s in shas))
    lines = p.stdout.splitlines()
    out: dict[str, str | None] = {}
    for sha, line in zip(shas, lines, strict=False):
        parts = line.split()
        out[sha] = parts[0] if len(parts) == 3 and parts[1] == "commit" else None
    for sha in shas:
        out.setdefault(sha, None)
    return out


def _is_ancestor(root: Path, a: str, b: str) -> bool:
    return _git(root, "merge-base", "--is-ancestor", a, b).returncode == 0


# -- the run records ---------------------------------------------------------------------------------------------

_MAX = 4096
_runs_cache: dict[tuple[str, int, int], _Parsed | None] = {}


def clear_cache() -> None:
    with _lock:
        _runs_cache.clear()
        _log_cache.clear()


def _text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None


def _prompt_facts(text: str) -> tuple[str | None, bool, bool]:
    """(the start sha the prompt names, whether it has a "The worktree" section, whether the branch started clean)."""
    at = text.find("## The worktree")
    if at < 0:
        return None, False, True
    end = text.find("\n## ", at + 5)
    section = text[at:end if end > 0 else len(text)]
    m = _START_RE.search(section)
    diff = _REAL_DIFF_RE.search(section)
    first = diff.group(1).lstrip() if diff is not None else ""
    fresh = not (first.startswith(("- `", "(empty: the files are the same")) or _DIRTY_RE.search(section))
    return (m.group(1) if m else None), True, fresh


def parse_run(data: dict[str, Any], paths: RuntimePaths, ticket: int, seq: int) -> _Parsed:
    steps = [s for s in data.get("steps") or [] if isinstance(s, dict)]
    coder = _coder_rounds(steps)
    before = coder[0]["index"] if coder else 10**9
    step = planner_step(steps, before)
    step_id: str | None = None
    plan_files: tuple[str, ...] | None = None
    start: str | None = None
    fresh = True
    if step is not None and step.get("id"):
        step_dir = paths.step_dir(str(ticket), seq, str(step["id"]))
        files = step.get("files") if isinstance(step.get("files"), dict) else {}
        prompt = _text(step_dir / (files.get("prompt") or "prompt.md"))
        if prompt and prompt.strip():
            step_id = str(step["id"])
            sha, has_section, fresh = _prompt_facts(prompt)
            base = str(data.get("base_sha") or "")
            if sha:
                start = sha
            elif not has_section and not data.get("main_merges") and not data.get("clean_merges"):
                start = base or None
            plan = _text(step_dir / (files.get("planner") or PLANNER_JSON))
            try:
                listed = json.loads(plan).get("files") if plan else None
            except (ValueError, AttributeError):
                listed = None
            if isinstance(listed, list) and listed:
                plan_files = tuple(f for f in listed if isinstance(f, str))
    pr = data.get("pr")
    return _Parsed(
        ticket=ticket, seq=seq, status=str(data.get("status") or ""), kind=str(data.get("kind") or ""),
        pr=pr.get("number") if isinstance(pr, dict) and isinstance(pr.get("number"), int) else None,
        base_sha=str(data.get("base_sha") or ""), created_at=str(data.get("created_at") or ""), step_id=step_id,
        plan_files=plan_files, start=start, fresh=fresh,
    )


def _read(paths: RuntimePaths, ticket: int, seq: int) -> _Parsed | None:
    path = paths.run_json(str(ticket), seq)
    try:
        st = path.stat()
    except OSError:
        return None
    key = (str(path), st.st_mtime_ns, st.st_size)
    with _lock:
        if key in _runs_cache:
            return _runs_cache[key]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        parsed = parse_run(data, paths, ticket, seq) if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None
    with _lock:
        if len(_runs_cache) >= _MAX:
            _runs_cache.clear()
        _runs_cache[key] = parsed
    return parsed


# -- the pool ----------------------------------------------------------------------------------------------------


def build_pool(project: Project, base_branch: str) -> Pool:
    """Every run of the numbered tickets: usable (one entry per ticket) or left out with exactly one reason."""
    paths = RuntimePaths(project)
    root = project.root
    runs: list[_Parsed] = []
    for name in paths.list_tickets():
        if not name.isdigit():
            continue
        for seq in paths.list_seqs(name):
            parsed = _read(paths, int(name), seq)
            if parsed is not None:
                runs.append(parsed)
    pool = Pool()
    left: Counter[str] = Counter()
    tip = _tip(root, base_branch)
    by_pr, positions = _merge_log(root, tip[0], tip[1]) if tip else ({}, {})
    starts = [r.start for r in runs if r.start and r.status == "succeeded"]
    known = _commits(root, sorted(set(starts)))
    usable: list[PoolEntry] = []
    for r in runs:
        reason = _reason(r)
        entry: PoolEntry | None = None
        if reason is None:
            start = known.get(r.start or "")
            if start is None or not _start_ok(root, start, r.base_sha):
                reason = "start_commit_missing"
            else:
                merged = by_pr.get(r.pr) if r.pr is not None else None
                if merged is None:
                    reason = "unknown_merge"
                elif _in_start(root, merged, start, positions):
                    reason = "already_in_start"
                else:
                    code = tuple(f for f in merged.files if is_code_file(f))
                    size = size_key(len(code))
                    if size is None:
                        reason = "no_code_files"
                    else:
                        entry = PoolEntry(
                            ticket=r.ticket, run=r.seq, step_id=r.step_id or "", start_commit=start, merge_commit=merged.sha,
                            planned_files=r.plan_files or (), merged_files=code,
                            renames=tuple((n, o) for n, o in merged.renames if n in code), size=size, area=area_of(code),
                            created_at=r.created_at,
                        )
        if entry is not None:
            usable.append(entry)
        else:
            left[reason or "no_prompt"] += 1
    newest: dict[int, PoolEntry] = {}
    for e in sorted(usable, key=lambda e: (e.created_at, e.run)):
        if e.ticket in newest:
            left["older_run"] += 1
        newest[e.ticket] = e
    pool.entries = sorted(newest.values(), key=lambda e: e.ticket)
    pool.left_out = {k: left[k] for k in REASONS if left[k]}
    return pool


def _reason(r: _Parsed) -> str | None:
    if r.status != "succeeded":
        return "not_succeeded"
    if r.kind != "issue":
        return "other_kind"
    if r.step_id is None:
        return "no_prompt"
    if not r.plan_files:
        return "no_plan_files"
    if not r.fresh:
        return "not_a_fresh_start"
    if not r.start:
        return "start_commit_missing"
    return None


def _start_ok(root: Path, start: str, base_sha: str) -> bool:
    """The start commit is where the run's base was, or an older commit of it."""
    if not base_sha:
        return True
    return start.startswith(base_sha) or base_sha.startswith(start) or _is_ancestor(root, start, base_sha)


def _in_start(root: Path, merged: _Merged, start: str, positions: dict[str, int]) -> bool:
    if merged.sha == start:
        return True
    at = positions.get(start)
    if at is not None:
        return merged.position >= at
    return _is_ancestor(root, merged.sha, start)


# -- the pick ----------------------------------------------------------------------------------------------------


def _shares(sizes: dict[tuple[str, str], int], n: int) -> dict[tuple[str, str], int]:
    """Largest-remainder shares of `n` over the groups, in proportion to their sizes; ties by group key. A group never gets
    more than it has."""
    total = sum(sizes.values())
    base = {g: (n * c) // total for g, c in sizes.items()}
    rest = n - sum(base.values())
    order = sorted(sizes, key=lambda g: (-((n * sizes[g]) % total), g))
    for g in order[:rest]:
        base[g] += 1
    return base


#: why a ticket does not fit an experiment (`pick_for(usable=...)`), as the message says it
SKIPPED = {"no_notes": "had no brain notes in the saved prompt", "unsure": "had a brain section whose end could not be found for sure"}


def pick(
    entries: list[PoolEntry], n: int, seed: int, uses: dict[int, dict[str, int]] | None = None,
    exclude: set[int] | frozenset[int] = frozenset(),
) -> list[PoolEntry]:
    """`n` tickets by code. Pure: the same entries (in any order), seed and uses give the same list.

    Left out first: the excluded tickets. Then each (size, area) group gets its share of `n` as in the pool that is left
    (largest remainder). In a group the least-used tickets go first; of a tier with more than needed, a seeded draw is made from
    its newest `2 x needed` tickets (newest runs first, yet the seed matters)."""
    uses = uses or {}
    left = sorted((e for e in entries if e.ticket not in exclude), key=lambda e: e.ticket)
    if len(left) < n or n <= 0:
        raise lab.refusal(
            409, f"only {len(left)} old tickets are left and the plan needs {n}",
            "wait for more finished tickets, or lower tickets in a new version of the plan",
        )
    groups: dict[tuple[str, str], list[PoolEntry]] = {}
    for e in left:
        groups.setdefault(e.group, []).append(e)
    shares = _shares({g: len(v) for g, v in groups.items()}, n)
    rng = random.Random(seed)
    chosen: list[PoolEntry] = []
    for g in sorted(groups):
        need = shares[g]
        members = sorted(groups[g], key=lambda e: (e.created_at, e.ticket), reverse=True)  # newest first
        tiers: dict[int, list[PoolEntry]] = {}
        for e in members:
            tiers.setdefault(sum(uses.get(e.ticket, {}).values()), []).append(e)
        for t in sorted(tiers):
            if need <= 0:
                break
            tier = tiers[t]
            if len(tier) <= need:
                chosen += tier
                need -= len(tier)
            else:
                chosen += rng.sample(tier[: 2 * need], need)
                need = 0
    rng.shuffle(chosen)
    return chosen


def first_side(seed: int, ticket: int) -> str:
    """Which side of a ticket runs first, `a` or `b`: seeded, so that it is the same on every read and after a restart."""
    return random.Random(f"{seed}:order:{ticket}").choice(("a", "b"))


def pick_reserve(
    entries: list[PoolEntry], chosen: list[PoolEntry], n: int, seed: int, exclude: set[int] | frozenset[int] = frozenset(),
) -> list[PoolEntry]:
    """Up to `n` more tickets, seeded, from those the pick did not take: they take the place of a ticket that is left out
    (#1388). Pure; fewer than `n` when the pool has no more."""
    taken = {e.ticket for e in chosen}
    left = sorted((e for e in entries if e.ticket not in exclude and e.ticket not in taken), key=lambda e: e.ticket)
    if n <= 0 or not left:
        return []
    return random.Random(f"{seed}:reserve").sample(left, min(n, len(left)))


def pick_for(
    engine: Engine, project: Project, base_branch: str, experiment_id: int, seed: int | None = None, *, reserve: int = 0,
    planner: dict[str, Any] | None = None, usable: Callable[[PoolEntry], str | None] | None = None,
) -> list[PoolEntry]:
    """Pick the tickets of a running experiment and store them with the seed. The only writer: no route or command takes a
    seed or a ticket. Under the Lab's lock, so two replications cannot pick the same ticket.

    With `reserve`, that many more tickets are drawn and stored apart (they are not used until a ticket is left out). The
    stored facts of every ticket (`bench`) and the side that runs first (`first`) go with them, and `planner` (what the Planner
    Trial pinned) is kept as given. The return value is the picks only. `usable(entry)` returns why a ticket cannot be used by
    this experiment (None when it can): such tickets leave the pool before the picks and the reserve (#1461)."""
    with lab._LOCK:
        row = lab.get_row(engine, experiment_id)
        if not row.tickets:
            raise lab.refusal(422, f"experiment {experiment_id} has no number of tickets", "set tickets in the plan")
        pool = build_pool(project, base_branch)
        entries, skipped = pool.entries, Counter[str]()
        if usable is not None:
            entries = []
            for e in pool.entries:
                why = usable(e)
                if why is None:
                    entries.append(e)
                else:
                    skipped[why] += 1
        used = seed if seed is not None else secrets.randbelow(2**31)
        uses, exclude = lab.ticket_uses(engine, row.repo), lab.excluded_tickets(engine, row)
        try:
            chosen = pick(entries, row.tickets, used, uses, exclude)
        except lab.LabError as exc:
            if not skipped or exc.status != 409:
                raise
            why = ", ".join(f"{n} {SKIPPED.get(k, k)}" for k, n in skipped.items())
            raise lab.refusal(409, f"{exc.message.removeprefix('error: ').split(' next: ')[0].rstrip('.')} ({why})", "lower tickets in a new version of the plan, or wait for more finished tickets") from exc
        spare = pick_reserve(entries, chosen, reserve, used, exclude)
        extra = {e.ticket: {"bench": e.as_dict(), "first": first_side(used, e.ticket)} for e in [*chosen, *spare]}
        lab.set_tickets(
            engine, experiment_id, [e.ticket for e in chosen], seed=used, runs={e.ticket: e.run for e in chosen},
            reserve=[e.ticket for e in spare], extra=extra, planner=planner,
            reserve_runs={e.ticket: e.run for e in spare},
        )
        return chosen


# -- the summary -------------------------------------------------------------------------------------------------


def bench(project: Project, engine: Engine, repo: str, base_branch: str | None = None) -> dict[str, Any]:
    """What `GET /lab/bench` and `mifal lab bench` show."""
    base = base_branch or base_branch_of(project, None)
    pool = build_pool(project, base)
    uses = lab.ticket_uses(engine, repo)
    groups = []
    for size, _, _ in SIZES:
        for area in AREAS:
            part = [e for e in pool.entries if e.group == (size, area)]
            if not part:
                continue
            total = [uses.get(e.ticket, {}) for e in part]
            groups.append({
                "size": size, "area": area, "tickets": len(part), "unused": sum(1 for u in total if not sum(u.values())),
                "explore": sum(u.get("explore", 0) for u in total), "trial": sum(u.get("trial", 0) for u in total),
            })
    times = Counter(sum(uses.get(e.ticket, {}).values()) for e in pool.entries)
    return {
        "runs": pool.runs, "usable": len(pool.entries), "groups": groups,
        "uses": [{"times": t, "tickets": times[t]} for t in sorted(times)],
        "left_out": [{"reason": k, "text": REASONS[k], "runs": v} for k, v in pool.left_out.items()],
    }
